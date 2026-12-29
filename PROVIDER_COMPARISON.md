# Future.news integration status

MetalPilot's configured venue is Future.news. Public Future.news pages are visible, but the project does not have official developer documentation for a supported public market-discovery, book, trade-history, or resolution interface. No undocumented endpoint or page-internal data is used.

`FutureNewsAdapter` implements the application boundary and returns an explicit unavailable connection state. To finish the live data adapter, the required information is an official endpoint/schema and supported access/authentication instructions for read-only market listings, token metadata, order books, trades, and authoritative resolution records. No credentials are needed for the work completed here, and no live order path exists.
