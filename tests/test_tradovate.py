from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mnq_agent.config import Credentials
from mnq_agent.risk import AccountState, OrderRequest, RiskLimits
from mnq_agent.router import OrderRouter, RiskRejected, RouteTarget
from mnq_agent.tradovate import DEMO_URL, TradovateClient, TradovateError

ET = ZoneInfo("America/New_York")

CREDS = Credentials(
    name="user", password="pw", app_id="app", app_version="1.0", cid="1", sec="secret"
)


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses=None):
        self.calls = []
        self._responses = responses or {}

    def request(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "json": json, "headers": headers})
        path = url.replace(DEMO_URL, "")
        return self._responses.get(path, FakeResponse(payload={}))


def authed_session(extra=None):
    responses = {"/auth/accesstokenrequest": FakeResponse(payload={"accessToken": "tok"})}
    responses.update(extra or {})
    return FakeSession(responses)


def state(**overrides):
    base = dict(
        net_position=0,
        realized_pnl_today=0.0,
        environment="demo",
        now_et=datetime(2026, 12, 14, 10, 0, tzinfo=ET),
        kill_switch_engaged=False,
        available_margin=10_000.0,
        required_margin_per_contract=2_000.0,
    )
    base.update(overrides)
    return AccountState(**base)


def entry(side="buy", qty=1, stop=10.0):
    return OrderRequest(side=side, qty=qty, stop_distance_points=stop, point_value=2.0)


TARGET = RouteTarget(account_id=42, account_spec="DEMO123", symbol="MNQZ6")


# --- environment guard ----------------------------------------------------

def test_live_environment_refused():
    with pytest.raises(ValueError, match="not enabled"):
        TradovateClient(CREDS, environment="live", session=FakeSession())


def test_unknown_environment_refused():
    with pytest.raises(ValueError):
        TradovateClient(CREDS, environment="staging", session=FakeSession())


def test_requests_go_to_demo_url():
    session = authed_session({"/account/list": FakeResponse(payload=[{"id": 42}])})
    client = TradovateClient(CREDS, session=session)
    client.list_accounts()
    assert all(c["url"].startswith(DEMO_URL) for c in session.calls)


# --- auth -----------------------------------------------------------------

def test_authenticate_sends_credentials_and_stores_token():
    session = authed_session({"/account/list": FakeResponse(payload=[])})
    client = TradovateClient(CREDS, session=session)
    client.list_accounts()
    auth_call, list_call = session.calls
    assert auth_call["json"]["name"] == "user"
    assert auth_call["json"]["sec"] == "secret"
    assert list_call["headers"]["Authorization"] == "Bearer tok"


def test_failed_auth_raises_without_leaking_secret():
    session = FakeSession({"/auth/accesstokenrequest": FakeResponse(payload={"errorText": "bad login"})})
    client = TradovateClient(CREDS, session=session)
    with pytest.raises(TradovateError, match="bad login") as exc:
        client.authenticate()
    assert "secret" not in str(exc.value)


def test_credentials_repr_hides_secrets():
    text = repr(CREDS)
    assert "secret" not in text and "pw" not in text


def test_credentials_from_env_reports_missing():
    with pytest.raises(RuntimeError, match="TRADOVATE_SEC"):
        Credentials.from_env({"TRADOVATE_NAME": "x"})


# --- orders ---------------------------------------------------------------

def test_place_order_payload_marks_automated():
    session = authed_session({"/order/placeorder": FakeResponse(payload={"orderId": 7})})
    client = TradovateClient(CREDS, session=session)
    client.place_order(42, "DEMO123", "MNQZ6", "Buy", 1)
    body = session.calls[-1]["json"]
    assert body["isAutomated"] is True
    assert body["action"] == "Buy"
    assert body["orderQty"] == 1


def test_place_order_rejects_bad_action_and_qty():
    client = TradovateClient(CREDS, session=authed_session())
    with pytest.raises(ValueError):
        client.place_order(42, "DEMO123", "MNQZ6", "Long", 1)
    with pytest.raises(ValueError):
        client.place_order(42, "DEMO123", "MNQZ6", "Buy", 0)


def test_http_error_raises():
    session = authed_session({"/order/placeorder": FakeResponse(status=500)})
    client = TradovateClient(CREDS, session=session)
    with pytest.raises(TradovateError, match="HTTP 500"):
        client.place_order(42, "DEMO123", "MNQZ6", "Buy", 1)


# --- router ---------------------------------------------------------------

def test_router_rejection_makes_no_broker_call():
    session = authed_session()
    client = TradovateClient(CREDS, session=session)
    router = OrderRouter(client, RiskLimits(), TARGET)
    with pytest.raises(RiskRejected):
        router.submit_entry(entry(stop=0.0), state())
    assert session.calls == []


def test_router_approved_entry_places_order():
    session = authed_session({"/order/placeorder": FakeResponse(payload={"orderId": 9})})
    client = TradovateClient(CREDS, session=session)
    router = OrderRouter(client, RiskLimits(), TARGET)
    result = router.submit_entry(entry(side="sell"), state())
    assert result == {"orderId": 9}
    order_body = session.calls[-1]["json"]
    assert order_body["action"] == "Sell"
    assert order_body["symbol"] == "MNQZ6"


def test_router_blocks_when_state_and_client_disagree():
    session = authed_session()
    client = TradovateClient(CREDS, session=session)
    router = OrderRouter(client, RiskLimits(), TARGET)
    with pytest.raises(RiskRejected, match="mismatch"):
        router.submit_entry(entry(), state(environment="live"))
    assert session.calls == []


def test_authenticate_stores_market_data_token():
    session = FakeSession({"/auth/accesstokenrequest": FakeResponse(payload={"accessToken": "tok", "mdAccessToken": "md-tok"})})
    client = TradovateClient(CREDS, session=session)
    client.authenticate()
    assert client.md_token == "md-tok"
