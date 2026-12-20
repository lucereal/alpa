"""Local on-disk cache for downloaded SIP sessions. Directory is gitignored."""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .models import NbboQuote, TapeTrade
from ..timeutil import parse_dt

DEFAULT_CACHE_DIR = Path(os.environ.get("ALPA_FOOTPRINT_CACHE", ".cache/footprint"))


def cache_dir() -> Path:
    path = Path(os.environ.get("ALPA_FOOTPRINT_CACHE", str(DEFAULT_CACHE_DIR)))
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_path(symbol: str, day: date, root: Optional[Path] = None) -> Path:
    base = root or cache_dir()
    folder = base / symbol.upper()
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{day.isoformat()}.json.gz"


def _trade_row(t: TapeTrade) -> dict:
    return {"t": t.timestamp.isoformat(), "p": t.price, "s": t.size, "x": t.exchange,
            "i": t.trade_id, "c": list(t.conditions), "z": t.tape}


def _quote_row(q: NbboQuote) -> dict:
    return {"t": q.timestamp.isoformat(), "bp": q.bid, "ap": q.ask, "bs": q.bid_size, "as": q.ask_size,
            "bx": q.bid_exchange, "ax": q.ask_exchange, "c": list(q.conditions), "z": q.tape}


def save_session(symbol: str, day: date, trades: list[TapeTrade], quotes: list[NbboQuote],
                 root: Optional[Path] = None) -> Path:
    path = session_path(symbol, day, root)
    payload = {
        "symbol": symbol.upper(),
        "date": day.isoformat(),
        "feed": "sip",
        "trades": [_trade_row(t) for t in trades],
        "quotes": [_quote_row(q) for q in quotes],
    }
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, separators=(",", ":"))
    return path


def load_session(symbol: str, day: date, root: Optional[Path] = None) -> Optional[tuple[list[TapeTrade], list[NbboQuote]]]:
    path = session_path(symbol, day, root)
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    trades = []
    for r in payload.get("trades") or []:
        ts = parse_dt(r.get("t"))
        if ts is None:
            continue
        trades.append(TapeTrade(symbol.upper(), ts, float(r["p"]), float(r["s"]), r.get("x"),
                                r.get("i"), tuple(r.get("c") or ()), r.get("z")))
    quotes = []
    for r in payload.get("quotes") or []:
        ts = parse_dt(r.get("t"))
        if ts is None:
            continue
        quotes.append(NbboQuote(symbol.upper(), ts, r.get("bp"), r.get("ap"), r.get("bs"), r.get("as"),
                                r.get("bx"), r.get("ax"), tuple(r.get("c") or ()), r.get("z")))
    return trades, quotes
