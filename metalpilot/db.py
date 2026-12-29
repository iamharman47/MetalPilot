from pathlib import Path
import sqlite3

SCHEMA='''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS schema_info(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS instruments(symbol TEXT PRIMARY KEY,name TEXT NOT NULL,metal TEXT NOT NULL,currency TEXT NOT NULL,active INTEGER NOT NULL CHECK(active IN (0,1)));
CREATE TABLE IF NOT EXISTS market_bars(instrument TEXT NOT NULL REFERENCES instruments(symbol),timeframe_minutes INTEGER NOT NULL CHECK(timeframe_minutes IN (15,60,240,1440)),bar_ts INTEGER NOT NULL,open REAL NOT NULL CHECK(open>0),high REAL NOT NULL CHECK(high>0),low REAL NOT NULL CHECK(low>0),close REAL NOT NULL CHECK(close>0),volume REAL,source TEXT NOT NULL,is_complete INTEGER NOT NULL DEFAULT 1 CHECK(is_complete IN (0,1)),source_url TEXT NOT NULL DEFAULT '',imported_at INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(instrument,timeframe_minutes,bar_ts),CHECK(high>=low AND high>=open AND high>=close AND low<=open AND low<=close));
CREATE TABLE IF NOT EXISTS paper_events(id INTEGER PRIMARY KEY,event_ts INTEGER NOT NULL,instrument TEXT NOT NULL,event_type TEXT NOT NULL,details_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS system_errors(id INTEGER PRIMARY KEY,event_ts INTEGER NOT NULL,component TEXT NOT NULL,error_type TEXT NOT NULL,message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prediction_markets(market_id TEXT PRIMARY KEY,venue TEXT NOT NULL,instrument TEXT NOT NULL CHECK(instrument='XAG'),title TEXT NOT NULL,start_ts INTEGER NOT NULL,end_ts INTEGER NOT NULL,status TEXT NOT NULL,rules_text TEXT NOT NULL DEFAULT '',resolution_source TEXT NOT NULL DEFAULT '',source_url TEXT NOT NULL DEFAULT '',source_observed_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,CHECK(end_ts>start_ts));
CREATE INDEX IF NOT EXISTS idx_pm_lifecycle ON prediction_markets(status,start_ts,end_ts);
CREATE TABLE IF NOT EXISTS outcome_tokens(token_id TEXT PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),outcome TEXT NOT NULL CHECK(outcome IN ('UP','DOWN')),current_price REAL CHECK(current_price IS NULL OR (current_price>=0 AND current_price<=1)),source TEXT NOT NULL,observed_at INTEGER NOT NULL,UNIQUE(market_id,outcome));
CREATE TABLE IF NOT EXISTS orderbook_snapshots(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),token_id TEXT NOT NULL REFERENCES outcome_tokens(token_id),observed_at INTEGER NOT NULL,best_bid REAL,best_ask REAL,spread REAL,bid_liquidity REAL,ask_liquidity REAL,bids_json TEXT NOT NULL,asks_json TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',CHECK(best_bid IS NULL OR (best_bid>=0 AND best_bid<=1)),CHECK(best_ask IS NULL OR (best_ask>=0 AND best_ask<=1)),CHECK(spread IS NULL OR spread>=0));
CREATE INDEX IF NOT EXISTS idx_book_market_time ON orderbook_snapshots(market_id,observed_at);
CREATE TABLE IF NOT EXISTS market_trades(trade_id TEXT PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),token_id TEXT NOT NULL REFERENCES outcome_tokens(token_id),trade_ts INTEGER NOT NULL,price REAL NOT NULL CHECK(price>=0 AND price<=1),size REAL NOT NULL CHECK(size>=0),side TEXT,source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_trades_market_time ON market_trades(market_id,trade_ts);
CREATE TABLE IF NOT EXISTS reference_observations(id INTEGER PRIMARY KEY,market_id TEXT REFERENCES prediction_markets(market_id),observed_at INTEGER NOT NULL,provider TEXT NOT NULL,reference_name TEXT NOT NULL,price REAL NOT NULL CHECK(price>0),is_official_settlement_source INTEGER NOT NULL DEFAULT 0 CHECK(is_official_settlement_source IN (0,1)),source_url TEXT NOT NULL DEFAULT '',payload_json TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS idx_reference_market_time ON reference_observations(market_id,observed_at);
CREATE TABLE IF NOT EXISTS forecasts(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),created_at INTEGER NOT NULL,p_up REAL NOT NULL CHECK(p_up>=0 AND p_up<=1),p_down REAL NOT NULL CHECK(p_down>=0 AND p_down<=1),confidence REAL NOT NULL CHECK(confidence>=0 AND confidence<=1),model_name TEXT NOT NULL,features_json TEXT NOT NULL,quality_status TEXT NOT NULL,source TEXT NOT NULL,CHECK(abs((p_up+p_down)-1.0)<0.00001));
CREATE INDEX IF NOT EXISTS idx_forecast_market_time ON forecasts(market_id,created_at);
CREATE TABLE IF NOT EXISTS paper_orders(order_id TEXT PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),token_id TEXT NOT NULL REFERENCES outcome_tokens(token_id),outcome TEXT NOT NULL CHECK(outcome IN ('UP','DOWN')),side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),limit_price REAL NOT NULL CHECK(limit_price>0 AND limit_price<=1),quantity REAL NOT NULL CHECK(quantity>0),status TEXT NOT NULL,created_at INTEGER NOT NULL,filled_at INTEGER,fee REAL NOT NULL DEFAULT 0,reason TEXT NOT NULL DEFAULT '',source TEXT NOT NULL DEFAULT 'paper');
CREATE TABLE IF NOT EXISTS simulated_fills(fill_id INTEGER PRIMARY KEY,order_id TEXT NOT NULL REFERENCES paper_orders(order_id),filled_at INTEGER NOT NULL,price REAL NOT NULL CHECK(price>0 AND price<=1),quantity REAL NOT NULL CHECK(quantity>0),fee REAL NOT NULL CHECK(fee>=0),liquidity_assumption TEXT NOT NULL,source TEXT NOT NULL DEFAULT 'paper');
CREATE TABLE IF NOT EXISTS paper_account(singleton INTEGER PRIMARY KEY CHECK(singleton=1),balance REAL NOT NULL CHECK(balance>=0),starting_balance REAL NOT NULL CHECK(starting_balance>0),updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS market_resolutions(market_id TEXT PRIMARY KEY REFERENCES prediction_markets(market_id),resolved_at INTEGER NOT NULL,outcome TEXT NOT NULL CHECK(outcome IN ('UP','DOWN','VOID','UNKNOWN')),resolution_source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',rules_text TEXT NOT NULL DEFAULT '',verified INTEGER NOT NULL DEFAULT 0 CHECK(verified IN (0,1)));
CREATE TABLE IF NOT EXISTS performance_results(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),order_id TEXT REFERENCES paper_orders(order_id),settled_at INTEGER NOT NULL,outcome TEXT NOT NULL,payout REAL NOT NULL,pnl REAL NOT NULL,balance_after REAL NOT NULL,drawdown REAL NOT NULL,source TEXT NOT NULL DEFAULT 'paper');
CREATE TABLE IF NOT EXISTS historical_quotes(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL,observed_at INTEGER NOT NULL,up_price REAL NOT NULL CHECK(up_price>=0 AND up_price<=1),down_price REAL NOT NULL CHECK(down_price>=0 AND down_price<=1),source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',imported_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_hq_market_time ON historical_quotes(market_id,observed_at,id);
CREATE TABLE IF NOT EXISTS historical_books(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL,outcome TEXT NOT NULL CHECK(outcome IN ('UP','DOWN')),observed_at INTEGER NOT NULL,bids_json TEXT NOT NULL,asks_json TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',imported_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_hb_market_time ON historical_books(market_id,outcome,observed_at,id);
CREATE TABLE IF NOT EXISTS historical_trades(trade_id TEXT PRIMARY KEY,market_id TEXT NOT NULL,token_id TEXT NOT NULL,outcome TEXT NOT NULL CHECK(outcome IN ('UP','DOWN')),trade_ts INTEGER NOT NULL,price REAL NOT NULL CHECK(price>=0 AND price<=1),size REAL NOT NULL CHECK(size>=0),side TEXT,source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',imported_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ht_market_time ON historical_trades(market_id,trade_ts);
CREATE TABLE IF NOT EXISTS historical_resolutions(market_id TEXT PRIMARY KEY,resolved_at INTEGER NOT NULL,winner TEXT NOT NULL CHECK(winner IN ('UP','DOWN','VOID','UNKNOWN')),resolution_source TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '',verified INTEGER NOT NULL CHECK(verified IN (0,1)),imported_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS market_price_observations(id INTEGER PRIMARY KEY,market_id TEXT NOT NULL REFERENCES prediction_markets(market_id),observed_at INTEGER NOT NULL,up_price REAL NOT NULL CHECK(up_price>=0 AND up_price<=1),down_price REAL NOT NULL CHECK(down_price>=0 AND down_price<=1),source TEXT NOT NULL,source_url TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_market_price_time ON market_price_observations(market_id,observed_at,id);
'''

def connect(path:Path)->sqlite3.Connection:
    path.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(str(path),timeout=30); c.row_factory=sqlite3.Row; c.executescript(SCHEMA)
    cols={r[1] for r in c.execute('PRAGMA table_info(market_bars)')}
    if cols:
        if 'source_url' not in cols: c.execute("ALTER TABLE market_bars ADD COLUMN source_url TEXT NOT NULL DEFAULT ''")
        if 'imported_at' not in cols: c.execute('ALTER TABLE market_bars ADD COLUMN imported_at INTEGER NOT NULL DEFAULT 0')
    if c.execute('SELECT COUNT(*) FROM schema_info').fetchone()[0]==0: c.execute('INSERT INTO schema_info VALUES(4)')
    else: c.execute('UPDATE schema_info SET version=4')
    c.commit(); return c

def initialize(c, instruments=None):
    # Keep prior database rows and schemas intact. The new app uses no conventional instrument records.
    if instruments:
        with c:
            for s,x in instruments.items(): c.execute('INSERT OR REPLACE INTO instruments VALUES(?,?,?,?,?)',(s,x['name'],x['metal'],x['currency'],int(x['active'])))
