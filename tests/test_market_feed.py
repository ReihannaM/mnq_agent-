import asyncio
from datetime import datetime, timezone

import pytest

from mnq_agent.market_feed import (
    FeedError,
    MarketFeed,
    decode_frame,
    encode_request,
    parse_trades,
)


def quote_event(entries, stamp="2026-12-14T15:00:01.250Z"):
    quote = {"contractId": 1, "entries": entries}
    if stamp is not None:
        quote["timestamp"] = stamp
    return {"e": "md", "d": {"quotes": [quote]}}


class FakeWS:
    def __init__(self, frames):
        self._frames = list(frames)
        self.sent = []

    async def send(self, text):
        self.sent.append(text)

    async def recv(self):
        if not self._frames:
            return "c"
        return self._frames.pop(0)


def connector(ws):
    async def connect(url):
        connector.url = url
        return ws

    return connect


# --- wire format --------------------------------------------------------------

def test_encode_request_with_body():
    assert encode_request("md/subscribeQuote", 2, {"symbol": "MNQZ6"}) == (
        'md/subscribeQuote\n2\n\n{"symbol":"MNQZ6"}'
    )


def test_encode_request_without_body():
    assert encode_request("authorize", 1) == "authorize\n1\n\n"


@pytest.mark.parametrize(
    "frame,kind",
    [("o", "open"), ("h", "heartbeat"), ("c", "close"), ("", "empty"), ("x", "unknown")],
)
def test_decode_control_frames(frame, kind):
    assert decode_frame(frame)[0] == kind


def test_decode_message_frame():
    kind, payload = decode_frame('a[{"s":200,"i":1}]')
    assert kind == "messages"
    assert payload == [{"s": 200, "i": 1}]


# --- trade parsing -------------------------------------------------------------

def test_parse_trades_extracts_trade_entry():
    event = quote_event({"Bid": {"price": 100.0, "size": 5}, "Trade": {"price": 100.25, "size": 3}})
    (trade,) = parse_trades(event, "MNQZ6")
    assert trade.symbol == "MNQZ6"
    assert trade.price == 100.25
    assert trade.size == 3
    assert trade.ts == datetime(2026, 12, 14, 15, 0, 1, 250000, tzinfo=timezone.utc)


def test_parse_trades_ignores_bid_offer_only_quotes():
    event = quote_event({"Bid": {"price": 100.0, "size": 5}, "Offer": {"price": 100.25, "size": 2}})
    assert parse_trades(event, "MNQZ6") == []


def test_parse_trades_skips_quote_without_timestamp():
    event = quote_event({"Trade": {"price": 100.0, "size": 1}}, stamp=None)
    assert parse_trades(event, "MNQZ6") == []


def test_parse_trades_ignores_non_md_events():
    assert parse_trades({"e": "chart", "d": {}}, "MNQZ6") == []


# --- stream --------------------------------------------------------------------

def test_feed_authorizes_subscribes_and_emits_trades():
    trade_event = quote_event({"Trade": {"price": 101.0, "size": 2}})
    frames = ['a[{"s":200,"i":1}]', 'a[{"s":200,"i":2}]', "h", "a[" + _json(trade_event) + "]", "c"]
    ws = FakeWS(frames)
    seen = []
    feed = MarketFeed("md-token", "MNQZ6", seen.append, connect=connector(ws))
    asyncio.run(feed.run())

    assert ws.sent[0] == "authorize\n1\n\nmd-token"
    assert ws.sent[1].startswith("md/subscribeQuote\n2\n\n")
    assert "[]" in ws.sent  # reply to the server heartbeat
    assert [t.price for t in seen] == [101.0]


def test_feed_uses_demo_market_data_host():
    ws = FakeWS(["c"])
    feed = MarketFeed("t", "MNQZ6", lambda _: None, connect=connector(ws))
    asyncio.run(feed.run())
    assert connector.url == "wss://md-demo.tradovateapi.com/v1/websocket"


def test_feed_raises_on_failed_authorize():
    ws = FakeWS(['a[{"s":401,"i":1}]'])
    feed = MarketFeed("bad", "MNQZ6", lambda _: None, connect=connector(ws))
    with pytest.raises(FeedError, match="request 1 failed"):
        asyncio.run(feed.run())


def _json(obj):
    import json

    return json.dumps(obj)
