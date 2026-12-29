from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime,timezone
from typing import Protocol,Any

class VenueUnavailable(RuntimeError): pass
class ParseError(ValueError): pass

def utc_epoch(value: str|int|float) -> int:
    if isinstance(value,(int,float)):
        n=int(value); return n//1000 if n>10_000_000_000 else n
    try:
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        if dt.tzinfo is None: raise ParseError('Market timestamps must include a timezone')
        return int(dt.astimezone(timezone.utc).timestamp())
    except ParseError: raise
    except Exception as exc: raise ParseError(f'Invalid market timestamp: {value!r}') from exc

@dataclass(frozen=True)
class OutcomeToken:
    token_id:str; outcome:str; current_price:float|None=None

@dataclass(frozen=True)
class PredictionMarket:
    market_id:str; title:str; start_ts:int; end_ts:int; tokens:tuple[OutcomeToken,...]
    rules_text:str; resolution_source:str; source_url:str; observed_at:int

@dataclass(frozen=True)
class BookLevel:
    price:float; size:float

@dataclass(frozen=True)
class OrderBook:
    token_id:str; observed_at:int; bids:tuple[BookLevel,...]; asks:tuple[BookLevel,...]; source:str; source_url:str=''
    @property
    def best_bid(self): return max((x.price for x in self.bids),default=None)
    @property
    def best_ask(self): return min((x.price for x in self.asks),default=None)
    @property
    def spread(self): return self.best_ask-self.best_bid if self.best_bid is not None and self.best_ask is not None else None
    @property
    def bid_liquidity(self): return sum(x.price*x.size for x in self.bids)
    @property
    def ask_liquidity(self): return sum(x.price*x.size for x in self.asks)

@dataclass(frozen=True)
class MarketTrade:
    trade_id:str; market_id:str; token_id:str; timestamp:int; price:float; size:float; side:str|None; source:str; source_url:str=''

def parse_trade(data:dict[str,Any],source='future_news')->MarketTrade:
    try:
        item=MarketTrade(str(data['trade_id']),str(data['market_id']),str(data['token_id']),utc_epoch(data['timestamp']),float(data['price']),float(data['size']),None if data.get('side') is None else str(data['side']).upper(),source,str(data.get('source_url') or ''))
    except Exception as exc: raise ParseError(f'Malformed trade: {exc}') from exc
    if not item.trade_id or not item.market_id or not item.token_id or not 0<=item.price<=1 or item.size<0: raise ParseError('Invalid trade fields')
    if item.side not in (None,'BUY','SELL','UP','DOWN'): raise ParseError('Unknown trade side')
    return item

def parse_market(data:dict[str,Any],venue='future_news',observed_at:int|None=None)->PredictionMarket:
    try:
        market_id=str(data['market_id']); title=str(data['title']); start=utc_epoch(data['start_time']); end=utc_epoch(data['end_time'])
        tokens=tuple(OutcomeToken(str(t['token_id']),str(t['outcome']).upper(),None if t.get('price') is None else float(t['price'])) for t in data['tokens'])
        rules=str(data.get('resolution_rules') or ''); ref=str(data.get('resolution_source') or '')
        got={t.outcome for t in tokens}
    except ParseError: raise
    except Exception as exc: raise ParseError(f'Malformed prediction market: {exc}') from exc
    if not market_id or not title or end<=start: raise ParseError('Market identity/title/times invalid')
    if end-start!=300: raise ParseError('MetalPilot accepts only five-minute silver markets')
    if data.get('instrument','XAG')!='XAG': raise ParseError('Only XAG silver markets are supported')
    if got!={'UP','DOWN'} or len(tokens)!=2: raise ParseError('Silver market must have exactly UP and DOWN outcome tokens')
    if any(t.current_price is not None and not 0<=t.current_price<=1 for t in tokens): raise ParseError('Outcome price must be in [0,1]')
    return PredictionMarket(market_id,title,start,end,tokens,rules,ref,str(data.get('source_url') or ''),observed_at or int(datetime.now(timezone.utc).timestamp()))

def parse_book(data:dict[str,Any],token_id:str,source='future_news',observed_at:int|None=None,source_url='')->OrderBook:
    def levels(key):
        vals=[]
        for x in data.get(key,[]):
            price=float(x['price']); size=float(x['size'])
            if not (0<=price<=1) or size<0: raise ParseError('Invalid order-book level')
            vals.append(BookLevel(price,size))
        return tuple(vals)
    bids,asks=levels('bids'),levels('asks')
    bid=max((x.price for x in bids),default=None); ask=min((x.price for x in asks),default=None)
    if bid is not None and ask is not None and bid>ask: raise ParseError('Crossed order book')
    return OrderBook(token_id,observed_at or int(datetime.now(timezone.utc).timestamp()),bids,asks,source,source_url)

class VenueAdapter(Protocol):
    name:str
    def connection_status(self)->dict[str,Any]: ...
    def discover_markets(self)->list[PredictionMarket]: ...
    def fetch_orderbook(self,token_id:str)->OrderBook: ...
    def fetch_trades(self,market_id:str)->list[MarketTrade]: ...

class FutureNewsAdapter:
    """Future.news adapter boundary. No supported public market-data API is documented/configured.

    Public pages are not a supported API. This adapter intentionally does not scrape page internals,
    reuse browser sessions, authenticate, sign, or submit orders.
    """
    name='future_news'
    def __init__(self,supported_interface_available=False): self.supported_interface_available=supported_interface_available
    def connection_status(self):
        if not self.supported_interface_available: return {'connected':False,'state':'integration_unavailable','detail':'No supported public Future.news data interface is configured','observed_at':int(datetime.now(timezone.utc).timestamp())}
        return {'connected':False,'state':'not_implemented','detail':'A supported Future.news interface must be implemented and verified'}
    def _blocked(self): raise VenueUnavailable('Future.news supported public data interface is not available/configured; no undocumented endpoint is used')
    def discover_markets(self): self._blocked()
    def fetch_orderbook(self,token_id): self._blocked()
    def fetch_trades(self,market_id): self._blocked()
