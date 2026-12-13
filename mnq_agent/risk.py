"""Pre-trade risk checks.

This module is pure: it takes a snapshot of account state and an order
request and returns a decision. It does not call the broker and does not
import any strategy code, so the strategy cannot bypass it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time


@dataclass(frozen=True)
class RiskLimits:
    max_contracts: int = 10
    max_loss_per_trade: float = 150.0  # USD, contracts x stop points x point value
    max_daily_loss: float = 300.0  # USD, checked against realized PnL
    session_start: time = time(9, 30)  # ET
    session_end: time = time(15, 45)  # ET
    allowed_environment: str = "demo"  # hard guard against pointing at live


@dataclass(frozen=True)
class OrderRequest:
    side: str  # "buy" or "sell"
    qty: int
    stop_distance_points: float  # entry-to-stop distance; 0 means no stop
    point_value: float  # MNQ = 2.0, NQ = 20.0


@dataclass(frozen=True)
class AccountState:
    net_position: int  # signed contracts, + long / - short
    realized_pnl_today: float
    environment: str  # "demo" or "live", as reported by the router
    now_et: datetime
    kill_switch_engaged: bool
    available_margin: float
    required_margin_per_contract: float


@dataclass(frozen=True)
class Decision:
    approved: bool
    reason: str


def check_order(order: OrderRequest, state: AccountState, limits: RiskLimits) -> Decision:
    if state.kill_switch_engaged:
        return Decision(False, "kill switch engaged")
    if state.environment != limits.allowed_environment:
        return Decision(False, f"environment '{state.environment}' not allowed")
    if order.side not in ("buy", "sell") or order.qty <= 0:
        return Decision(False, "malformed order")

    delta = order.qty if order.side == "buy" else -order.qty
    new_position = state.net_position + delta
    reduces_exposure = abs(new_position) < abs(state.net_position)

    # Closing orders always pass so the agent can get flat, even after a
    # loss limit has been hit.
    if reduces_exposure:
        return Decision(True, "reduces exposure")

    if not (limits.session_start <= state.now_et.time() <= limits.session_end):
        return Decision(False, "outside trading window")
    if state.realized_pnl_today <= -limits.max_daily_loss:
        return Decision(False, "daily loss limit reached")
    if abs(new_position) > limits.max_contracts:
        return Decision(
            False,
            f"position would be {new_position}, max is {limits.max_contracts}",
        )
    if order.stop_distance_points <= 0:
        return Decision(False, "entry requires a stop distance")

    risk = order.qty * order.stop_distance_points * order.point_value
    if risk > limits.max_loss_per_trade:
        return Decision(False, f"risk ${risk:.2f} exceeds per-trade limit")

    margin_needed = order.qty * state.required_margin_per_contract
    if margin_needed > state.available_margin:
        return Decision(False, "insufficient margin")

    return Decision(True, "ok")
