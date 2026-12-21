"""Deterministic synthetic SIP tick+quote sessions for SPY, QQQ, and SOXX.

These fixtures are generated locally so the viewer can be previewed without
API keys. They are not downloaded market-data dumps.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from .classify import classify_trades
from .models import ClassifiedTrade, NbboQuote, TapeTrade
from .session import previous_trading_day, session_bounds

DEMO_SYMBOLS = ("SPY", "QQQ", "SOXX")

# Plausible late-2026 reference prices and typical session ranges.
_SPEC = {
    "SPY": {"price": 582.40, "spread": 0.01, "tick": 0.01, "vol": 180, "range": 6.4, "seed": 11},
    "QQQ": {"price": 512.15, "spread": 0.01, "tick": 0.01, "vol": 140, "range": 7.2, "seed": 22},
    "SOXX": {"price": 248.70, "spread": 0.02, "tick": 0.01, "vol": 90, "range": 4.8, "seed": 33},
}


def _round_tick(price: float, tick: float) -> float:
    return round(round(price / tick) * tick, 2)


def generate_demo_tape(
    symbol: str,
    day: Optional[date] = None,
    *,
    n_trades: int = 9000,
) -> tuple[list[TapeTrade], list[NbboQuote]]:
    """Build a regular-hours tape with a moving NBBO and mixed aggressors."""
    symbol = symbol.upper()
    spec = _SPEC.get(symbol, {"price": 100.0, "spread": 0.01, "tick": 0.01, "vol": 80, "range": 2.0,
                              "seed": abs(hash(symbol)) % 10_000})
    day = day or date(2026, 12, 18)
    start, end = session_bounds(day)
    rng = random.Random(spec["seed"] + day.toordinal())
    tick = spec["tick"]
    spread = spec["spread"]
    mid = spec["price"]
    poc = _round_tick(mid + spec["range"] * 0.08, tick)

    trades: list[TapeTrade] = []
    quotes: list[NbboQuote] = []
    t = start
    trade_id = 1
    # Seed an opening quote slightly before the first print.
    bid = _round_tick(mid - spread / 2, tick)
    ask = _round_tick(bid + spread, tick)
    quotes.append(NbboQuote(symbol, start - timedelta(milliseconds=5), bid, ask, 12, 10, "Q", "P"))

    duration = (end - start).total_seconds()
    for i in range(n_trades):
        frac = i / max(n_trades - 1, 1)
        # Open drive, midday balance around POC, afternoon trend.
        if frac < 0.18:
            drift = spec["range"] * 0.22 * (frac / 0.18)
        elif frac < 0.62:
            drift = spec["range"] * 0.22 + math.sin(frac * 18) * spec["range"] * 0.10
        else:
            drift = spec["range"] * 0.22 - spec["range"] * 0.55 * ((frac - 0.62) / 0.38)
        target = spec["price"] + drift
        # Pull mid toward target and toward the session POC so the profile has a belly.
        mid += (target - mid) * 0.055 + (poc - mid) * 0.008 + rng.gauss(0, tick * 2.6)
        mid = _round_tick(mid, tick)
        bid = _round_tick(mid - spread / 2, tick)
        ask = _round_tick(bid + spread, tick)
        step = duration / n_trades
        t = start + timedelta(seconds=step * i + rng.random() * step * 0.4)
        if t >= end:
            t = end - timedelta(milliseconds=1)
        quotes.append(NbboQuote(
            symbol, t - timedelta(milliseconds=rng.randint(1, 8)),
            bid, ask, rng.randint(2, 40), rng.randint(2, 40), "Q", "P",
        ))
        # Mix: lift the offer, hit the bid, or print inside / at mid for tick-rule cases.
        roll = rng.random()
        if roll < 0.46:
            price, side_hint = ask, 1
        elif roll < 0.90:
            price, side_hint = bid, -1
        elif roll < 0.96:
            price = _round_tick((bid + ask) / 2, tick)
            side_hint = 0
        else:
            price = ask if rng.random() < 0.5 else bid
            side_hint = 1 if price == ask else -1
        # Occasional sweep through a couple of ticks.
        if rng.random() < 0.04:
            price = _round_tick(price + (tick if side_hint >= 0 else -tick), tick)
        size = float(rng.choice([1, 10, 20, 40, 50, 80, 100, 100, 100, 150, 200, 300, 500, 800]))
        if rng.random() < 0.03:
            size *= rng.choice([5, 8, 12])
        trades.append(TapeTrade(symbol, t, price, size, rng.choice(["Q", "P", "N", "K", "Z"]),
                                trade_id, ("@",), "C"))
        trade_id += 1
        # Extra quote updates between prints so prevailing NBBO is well-defined.
        if rng.random() < 0.55:
            qt = t + timedelta(milliseconds=rng.randint(1, 12))
            quotes.append(NbboQuote(symbol, qt, bid, ask, rng.randint(2, 30), rng.randint(2, 30), "Q", "P"))

    quotes.sort(key=lambda q: q.timestamp)
    trades.sort(key=lambda x: x.timestamp)
    return trades, quotes


def generate_demo_session(symbol: str, day: Optional[date] = None, *, n_trades: int = 9000) -> list[ClassifiedTrade]:
    trades, quotes = generate_demo_tape(symbol, day, n_trades=n_trades)
    return classify_trades(trades, quotes)


def generate_demo_sessions(symbol: str, day: Optional[date] = None) -> dict[str, list[ClassifiedTrade]]:
    day = day or date(2026, 12, 18)
    prev = previous_trading_day(day)
    return {
        "prior": generate_demo_session(symbol, prev, n_trades=5000),
        "session": generate_demo_session(symbol, day, n_trades=9000),
    }
