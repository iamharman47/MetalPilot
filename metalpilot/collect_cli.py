from __future__ import annotations
import argparse
import time
from pathlib import Path
from .config import load_config
from .db import connect
from .collection import CollectionRunner, PaperPolicy
from .prediction import PaperGateway
from .venues import FutureNewsAdapter

def main():
    p=argparse.ArgumentParser(description='Collect supported Future.news silver market data and research forecasts')
    p.add_argument('--once',action='store_true',help='perform one collection cycle and exit')
    p.add_argument('--paper-decisions',action='store_true',help='allow the research forecast to create simulated paper entries')
    p.add_argument('--interval',type=float,default=2.0)
    a=p.parse_args()
    if a.interval<=0: p.error('--interval must be positive')
    cfg=load_config();root=Path(cfg['_root']);db=connect(root/cfg['storage']['database_path'])
    adapter=FutureNewsAdapter(cfg['venue'].get('supported_interface_available',False))
    gateway=None
    if a.paper_decisions:
        gateway=PaperGateway(db,cfg['paper']['starting_balance'],cfg['risk']['max_position_cost'],cfg['risk']['max_daily_loss'],cfg['risk']['max_open_positions'],cfg['paper']['fee_rate'])
    runner=CollectionRunner(db,adapter,paper_gateway=gateway,paper_policy=PaperPolicy(a.paper_decisions),max_data_age_seconds=int(cfg['venue']['stale_after_seconds']))
    try:
        while True:
            result=runner.run_once()
            print(f'{result.state}: markets={result.markets_seen} books={result.books_saved} trades={result.trades_saved} forecasts={result.forecasts_saved} paper_orders={result.paper_orders} {result.detail}')
            if a.once or result.state!='connected': break
            time.sleep(a.interval)
    finally: db.close()
if __name__=='__main__':main()
