"""Typed ticks, quotes, and aggregated footprint structures."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class TapeTrade:
    symbol: str
    timestamp: datetime
    price: float
    size: float
    exchange: Optional[str] = None
    trade_id: Optional[int] = None
    conditions: tuple[str, ...] = ()
    tape: Optional[str] = None


@dataclass(frozen=True)
class NbboQuote:
    symbol: str
    timestamp: datetime
    bid: Optional[float]
    ask: Optional[float]
    bid_size: Optional[float] = None
    ask_size: Optional[float] = None
    bid_exchange: Optional[str] = None
    ask_exchange: Optional[str] = None
    conditions: tuple[str, ...] = ()
    tape: Optional[str] = None

    @property
    def mid(self) -> Optional[float]:
        if self.bid is None or self.ask is None:
            return None
        return (self.bid + self.ask) / 2.0


@dataclass(frozen=True)
class ClassifiedTrade:
    symbol: str
    timestamp: datetime
    price: float
    size: float
    side: int                      # +1 aggressive buy, -1 aggressive sell
    rule: str                      # "quote" | "tick"
    bid: Optional[float] = None
    ask: Optional[float] = None

    @property
    def signed_size(self) -> float:
        return self.side * self.size


@dataclass
class PriceLevel:
    price: float
    buy: float = 0.0
    sell: float = 0.0

    @property
    def volume(self) -> float:
        return self.buy + self.sell

    @property
    def delta(self) -> float:
        return self.buy - self.sell


@dataclass
class FootprintBar:
    start: datetime
    end: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    delta: float
    buy_volume: float
    sell_volume: float
    poc: Optional[float]
    levels: list[PriceLevel] = field(default_factory=list)
    trade_count: int = 0

    @property
    def delta_pct(self) -> float:
        if self.volume <= 0:
            return 0.0
        return 100.0 * self.delta / self.volume


@dataclass
class ProfileLevel:
    price: float
    volume: float
    buy: float
    sell: float
    delta: float


@dataclass
class VolumeProfile:
    levels: list[ProfileLevel]
    poc: Optional[float]
    vah: Optional[float]
    val: Optional[float]
    total_volume: float
    value_area_pct: float = 0.70


@dataclass
class VwapPoint:
    timestamp: datetime
    vwap: float
    stdev: float
    upper1: float
    lower1: float
    upper2: float
    lower2: float


@dataclass
class SessionTick:
    """One classified print used by the aggregator (demo, historical, or live)."""
    timestamp: datetime
    price: float
    size: float
    side: int
    bid: Optional[float] = None
    ask: Optional[float] = None
