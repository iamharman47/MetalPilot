import sqlite3,pytest
from metalpilot.config import load_config
from metalpilot.db import connect,initialize
from metalpilot.market_data import DataImportError,parse_csv,import_bars,quality_report
GOOD='Date,Open,High,Low,Close,Volume\n2024-01-02,23,24,22,23.5,10\n2024-01-03,23.5,25,23,24.5,12\n'
class FixtureProvider:
 name='fixture'
 def fetch_csv(self,instrument,timeframe_minutes,start=None,end=None):return GOOD,'fixture://silver.csv'
def test_parse_daily_normalizes_utc():
 bars=parse_csv(GOOD,1440);assert len(bars)==2 and bars[0].timestamp==1704153600 and bars[1].close==24.5
@pytest.mark.parametrize('data',[GOOD+'2024-01-03,23,24,22,23,1\n','Date,Open,High,Low,Close\n2024-01-02,23,22,22,23\n','Date,Open,High,Low,Close\n2024-01-02,0,22,22,23\n','Date,Open,High,Low,Close\nnot-a-date,23,24,22,23\n'])
def test_invalid_candles_rejected(data):
 with pytest.raises(DataImportError):parse_csv(data,1440)
def test_intraday_never_synthesized():
 with pytest.raises(DataImportError,match='not synthesized'):import_bars(None,FixtureProvider(),timeframe_minutes=15)
def test_import_stores_provenance(tmp_path):
 cfg=load_config();db=connect(tmp_path/'db.sqlite');initialize(db,cfg['instruments']);r=import_bars(db,FixtureProvider())
 assert r['imported']==2 and db.execute('select source,source_url,imported_at from market_bars limit 1').fetchone()['source_url']=='fixture://silver.csv';db.close()
def test_daily_gap_candidates():
 bars=parse_csv('Date,Open,High,Low,Close\n2024-01-02,23,24,22,23\n2024-01-05,23,24,22,23\n',1440)
 assert quality_report(bars,1440)['possible_missing_daily_sessions']==['2024-01-03','2024-01-04']
def test_phase1_db_migration(tmp_path):
 p=tmp_path/'old.db';c=sqlite3.connect(p);c.executescript("create table market_bars(instrument text,timeframe_minutes integer,bar_ts integer,open real,high real,low real,close real,volume real,source text,is_complete integer,primary key(instrument,timeframe_minutes,bar_ts));");c.close()
 c=connect(p);assert {'source_url','imported_at'}<={r[1] for r in c.execute('pragma table_info(market_bars)')};c.close()
