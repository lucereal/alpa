"""Live SIP trades and quotes via Alpaca WebSocket ``wss://stream.data.alpaca.markets/v2/sip``."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Optional

from .classify import classify_trade
from .credentials import footprint_credentials
from .models import ClassifiedTrade, NbboQuote, SessionTick
from .parse import parse_ws_message

log = logging.getLogger("alpaca_core.footprint.stream")

SIP_WS_URL = "wss://stream.data.alpaca.markets/v2/sip"


class LiveTape:
    """Thread-safe classified tape fed by the SIP websocket."""

    def __init__(self, symbol: str, maxlen: int = 250_000):
        self.symbol = symbol.upper()
        self.ticks: deque[SessionTick] = deque(maxlen=maxlen)
        self.quote: Optional[NbboQuote] = None
        self.prev_price: Optional[float] = None
        self.prev_side = 1
        self.status = "idle"
        self.error: Optional[str] = None
        self._lock = threading.Lock()

    def on_quote(self, quote: NbboQuote) -> None:
        if quote.symbol != self.symbol:
            return
        with self._lock:
            self.quote = quote

    def on_trade(self, trade) -> Optional[ClassifiedTrade]:
        if trade.symbol != self.symbol or trade.size <= 0:
            return None
        with self._lock:
            classified = classify_trade(
                trade, self.quote, prev_price=self.prev_price, prev_side=self.prev_side
            )
            self.prev_price = trade.price
            self.prev_side = classified.side
            self.ticks.append(SessionTick(
                classified.timestamp, classified.price, classified.size, classified.side,
                classified.bid, classified.ask,
            ))
            return classified

    def snapshot_ticks(self) -> list[SessionTick]:
        with self._lock:
            return list(self.ticks)

    def set_status(self, status: str, error: Optional[str] = None) -> None:
        with self._lock:
            self.status = status
            self.error = error


class SipStreamer:
    """Background asyncio websocket client. Auth material is never logged."""

    def __init__(self, tape: LiveTape, *, url: str = SIP_WS_URL,
                 key_id: Optional[str] = None, secret: Optional[str] = None):
        if key_id is None or secret is None:
            key_id, secret = footprint_credentials()
        self.tape = tape
        self.url = url
        self._key_id = key_id
        self._secret = secret
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="sip-stream", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            asyncio.run(self._loop())
        except Exception as exc:  # noqa: BLE001 - surface any stream failure to the UI
            log.exception("SIP stream crashed")
            self.tape.set_status("error", str(exc))

    async def _loop(self) -> None:
        try:
            import websockets
        except ImportError as exc:
            self.tape.set_status("error", "websockets package is required for live mode")
            raise RuntimeError("websockets package is required for live mode") from exc

        backoff = 1.0
        while not self._stop.is_set():
            try:
                self.tape.set_status("connecting")
                async with websockets.connect(self.url, ping_interval=20, ping_timeout=20) as ws:
                    await self._handshake(ws)
                    self.tape.set_status("live")
                    backoff = 1.0
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        self._handle_frame(raw)
            except Exception as exc:  # noqa: BLE001
                if self._stop.is_set():
                    break
                self.tape.set_status("reconnecting", str(exc))
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
        self.tape.set_status("stopped")

    async def _handshake(self, ws) -> None:
        hello = await asyncio.wait_for(ws.recv(), timeout=10)
        events = parse_ws_message(hello)
        if not any(e.get("kind") == "status" for e in events):
            log.warning("unexpected SIP hello frame")
        await ws.send(json.dumps({"action": "auth", "key": self._key_id, "secret": self._secret}))
        auth = parse_ws_message(await asyncio.wait_for(ws.recv(), timeout=10))
        if any(e.get("kind") == "error" for e in auth):
            msg = next(e.get("msg") for e in auth if e.get("kind") == "error")
            raise RuntimeError(f"SIP websocket auth failed: {msg}")
        authenticated = any(
            e.get("kind") == "status" and (
                "auth" in str(e.get("msg", "")).lower()
                or (e.get("raw") or {}).get("msg") == "authenticated"
            )
            for e in auth
        )
        if not authenticated:
            raise RuntimeError("SIP websocket authentication did not succeed")
        await ws.send(json.dumps({
            "action": "subscribe",
            "trades": [self.tape.symbol],
            "quotes": [self.tape.symbol],
        }))
        parse_ws_message(await asyncio.wait_for(ws.recv(), timeout=10))

    def _handle_frame(self, raw) -> None:
        for event in parse_ws_message(raw):
            kind = event.get("kind")
            if kind == "quote":
                self.tape.on_quote(event["quote"])
            elif kind == "trade":
                self.tape.on_trade(event["trade"])
            elif kind == "error":
                self.tape.set_status("error", event.get("msg"))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
