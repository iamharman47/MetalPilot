from __future__ import annotations
import json,math,sqlite3,time,uuid
from dataclasses import dataclass
from .venues import PredictionMarket,OrderBook,MarketTrade

@dataclass(frozen=True)
class DataStatus:
    state:str; detail:str; age_seconds:int|None

def check_freshness(observed_at:int|None,now:int,max_age:int)->DataStatus:
    if observed_at is None: return DataStatus('missing','No market observation received',None)
    age=max(0,now-observed_at)
    return DataStatus('fresh' if age<=max_age else 'stale',f'Data age {age}s; limit {max_age}s',age)

def market_phase(market:PredictionMarket,now:int)->str:
    if now<market.start_ts:return 'upcoming'
    if now<market.end_ts:return 'open'
    return 'awaiting_resolution'

def book_imbalance(book:OrderBook)->float|None:
    bid=book.bid_liquidity; ask=book.ask_liquidity; total=bid+ask
    return (bid-ask)/total if total>0 else None

@dataclass(frozen=True)
class Forecast:
    p_up:float;p_down:float;confidence:float;features:dict;quality_status:str;model_name:str='transparent_baseline_v1'

class Strategy:
    name='strategy'
    def forecast(self,features:dict)->Forecast: raise NotImplementedError

class TransparentBaseline(Strategy):
    """Research baseline only; uncalibrated and not evidence of profitability."""
    name='transparent_baseline_v1'
    def __init__(self,max_spread=.20,min_liquidity=1.0): self.max_spread=max_spread;self.min_liquidity=min_liquidity
    def forecast(self,features):
        required=('market_up','momentum','volatility','imbalance','spread','liquidity','seconds_remaining')
        if any(features.get(k) is None for k in required): return Forecast(.5,.5,0.0,dict(features),'missing_inputs',self.name)
        if features['spread']>self.max_spread or features['liquidity']<self.min_liquidity: return Forecast(.5,.5,0.0,dict(features),'poor_market_quality',self.name)
        # Bounded explanatory score, intentionally not trained/calibrated.
        score=(features['market_up']-.5)*1.4 + max(-1,min(1,features['momentum']))*.25 + max(-1,min(1,features['imbalance']))*.15
        score*=max(0,min(1,features['seconds_remaining']/300))
        p=1/(1+math.exp(-score)); confidence=min(1,abs(p-.5)*2)
        return Forecast(p,1-p,confidence,dict(features),'research_only',self.name)

def make_features(up_price,down_price,momentum=None,volatility=None,book_up:OrderBook|None=None,book_down:OrderBook|None=None,seconds_remaining=None):
    if up_price is None or down_price is None: return {'market_up':None,'momentum':momentum,'volatility':volatility,'imbalance':None,'spread':None,'liquidity':None,'seconds_remaining':seconds_remaining}
    if not (0<=up_price<=1 and 0<=down_price<=1): raise ValueError('Market prices must be probabilities in [0,1]')
    books=[b for b in (book_up,book_down) if b]
    spreads=[b.spread for b in books if b.spread is not None]
    imbalances=[book_imbalance(b) for b in books if book_imbalance(b) is not None]
    liquidities=[b.bid_liquidity+b.ask_liquidity for b in books]
    return {'market_up':up_price/(up_price+down_price) if up_price+down_price else .5,'momentum':momentum,'volatility':volatility,'imbalance':sum(imbalances)/len(imbalances) if imbalances else None,'spread':sum(spreads)/len(spreads) if spreads else None,'liquidity':sum(liquidities) if liquidities else None,'seconds_remaining':seconds_remaining}

def save_market(c:sqlite3.Connection,m:PredictionMarket,venue='future_news'):
    with c:
        c.execute('''INSERT INTO prediction_markets VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(market_id) DO UPDATE SET title=excluded.title,start_ts=excluded.start_ts,end_ts=excluded.end_ts,status=excluded.status,rules_text=excluded.rules_text,resolution_source=excluded.resolution_source,source_url=excluded.source_url,source_observed_at=excluded.source_observed_at,updated_at=excluded.updated_at''',(m.market_id,venue,'XAG',m.title,m.start_ts,m.end_ts,'open',m.rules_text,m.resolution_source,m.source_url,m.observed_at,int(time.time())))
        for t in m.tokens: c.execute('INSERT INTO outcome_tokens(token_id,market_id,outcome,current_price,source,observed_at) VALUES(?,?,?,?,?,?) ON CONFLICT(token_id) DO UPDATE SET current_price=excluded.current_price,source=excluded.source,observed_at=excluded.observed_at',(t.token_id,m.market_id,t.outcome,t.current_price,venue,m.observed_at))

