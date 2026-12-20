"""Tick-level delta footprint and volume-profile engine.

Classifies SIP trades against the prevailing NBBO, bins prices, and builds
time/range bars, session volume profiles, and VWAP. The interactive viewer
lives in ``alpaca_core.footprint.server``.
"""
from .aggregate import (
    auto_bin_size,
    build_chart,
    build_range_bars,
    build_time_bars,
    session_volume_profile,
    value_area,
    vwap_series,
)
from .classify import classify_trade, classify_trades
from .credentials import footprint_credentials, has_footprint_credentials
from .demo import DEMO_SYMBOLS, generate_demo_session
from .models import ClassifiedTrade, FootprintBar, NbboQuote, SessionTick, TapeTrade
from .parse import parse_rest_quote, parse_rest_trade, parse_ws_message

__all__ = [
    "ClassifiedTrade",
    "DEMO_SYMBOLS",
    "FootprintBar",
    "NbboQuote",
    "SessionTick",
    "TapeTrade",
    "auto_bin_size",
    "build_chart",
    "build_range_bars",
    "build_time_bars",
    "classify_trade",
    "classify_trades",
    "footprint_credentials",
    "generate_demo_session",
    "has_footprint_credentials",
    "parse_rest_quote",
    "parse_rest_trade",
    "parse_ws_message",
    "session_volume_profile",
    "value_area",
    "vwap_series",
]
