from __future__ import annotations
import json
from pathlib import Path
from typing import Any

class ConfigError(ValueError): pass

def load_config(path: str | Path | None = None) -> dict[str, Any]:
    root=Path(__file__).resolve().parent.parent; p=Path(path) if path else root/'config/default.json'
    if not p.is_absolute(): p=root/p
    try: cfg=json.loads(p.read_text(encoding='utf-8'))
    except (OSError,json.JSONDecodeError) as exc: raise ConfigError(f'Cannot read config {p}: {exc}') from exc
    validate_config(cfg); cfg['_root']=str(root); return cfg

def validate_config(cfg: dict[str,Any]) -> None:
    if not isinstance(cfg,dict) or not {'app','storage','instruments','venue','paper','risk'}<=cfg.keys(): raise ConfigError('Missing required config sections')
    if set(cfg['instruments'])!={'XAGUSD'}: raise ConfigError('Only silver XAG is supported')
    if cfg['venue'].get('name')!='future_news': raise ConfigError('Future.news must be the configured venue')
    if cfg['venue'].get('instrument')!='XAG': raise ConfigError('Only XAG silver is supported')
    if cfg['paper'].get('mode')!='paper' or cfg['paper'].get('live_trading_enabled') is not False: raise ConfigError('Paper-only mode is mandatory; live trading must remain disabled')
    for key in ('starting_balance','fee_rate'):
        if not isinstance(cfg['paper'].get(key),(int,float)) or cfg['paper'][key]<0: raise ConfigError(f'paper.{key} must be non-negative')
    for key in ('max_position_cost','max_daily_loss','max_open_positions'):
        if not isinstance(cfg['risk'].get(key),(int,float)) or cfg['risk'][key]<=0: raise ConfigError(f'risk.{key} must be positive')
    if not isinstance(cfg['venue'].get('stale_after_seconds'),(int,float)) or cfg['venue']['stale_after_seconds']<=0: raise ConfigError('venue.stale_after_seconds must be positive')
