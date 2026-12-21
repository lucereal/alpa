"""Price binning, time/range bars, session volume profile, value area, and VWAP."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence
from zoneinfo import ZoneInfo

from .models import (
    ClassifiedTrade,
    FootprintBar,
    PriceLevel,
    ProfileLevel,
    SessionTick,
    VolumeProfile,
    VwapPoint,
)

ET = ZoneInfo("America/New_York")
BIN_CHOICES = (0.01, 0.05, 0.10, 0.25, 0.50, 1.00)
VALUE_AREA_PCT = 0.70


def as_ticks(trades: Iterable[ClassifiedTrade | SessionTick]) -> list[SessionTick]:
    out: list[SessionTick] = []
    for t in trades:
        if isinstance(t, SessionTick):
            out.append(t)
        else:
            out.append(SessionTick(t.timestamp, t.price, t.size, t.side, t.bid, t.ask))
    out.sort(key=lambda x: x.timestamp)
    return out


def bin_price(price: float, tick: float) -> float:
    """Floor ``price`` into a bucket of width ``tick``."""
    if tick <= 0:
        raise ValueError("tick size must be positive")
    steps = math.floor((price / tick) + 1e-12)
    return round(steps * tick, 10)


def auto_bin_size(prices: Sequence[float], target_rows: int = 48) -> float:
    """Pick a readable cents-per-row grouping from the session range."""
    if not prices:
        return 0.05
    lo, hi = min(prices), max(prices)
    span = max(hi - lo, 0.01)
    raw = span / max(target_rows, 8)
    for choice in BIN_CHOICES:
        if choice + 1e-12 >= raw:
            return choice
    return BIN_CHOICES[-1]


def _empty_levels() -> dict[float, PriceLevel]:
    return {}


def _add_tick(levels: dict[float, PriceLevel], tick: SessionTick, bin_size: float) -> None:
    px = bin_price(tick.price, bin_size)
    lvl = levels.get(px)
    if lvl is None:
        lvl = PriceLevel(price=px)
        levels[px] = lvl
    if tick.side >= 0:
        lvl.buy += tick.size
    else:
        lvl.sell += tick.size


def _poc_of(levels: dict[float, PriceLevel] | Sequence[PriceLevel]) -> Optional[float]:
    items = levels.values() if isinstance(levels, dict) else levels
    best: Optional[PriceLevel] = None
    for lvl in items:
        if best is None or lvl.volume > best.volume or (
            lvl.volume == best.volume and (best.price is None or lvl.price < best.price)
        ):
            best = lvl
    return None if best is None or best.volume <= 0 else best.price


def _bar_from_ticks(ticks: Sequence[SessionTick], start: datetime, end: datetime, bin_size: float) -> FootprintBar:
    levels: dict[float, PriceLevel] = {}
    buy = sell = 0.0
    high = ticks[0].price
    low = ticks[0].price
    for t in ticks:
        high = max(high, t.price)
        low = min(low, t.price)
        _add_tick(levels, t, bin_size)
        if t.side >= 0:
            buy += t.size
        else:
            sell += t.size
    ordered = [levels[p] for p in sorted(levels)]
    volume = buy + sell
    return FootprintBar(
        start=start,
        end=end,
        open=ticks[0].price,
        high=high,
        low=low,
        close=ticks[-1].price,
        volume=volume,
        delta=buy - sell,
        buy_volume=buy,
        sell_volume=sell,
        poc=_poc_of(ordered),
        levels=ordered,
        trade_count=len(ticks),
    )


def _floor_time(ts: datetime, minutes: int) -> datetime:
    local = ts.astimezone(ET)
    discard = local.minute % minutes
    floored = local.replace(minute=local.minute - discard, second=0, microsecond=0)
    return floored.astimezone(timezone.utc)


def build_time_bars(ticks: Sequence[SessionTick], minutes: int, bin_size: float) -> list[FootprintBar]:
    if minutes <= 0:
        raise ValueError("minutes must be positive")
    buckets: dict[datetime, list[SessionTick]] = defaultdict(list)
    for t in ticks:
        buckets[_floor_time(t.timestamp, minutes)].append(t)
    bars: list[FootprintBar] = []
    for start in sorted(buckets):
        group = buckets[start]
        end = start + timedelta(minutes=minutes)
        bars.append(_bar_from_ticks(group, start, end, bin_size))
    return bars


def build_range_bars(ticks: Sequence[SessionTick], range_size: float, bin_size: float) -> list[FootprintBar]:
    """Close a bar when high - low reaches ``range_size`` (price units)."""
    if range_size <= 0:
        raise ValueError("range_size must be positive")
    if not ticks:
        return []
    bars: list[FootprintBar] = []
    current: list[SessionTick] = []
    high = low = ticks[0].price
    for t in ticks:
        if not current:
            current = [t]
            high = low = t.price
            continue
        high = max(high, t.price)
        low = min(low, t.price)
        current.append(t)
        if high - low + 1e-12 >= range_size:
            bars.append(_bar_from_ticks(current, current[0].timestamp, current[-1].timestamp, bin_size))
            current = []
    if current:
        bars.append(_bar_from_ticks(current, current[0].timestamp, current[-1].timestamp, bin_size))
    return bars


def value_area(levels: Sequence[PriceLevel | ProfileLevel], pct: float = VALUE_AREA_PCT) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (poc, vah, val) using the standard expand-from-POC 70% rule."""
    rows = sorted(levels, key=lambda x: x.price)
    if not rows:
        return None, None, None
    total = sum(r.volume for r in rows)
    if total <= 0:
        return None, None, None
    poc_idx = max(range(len(rows)), key=lambda i: (rows[i].volume, -rows[i].price))
    poc = rows[poc_idx].price
    included = {poc_idx}
    acc = rows[poc_idx].volume
    lo = hi = poc_idx
    target = total * pct
    while acc + 1e-12 < target and (lo > 0 or hi < len(rows) - 1):
        down = rows[lo - 1].volume if lo > 0 else -1.0
        up = rows[hi + 1].volume if hi < len(rows) - 1 else -1.0
        # When both neighbours exist, take the heavier side; ties expand up then down
        # by consuming both if needed. Standard Market Profile takes the larger neighbour.
        if up > down:
            hi += 1
            included.add(hi)
            acc += rows[hi].volume
        elif down > up:
            lo -= 1
            included.add(lo)
            acc += rows[lo].volume
        else:
            if hi < len(rows) - 1:
                hi += 1
                included.add(hi)
                acc += rows[hi].volume
            if acc + 1e-12 >= target:
                break
            if lo > 0:
                lo -= 1
                included.add(lo)
                acc += rows[lo].volume
    prices = [rows[i].price for i in included]
    return poc, max(prices), min(prices)


