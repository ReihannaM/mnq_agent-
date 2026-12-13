"""Order router. Every entry passes check_order before any broker call.

Stop-loss placement after fill is NOT implemented yet. Fill tracking needs
the market data / fill feed, which comes next. Until then, entries sent
through this router are unprotected, so keep this path demo-only.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from .risk import AccountState, Decision, OrderRequest, RiskLimits, check_order
from .tradovate import TradovateClient

log = logging.getLogger("mnq_agent.audit")

SIDE_TO_ACTION = {"buy": "Buy", "sell": "Sell"}


class RiskRejected(RuntimeError):
    def __init__(self, decision: Decision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


@dataclass(frozen=True)
class RouteTarget:
    account_id: int
    account_spec: str
    symbol: str  # front-month MNQ, e.g. "MNQZ6"


class OrderRouter:
    def __init__(self, client: TradovateClient, limits: RiskLimits, target: RouteTarget) -> None:
        self._client = client
        self._limits = limits
        self._target = target

    def submit_entry(self, order: OrderRequest, state: AccountState) -> dict[str, Any]:
        self._audit("signal", order=order, state=state)

        # Defense in depth: the state must describe the same environment as the client.
        if state.environment != self._client.environment:
            decision = Decision(False, "state/client environment mismatch")
        else:
            decision = check_order(order, state, self._limits)

        self._audit("risk_decision", approved=decision.approved, reason=decision.reason)
        if not decision.approved:
            raise RiskRejected(decision)

        result = self._client.place_order(
            account_id=self._target.account_id,
            account_spec=self._target.account_spec,
            symbol=self._target.symbol,
            action=SIDE_TO_ACTION[order.side],
            qty=order.qty,
        )
        self._audit("order_sent", response=result)
        return result

    def _audit(self, event: str, **fields: Any) -> None:
        payload = {"event": event, "environment": self._client.environment, **_jsonable(fields)}
        log.info(json.dumps(payload, default=str))


def _jsonable(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in fields.items():
        if hasattr(v, "__dataclass_fields__"):
            out[k] = {f: getattr(v, f) for f in v.__dataclass_fields__}
        else:
            out[k] = v
    return out
