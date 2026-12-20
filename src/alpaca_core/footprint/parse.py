"""Parse Alpaca SIP REST and WebSocket trade/quote payloads."""
from __future__ import annotations

from typing import Any, Iterable, Optional

from ..timeutil import parse_dt
from .models import NbboQuote, TapeTrade


def _f(v) -> Optional[float]:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v) -> Optional[int]:
    x = _f(v)
    return None if x is None else int(x)


def _conds(v) -> tuple[str, ...]:
    if not v:
        return ()
    if isinstance(v, str):
        return (v,)
    return tuple(str(x) for x in v)


def parse_rest_trade(symbol: str, row: dict) -> Optional[TapeTrade]:
    """Parse one historical trade object from ``/v2/stocks/{symbol}/trades``."""
    ts = parse_dt(row.get("t"))
    price = _f(row.get("p"))
    size = _f(row.get("s"))
    if ts is None or price is None or size is None:
        return None
    return TapeTrade(
        symbol=symbol.upper(),
        timestamp=ts,
        price=price,
        size=size,
        exchange=row.get("x"),
        trade_id=_i(row.get("i")),
        conditions=_conds(row.get("c")),
        tape=row.get("z"),
    )


def parse_rest_quote(symbol: str, row: dict) -> Optional[NbboQuote]:
    """Parse one historical quote object from ``/v2/stocks/{symbol}/quotes``."""
    ts = parse_dt(row.get("t"))
    if ts is None:
        return None
    return NbboQuote(
        symbol=symbol.upper(),
        timestamp=ts,
        bid=_f(row.get("bp")),
        ask=_f(row.get("ap")),
        bid_size=_f(row.get("bs")),
        ask_size=_f(row.get("as")),
        bid_exchange=row.get("bx"),
        ask_exchange=row.get("ax"),
        conditions=_conds(row.get("c")),
        tape=row.get("z"),
    )


def parse_rest_trades_page(symbol: str, body: dict) -> tuple[list[TapeTrade], Optional[str]]:
    rows = body.get("trades") or []
    if isinstance(rows, dict):
        rows = rows.get(symbol.upper()) or rows.get(symbol) or []
    trades = [t for r in rows if (t := parse_rest_trade(symbol, r))]
    return trades, body.get("next_page_token")


def parse_rest_quotes_page(symbol: str, body: dict) -> tuple[list[NbboQuote], Optional[str]]:
    rows = body.get("quotes") or []
    if isinstance(rows, dict):
        rows = rows.get(symbol.upper()) or rows.get(symbol) or []
    quotes = [q for r in rows if (q := parse_rest_quote(symbol, r))]
    return quotes, body.get("next_page_token")


def parse_ws_trade(msg: dict) -> Optional[TapeTrade]:
    if msg.get("T") != "t":
        return None
    return parse_rest_trade(str(msg.get("S") or ""), {
        "t": msg.get("t"), "p": msg.get("p"), "s": msg.get("s"),
        "x": msg.get("x"), "i": msg.get("i"), "c": msg.get("c"), "z": msg.get("z"),
    })


def parse_ws_quote(msg: dict) -> Optional[NbboQuote]:
    if msg.get("T") != "q":
        return None
    return parse_rest_quote(str(msg.get("S") or ""), {
        "t": msg.get("t"), "bp": msg.get("bp"), "ap": msg.get("ap"),
        "bs": msg.get("bs"), "as": msg.get("as"), "bx": msg.get("bx"),
        "ax": msg.get("ax"), "c": msg.get("c"), "z": msg.get("z"),
    })


def parse_ws_message(payload: Any) -> list[dict]:
    """Normalize a WebSocket frame into a list of typed event dicts.

    Alpaca sends a JSON array. Each item is returned as
    ``{"kind": "trade"|"quote"|"status"|"error", ...}``.
    """
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    if isinstance(payload, str):
        import json
        payload = json.loads(payload)
    items: Iterable
    if isinstance(payload, dict):
        items = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    out: list[dict] = []
    for msg in items:
        if not isinstance(msg, dict):
            continue
        kind = msg.get("T")
        if kind == "t":
            trade = parse_ws_trade(msg)
            if trade:
                out.append({"kind": "trade", "trade": trade, "raw": msg})
        elif kind == "q":
            quote = parse_ws_quote(msg)
            if quote:
                out.append({"kind": "quote", "quote": quote, "raw": msg})
        elif kind in {"success", "subscription"}:
            out.append({"kind": "status", "msg": msg.get("msg") or kind, "raw": msg})
        elif kind == "error":
            out.append({"kind": "error", "msg": msg.get("msg") or "stream error",
                        "code": msg.get("code"), "raw": msg})
        else:
            out.append({"kind": "other", "raw": msg})
    return out
