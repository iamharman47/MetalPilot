from __future__ import annotations
import argparse, json, logging
from pathlib import Path
from .config import load_config
from .db import connect, initialize
from .logging_setup import configure
from .market_data import DataImportError, StooqDailyProvider, import_bars

def main() -> int:
    parser=argparse.ArgumentParser(description='Import historical daily silver OHLC from Stooq (not a live quote)')
    parser.add_argument('--start',help='Start date YYYY-MM-DD'); parser.add_argument('--end',help='End date YYYY-MM-DD')
    args=parser.parse_args(); cfg=load_config(); root=Path(cfg['_root'])
    configure(root/cfg['app']['log_file'],cfg['app']['log_level'])
    con=connect(root/cfg['storage']['database_path'])
    try:
        initialize(con,cfg['instruments'])
        result=import_bars(con,StooqDailyProvider(),instrument='XAGUSD',timeframe_minutes=1440,start=args.start,end=args.end)
        print(json.dumps(result,indent=2)); logging.info('Historical import completed: %s',result); return 0
    except Exception as exc:
        with con: con.execute("INSERT INTO system_errors(event_ts,component,error_type,message) VALUES(strftime('%s','now'),?,?,?)",('historical_import',type(exc).__name__,str(exc)))
        logging.exception('Silver historical import failed'); raise
    finally: con.close()
if __name__=='__main__': raise SystemExit(main())
