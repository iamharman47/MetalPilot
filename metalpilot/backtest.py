"""Documented historical import, point-in-time replay, strategies and backtesting.

Input records are venue observations, never generated prices. JSON accepts a list of
event objects; CSV uses one event per row. See README for exact fields.
"""
from __future__ import annotations

import csv
import json
import math
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .prediction import Forecast
from .venues import ParseError, utc_epoch


def _number(v: Any, name: str, minimum: float | None = None, maximum: float | None = None) -> float:
    try: n = float(v)
    except (TypeError, ValueError) as e: raise ValueError(f"{name} must be numeric") from e
    if not math.isfinite(n) or (minimum is not None and n < minimum) or (maximum is not None and n > maximum):
        raise ValueError(f"{name} is outside allowed range")
    return n


def load_records(path: Path) -> list[dict[str, Any]]:
    """Read .json (array or {events:[...]}) or .csv without weakening provenance."""
    if path.suffix.lower() == '.json':
        raw = json.loads(path.read_text(encoding='utf-8'))
        rows = raw.get('events') if isinstance(raw, dict) else raw
    elif path.suffix.lower() == '.csv':
        with path.open(newline='', encoding='utf-8-sig') as f: rows = list(csv.DictReader(f))
    else: raise ValueError('Historical files must be .csv or .json')
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows): raise ValueError('Input must contain an array of event objects')
    return rows


def normalize_event(row: dict[str, Any], default_source: str | None = None) -> dict[str, Any]:
    kind = str(row.get('type', '')).lower()
    if kind not in {'quote', 'book', 'trade', 'resolution'}: raise ValueError('type must be quote, book, trade, or resolution')
    raw_ts=row['timestamp']
    if isinstance(raw_ts,str) and raw_ts.strip().replace('.','',1).isdigit(): raw_ts=float(raw_ts) if '.' in raw_ts else int(raw_ts)
    ts = utc_epoch(raw_ts)
    market = str(row['market_id']).strip(); source = str(row.get('source') or default_source or '').strip()
    if not market or not source: raise ValueError('market_id and source provenance are required')
    out = {'type': kind, 'timestamp': ts, 'market_id': market, 'source': source,
           'source_url': str(row.get('source_url') or ''), 'raw': dict(row)}
    if kind == 'quote':
        out['up_price'] = _number(row.get('up_price'), 'up_price', 0, 1)
        out['down_price'] = _number(row.get('down_price'), 'down_price', 0, 1)
    elif kind == 'book':
        out['outcome'] = str(row.get('outcome', '')).upper()
        if out['outcome'] not in ('UP', 'DOWN'): raise ValueError('book outcome must be UP or DOWN')
        for side in ('bids', 'asks'):
            levels = row.get(side, [])
            if isinstance(levels, str): levels = json.loads(levels or '[]')
            if not isinstance(levels, list): raise ValueError(f'{side} must be a JSON array')
            out[side] = [{'price': _number(x['price'], 'level price', 0, 1), 'size': _number(x['size'], 'level size', 0)} for x in levels]
    elif kind == 'trade':
        out.update(token_id=str(row['token_id']), trade_id=str(row['trade_id']), outcome=str(row.get('outcome','')).upper(), price=_number(row['price'],'price',0,1), size=_number(row['size'],'size',0), side=row.get('side'))
        if out['outcome'] not in ('UP','DOWN'): raise ValueError('trade outcome must be UP or DOWN')
    else:
        out['winner'] = str(row['winner']).upper()
        if out['winner'] not in ('UP','DOWN','VOID','UNKNOWN'): raise ValueError('invalid resolution winner')
        if not row.get('resolution_source'): raise ValueError('resolution_source is required')
        out['resolution_source'] = str(row['resolution_source'])
        out['verified'] = str(row.get('verified', False)).lower() in ('true','1','yes')
    return out


