"""Historical SIP trades and quotes from Alpaca Market Data v2 REST."""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Optional

import httpx

from ..errors import AuthError, ConfigError, PlanLimitError, RateLimitError, ServerError, ValidationError
from ..timeutil import to_rfc3339
from .cache import load_session, save_session
from .credentials import footprint_credentials
from .models import NbboQuote, TapeTrade
from .parse import parse_rest_quotes_page, parse_rest_trades_page
from .session import session_bounds

log = logging.getLogger("alpaca_core.footprint.sip")

DATA_URL = "https://data.alpaca.markets"
PAGE_LIMIT = 10000


class SipHistoryClient:
    """Paginated ``feed=sip`` reader for ``/v2/stocks/{symbol}/trades|quotes``."""

    def __init__(
        self,
        key_id: Optional[str] = None,
        secret: Optional[str] = None,
        *,
        client: Optional[httpx.Client] = None,
        timeout: float = 30.0,
        data_url: str = DATA_URL,
    ):
        if key_id is None or secret is None:
            key_id, secret = footprint_credentials()
        self._key_id = key_id
        self._secret = secret
        self.data_url = data_url.rstrip("/")
        self._owns = client is None
        self._http = client or httpx.Client(timeout=timeout)
        self._headers = {
            "APCA-API-KEY-ID": self._key_id,
            "APCA-API-SECRET-KEY": self._secret,
            "Accept": "application/json",
        }

    def close(self) -> None:
        if self._owns:
            self._http.close()

    def __enter__(self) -> "SipHistoryClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _get(self, path: str, params: dict) -> dict:
        url = f"{self.data_url}{path}"
        last_exc: Optional[Exception] = None
        for attempt in range(5):
            try:
                resp = self._http.get(url, params=params, headers=self._headers)
            except httpx.HTTPError as exc:
                last_exc = exc
                continue
            if resp.status_code == 429:
                last_exc = RateLimitError("Alpaca rate limit", status=429, body=resp.text)
                continue
            if resp.status_code in {500, 502, 503, 504}:
                last_exc = ServerError(f"Alpaca {resp.status_code}", status=resp.status_code, body=resp.text)
                continue
            if resp.status_code == 401:
                raise AuthError("Alpaca rejected the API credentials", status=401, body=resp.text)
            if resp.status_code == 403:
                body = resp.text
                if "subscription" in body.lower() or "sip" in body.lower():
                    raise PlanLimitError(
                        "SIP trades/quotes require an Alpaca SIP (Algo Trader Plus) market-data plan",
                        status=403, body=body,
                    )
                raise AuthError("Alpaca forbade the SIP request", status=403, body=body)
            if resp.status_code == 422:
                raise ValidationError(resp.text, status=422, body=resp.text)
            if resp.status_code >= 400:
                raise ServerError(f"Alpaca HTTP {resp.status_code}", status=resp.status_code, body=resp.text)
            return resp.json()
        if isinstance(last_exc, Exception) and not isinstance(last_exc, httpx.HTTPError):
            raise last_exc
        raise ServerError(f"Alpaca request failed: {last_exc}")

    def _paginate(self, path: str, symbol: str, start: datetime, end: datetime, parser):
        token = None
        out = []
        while True:
            params = {
                "start": to_rfc3339(start),
                "end": to_rfc3339(end),
                "feed": "sip",
                "limit": PAGE_LIMIT,
                "sort": "asc",
            }
            if token:
                params["page_token"] = token
            body = self._get(path, params)
            rows, token = parser(symbol, body)
            out.extend(rows)
            if not token:
                break
        return out

    def trades(self, symbol: str, start: datetime, end: datetime) -> list[TapeTrade]:
        symbol = symbol.upper()
        return self._paginate(f"/v2/stocks/{symbol}/trades", symbol, start, end, parse_rest_trades_page)

    def quotes(self, symbol: str, start: datetime, end: datetime) -> list[NbboQuote]:
        symbol = symbol.upper()
        # Pull a short quote lookback so the first prints have a prevailing NBBO.
        return self._paginate(f"/v2/stocks/{symbol}/quotes", symbol, start, end, parse_rest_quotes_page)

    def session(self, symbol: str, day: date, *, use_cache: bool = True) -> tuple[list[TapeTrade], list[NbboQuote]]:
        symbol = symbol.upper()
        if use_cache:
            cached = load_session(symbol, day)
            if cached is not None:
                log.info("loaded cached SIP session %s %s", symbol, day)
                return cached
        start, end = session_bounds(day)
        from datetime import timedelta
        quote_start = start - timedelta(minutes=2)
        trades = self.trades(symbol, start, end)
        quotes = self.quotes(symbol, quote_start, end)
        if use_cache:
            save_session(symbol, day, trades, quotes)
        return trades, quotes


def load_historical_session(symbol: str, day: date, *, use_cache: bool = True) -> tuple[list[TapeTrade], list[NbboQuote]]:
    if not symbol or not symbol.replace(".", "").isalnum():
        raise ValidationError(f"invalid symbol {symbol!r}")
    try:
        with SipHistoryClient() as client:
            return client.session(symbol, day, use_cache=use_cache)
    except ConfigError:
        raise