def session_volume_profile(ticks: Sequence[SessionTick], bin_size: float, pct: float = VALUE_AREA_PCT) -> VolumeProfile:
    levels: dict[float, PriceLevel] = {}
    for t in ticks:
        _add_tick(levels, t, bin_size)
    ordered = [
        ProfileLevel(price=lvl.price, volume=lvl.volume, buy=lvl.buy, sell=lvl.sell, delta=lvl.delta)
        for lvl in (levels[p] for p in sorted(levels))
    ]
    poc, vah, val = value_area(ordered, pct)
    return VolumeProfile(
        levels=ordered,
        poc=poc,
        vah=vah,
        val=val,
        total_volume=sum(x.volume for x in ordered),
        value_area_pct=pct,
    )


def vwap_series(ticks: Sequence[SessionTick], bar_ends: Optional[Sequence[datetime]] = None) -> list[VwapPoint]:
    """Session VWAP and ±1/±2 volume-weighted deviation bands, sampled at bar ends."""
    if not ticks:
        return []
    points: list[VwapPoint] = []
    cum_pv = cum_v = cum_pv2 = 0.0
    idx = 0
    n = len(ticks)
    ends = list(bar_ends) if bar_ends is not None else [ticks[-1].timestamp]
    for end in ends:
        while idx < n and ticks[idx].timestamp <= end:
            t = ticks[idx]
            cum_pv += t.price * t.size
            cum_v += t.size
            cum_pv2 += t.price * t.price * t.size
            idx += 1
        if cum_v <= 0:
            continue
        vwap = cum_pv / cum_v
        var = max(cum_pv2 / cum_v - vwap * vwap, 0.0)
        stdev = math.sqrt(var)
        points.append(VwapPoint(
            timestamp=end,
            vwap=vwap,
            stdev=stdev,
            upper1=vwap + stdev,
            lower1=vwap - stdev,
            upper2=vwap + 2 * stdev,
            lower2=vwap - 2 * stdev,
        ))
    return points


