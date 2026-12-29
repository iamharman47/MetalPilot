import sqlite3,pytest
from metalpilot.config import load_config,validate_config,ConfigError
from metalpilot.db import connect,initialize
def test_defaults():
 c=load_config(); assert set(c['instruments'])=={'XAGUSD'} and c['paper']['mode']=='paper'
@pytest.mark.parametrize('key,value',[('mode','live'),('live_trading_enabled',True)])
def test_live_rejected(key,value):
 c=load_config();c['paper'][key]=value
 with pytest.raises(ConfigError):validate_config(c)
def test_db_constraints(tmp_path):
 c=load_config();db=connect(tmp_path/'x.db');initialize(db,c['instruments'])
 assert db.execute("select active from instruments where symbol='XAGUSD'").fetchone()[0]==1
 with pytest.raises(sqlite3.IntegrityError):db.execute("insert into market_bars(instrument,timeframe_minutes,bar_ts,open,high,low,close,source) values('XAGUSD',15,1,10,9,8,9,'t')")
 db.close()
