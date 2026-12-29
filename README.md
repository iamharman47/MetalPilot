# MetalPilot

MetalPilot is a Python research and paper-trading project for **silver (XAG) five-minute UP/DOWN prediction markets**, with Future.news as its intended venue. It provides a venue boundary, market-data models, historical event import, point-in-time replay, strategy experiments, backtesting metrics, and a paper-only simulation layer.

The repository is a development portfolio project, not a trading product. It does not contain market history, prove an edge, or place live orders.

## Scope and current status

- Silver only; no gold, spot brokerage, CFD, or futures trading.
- Future.news is the intended venue adapter.
- The adapter is currently disconnected because a supported public interface and schema have not been configured. The app does not scrape undocumented page internals or claim to be connected.
- Use only historical data that you obtained lawfully and that is permitted for your research use. No market prices are bundled or fabricated.
- Resolution labels are included in scoring only when the source explicitly marks them verified.

Official Future.news pages expose the market user interface, but the reviewed public pages did not provide a supported developer interface for this integration ([Future.news](https://future.news/)). MetalPilot does not scrape undocumented page internals or claim a connection.

## Architecture

| Area | Files | Responsibility |
| --- | --- | --- |
| Configuration and safety | `config/default.json`, `metalpilot/config.py` | Validated silver-only, paper-only settings; live trading must remain disabled. |
| Venue boundary | `metalpilot/venues.py` | Normalized market, token, order book, and trade models; Future.news adapter reports the missing supported connection. |
| Prediction and paper simulation | `metalpilot/prediction.py` | Market features, transparent baseline, persistence helpers, simulated fills, settlement, and risk checks. |
| Historical research | `metalpilot/backtest.py`, `metalpilot/backtest_cli.py` | CSV/JSON importer, chronological replay, strategy implementations, simulated entries, and performance report. |
| Collection orchestration | `metalpilot/collection.py`, `metalpilot/collect_cli.py` | Provider-neutral polling, observation persistence, forecasts, and optional paper-only decisions. |
| Persistence | `metalpilot/db.py` | SQLite schema for market observations, historical events, forecasts, paper activity, and results. |
| Terminal dashboard | `metalpilot/cli.py` | Current connection/data status and paper account view. |
| Tests | `tests/` | Config, database, parser, safety, importer, replay, strategy, and metric checks. |

The code uses Python 3.11+, the Python standard library (including `sqlite3`, `csv`, and `json`), SQLite, and pytest for tests. There are no runtime third-party dependencies.

## Strategies and backtesting

The research module includes short-term momentum, volatility, order-book imbalance, market-implied probability, and a combined probability heuristic. These are modular research baselines, not trained or demonstrated profitable strategies.

Replay processes quote observations by timestamp. Each forecast can use only its quote and book observations timestamped at or before that point; momentum and volatility are derived from prior quotes. Backtests use verified resolution labels and report prediction accuracy, Brier score, calibration bins, win rate, number of simulated trades, net simulated P/L, and maximum drawdown.

Simulated entries need a recorded ask at or before the forecast time and use the configured fee assumption. Missing asks result in no fill. Current fill sizing is optimistic because it does not cap stake quantity to the ask's recorded available size. Treat results cautiously, particularly when samples are small. No profitability claim is made.

## Paper-trading safety

The configuration requires `paper` mode and `live_trading_enabled: false`. There is no wallet, signing-key, deposit, or live execution adapter. Paper orders are local hypothetical records. Risk settings constrain simulated position cost, daily loss, and open positions. Do not put credentials in configuration files.

## Windows installation

1. Install Python 3.11 or newer and make sure the Python launcher (`py`) is available.
2. Run `setup.bat` from this directory. It creates `.venv` and installs the project with pytest.
3. Run `run_metalpilot.bat` to show the terminal dashboard.
4. Run `run_tests.bat` to run the full test suite.
5. Run `run_collect.bat --once` to check the read-only data connection. Until a supported Future.news interface is configured, the expected result is `integration_unavailable`.

## Phase 4 collection and research

`CollectionRunner` consumes the `VenueAdapter` protocol. When a supported adapter is implemented, it discovers silver five-minute markets, stores UP/DOWN quote observations, order books and trades with provenance, computes/persists forecasts, and can optionally request simulated paper entries. Stale/future quotes do not produce forecasts or paper entries, and stale books are not used for features or fills. The current `FutureNewsAdapter` remains disconnected; the collector reports this and stores no market data. No unrelated market feed is substituted.

Use `run_collect.bat --once` to perform one cycle, or `run_collect.bat --interval 2` for repeated polling. The latter stops when the adapter reports unavailable. Add `--paper-decisions` only when you want forecast-driven simulated paper entries; it is disabled by default. These entries use an observed ask, cap quantity to recorded best-ask size and pass through the existing paper risk limits. Live trading remains unavailable by design. `run_metalpilot.bat --watch` refreshes the database-backed dashboard every two seconds; it does not itself poll the venue.

## Import and run a backtest

Historical files may be JSON (a list or `{"events": [...]}`) or CSV (one event per row). Timestamps are Unix seconds or timezone-aware ISO 8601 strings. Every event must include a `source` provenance label; `source_url` is optional.

Supported event types:

- Quote: `type, market_id, timestamp, up_price, down_price, source, source_url`
- Book: `type, market_id, timestamp, outcome, bids, asks, source, source_url`. Bids and asks are arrays such as `[ {"price": 0.48, "size": 20} ]`; use JSON text in CSV cells.
- Trade: `type, market_id, timestamp, trade_id, token_id, outcome, price, size, side, source, source_url`
- Resolution: `type, market_id, timestamp, winner, resolution_source, verified, source, source_url`

From Command Prompt or PowerShell:

```bat
run_backtest.bat import data\my_history.json
run_backtest.bat import data\my_quotes.csv --source archive_name
run_backtest.bat run --fee-rate 0.01 --edge 0.08 --stake 10
```

`--fee-rate` is a fraction (for example, `0.01` is 1%). `--edge` sets the minimum forecast-to-ask difference required for a hypothetical entry. These are explicit simulation assumptions, not venue fee or execution guarantees.

## Data and privacy

The SQLite database, imported history, logs, virtual environment, Python caches, build outputs, and local environment files are ignored by Git. Keep private or licensed data out of commits. Configuration committed to this repository is an example with no credentials.

## License

Released under the MIT License; see [LICENSE](LICENSE).