def _level_dict(lvl: PriceLevel) -> dict:
    return {"price": lvl.price, "buy": lvl.buy, "sell": lvl.sell, "volume": lvl.volume, "delta": lvl.delta}


def bar_to_dict(bar: FootprintBar) -> dict:
    return {
        "start": bar.start.isoformat(),
        "end": bar.end.isoformat(),
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume": bar.volume,
        "delta": bar.delta,
        "delta_pct": round(bar.delta_pct, 2),
        "buy_volume": bar.buy_volume,
        "sell_volume": bar.sell_volume,
        "poc": bar.poc,
        "trade_count": bar.trade_count,
        "levels": [_level_dict(lvl) for lvl in bar.levels],
    }


def profile_to_dict(profile: VolumeProfile) -> dict:
    return {
        "poc": profile.poc,
        "vah": profile.vah,
        "val": profile.val,
        "total_volume": profile.total_volume,
        "value_area_pct": profile.value_area_pct,
        "levels": [
            {"price": x.price, "volume": x.volume, "buy": x.buy, "sell": x.sell, "delta": x.delta}
            for x in profile.levels
        ],
    }


def vwap_to_dict(p: VwapPoint) -> dict:
    return {
        "timestamp": p.timestamp.isoformat(),
        "vwap": p.vwap,
        "stdev": p.stdev,
        "upper1": p.upper1,
        "lower1": p.lower1,
        "upper2": p.upper2,
        "lower2": p.lower2,
    }


def build_chart(
    ticks: Sequence[SessionTick],
    *,
    bar_type: str = "5m",
    range_size: float = 0.50,
    bin_size: Optional[float] = None,
    until: Optional[datetime] = None,
) -> dict:
    """Aggregate classified ticks into the payload consumed by the viewer."""
    selected = [t for t in ticks if until is None or t.timestamp <= until]
    prices = [t.price for t in selected]
    tick = bin_size if bin_size and bin_size > 0 else auto_bin_size(prices)
    if bar_type == "range":
        bars = build_range_bars(selected, range_size, tick)
    else:
        minutes = {"1m": 1, "5m": 5, "15m": 15}.get(bar_type)
        if minutes is None:
            raise ValueError(f"unknown bar type {bar_type!r}")
        bars = build_time_bars(selected, minutes, tick)
    profile = session_volume_profile(selected, tick)
    vwap = vwap_series(selected, [b.end for b in bars] if bars else None)
    last = selected[-1] if selected else None
    return {
        "bin_size": tick,
        "bar_type": bar_type,
        "range_size": range_size,
        "trade_count": len(selected),
        "last_price": None if last is None else last.price,
        "last_time": None if last is None else last.timestamp.isoformat(),
        "bars": [bar_to_dict(b) for b in bars],
        "session_profile": profile_to_dict(profile),
        "vwap": [vwap_to_dict(p) for p in vwap],
        "stats": {
            "volume": sum(b.volume for b in bars),
            "delta": sum(b.delta for b in bars),
        },
    }
