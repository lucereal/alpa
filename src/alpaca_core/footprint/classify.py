"""Quote-rule / tick-rule aggressor classification against the prevailing NBBO."""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

from .models import ClassifiedTrade, NbboQuote, TapeTrade

# Treat prices this close as equal when comparing to bid/ask/mid.
_EPS = 1e-9


def _valid_nbbo(quote: Optional[NbboQuote]) -> bool:
    if quote is None or quote.bid is None or quote.ask is None:
        return False
    if quote.bid <= 0 or quote.ask <= 0:
        return False
    return quote.ask + _EPS >= quote.bid


def quote_rule_side(price: float, quote: Optional[NbboQuote]) -> Optional[int]:
    """Lee-Ready quote rule.

    price >= ask -> aggressive buy (+1)
    price <= bid -> aggressive sell (-1)
    strictly inside the spread (including midpoint) -> None (ambiguous)
    """
    if not _valid_nbbo(quote):
        return None
    assert quote is not None and quote.bid is not None and quote.ask is not None
    if price + _EPS >= quote.ask:
        return 1
    if price - _EPS <= quote.bid:
        return -1
    return None


def tick_rule_side(price: float, prev_price: Optional[float], prev_side: int) -> int:
    """Tick rule fallback. Unchanged price keeps the previous aggressor (default buy)."""
    if prev_price is None:
        return prev_side or 1
    if price > prev_price + _EPS:
        return 1
    if price < prev_price - _EPS:
        return -1
    return prev_side or 1


def prevailing_quote(quotes: Sequence[NbboQuote], timestamp, start: int = 0) -> tuple[Optional[NbboQuote], int]:
    """Last quote with timestamp <= trade time. ``quotes`` must be sorted ascending."""
    i = start
    n = len(quotes)
    chosen = quotes[i] if i < n and quotes[i].timestamp <= timestamp else None
    while i + 1 < n and quotes[i + 1].timestamp <= timestamp:
        i += 1
        chosen = quotes[i]
    if chosen is None:
        return None, start
    return chosen, i


def classify_trade(
    trade: TapeTrade,
    quote: Optional[NbboQuote],
    *,
    prev_price: Optional[float] = None,
    prev_side: int = 1,
) -> ClassifiedTrade:
    side = quote_rule_side(trade.price, quote)
    rule = "quote"
    if side is None:
        side = tick_rule_side(trade.price, prev_price, prev_side)
        rule = "tick"
    bid = quote.bid if quote else None
    ask = quote.ask if quote else None
    return ClassifiedTrade(
        symbol=trade.symbol,
        timestamp=trade.timestamp,
        price=trade.price,
        size=trade.size,
        side=side,
        rule=rule,
        bid=bid,
        ask=ask,
    )


def classify_trades(trades: Iterable[TapeTrade], quotes: Sequence[NbboQuote]) -> list[ClassifiedTrade]:
    """Classify each trade against the NBBO at or immediately before its timestamp."""
    ordered_quotes = sorted(quotes, key=lambda q: q.timestamp)
    ordered_trades = sorted(trades, key=lambda t: (t.timestamp, t.trade_id or 0))
    out: list[ClassifiedTrade] = []
    qi = 0
    prev_price: Optional[float] = None
    prev_side = 1
    for trade in ordered_trades:
        if trade.size <= 0 or trade.price <= 0:
            continue
        quote, qi = prevailing_quote(ordered_quotes, trade.timestamp, qi)
        classified = classify_trade(trade, quote, prev_price=prev_price, prev_side=prev_side)
        out.append(classified)
        prev_price = trade.price
        prev_side = classified.side
    return out
