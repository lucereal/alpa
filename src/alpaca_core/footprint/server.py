"""Local Quantower-style footprint viewer. Binds to loopback only."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ..errors import ConfigError, MarketClientError, ValidationError
from ..timeutil import parse_dt
from .aggregate import as_ticks, build_chart, profile_to_dict, session_volume_profile
from .classify import classify_trades
from .credentials import credential_source, has_footprint_credentials
from .demo import DEMO_SYMBOLS, generate_demo_session, generate_demo_tape
from .session import parse_day, previous_trading_day
from .sip import load_historical_session
from .stream import LiveTape, SipStreamer

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DEFAULT_PORT = 8770

_STATE: dict = {
    "sessions": {},          # (mode, symbol, date) -> list[SessionTick]
    "priors": {},            # (mode, symbol, date) -> list[SessionTick]
    "live_tape": None,
    "live_streamer": None,
}


def _norm_symbol(symbol: str) -> str:
    sym = (symbol or "SPY").strip().upper()
    if not sym or len(sym) > 10 or not all(ch.isalnum() or ch in ".-" for ch in sym):
        raise ValidationError(f"invalid symbol {symbol!r}")
    return sym


def _classified_to_ticks(classified):
    return as_ticks(classified)


def _load_demo(symbol: str, day) -> tuple[list, list]:
    session = _classified_to_ticks(generate_demo_session(symbol, day, n_trades=9000))
    prior = _classified_to_ticks(generate_demo_session(symbol, previous_trading_day(day), n_trades=5000))
    return session, prior


def _load_historical(symbol: str, day) -> tuple[list, list]:
    trades, quotes = load_historical_session(symbol, day, use_cache=True)
    session = _classified_to_ticks(classify_trades(trades, quotes))
    prior_day = previous_trading_day(day)
    try:
        ptrades, pquotes = load_historical_session(symbol, prior_day, use_cache=True)
        prior = _classified_to_ticks(classify_trades(ptrades, pquotes))
    except MarketClientError:
        prior = []
    return session, prior


def _session_ticks(mode: str, symbol: str, day) -> tuple[list, list]:
    key = (mode, symbol, day.isoformat())
    if mode == "live":
        tape: Optional[LiveTape] = _STATE.get("live_tape")
        if tape is None or tape.symbol != symbol:
            raise HTTPException(status_code=409, detail="live stream is not running for this symbol")
        return tape.snapshot_ticks(), []
    cached = _STATE["sessions"].get(key)
    if cached is not None:
        return cached, _STATE["priors"].get(key, [])
    if mode == "demo":
        session, prior = _load_demo(symbol, day)
    elif mode == "historical":
        if not has_footprint_credentials():
            raise HTTPException(
                status_code=401,
                detail="Historical SIP download needs ALPACA_PRO_API_KEY_ID and ALPACA_PRO_API_SECRET_KEY "
                       "(or APCA_API_KEY_ID / APCA_API_SECRET_KEY). Use demo mode to preview without keys.",
            )
        session, prior = _load_historical(symbol, day)
    else:
        raise HTTPException(status_code=422, detail=f"unknown mode {mode!r}")
    _STATE["sessions"][key] = session
    _STATE["priors"][key] = prior
    return session, prior


def create_app() -> FastAPI:
    app = FastAPI(title="alpa footprint viewer", version="0.1.0")
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    def status():
        tape: Optional[LiveTape] = _STATE.get("live_tape")
        return {
            "credentials": has_footprint_credentials(),
            "credential_source": credential_source(),
            "demo_symbols": list(DEMO_SYMBOLS),
            "live": None if tape is None else {
                "symbol": tape.symbol,
                "status": tape.status,
                "error": tape.error,
                "ticks": len(tape.snapshot_ticks()),
            },
        }

    @app.get("/api/chart")
    def chart(
        symbol: str = "SPY",
        mode: str = "demo",
        date: Optional[str] = None,
        bar: str = "5m",
        bin: Optional[float] = Query(None, alias="bin"),
        range_size: float = 0.50,
        until: Optional[str] = None,
    ):
        try:
            sym = _norm_symbol(symbol)
            day = parse_day(date) if mode != "live" else parse_day(date)
            ticks, prior = _session_ticks(mode, sym, day)
            until_dt = parse_dt(until) if until else None
            payload = build_chart(
                ticks,
                bar_type=bar,
                range_size=range_size,
                bin_size=bin,
                until=until_dt,
            )
            prior_profile = None
            if prior:
                bin_size = payload["bin_size"]
                prior_ticks = [t for t in prior if until_dt is None or t.timestamp <= until_dt]
                prior_profile = profile_to_dict(session_volume_profile(prior_ticks, bin_size))
            times = [t.timestamp.isoformat() for t in ticks]
            payload.update({
                "symbol": sym,
                "mode": mode,
                "date": day.isoformat(),
                "prior_profile": prior_profile,
                "session_start": times[0] if times else None,
                "session_end": times[-1] if times else None,
                "tick_count": len(ticks),
            })
            if mode == "live":
                tape: LiveTape = _STATE["live_tape"]
                payload["live_status"] = tape.status
                payload["live_error"] = tape.error
            return payload
        except HTTPException:
            raise
        except MarketClientError as exc:
            raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/live/start")
    def live_start(symbol: str = "SPY"):
        if not has_footprint_credentials():
            raise HTTPException(status_code=401, detail="Live SIP streaming needs Alpaca Pro API credentials in the environment")
        try:
            sym = _norm_symbol(symbol)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        stop_live()
        tape = LiveTape(sym)
        streamer = SipStreamer(tape)
        _STATE["live_tape"] = tape
        _STATE["live_streamer"] = streamer
        streamer.start()
        return {"ok": True, "symbol": sym, "status": tape.status}

    @app.post("/api/live/stop")
    def live_stop():
        stop_live()
        return {"ok": True}

    @app.get("/api/demo/preview")
    def demo_preview(symbol: str = "SPY"):
        """Tiny tape sample used by tests and the status panel. Not a market-data dump."""
        trades, quotes = generate_demo_tape(_norm_symbol(symbol), n_trades=8)
        return {
            "symbol": symbol.upper(),
            "trades": len(trades),
            "quotes": len(quotes),
            "first_trade": trades[0].price,
            "first_quote": {"bid": quotes[0].bid, "ask": quotes[0].ask},
        }

    return app


def stop_live() -> None:
    streamer: Optional[SipStreamer] = _STATE.get("live_streamer")
    if streamer is not None:
        streamer.stop()
    _STATE["live_streamer"] = None
    _STATE["live_tape"] = None


def run(host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> None:
    if host not in LOOPBACK:
        raise SystemExit(f"refusing to bind to {host}; this viewer is loopback-only")
    import uvicorn
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="alpa-footprint", description="Tick-level delta footprint viewer")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--demo", action="store_true", help="start the viewer (demo is the default UI mode)")
    ap.add_argument("--live", action="store_true", help="reserved; start live from the UI after launch")
    ap.add_argument("--symbol", default="SPY")
    args = ap.parse_args(argv)
    if args.live and not has_footprint_credentials():
        raise SystemExit("Live mode needs ALPACA_PRO_API_KEY_ID and ALPACA_PRO_API_SECRET_KEY in the environment")
    run(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