def import_history(db: sqlite3.Connection, path: Path, source: str | None = None) -> int:
    records = [normalize_event(x, source) for x in load_records(path)]
    # Stable ordering and transactional write; record original provenance and import timestamp.
    records.sort(key=lambda x: (x['timestamp'], x['market_id']))
    imported_at = int(time.time())
    with db:
        for e in records:
            mid, ts, src, url = e['market_id'], e['timestamp'], e['source'], e['source_url']
            if e['type'] == 'quote':
                db.execute('INSERT INTO historical_quotes(market_id,observed_at,up_price,down_price,source,source_url,imported_at) VALUES(?,?,?,?,?,?,?)',(mid,ts,e['up_price'],e['down_price'],src,url,imported_at))
            elif e['type'] == 'book':
                db.execute('INSERT INTO historical_books(market_id,outcome,observed_at,bids_json,asks_json,source,source_url,imported_at) VALUES(?,?,?,?,?,?,?,?)',(mid,e['outcome'],ts,json.dumps(e['bids']),json.dumps(e['asks']),src,url,imported_at))
            elif e['type'] == 'trade':
                db.execute('INSERT OR IGNORE INTO historical_trades(trade_id,market_id,token_id,outcome,trade_ts,price,size,side,source,source_url,imported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(e['trade_id'],mid,e['token_id'],e['outcome'],ts,e['price'],e['size'],e.get('side'),src,url,imported_at))
            else:
                db.execute('INSERT OR REPLACE INTO historical_resolutions(market_id,resolved_at,winner,resolution_source,source,source_url,verified,imported_at) VALUES(?,?,?,?,?,?,?,?)',(mid,ts,e['winner'],e['resolution_source'],src,url,int(e['verified']),imported_at))
    return len(records)


@dataclass(frozen=True)
class Observation:
    timestamp: int
    market_id: str
    features: dict[str, float | None]
    source: str


class Replay:
    """Replay quotes in timestamp order. A quote is scored from prior quotes only."""
    def __init__(self, db: sqlite3.Connection, market_id: str): self.db, self.market_id = db, market_id
    def observations(self) -> Iterable[Observation]:
        rows = self.db.execute('SELECT * FROM historical_quotes WHERE market_id=? ORDER BY observed_at,id',(self.market_id,)).fetchall()
        prior: list[sqlite3.Row] = []
        for r in rows:
            up, down = float(r['up_price']), float(r['down_price'])
            momentum = None; volatility = None
            if len(prior) >= 1:
                prev = prior[-1]['up_price']; momentum = up - prev
            if len(prior) >= 2:
                changes = [float(prior[i]['up_price'])-float(prior[i-1]['up_price']) for i in range(1,len(prior))]
                mean = sum(changes)/len(changes); volatility = math.sqrt(sum((x-mean)**2 for x in changes)/len(changes))
            book_rows = self.db.execute('SELECT outcome,bids_json,asks_json FROM historical_books WHERE market_id=? AND observed_at<=? ORDER BY observed_at DESC,id DESC',(self.market_id,r['observed_at'])).fetchall()
            by = {}
            for b in book_rows:
                by.setdefault(b['outcome'], b)
            spreads=[]; imbalances=[]; liquidity=[]
            for b in by.values():
                bids,asks=json.loads(b['bids_json']),json.loads(b['asks_json'])
                bb=max((x['price'] for x in bids),default=None); ba=min((x['price'] for x in asks),default=None)
                if bb is not None and ba is not None: spreads.append(ba-bb)
                bid=sum(x['price']*x['size'] for x in bids); ask=sum(x['price']*x['size'] for x in asks)
                if bid+ask: imbalances.append((bid-ask)/(bid+ask))
                liquidity.append(bid+ask)
            market = self.db.execute('SELECT start_ts,end_ts FROM prediction_markets WHERE market_id=?',(self.market_id,)).fetchone()
            remaining=max(0,market['end_ts']-r['observed_at']) if market else None
            features={'market_up':up/(up+down) if up+down else .5,'momentum':momentum,'volatility':volatility,
                      'imbalance':sum(imbalances)/len(imbalances) if imbalances else None,
                      'spread':sum(spreads)/len(spreads) if spreads else None,
                      'liquidity':sum(liquidity) if liquidity else None,'seconds_remaining':remaining}
            yield Observation(r['observed_at'],self.market_id,features,r['source'])
            prior.append(r)


class Strategy:
    name='strategy'
    def forecast(self, f: dict[str, Any]) -> Forecast: raise NotImplementedError

class _Signal(Strategy):
    key=''; scale=1.0
    def forecast(self,f):
        x=f.get(self.key)
        if x is None: return Forecast(.5,.5,0,dict(f),'missing_inputs',self.name)
        p=1/(1+math.exp(-max(-8,min(8,float(x)*self.scale))))
        return Forecast(p,1-p,abs(p-.5)*2,dict(f),'research_only',self.name)

class MomentumStrategy(_Signal): name='momentum_v1'; key='momentum'; scale=4.0
class VolatilityStrategy(_Signal):
    name='volatility_v1'; key='volatility'; scale=1.0
    def forecast(self,f):
        v=f.get('volatility')
        if v is None or f.get('momentum') is None: return Forecast(.5,.5,0,dict(f),'missing_inputs',self.name)
        return Forecast(.5+max(-.45,min(.45,float(f['momentum'])/(1+float(v)*100))),.5-max(-.45,min(.45,float(f['momentum'])/(1+float(v)*100))),0,dict(f),'research_only',self.name)
class BookImbalanceStrategy(_Signal): name='book_imbalance_v1'; key='imbalance'; scale=2.0
class MarketImpliedStrategy(_Signal):
    name='market_implied_v1'; key='market_up'; scale=1.0
    def forecast(self,f):
        x=f.get('market_up')
        return Forecast(float(x),1-float(x),0,dict(f),'research_only',self.name) if x is not None else Forecast(.5,.5,0,dict(f),'missing_inputs',self.name)
class CombinedStrategy(Strategy):
    name='combined_v1'
    def forecast(self,f):
        vals=[]
        for key,weight in (('market_up',.4),('momentum',.25),('imbalance',.2)):
            x=f.get(key)
            if x is not None: vals.append((float(x) if key=='market_up' else .5+.5*max(-1,min(1,float(x))),weight))
        if not vals: return Forecast(.5,.5,0,dict(f),'missing_inputs',self.name)
        total=sum(w for _,w in vals); p=sum(x*w for x,w in vals)/total
        return Forecast(p,1-p,abs(p-.5)*2,dict(f),'research_only',self.name)

STRATEGIES=(MomentumStrategy(),VolatilityStrategy(),BookImbalanceStrategy(),MarketImpliedStrategy(),CombinedStrategy())


@dataclass(frozen=True)
class BacktestResult:
    strategy: str; forecasts: int; correct: int; accuracy: float|None; brier: float|None
    trades: int; wins: int; win_rate: float|None; net_pnl: float; max_drawdown: float; calibration: list[dict[str,float|int]]

def _metrics(strategy: str, scored: list[tuple[float,int]], pnls: list[float]) -> BacktestResult:
    correct=sum((p>=.5)==bool(y) for p,y in scored); brier=sum((p-y)**2 for p,y in scored)/len(scored) if scored else None
    bins=[]
    for i in range(10):
        group=[(p,y) for p,y in scored if i/10<=p<(i+1)/10 or (i==9 and p==1)]
        if group: bins.append({'bin_low':i/10,'bin_high':(i+1)/10,'count':len(group),'mean_probability':sum(x for x,_ in group)/len(group),'observed_rate':sum(y for _,y in group)/len(group)})
    bal=peak=0.; dd=0.
    for p in pnls:
        bal+=p;peak=max(peak,bal);dd=max(dd,peak-bal)
    wins=sum(x>0 for x in pnls)
    return BacktestResult(strategy,len(scored),correct,correct/len(scored) if scored else None,brier,len(pnls),wins,wins/len(pnls) if pnls else None,sum(pnls),dd,bins)


def run_backtest(db: sqlite3.Connection, market_ids: list[str] | None = None,
                 strategies: Iterable[Strategy] = STRATEGIES, fee_rate: float=0.0,
                 edge_threshold: float=.08, stake: float=10.0) -> list[BacktestResult]:
    """Score only verified resolutions. Paper entry buys UP/DOWN at observed quote + fee.

    Requires observed side price <= 1-edge_threshold. No future event is visible to forecast.
    At market resolution winning contract pays $1; losing contract pays zero.
    """
    if not 0<=fee_rate<1 or stake<=0 or not 0<=edge_threshold<1: raise ValueError('invalid execution assumptions')
    ids=market_ids or [r[0] for r in db.execute('SELECT market_id FROM historical_resolutions WHERE verified=1 ORDER BY market_id')]
    results=[]
    for strat in strategies:
        scored=[]; pnls=[]
        for mid in ids:
            res=db.execute('SELECT winner FROM historical_resolutions WHERE market_id=? AND verified=1',(mid,)).fetchone()
            if not res or res['winner'] not in ('UP','DOWN'): continue
            for obs in Replay(db,mid).observations():
                f=strat.forecast(obs.features); y=int(res['winner']=='UP'); scored.append((f.p_up,y))
                if f.quality_status=='missing_inputs': continue
                side='UP' if f.p_up>=.5 else 'DOWN'; prob=f.p_up if side=='UP' else f.p_down
                # Marketable ask if recorded, otherwise no execution. Never fill from mid/last trade.
                br=db.execute('SELECT asks_json FROM historical_books WHERE market_id=? AND outcome=? AND observed_at<=? ORDER BY observed_at DESC,id DESC LIMIT 1',(mid,side,obs.timestamp)).fetchone()
                if br:
                    asks=json.loads(br['asks_json']); ask=min((x['price'] for x in asks),default=None)
                else: ask=None
                if ask is None or prob-ask<edge_threshold: continue
                qty=stake/ask
                fee=stake*fee_rate
                payout=qty if res['winner']==side else 0.0
                pnls.append(payout-stake-fee)
        results.append(_metrics(strat.name,scored,pnls))
    return results


def format_report(results: list[BacktestResult]) -> str:
    lines=['Strategy | Forecasts | Accuracy | Brier | Trades | Win rate | Net P/L | Max DD','-'*88]
    for r in results:
        pct=lambda x: 'n/a' if x is None else f'{x:.1%}'
        lines.append(f'{r.strategy} | {r.forecasts} | {pct(r.accuracy)} | {"n/a" if r.brier is None else f"{r.brier:.4f}"} | {r.trades} | {pct(r.win_rate)} | ${r.net_pnl:.2f} | ${r.max_drawdown:.2f}')
    return '\n'.join(lines)

