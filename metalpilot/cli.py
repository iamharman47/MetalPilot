from pathlib import Path
from .config import load_config
from .db import connect
from .logging_setup import configure
from .venues import FutureNewsAdapter
from .prediction import check_freshness
import time, argparse

def render_dashboard(c,adapter,db):
    status=adapter.connection_status(); now=int(time.time())
    market=db.execute("SELECT * FROM prediction_markets WHERE status='open' ORDER BY end_ts LIMIT 1").fetchone()
    print('\nMetalPilot | Silver 5-minute UP/DOWN | PAPER ONLY | LIVE TRADING DISABLED')
    print('-'*72)
    print('Venue:',status['state'],'-',status['detail'])
    if not market:
        print('Current market: unavailable (no connected supported market feed)')
        print('Time remaining: n/a | UP: n/a | DOWN: n/a | spread/liquidity: n/a')
    else:
        seconds=max(0,market['end_ts']-now)
        print('Current market:',market['title']);print(f'Time remaining: {seconds}s')
        for outcome in ('UP','DOWN'):
            r=db.execute('SELECT current_price FROM outcome_tokens WHERE market_id=? AND outcome=?',(market['market_id'],outcome)).fetchone()
            print(f'{outcome}:',f"{r['current_price']:.4f}" if r and r['current_price'] is not None else 'n/a')
        last=db.execute('SELECT observed_at,spread,bid_liquidity,ask_liquidity FROM orderbook_snapshots WHERE market_id=? ORDER BY observed_at DESC LIMIT 1',(market['market_id'],)).fetchone()
        print('Spread/liquidity:',f"{last['spread']:.4f} / bid ${last['bid_liquidity']:.2f}, ask ${last['ask_liquidity']:.2f}" if last else 'n/a')
        f=db.execute('SELECT p_up,confidence,quality_status,created_at FROM forecasts WHERE market_id=? ORDER BY created_at DESC LIMIT 1',(market['market_id'],)).fetchone()
        fresh=check_freshness(last['observed_at'] if last else market['source_observed_at'],now,int(c['venue']['stale_after_seconds']))
        print('Latest market data:',fresh.state,'—',fresh.detail)
        print('Forecast:',f"UP {f['p_up']:.1%}, confidence {f['confidence']:.1%} ({f['quality_status']})" if f else 'unavailable')
    account=db.execute('SELECT balance,starting_balance FROM paper_account WHERE singleton=1').fetchone()
    if account: print(f"Paper balance: ${account['balance']:.2f} (starting ${account['starting_balance']:.2f})")
    else: print(f"Paper balance: ${c['paper']['starting_balance']:.2f} (starting balance; no account activity)")
    print('Data status: no market data will be fabricated; unresolved/unverified rules are not settled.')

def main():
    parser=argparse.ArgumentParser(description='MetalPilot silver research dashboard')
    parser.add_argument('--watch',action='store_true',help='refresh the SQLite-backed dashboard every two seconds')
    args=parser.parse_args()
    cfg=load_config(); root=Path(cfg['_root']); configure(root/cfg['app']['log_file'],cfg['app']['log_level'])
    db=connect(root/cfg['storage']['database_path']); adapter=FutureNewsAdapter(cfg['venue'].get('supported_interface_available',False))
    try:
        while True:
            if args.watch: print('\033[2J\033[H',end='')
            render_dashboard(cfg,adapter,db)
            if not args.watch: break
            time.sleep(2)
    except KeyboardInterrupt:
        print('\nDashboard stopped.')
    finally: db.close()
if __name__=='__main__': main()
