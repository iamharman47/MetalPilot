from __future__ import annotations
import argparse
from pathlib import Path
from .config import load_config
from .db import connect
from .backtest import import_history, run_backtest, format_report

def main():
    p=argparse.ArgumentParser(description='Import documented history and run paper-only strategy backtests')
    sub=p.add_subparsers(dest='cmd',required=True)
    imp=sub.add_parser('import');imp.add_argument('file',type=Path);imp.add_argument('--source',help='provenance name required if rows omit source')
    bt=sub.add_parser('run');bt.add_argument('--fee-rate',type=float,default=0.0);bt.add_argument('--edge',type=float,default=.08);bt.add_argument('--stake',type=float,default=10.0)
    a=p.parse_args();cfg=load_config();db=connect(Path(cfg['_root'])/cfg['storage']['database_path'])
    try:
        if a.cmd=='import': print(f'Imported {import_history(db,a.file,a.source)} historical events (no prices generated).')
        else: print(format_report(run_backtest(db,fee_rate=a.fee_rate,edge_threshold=a.edge,stake=a.stake)))
    finally: db.close()
if __name__=='__main__':main()
