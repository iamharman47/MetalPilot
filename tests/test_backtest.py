import json
import pytest
from metalpilot.db import connect
from metalpilot.backtest import import_history, Replay, MomentumStrategy, CombinedStrategy, run_backtest

def fixture_rows():
    return [
      {'type':'quote','market_id':'m1','timestamp':100,'up_price':.50,'down_price':.50,'source':'fixture','source_url':'fixture://q1'},
      {'type':'book','market_id':'m1','timestamp':100,'outcome':'UP','bids':[{'price':.48,'size':20}],'asks':[{'price':.50,'size':20}],'source':'fixture'},
      {'type':'quote','market_id':'m1','timestamp':160,'up_price':.60,'down_price':.40,'source':'fixture'},
      {'type':'book','market_id':'m1','timestamp':160,'outcome':'UP','bids':[{'price':.58,'size':20}],'asks':[{'price':.60,'size':20}],'source':'fixture'},
      {'type':'quote','market_id':'m1','timestamp':220,'up_price':.70,'down_price':.30,'source':'fixture'},
      {'type':'resolution','market_id':'m1','timestamp':400,'winner':'UP','resolution_source':'fixture supplied rules','verified':True,'source':'fixture'}]

def seeded(tmp_path):
    db=connect(tmp_path/'bt.sqlite3'); path=tmp_path/'history.json';path.write_text(json.dumps({'events':fixture_rows()})); assert import_history(db,path)==6; return db

def test_json_import_provenance_and_validation(tmp_path):
    db=seeded(tmp_path)
    row=db.execute('select source,source_url,imported_at from historical_quotes order by id limit 1').fetchone()
    assert row['source']=='fixture' and row['source_url']=='fixture://q1' and row['imported_at']>0
    bad=tmp_path/'bad.json';bad.write_text(json.dumps([{'type':'quote','market_id':'x','timestamp':'2024-01-01T00:00:00','up_price':.5,'down_price':.5,'source':'x'}]))
    with pytest.raises(Exception):import_history(db,bad)

def test_csv_import(tmp_path):
    db=connect(tmp_path/'c.sqlite3');p=tmp_path/'q.csv';p.write_text('type,market_id,timestamp,up_price,down_price,source\nquote,m,100,.4,.6,archive\n')
    assert import_history(db,p)==1

def test_replay_chronology_and_no_lookahead(tmp_path):
    db=seeded(tmp_path);obs=list(Replay(db,'m1').observations())
    assert [x.timestamp for x in obs]==[100,160,220]
    assert obs[0].features['momentum'] is None
    assert obs[1].features['momentum']==pytest.approx(.1)
    assert obs[2].features['momentum']==pytest.approx(.1)
    # A future book cannot enter the earlier observation.
    assert obs[0].features['spread']==pytest.approx(.02)

def test_strategy_forecasts_and_backtest_metrics(tmp_path):
    db=seeded(tmp_path);results=run_backtest(db,strategies=[MomentumStrategy(),CombinedStrategy()],fee_rate=.01,edge_threshold=.02,stake=10)
    assert len(results)==2 and results[0].forecasts==3
    assert results[0].brier is not None and 0<=results[0].accuracy<=1
    assert results[0].trades==0 and results[0].net_pnl==0
    assert results[0].calibration

def test_fees_and_no_fill_without_historical_ask(tmp_path):
    db=seeded(tmp_path)
    # Remove books: no valid ask means no simulated fill.
    db.execute('delete from historical_books');db.commit()
    r=run_backtest(db,strategies=[CombinedStrategy()],fee_rate=.1)[0]
    assert r.trades==0 and r.net_pnl==0
