"""Provider-neutral read-only market collection and paper-only research decisions."""
from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from .prediction import (Forecast, PaperGateway, Strategy, TransparentBaseline,
                         make_features, save_book, save_forecast, save_market,
                         save_trade)
from .venues import OrderBook, VenueAdapter, VenueUnavailable


@dataclass(frozen=True)
class PaperPolicy:
    enabled: bool = False
    edge_threshold: float = 0.08
    stake: float = 10.0

    def __post_init__(self):
        if not 0 <= self.edge_threshold < 1 or self.stake <= 0:
            raise ValueError('Invalid paper policy')


@dataclass(frozen=True)
class CollectionResult:
    state: str
    markets_seen: int = 0
    books_saved: int = 0
    trades_saved: int = 0
    forecasts_saved: int = 0
    paper_orders: int = 0
    detail: str = ''
    stale_markets: int = 0


def _momentum_and_volatility(db: sqlite3.Connection, market_id: str, up: float):
    rows = db.execute('SELECT up_price FROM market_price_observations WHERE market_id=? ORDER BY observed_at DESC,id DESC LIMIT 20',(market_id,)).fetchall()
    prior = [float(r['up_price']) for r in reversed(rows)]
    momentum = up-prior[-1] if prior else 0.0
    changes = [prior[i]-prior[i-1] for i in range(1,len(prior))]
    if len(prior) >= 2: changes.append(up-prior[-1])
    if len(changes) < 2: return momentum, 0.0
    mean = sum(changes)/len(changes)
    vol = math.sqrt(sum((x-mean)**2 for x in changes)/len(changes))
    return momentum, vol


def _ask_level(book: OrderBook | None):
    if book is None or book.best_ask is None: return None
    return next((level for level in book.asks if level.price == book.best_ask), None)


class CollectionRunner:
    """Poll a supported venue adapter; this class itself does not perform networking."""
    def __init__(self, db: sqlite3.Connection, adapter: VenueAdapter,
                 strategy: Strategy | None = None, paper_gateway: PaperGateway | None = None,
                 paper_policy: PaperPolicy | None = None, max_data_age_seconds: int = 10):
        self.db, self.adapter = db, adapter
        self.strategy = strategy or TransparentBaseline()
        self.paper_gateway = paper_gateway
        self.paper_policy = paper_policy or PaperPolicy()
        if max_data_age_seconds <= 0: raise ValueError('max_data_age_seconds must be positive')
        self.max_data_age_seconds=max_data_age_seconds
        if self.paper_policy.enabled and self.paper_gateway is None:
            raise ValueError('Enabled paper policy requires a PaperGateway')

    def run_once(self, now: int | None = None) -> CollectionResult:
        now = int(time.time()) if now is None else int(now)
        status = self.adapter.connection_status()
        if not status.get('connected'):
            return CollectionResult(str(status.get('state','disconnected')),detail=str(status.get('detail','Venue unavailable')))
        try:
            markets = self.adapter.discover_markets()
        except VenueUnavailable as exc:
            return CollectionResult('integration_unavailable',detail=str(exc))
        books_saved=trades_saved=forecasts_saved=paper_orders=stale_markets=0
        for market in markets:
            save_market(self.db,market,self.adapter.name)
            books: dict[str,OrderBook] = {}
            for token in market.tokens:
                try: book=self.adapter.fetch_orderbook(token.token_id)
                except VenueUnavailable: continue
                save_book(self.db,market.market_id,book); books_saved+=1
                if 0 <= now-book.observed_at <= self.max_data_age_seconds:
                    books[token.outcome]=book
            for trade in self.adapter.fetch_trades(market.market_id):
                save_trade(self.db,trade); trades_saved+=1
            prices={t.outcome:t.current_price for t in market.tokens}
            up,down=prices.get('UP'),prices.get('DOWN')
            if up is None or down is None:
                continue
            age=now-market.observed_at
            if age < 0 or age > self.max_data_age_seconds:
                stale_markets+=1
                continue
            momentum,volatility=_momentum_and_volatility(self.db,market.market_id,up)
            with self.db:
                self.db.execute('INSERT INTO market_price_observations(market_id,observed_at,up_price,down_price,source,source_url) VALUES(?,?,?,?,?,?)',(market.market_id,market.observed_at,up,down,self.adapter.name,market.source_url))
            features=make_features(up,down,momentum,volatility,books.get('UP'),books.get('DOWN'),max(0,market.end_ts-now))
            forecast=self.strategy.forecast(features)
            save_forecast(self.db,market.market_id,forecast,created_at=market.observed_at)
            forecasts_saved+=1
            if self.paper_policy.enabled and forecast.quality_status not in ('missing_inputs','poor_market_quality'):
                existing=self.db.execute("SELECT 1 FROM paper_orders WHERE market_id=? AND status IN ('filled','settled') LIMIT 1",(market.market_id,)).fetchone()
                if existing: continue
                candidates=[]
                for outcome,prob in (('UP',forecast.p_up),('DOWN',forecast.p_down)):
                    book=books.get(outcome); level=_ask_level(book)
                    if level and prob-level.price >= self.paper_policy.edge_threshold and level.size>0:
                        candidates.append((prob-level.price,outcome,level,book))
                if candidates:
                    _,outcome,level,book=max(candidates,key=lambda x:x[0])
                    # Respect best ask size and configured max position cost.
                    cost=min(self.paper_policy.stake,level.price*level.size,self.paper_gateway.max_position_cost)
                    if cost>0:
                        qty=cost/level.price
                        token=next(t for t in market.tokens if t.outcome==outcome)
                        try:
                            self.paper_gateway.place_market_buy(market.market_id,token.token_id,outcome,level.price,qty,now=now)
                            paper_orders+=1
                        except ValueError:
                            pass  # Risk rejection is expected and remains a no-trade outcome.
        detail='Read-only collection; paper orders are simulated only'
        if stale_markets: detail+=f'; skipped {stale_markets} stale/future quote(s)'
        return CollectionResult('connected',len(markets),books_saved,trades_saved,forecasts_saved,paper_orders,detail,stale_markets)


def run_poll_loop(runner: CollectionRunner, interval_seconds: float, stop_event: Any | None = None,
                  on_result=None):
    if interval_seconds <= 0: raise ValueError('interval_seconds must be positive')
    while stop_event is None or not stop_event.is_set():
        result=runner.run_once()
        if on_result: on_result(result)
        if stop_event is None: time.sleep(interval_seconds)
        elif stop_event.wait(interval_seconds): break
