from __future__ import annotations
import csv, io, time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

class DataImportError(ValueError): pass

@dataclass(frozen=True)
class Bar:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None

class MarketDataProvider(Protocol):
    name: str
    def fetch_csv(self, instrument: str, timeframe_minutes: int, start: str | None = None, end: str | None = None) -> tuple[str, str]: ...

class StooqDailyProvider:
    """Free public historical daily CSV. Availability and terms are provider-controlled."""
    name = "stooq"
    endpoint = "https://stooq.com/q/d/l/"
    def __init__(self, timeout: int = 20): self.timeout = timeout
    def fetch_csv(self, instrument, timeframe_minutes, start=None, end=None):
        if instrument != "XAGUSD": raise DataImportError("Only silver XAGUSD is supported")
        if timeframe_minutes != 1440: raise DataImportError("Stooq adapter supports daily bars only")
        query = "?s=xagusd&i=d"
        if start: query += "&d1=" + start.replace("-", "")
        if end: query += "&d2=" + end.replace("-", "")
        url = self.endpoint + query
        try:
            from urllib.request import Request, urlopen
            req = Request(url, headers={"User-Agent": "MetalPilot/0.1 research"})
            with urlopen(req, timeout=self.timeout) as response:
                text = response.read().decode("utf-8-sig")
            if not text.lstrip().lower().startswith("date,"):
                raise DataImportError(f"Stooq returned a non-CSV response: {text[:120]!r}")
            return text, url
        except DataImportError:
            raise
        except Exception as exc: raise DataImportError(f"Stooq historical CSV request failed: {exc}") from exc

def parse_csv(text: str, timeframe_minutes: int) -> list[Bar]:
    if timeframe_minutes not in (15, 60, 240, 1440): raise DataImportError("Unsupported timeframe")
    reader = csv.DictReader(io.StringIO(text))
    if not {"date", "open", "high", "low", "close"} <= {x.lower() for x in (reader.fieldnames or [])}: raise DataImportError("CSV requires Date, Open, High, Low, Close")
    bars, seen = [], set()
    for line, row in enumerate(reader, 2):
        try:
            raw = row.get("Date") or row.get("date"); dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            ts = int(dt.astimezone(timezone.utc).timestamp())
            o, h, l, c = (float(row.get(k) or row.get(k.title())) for k in ("open", "high", "low", "close"))
            vraw = row.get("Volume") or row.get("volume"); vol = float(vraw) if vraw not in (None, "") else None
        except Exception as exc: raise DataImportError(f"Invalid date or numeric value on CSV line {line}: {exc}") from exc
        if ts in seen: raise DataImportError(f"Duplicate candle timestamp on CSV line {line}")
        seen.add(ts)
        if min(o, h, l, c) <= 0: raise DataImportError(f"Non-positive OHLC on CSV line {line}")
        if h < max(o, c, l) or l > min(o, c, h): raise DataImportError(f"Invalid OHLC relationship on CSV line {line}")
        if vol is not None and vol < 0: raise DataImportError(f"Negative volume on CSV line {line}")
        if ts % (timeframe_minutes * 60): raise DataImportError(f"Timestamp not aligned to timeframe on CSV line {line}")
        bars.append(Bar(ts, o, h, l, c, vol))
    bars.sort(key=lambda b: b.timestamp)
    if not bars: raise DataImportError("Provider returned no candles")
    return bars

def quality_report(bars: list[Bar], timeframe_minutes: int) -> dict:
    gaps, possible_daily_gaps, step = [], [], timeframe_minutes * 60
    for prev, cur in zip(bars, bars[1:]):
        delta = cur.timestamp - prev.timestamp
        if delta <= 0: raise DataImportError("Duplicate or out-of-order timestamps")
        if timeframe_minutes < 1440 and delta > step: gaps.append({"from": prev.timestamp, "to": cur.timestamp, "missing_intervals": delta // step - 1})
        elif timeframe_minutes == 1440 and delta > step:
            # A weekday without a bar might be a holiday; report candidates for review, not confirmed feed defects.
            a = datetime.fromtimestamp(prev.timestamp, timezone.utc).date()
            b = datetime.fromtimestamp(cur.timestamp, timezone.utc).date()
            d = a
            while (d := d.fromordinal(d.toordinal() + 1)) < b:
                if d.weekday() < 5: possible_daily_gaps.append(d.isoformat())
    return {"rows": len(bars), "duplicates": 0, "invalid_ohlc": 0, "gap_count": len(gaps), "gaps": gaps,
            "possible_missing_daily_sessions": possible_daily_gaps,
            "daily_gap_note": "Weekday candidates are not confirmed missing candles; exchange holidays are not available."}

def import_bars(connection, provider: MarketDataProvider, instrument="XAGUSD", timeframe_minutes=1440, start=None, end=None) -> dict:
    if instrument != "XAGUSD": raise DataImportError("Only silver XAGUSD is supported")
    if timeframe_minutes != 1440: raise DataImportError("Selected provider has daily data only; intraday bars are not synthesized")
    text, url = provider.fetch_csv(instrument, timeframe_minutes, start, end)
    bars = parse_csv(text, timeframe_minutes); report = quality_report(bars, timeframe_minutes); imported_at = int(time.time())
    with connection:
        for b in bars:
            connection.execute("""INSERT INTO market_bars(instrument,timeframe_minutes,bar_ts,open,high,low,close,volume,source,is_complete,source_url,imported_at)
            VALUES(?,?,?,?,?,?,?,?,?,1,?,?) ON CONFLICT(instrument,timeframe_minutes,bar_ts) DO UPDATE SET open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,volume=excluded.volume,source=excluded.source,source_url=excluded.source_url,imported_at=excluded.imported_at""",
            (instrument,timeframe_minutes,b.timestamp,b.open,b.high,b.low,b.close,b.volume,provider.name,url,imported_at))
    report.update(imported=len(bars), source=provider.name, source_url=url, imported_at=imported_at, timeframe_minutes=timeframe_minutes)
    return report
