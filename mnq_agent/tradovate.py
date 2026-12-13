"""Minimal Tradovate REST client. Demo only.

Endpoint paths and payload fields follow Tradovate's public API docs as
understood when this was written. Verify them against the current docs
before relying on them, especially isAutomated and the liquidate payload.
"""

from __future__ import annotations

from typing import Any

import requests

from .config import Credentials

DEMO_URL = "https://demo.tradovateapi.com/v1"


class TradovateError(RuntimeError):
    pass


class TradovateClient:
    def __init__(
        self,
        creds: Credentials,
        environment: str = "demo",
        session: Any = None,
        timeout: float = 10.0,
    ) -> None:
        if environment == "live":
            raise ValueError("live trading is not enabled in this build")
        if environment != "demo":
            raise ValueError(f"unknown environment: {environment!r}")
        self.environment = environment
        self.base_url = DEMO_URL
        self._creds = creds
        self._http = session if session is not None else requests.Session()
        self._timeout = timeout
        self._token: str | None = None
        self._md_token: str | None = None

    @property
    def md_token(self) -> str | None:
        """Market data token, used to authorize the market data WebSocket. Set by authenticate()."""
        return self._md_token

    # --- auth -------------------------------------------------------------

    def authenticate(self) -> None:
        body = {
            "name": self._creds.name,
            "password": self._creds.password,
            "appId": self._creds.app_id,
            "appVersion": self._creds.app_version,
            "cid": self._creds.cid,
            "sec": self._creds.sec,
        }
        data = self._request("POST", "/auth/accesstokenrequest", body, authed=False)
        token = data.get("accessToken")
        if not token:
            raise TradovateError(f"authentication failed: {data.get('errorText', 'no token returned')}")
        self._token = token
        self._md_token = data.get("mdAccessToken")

    # --- reads ------------------------------------------------------------

    def list_accounts(self) -> list[dict]:
        return self._request("GET", "/account/list")

    def list_positions(self) -> list[dict]:
        return self._request("GET", "/position/list")

    # --- writes -----------------------------------------------------------

    def place_order(
        self,
        account_id: int,
        account_spec: str,
        symbol: str,
        action: str,
        qty: int,
        order_type: str = "Market",
        limit_price: float | None = None,
        stop_price: float | None = None,
    ) -> dict:
        if action not in ("Buy", "Sell"):
            raise ValueError(f"action must be 'Buy' or 'Sell', got {action!r}")
        if qty <= 0:
            raise ValueError("qty must be positive")
        body: dict[str, Any] = {
            "accountId": account_id,
            "accountSpec": account_spec,
            "symbol": symbol,
            "action": action,
            "orderQty": qty,
            "orderType": order_type,
            "isAutomated": True,
        }
        if limit_price is not None:
            body["price"] = limit_price
        if stop_price is not None:
            body["stopPrice"] = stop_price
        return self._request("POST", "/order/placeorder", body)

    def cancel_order(self, order_id: int) -> dict:
        return self._request("POST", "/order/cancelorder", {"orderId": order_id, "isAutomated": True})

    def liquidate_position(self, account_id: int, contract_id: int) -> dict:
        return self._request(
            "POST",
            "/order/liquidateposition",
            {"accountId": account_id, "contractId": contract_id, "admin": False, "isAutomated": True},
        )

    # --- plumbing ---------------------------------------------------------

    def _request(self, method: str, path: str, body: dict | None = None, authed: bool = True) -> Any:
        headers = {}
        if authed:
            if self._token is None:
                self.authenticate()
            headers["Authorization"] = f"Bearer {self._token}"
        resp = self._http.request(
            method,
            f"{self.base_url}{path}",
            json=body,
            headers=headers,
            timeout=self._timeout,
        )
        if resp.status_code >= 400:
            raise TradovateError(f"{method} {path} failed with HTTP {resp.status_code}")
        return resp.json()
