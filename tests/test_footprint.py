"""Tick-level footprint engine tests. No network and no API keys."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from alpaca_core.footprint.aggregate import (
    auto_bin_size,
    bin_price,
    build_chart,
    build_range_bars,
    build_time_bars,
    session_volume_profile,
    value_area,
    vwap_series,
)
from alpaca_core.footprint.classify import classify_trade, classify_trades, quote_rule_side, tick_rule_side
from alpaca_core.footprint.credentials import footprint_credentials, has_footprint_credentials
from alpaca_core.footprint.demo import generate_demo_session, generate_demo_tape
from alpaca_core.footprint.models import ClassifiedTrade, NbboQuote, PriceLevel, SessionTick, TapeTrade
from alpaca_core.footprint.parse import parse_rest_quote, parse_rest_trade, parse_ws_message
from alpaca_core.footprint.session import most_recent_trading_day, session_bounds
from alpaca_core.footprint.sip import SipHistoryClient

ET_OPEN = datetime(2026, 12, 18, 14, 30, tzinfo=timezone.utc)  # 09:30 ET


def _ts(seconds: float) -> datetime:
    return ET_OPEN + timedelta(seconds=seconds)


def _trade(sec, price, size=100, tid=1) -> TapeTrade:
    return TapeTrade("SPY", _ts(sec), price, size, "Q", tid)


def _quote(sec, bid, ask) -> NbboQuote:
    return NbboQuote("SPY", _ts(sec), bid, ask, 10, 10)


def test_quote_rule_buy_sell_and_mid():
    q = _quote(0, 100.00, 100.02)
    assert quote_rule_side(100.02, q) == 1
    assert quote_rule_side(100.03, q) == 1
    assert quote_rule_side(100.00, q) == -1
    assert quote_rule_side(99.99, q) == -1
    assert quote_rule_side(100.01, q) is None  # midpoint / inside spread


def test_tick_rule_fallback():
    assert tick_rule_side(100.02, 100.00, -1) == 1
    assert tick_rule_side(99.98, 100.00, 1) == -1
    assert tick_rule_side(100.00, 100.00, -1) == -1
    assert tick_rule_side(100.00, None, 1) == 1


def test_classify_uses_prevailing_nbbo_then_tick_rule():
    quotes = [_quote(0, 100.00, 100.02), _quote(5, 100.10, 100.12)]
    trades = [
        _trade(1, 100.02, tid=1),   # at ask -> buy
        _trade(2, 100.00, tid=2),   # at bid -> sell
        _trade(3, 100.01, tid=3),   # mid, downtick vs 100.00? 100.01 > 100.00 -> buy
        _trade(6, 100.11, tid=4),   # new quote mid -> tick vs 100.01 uptick buy
        _trade(7, 100.10, tid=5),   # at new bid -> sell
    ]
    out = classify_trades(trades, quotes)
    assert [c.side for c in out] == [1, -1, 1, 1, -1]
    assert [c.rule for c in out] == ["quote", "quote", "tick", "tick", "quote"]
    assert out[0].ask == 100.02 and out[4].bid == 100.10


def test_classify_trade_without_quote_uses_tick_rule():
    t = classify_trade(_trade(1, 50.1), None, prev_price=50.0, prev_side=-1)
    assert t.side == 1 and t.rule == "tick"


def test_price_binning_floors_to_tick():
    assert bin_price(582.47, 0.05) == 582.45
    assert bin_price(582.45, 0.05) == 582.45
    assert bin_price(582.50, 0.10) == 582.50
    assert bin_price(248.74, 0.25) == 248.50
    auto = auto_bin_size([580.0, 584.0])
    assert auto in {0.05, 0.10, 0.25}


def _ticks_for_bars():
    # Two minutes of prints walking up then down.
    rows = [
        (1, 100.00, 100, 1),
        (10, 100.05, 50, 1),
        (20, 100.10, 80, -1),
        (70, 100.04, 40, -1),
        (80, 100.00, 60, -1),
        (90, 100.08, 30, 1),
    ]
    return [SessionTick(_ts(s), p, sz, side) for s, p, sz, side in rows]


def test_time_bars_poc_and_delta():
    ticks = _ticks_for_bars()
    bars = build_time_bars(ticks, 1, 0.05)
    assert len(bars) == 2
    first = bars[0]
    assert first.open == 100.00 and first.high == 100.10 and first.close == 100.10
    assert first.volume == 230
    assert first.delta == 100 + 50 - 80
    # 100.00 bin has 100 buy; 100.05 has 50; 100.10 has 80 sell. POC is 100.00
    assert first.poc == 100.00
    assert first.delta_pct == pytest.approx(100 * first.delta / first.volume)


def test_range_bar_aggregation():
    ticks = [
        SessionTick(_ts(1), 100.00, 10, 1),
        SessionTick(_ts(2), 100.20, 10, 1),
        SessionTick(_ts(3), 100.50, 10, -1),  # range 0.50 reached
        SessionTick(_ts(4), 100.40, 10, -1),
        SessionTick(_ts(5), 100.10, 10, 1),  # range 0.30 from 100.40
        SessionTick(_ts(6), 99.90, 10, -1),  # range 0.50 from 100.40
    ]
    bars = build_range_bars(ticks, 0.50, 0.10)
    assert len(bars) == 2
    assert bars[0].high == 100.50 and bars[0].low == 100.00
    assert bars[0].volume == 30
    assert bars[1].low == 99.90 and bars[1].high == 100.40
    assert bars[1].delta == 10 - 10 - 10


def test_session_volume_profile_poc_and_value_area():
    ticks = [
        SessionTick(_ts(1), 10.00, 10, 1),
        SessionTick(_ts(2), 10.05, 50, 1),
        SessionTick(_ts(3), 10.10, 20, -1),
        SessionTick(_ts(4), 10.15, 10, -1),
        SessionTick(_ts(5), 10.20, 10, 1),
    ]
    profile = session_volume_profile(ticks, 0.05, pct=0.70)
    assert profile.poc == 10.05
    assert profile.total_volume == 100
    # 70% of 100 = 70. POC 50, next heavier neighbour is 10.10 (20) -> 70.
    assert profile.val == 10.05
    assert profile.vah == 10.10
    poc, vah, val = value_area(profile.levels, 0.70)
    assert (poc, vah, val) == (10.05, 10.10, 10.05)


def test_value_area_expands_to_heavier_side():
    levels = [
        PriceLevel(1.00, buy=5, sell=0),
        PriceLevel(1.05, buy=10, sell=0),
        PriceLevel(1.10, buy=40, sell=0),
        PriceLevel(1.15, buy=20, sell=0),
        PriceLevel(1.20, buy=5, sell=0),
    ]
    poc, vah, val = value_area(levels, 0.70)
    # Total 80, 70% = 56. POC 40, heavier neighbour 1.15 (20) -> 60.
    assert poc == 1.10 and val == 1.10 and vah == 1.15


def test_vwap_and_bands():
    ticks = [
        SessionTick(_ts(1), 10.0, 100, 1),
        SessionTick(_ts(2), 12.0, 100, -1),
    ]
    pts = vwap_series(ticks)
    assert len(pts) == 1
    assert pts[0].vwap == pytest.approx(11.0)
    assert pts[0].stdev == pytest.approx(1.0)
    assert pts[0].upper1 == pytest.approx(12.0)
    assert pts[0].lower2 == pytest.approx(9.0)


def test_build_chart_payload():
    ticks = _ticks_for_bars()
    chart = build_chart(ticks, bar_type="1m", bin_size=0.05)
    assert chart["bin_size"] == 0.05
    assert len(chart["bars"]) == 2
    assert chart["session_profile"]["poc"] is not None
    assert chart["vwap"]
    assert chart["stats"]["volume"] == 360


def test_parse_rest_trade_and_quote():
    trade = parse_rest_trade("SPY", {
        "t": "2026-12-18T14:30:01.123456789Z", "x": "Q", "p": 582.41, "s": 100,
        "c": ["@", "I"], "i": 99, "z": "C",
    })
    assert trade.price == 582.41 and trade.size == 100 and trade.exchange == "Q"
    quote = parse_rest_quote("SPY", {
        "t": "2026-12-18T14:30:01.100000000Z", "bp": 582.40, "ap": 582.41,
        "bs": 4, "as": 6, "bx": "Q", "ax": "P", "c": ["R"], "z": "C",
    })
    assert quote.bid == 582.40 and quote.ask == 582.41 and quote.mid == pytest.approx(582.405)


def test_parse_ws_trade_and_quote_frames():
    frame = [
        {"T": "success", "msg": "authenticated"},
        {"T": "t", "S": "SPY", "i": 1, "x": "Q", "p": 582.41, "s": 50,
         "c": ["@"], "t": "2026-12-18T15:00:00.123Z", "z": "C"},
        {"T": "q", "S": "SPY", "bp": 582.40, "ap": 582.42, "bs": 3, "as": 5,
         "bx": "Q", "ax": "P", "t": "2026-12-18T15:00:00.100Z", "c": ["R"], "z": "C"},
    ]
    events = parse_ws_message(frame)
    kinds = [e["kind"] for e in events]
    assert kinds == ["status", "trade", "quote"]
    assert events[1]["trade"].price == 582.41
    assert events[2]["quote"].ask == 582.42


def test_parse_ws_json_string_and_error():
    events = parse_ws_message('[{"T":"error","code":406,"msg":"connection limit exceeded"}]')
    assert events[0]["kind"] == "error" and events[0]["code"] == 406


@respx.mock
def test_sip_historical_pagination_and_feed():
    trade_route = respx.get("https://data.alpaca.markets/v2/stocks/SPY/trades").mock(side_effect=[
        httpx.Response(200, json={
            "trades": [{"t": "2026-12-18T14:30:01Z", "p": 582.41, "s": 100, "x": "Q", "i": 1, "c": ["@"], "z": "C"}],
            "symbol": "SPY", "next_page_token": "page2",
        }),
        httpx.Response(200, json={
            "trades": [{"t": "2026-12-18T14:30:02Z", "p": 582.40, "s": 80, "x": "P", "i": 2, "c": ["@"], "z": "C"}],
            "symbol": "SPY", "next_page_token": None,
        }),
    ])
    quote_route = respx.get("https://data.alpaca.markets/v2/stocks/SPY/quotes").mock(return_value=httpx.Response(200, json={
        "quotes": [{"t": "2026-12-18T14:30:00Z", "bp": 582.40, "ap": 582.41, "bs": 2, "as": 3, "bx": "Q", "ax": "P"}],
        "symbol": "SPY", "next_page_token": None,
    }))
    start, end = session_bounds(datetime(2026, 12, 18).date())
    with SipHistoryClient("KEY", "SECRET") as client:
        trades = client.trades("SPY", start, end)
        quotes = client.quotes("SPY", start, end)
    assert trade_route.call_count == 2
    assert trade_route.calls[0].request.url.params["feed"] == "sip"
    assert trade_route.calls[1].request.url.params["page_token"] == "page2"
    assert quote_route.calls[0].request.url.params["feed"] == "sip"
    assert [t.price for t in trades] == [582.41, 582.40]
    assert quotes[0].bid == 582.40
    headers = trade_route.calls[0].request.headers
    assert headers["APCA-API-KEY-ID"] == "KEY"


def test_credentials_prefer_pro_then_apca(monkeypatch):
    for name in ("ALPACA_PRO_API_KEY_ID", "ALPACA_PRO_API_SECRET_KEY",
                 "APCA_API_KEY_ID", "APCA_API_SECRET_KEY",
                 "ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert not has_footprint_credentials()
    monkeypatch.setenv("APCA_API_KEY_ID", "apca-key")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "apca-secret")
    assert footprint_credentials() == ("apca-key", "apca-secret")
    monkeypatch.setenv("ALPACA_PRO_API_KEY_ID", "pro-key")
    monkeypatch.setenv("ALPACA_PRO_API_SECRET_KEY", "pro-secret")
    assert footprint_credentials() == ("pro-key", "pro-secret")


def test_demo_session_classifies_and_builds_chart():
    ticks = generate_demo_session("SPY")
    assert len(ticks) > 1000
    assert {t.side for t in ticks} <= {1, -1}
    chart = build_chart(
        [SessionTick(t.timestamp, t.price, t.size, t.side, t.bid, t.ask) for t in ticks],
        bar_type="5m",
        bin_size=0.10,
    )
    assert chart["bars"]
    assert chart["session_profile"]["poc"] is not None
    assert chart["session_profile"]["vah"] >= chart["session_profile"]["val"]
    trades, quotes = generate_demo_tape("QQQ", n_trades=20)
    assert trades and quotes and quotes[0].timestamp <= trades[0].timestamp


def test_session_helpers_weekend_and_bounds():
    # Sunday 2026-12-20 -> Friday 2026-12-18
    sunday = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
    assert most_recent_trading_day(sunday).isoformat() == "2026-12-18"
    start, end = session_bounds(datetime(2026, 12, 18).date())
    assert start.hour == 14 and start.minute == 30  # 09:30 ET in December is 14:30 UTC
    assert end.hour == 21


def test_cache_roundtrip(tmp_path, monkeypatch):
    from alpaca_core.footprint.cache import load_session, save_session
    trades, quotes = generate_demo_tape("SOXX", n_trades=12)
    day = datetime(2026, 12, 18).date()
    save_session("SOXX", day, trades, quotes, root=tmp_path)
    loaded = load_session("SOXX", day, root=tmp_path)
    assert loaded is not None
    lt, lq = loaded
    assert len(lt) == len(trades) and lt[0].price == trades[0].price
    assert lq[0].bid == quotes[0].bid
    assert (tmp_path / "SOXX" / "2026-12-18.json.gz").exists()


def test_viewer_demo_chart_endpoint():
    from fastapi.testclient import TestClient
    from alpaca_core.footprint.server import create_app
    with TestClient(create_app()) as http:
        assert http.get("/").status_code == 200
        st = http.get("/api/status").json()
        assert "SPY" in st["demo_symbols"]
        r = http.get("/api/chart", params={"symbol": "SPY", "mode": "demo", "date": "2026-12-18", "bar": "5m", "bin": 0.1})
        assert r.status_code == 200
        body = r.json()
        assert body["symbol"] == "SPY" and body["bars"] and body["session_profile"]["levels"]
        assert body["prior_profile"]["poc"] is not None
        css = http.get("/static/styles.css")
        assert css.status_code == 200 and "07080a" in css.text


def test_gitignore_excludes_secrets_and_cache():
    text = Path(__file__).resolve().parents[1].joinpath(".gitignore").read_text()
    assert ".env" in text and ".env.*" in text
    assert ".cache/" in text
