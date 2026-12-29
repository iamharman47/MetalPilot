from metalpilot.collection import CollectionRunner,PaperPolicy
from metalpilot.db import connect
from metalpilot.prediction import PaperGateway
from metalpilot.venues import parse_market,parse_book,parse_trade,FutureNewsAdapter

def payload():
    return {'market_id':'silver-live-fixture','title':'Silver UP/DOWN 5m','instrument':'XAG','start_time':'2024-01-01T00:00:00Z','end_time':'2024-01-01T00:05:00Z','tokens':[{'token_id':'u','outcome':'UP','price':.9},{'token_id':'d','outcome':'DOWN','price':.1}],'resolution_rules':'Fixture only','resolution_source':'fixture','source_url':'fixture://market'}

class ConnectedFixture:
    name='fixture_readonly'
    def connection_status(self): return {'connected':True,'state':'connected'}
    def discover_markets(self): return [parse_market(payload(),observed_at=1704067200)]
    def fetch_orderbook(self,token_id):
        if token_id=='u': return parse_book({'bids':[{'price':.39,'size':20}],'asks':[{'price':.4,'size':30}]},'u',source=self.name,observed_at=1704067201,source_url='fixture://book')
        return parse_book({'bids':[{'price':.49,'size':20}],'asks':[{'price':.5,'size':30}]},'d',source=self.name,observed_at=1704067201,source_url='fixture://book')
    def fetch_trades(self,market_id): return [parse_trade({'trade_id':'t','market_id':market_id,'token_id':'u','timestamp':1704067202,'price':.4,'size':2,'side':'BUY','source_url':'fixture://trade'},source=self.name)]

def test_collection_persists_data_and_forecast_without_trading_by_default(tmp_path):
    db=connect(tmp_path/'collector.sqlite3');r=CollectionRunner(db,ConnectedFixture()).run_once(now=1704067210)
    assert (r.state,r.markets_seen,r.books_saved,r.trades_saved,r.forecasts_saved,r.paper_orders)==('connected',1,2,1,1,0)
    assert db.execute('select count(*) from market_price_observations').fetchone()[0]==1
    row=db.execute('select source,source_url from orderbook_snapshots limit 1').fetchone()
    assert row['source']=='fixture_readonly' and row['source_url']=='fixture://book'
    assert db.execute('select created_at from forecasts').fetchone()[0]==1704067200

def test_forecast_can_create_only_liquidity_capped_paper_entry(tmp_path):
    db=connect(tmp_path/'paper-collector.sqlite3')
    gateway=PaperGateway(db,100,100,50,2,.01)
    r=CollectionRunner(db,ConnectedFixture(),paper_gateway=gateway,paper_policy=PaperPolicy(True,.08,10)).run_once(now=1704067210)
    assert r.paper_orders==1
    fill=db.execute('select price,quantity,fee from simulated_fills').fetchone()
    assert fill['price']==.4 and fill['quantity']<=30 and fill['fee']==.1

def test_disconnected_adapter_does_not_claim_collection(tmp_path):
    db=connect(tmp_path/'offline.sqlite3');r=CollectionRunner(db,FutureNewsAdapter()).run_once()
    assert r.state=='integration_unavailable' and r.markets_seen==0
    assert db.execute('select count(*) from market_price_observations').fetchone()[0]==0

def test_stale_quote_is_not_forecast_or_paper_traded(tmp_path):
    db=connect(tmp_path/'stale.sqlite3');gateway=PaperGateway(db,100,100,50,2)
    r=CollectionRunner(db,ConnectedFixture(),paper_gateway=gateway,paper_policy=PaperPolicy(True,.01,10),max_data_age_seconds=2).run_once(now=1704067210)
    assert r.stale_markets==1 and r.forecasts_saved==0 and r.paper_orders==0
    assert db.execute('select count(*) from market_price_observations').fetchone()[0]==0
