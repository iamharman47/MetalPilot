# Future.news integration status

MetalPilot's intended venue is Future.news. Public Future.news pages display market interfaces, but no supported read-only API documentation or schema for discovering XAG five-minute markets, token prices, order books, trades, or authoritative resolutions was available in the public documentation reviewed. No undocumented endpoint or page-internal data is used.

`FutureNewsAdapter` implements the venue boundary and reports `integration_unavailable`. Phase 4 adds a provider-neutral `CollectionRunner`, but it cannot receive market data until the platform provides an official endpoint/schema and supported access details, including rate limits and transport. Until then, `run_collect.bat --once` returns unavailable and stores no market data. No credentials are requested, and no live-order path exists.
