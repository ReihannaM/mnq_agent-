"""Tradovate market data WebSocket: wire protocol and a trade stream.

Market data uses its own host and the mdAccessToken from the auth response,
not the trading token. Protocol details follow the public Tradovate/NinjaTrader
docs. This has been checked against the docs, not against the live demo server.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Protocol

DEMO_MD_URL = "wss://md-demo.tradovateapi.com/v1/websocket"
HEARTBEAT_INTERVAL_S = 2.5


class FeedError(RuntimeError):
    pass


class WebSocketLike(Protocol):
    async def send(self, text: str) -> None: ...
    async def recv(self) -> str: ...


@dataclass(frozen=True)
class Trade:
    symbol: str
    ts: datetime
    price: float
    size: int


# --- wire format --------------------------------------------------------------

def encode_request(endpoint: str, request_id: int, body: Any = None) -> str:
    payload = "" if body is None else json.dumps(body, separators=(",", ":"))
    return f"{endpoint}\n{request_id}\n\n{payload}"


def decode_frame(text: str) -> tuple[str, Any]:
    if not text:
        return ("empty", None)
    kind = text[0]
    if kind == "o":
        return ("open", None)
    if kind == "h":
        return ("heartbeat", None)
    if kind == "c":
        return ("close", None)
    if kind == "a":
        return ("messages", json.loads(text[1:]))
    return ("unknown", text)


def parse_trades(message: dict, symbol: str) -> list[Trade]:
    """Extract trades from one md event. Bid/offer-only quotes are ignored."""
    if message.get("e") != "md":
        return []
    trades: list[Trade] = []
    for quote in message.get("d", {}).get("quotes", []):
        trade = quote.get("entries", {}).get("Trade")
        stamp = quote.get("timestamp")
        if not trade or "price" not in trade or not stamp:
            continue
        ts = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        trades.append(Trade(symbol, ts, float(trade["price"]), int(trade.get("size", 0))))
    return trades


# --- stream -------------------------------------------------------------------

Connect = Callable[[str], Awaitable[WebSocketLike]]


class MarketFeed:
    """Authorizes, subscribes to one contract's quotes, and emits trades.

    Reconnects and resubscribing on contract roll are not handled yet.
    """

    def __init__(
        self,
        md_token: str,
        symbol: str,
        on_trade: Callable[[Trade], None],
        url: str = DEMO_MD_URL,
        connect: Connect | None = None,
    ) -> None:
        self._token = md_token
        self._symbol = symbol
        self._on_trade = on_trade
        self._url = url
        self._connect = connect or _default_connect

    async def run(self) -> None:
        ws = await self._connect(self._url)
        heartbeat = asyncio.create_task(self._send_heartbeats(ws))
        try:
            await ws.send(f"authorize\n1\n\n{self._token}")
            await ws.send(encode_request("md/subscribeQuote", 2, {"symbol": self._symbol}))
            while True:
                kind, payload = decode_frame(await ws.recv())
                if kind == "heartbeat":
                    await ws.send("[]")
                elif kind == "messages":
                    for message in payload:
                        self._check_response(message)
                        for trade in parse_trades(message, self._symbol):
                            self._on_trade(trade)
                elif kind == "close":
                    break
        finally:
            heartbeat.cancel()

    async def _send_heartbeats(self, ws: WebSocketLike) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_S)
            await ws.send("[]")

    @staticmethod
    def _check_response(message: dict) -> None:
        # Responses look like {"s": 200, "i": 1}. Request 1 is authorize, 2 is subscribe.
        if "s" in message and message.get("i") in (1, 2) and message["s"] != 200:
            raise FeedError(f"request {message.get('i')} failed with status {message['s']}")


async def _default_connect(url: str) -> WebSocketLike:
    import websockets  # imported lazily so the pure helpers work without it

    return await websockets.connect(url)
