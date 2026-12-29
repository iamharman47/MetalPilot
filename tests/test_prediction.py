import pytest
from metalpilot.db import connect
from metalpilot.venues import parse_market,parse_book,parse_trade,ParseError,FutureNewsAdapter,VenueUnavailable
from metalpilot.prediction import (check_freshness,market_phase,make_features,TransparentBaseline,PaperGateway,save_market,save_book,save_trade,save_reference)

def market_payload():
    return {'market_id':'xag-5m-100','title':'Silver UP/DOWN 5m','start_time':'2024-01-01T00:00:00Z','end_time':'2024-01-01T00:05:00Z','tokens':[{'token_id':'up-1','outcome':'UP','price':.54},{'token_id':'dn-1','outcome':'DOWN','price':.46}],'resolution_rules':'Use the market-published rules','resolution_source':'future.news rules','source_url':'https://future.news/example'}

def seeded(tmp_path):
    db=connect(tmp_path/'pm.sqlite3'); m=parse_market(market_payload(),observed_at=1704067200);save_market(db,m);return db,m

def test_market_parsing_and_timezone_normalization():
    m=parse_market(market_payload(),observed_at=123)
    assert m.market_id=='xag-5m-100' and m.start_ts==1704067200 and m.end_ts==1704067500
    assert {t.outcome for t in m.tokens}=={'UP','DOWN'}

def test_market_rejects_naive_or_bad_interval():
    p=market_payload();p['start_time']='2024-01-01T00:00:00'
    with pytest.raises(ParseError):parse_market(p)
    p=market_payload();p['end_time']=p['start_time']
    with pytest.raises(ParseError):parse_market(p)
    p=market_payload();p['instrument']='BTC'
    with pytest.raises(ParseError):parse_market(p)
    p=market_payload();p['end_time']='2024-01-01T00:06:00Z'
    with pytest.raises(ParseError):parse_market(p)

def test_book_spread_and_liquidity_validation():
    b=parse_book({'bids':[{'price':.4,'size':10}],'asks':[{'price':.5,'size':4}]},'up',observed_at=2)
    assert b.spread==pytest.approx(.1) and b.bid_liquidity==pytest.approx(4) and b.ask_liquidity==pytest.approx(2)
    with pytest.raises(ParseError):parse_book({'bids':[{'price':.7,'size':1}],'asks':[{'price':.6,'size':1}]},'x')

def test_trade_and_reference_provenance(tmp_path):
    db,m=seeded(tmp_path)
    trade=parse_trade({'trade_id':'t1','market_id':m.market_id,'token_id':'up-1','timestamp':'2024-01-01T00:01:00Z','price':.55,'size':4,'side':'BUY','source_url':'fixture://trade'})
    save_trade(db,trade);save_reference(db,m.market_id,m.start_ts+60,'fixture','observed silver reference',24.5,'fixture://ref')
    assert db.execute('select source_url from market_trades').fetchone()[0]=='fixture://trade'
    assert db.execute('select is_official_settlement_source from reference_observations').fetchone()[0]==0
    db.close()

def test_stale_and_missing_data_detection():
    assert check_freshness(None,100,10).state=='missing'
    assert check_freshness(95,100,10).state=='fresh'
    assert check_freshness(80,100,10).state=='stale'

def test_market_lifecycle():
    m=parse_market(market_payload())
    assert market_phase(m,m.start_ts-1)=='upcoming'
    assert market_phase(m,m.start_ts)=='open'
    assert market_phase(m,m.end_ts)=='awaiting_resolution'

def test_probability_features_and_strategy():
    bu=parse_book({'bids':[{'price':.5,'size':20}],'asks':[{'price':.55,'size':20}]},'up')
    bd=parse_book({'bids':[{'price':.4,'size':20}],'asks':[{'price':.45,'size':20}]},'down')
    features=make_features(.6,.4,momentum=.5,volatility=.2,book_up=bu,book_down=bd,seconds_remaining=120)
    forecast=TransparentBaseline().forecast(features)
    assert 0<=forecast.p_up<=1 and forecast.p_up+forecast.p_down==pytest.approx(1)
    assert forecast.p_up>.5 and forecast.quality_status=='research_only'
    assert TransparentBaseline().forecast({'market_up':None}).quality_status=='missing_inputs'

def test_save_market_book_and_provenance(tmp_path):
    db,m=seeded(tmp_path); b=parse_book({'bids':[{'price':.4,'size':3}],'asks':[{'price':.5,'size':2}]},'up-1',observed_at=1704067210,source_url='test://book');save_book(db,m.market_id,b)
    assert db.execute('select count(*) from prediction_markets').fetchone()[0]==1
    assert db.execute('select source_url from orderbook_snapshots').fetchone()[0]=='test://book'
    assert db.execute('select count(*) from outcome_tokens').fetchone()[0]==2
    db.close()

def test_paper_fill_settlement_and_performance(tmp_path):
    db,m=seeded(tmp_path); gw=PaperGateway(db,100,20,50,2,.01)
    oid=gw.place_market_buy(m.market_id,'up-1','UP',.5,10,now=m.start_ts)
    assert db.execute('select status from paper_orders where order_id=?',(oid,)).fetchone()[0]=='filled'
    assert gw.balance()==pytest.approx(94.95)
    assert gw.settle(m.market_id,'UP','fixture','fixture://resolved',True,now=m.end_ts)==1
    assert gw.balance()==pytest.approx(104.95)
    row=db.execute('select pnl,drawdown from performance_results').fetchone()
    assert row['pnl']==pytest.approx(4.95) and row['drawdown']==0

def test_paper_risk_limits(tmp_path):
    db,m=seeded(tmp_path); gw=PaperGateway(db,100,5,50,2)
    with pytest.raises(ValueError,match='max position cost'):gw.place_market_buy(m.market_id,'up-1','UP',.5,20)

def test_future_news_adapter_stays_disconnected_without_supported_api():
    a=FutureNewsAdapter();assert a.connection_status()['state']=='integration_unavailable'
    with pytest.raises(VenueUnavailable):a.discover_markets()
