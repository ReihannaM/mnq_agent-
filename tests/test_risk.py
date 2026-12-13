from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mnq_agent.risk import AccountState, OrderRequest, RiskLimits, check_order

ET = ZoneInfo("America/New_York")
LIMITS = RiskLimits()
MNQ = 2.0


def state(**overrides) -> AccountState:
    base = dict(
        net_position=0,
        realized_pnl_today=0.0,
        environment="demo",
        now_et=datetime(2026, 12, 14, 10, 0, tzinfo=ET),  # a Monday
        kill_switch_engaged=False,
        available_margin=10_000.0,
        required_margin_per_contract=2_000.0,
    )
    base.update(overrides)
    return AccountState(**base)


def entry(side="buy", qty=1, stop=10.0, point_value=MNQ) -> OrderRequest:
    return OrderRequest(side=side, qty=qty, stop_distance_points=stop, point_value=point_value)


def test_normal_entry_approved():
    assert check_order(entry(), state(), LIMITS).approved


def test_daily_loss_blocks_entry_but_not_close():
    s = state(realized_pnl_today=-300.0, net_position=1)
    assert not check_order(entry(side="buy"), s, LIMITS).approved
    close = check_order(entry(side="sell"), s, LIMITS)
    assert close.approved and close.reason == "reduces exposure"


def test_daily_loss_cutoff_is_inclusive():
    assert not check_order(entry(), state(realized_pnl_today=-299.99 - 0.01), LIMITS).approved
    assert check_order(entry(), state(realized_pnl_today=-299.99), LIMITS).approved


def test_zero_stop_entry_rejected():
    decision = check_order(entry(stop=0.0), state(), LIMITS)
    assert not decision.approved
    assert "stop" in decision.reason


def test_position_cap_enforced():
    s = state(net_position=10)
    assert not check_order(entry(side="buy"), s, LIMITS).approved
    assert check_order(entry(side="sell"), s, LIMITS).approved


def test_ten_contracts_allowed_eleven_rejected():
    # Tiny stop keeps dollar risk under the $150 cap; margin set high so only the contract cap binds.
    big_margin = state(available_margin=1_000_000.0)
    assert check_order(entry(qty=10, stop=1.0), big_margin, LIMITS).approved
    assert not check_order(entry(qty=11, stop=1.0), big_margin, LIMITS).approved


def test_default_per_trade_limit_is_150_dollars():
    assert RiskLimits().max_loss_per_trade == 150.0


def test_dollar_risk_at_limit_allowed_over_limit_rejected():
    # 1 MNQ x 75 pts x $2 = $150 (allowed); x 75.5 pts = $151 (rejected).
    assert check_order(entry(stop=75.0), state(), LIMITS).approved
    assert not check_order(entry(stop=75.5), state(), LIMITS).approved


def test_flip_through_zero_counts_as_increase():
    # Going from +1 to -2 puts |position| at 2, which is allowed,
    # but it does not reduce exposure, so the normal checks run.
    s = state(net_position=1)
    assert check_order(entry(side="sell", qty=3), s, LIMITS).reason != "reduces exposure"


def test_per_trade_risk_limit():
    # 2 contracts x 30 pts x $2 = $120, over the $100 per-trade limit.
    limits = RiskLimits(max_loss_per_trade=100.0)
    decision = check_order(entry(qty=2, stop=30.0), state(), limits)
    assert not decision.approved
    assert "per-trade" in decision.reason


def test_trading_window_enforced():
    early = state(now_et=datetime(2026, 12, 14, 9, 0, tzinfo=ET))
    assert not check_order(entry(), early, LIMITS).approved
    late = state(now_et=datetime(2026, 12, 14, 16, 0, tzinfo=ET))
    assert not check_order(entry(), late, LIMITS).approved


def test_wrong_environment_blocked():
    assert not check_order(entry(), state(environment="live"), LIMITS).approved


def test_kill_switch_blocks_everything():
    s = state(kill_switch_engaged=True, net_position=1)
    assert not check_order(entry(side="buy"), s, LIMITS).approved
    # Even closing orders are blocked by the kill switch in the risk layer.
    # The kill switch itself flattens through the broker, not through this check.
    assert not check_order(entry(side="sell"), s, LIMITS).approved


def test_insufficient_margin_blocks_entry():
    s = state(available_margin=1_000.0)
    assert not check_order(entry(), s, LIMITS).approved


@pytest.mark.parametrize("side,qty", [("hold", 1), ("buy", 0), ("sell", -1)])
def test_malformed_orders_rejected(side, qty):
    assert not check_order(entry(side=side, qty=qty), state(), LIMITS).approved