def save_book(c,market_id,book):
    with c: c.execute('INSERT INTO orderbook_snapshots(market_id,token_id,observed_at,best_bid,best_ask,spread,bid_liquidity,ask_liquidity,bids_json,asks_json,source,source_url) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(market_id,book.token_id,book.observed_at,book.best_bid,book.best_ask,book.spread,book.bid_liquidity,book.ask_liquidity,json.dumps([x.__dict__ for x in book.bids]),json.dumps([x.__dict__ for x in book.asks]),book.source,book.source_url))

def save_trade(c,t:MarketTrade):
    with c: c.execute('INSERT OR IGNORE INTO market_trades(trade_id,market_id,token_id,trade_ts,price,size,side,source,source_url) VALUES(?,?,?,?,?,?,?,?,?)',(t.trade_id,t.market_id,t.token_id,t.timestamp,t.price,t.size,t.side,t.source,t.source_url))

def save_reference(c,market_id,observed_at,provider,reference_name,price,source_url='',payload_json='{}',is_official_settlement_source=False):
    """Persist a reference observation; callers must explicitly attest official-source status."""
    with c:
        cur=c.execute('INSERT INTO reference_observations(market_id,observed_at,provider,reference_name,price,is_official_settlement_source,source_url,payload_json) VALUES(?,?,?,?,?,?,?,?)',(market_id,observed_at,provider,reference_name,price,int(is_official_settlement_source),source_url,payload_json))
        return cur.lastrowid

def save_forecast(c,market_id,f:Forecast,created_at=None):
    with c:
        cur=c.execute('INSERT INTO forecasts(market_id,created_at,p_up,p_down,confidence,model_name,features_json,quality_status,source) VALUES(?,?,?,?,?,?,?,?,?)',(market_id,created_at or int(time.time()),f.p_up,f.p_down,f.confidence,f.model_name,json.dumps(f.features),f.quality_status,'metalpilot'))
        return cur.lastrowid

class PaperGateway:
    def __init__(self,c,starting_balance,max_position_cost,max_daily_loss,max_open_positions,fee_rate=0.0):
        self.c=c; self.max_position_cost=max_position_cost;self.max_daily_loss=max_daily_loss;self.max_open_positions=max_open_positions;self.fee_rate=fee_rate
        with c:
            c.execute('INSERT OR IGNORE INTO paper_account VALUES(1,?,?,?)',(starting_balance,starting_balance,int(time.time())))
    def balance(self): return float(self.c.execute('SELECT balance FROM paper_account WHERE singleton=1').fetchone()[0])
    def place_market_buy(self,market_id,token_id,outcome,limit_price,quantity,now=None):
        now=now or int(time.time()); cost=limit_price*quantity
        if outcome not in ('UP','DOWN') or not 0<limit_price<=1 or quantity<=0: raise ValueError('Invalid paper order')
        if cost>self.max_position_cost: raise ValueError('Risk limit: max position cost exceeded')
        op=self.c.execute("SELECT COUNT(*) FROM paper_orders WHERE status='filled' AND market_id IN (SELECT market_id FROM prediction_markets WHERE status='open')").fetchone()[0]
        if op>=self.max_open_positions: raise ValueError('Risk limit: max open positions reached')
        today=now-now%86400
        pnl=self.c.execute('SELECT COALESCE(SUM(pnl),0) FROM performance_results WHERE settled_at>=?',(today,)).fetchone()[0]
        if pnl<=-self.max_daily_loss: raise ValueError('Risk limit: daily loss limit reached')
        if cost>self.balance(): raise ValueError('Insufficient paper balance')
        order_id=uuid.uuid4().hex; fee=cost*self.fee_rate
        with self.c:
            self.c.execute("INSERT INTO paper_orders(order_id,market_id,token_id,outcome,side,limit_price,quantity,status,created_at,filled_at,fee,reason) VALUES(?,?,?,?,?,?,?,'filled',?,?,?,?)",(order_id,market_id,token_id,outcome,'BUY',limit_price,quantity,now,now,fee,'paper fill at requested limit; no venue fill evidence'))
            self.c.execute('INSERT INTO simulated_fills(order_id,filled_at,price,quantity,fee,liquidity_assumption) VALUES(?,?,?,?,?,?)',(order_id,now,limit_price,quantity,fee,'optimistic requested-price simulation'))
            self.c.execute('UPDATE paper_account SET balance=balance-?,updated_at=? WHERE singleton=1',(cost+fee,now))
        return order_id
    def settle(self,market_id,winner,resolution_source,source_url='',verified=False,now=None):
        if winner not in ('UP','DOWN','VOID','UNKNOWN'): raise ValueError('Invalid resolution outcome')
        now=now or int(time.time()); m=self.c.execute('SELECT rules_text FROM prediction_markets WHERE market_id=?',(market_id,)).fetchone()
        if not m: raise ValueError('Unknown market')
        orders=self.c.execute("SELECT order_id,outcome,limit_price,quantity,fee FROM paper_orders WHERE market_id=? AND status='filled'",(market_id,)).fetchall()
        with self.c:
            self.c.execute('INSERT OR REPLACE INTO market_resolutions VALUES(?,?,?,?,?,?,?)',(market_id,now,winner,resolution_source,source_url,m['rules_text'],int(verified)))
            self.c.execute("UPDATE prediction_markets SET status='resolved',updated_at=? WHERE market_id=?",(now,market_id))
            for o in orders:
                payout=o['quantity'] if winner==o['outcome'] else (o['limit_price']*o['quantity'] if winner=='VOID' else 0.0)
                cost=o['limit_price']*o['quantity']+o['fee']; pnl=payout-cost
                self.c.execute('UPDATE paper_account SET balance=balance+?,updated_at=? WHERE singleton=1',(payout,now))
                balance=self.balance(); peak=self.c.execute('SELECT MAX(balance_after) FROM performance_results').fetchone()[0] or balance
                dd=max(0.0,(peak-balance)/peak) if peak else 0.0
                self.c.execute('INSERT INTO performance_results(market_id,order_id,settled_at,outcome,payout,pnl,balance_after,drawdown) VALUES(?,?,?,?,?,?,?,?)',(market_id,o['order_id'],now,winner,payout,pnl,balance,dd))
                self.c.execute("UPDATE paper_orders SET status='settled' WHERE order_id=?",(o['order_id'],))
        return len(orders)
