from datetime import date, datetime, timezone

import pytest

from mnq_agent.market_data import BarBuilder, contract_symbol, front_month, third_friday

UTC = timezone.utc


def ts(h, m=0, s=0, day=14):
    return datetime(2026, 12, day, h, m, s, tzinfo=UTC)


# --- expiry and roll ------------------------------------------------------

def test_third_friday_dec_2026():
    # Dec 2026: Fridays are the 4th, 11th, 18th.
    assert third_friday(2026, 12) == date(2026, 12, 18)


def test_contract_symbol_format():
    assert contract_symbol("MNQ", 2026, 12) == "MNQZ6"
    assert contract_symbol("MNQ", 2027, 3) == "MNQH7"


def test_front_month_before_roll_is_current_quarter():
    # Z26 rolls Dec 10 (8 days before Dec 18 expiry); Dec 9 is still Z26.
    assert front_month(date(2026, 12, 9)) == "MNQZ6"


def test_front_month_on_roll_date_moves_to_next_quarter():
    assert front_month(date(2026, 12, 10)) == "MNQH7"


def test_front_month_rolls_into_next_year():
    assert front_month(date(2026, 12, 12)) == "MNQH7"


def test_front_month_mid_quarter():
    assert front_month(date(2026, 7, 1)) == "MNQU6"


# --- bars -----------------------------------------------------------------

def test_bar_ohlcv_within_interval():
    b = BarBuilder(minutes=5)
    assert b.on_trade("MNQZ6", ts(10, 0, 5), 100.0, 2) is None
    assert b.on_trade("MNQZ6", ts(10, 1, 0), 103.0, 1) is None
    assert b.on_trade("MNQZ6", ts(10, 2, 0), 99.0, 3) is None
    closed = b.on_trade("MNQZ6", ts(10, 5, 0), 101.0, 1)
    assert closed is not None
    assert (closed.open, closed.high, closed.low, closed.close) == (100.0, 103.0, 99.0, 99.0)
    assert closed.volume == 6
    assert closed.start == ts(10, 0, 0)


def test_bar_start_is_aligned_to_interval():
    b = BarBuilder(minutes=5)
    b.on_trade("MNQZ6", ts(10, 7, 30), 100.0, 1)
    closed = b.on_trade("MNQZ6", ts(10, 10, 0), 100.0, 1)
    assert closed.start == ts(10, 5, 0)


def test_contract_change_drops_partial_bar():
    b = BarBuilder(minutes=5)
    b.on_trade("MNQZ6", ts(10, 0, 0), 100.0, 1)
    assert b.on_trade("MNQH7", ts(10, 1, 0), 200.0, 1) is None
    closed = b.on_trade("MNQH7", ts(10, 5, 0), 201.0, 1)
    # The old contract's partial bar was discarded, so the first new bar
    # closes with only the new contract's trades.
    assert closed.symbol == "MNQH7"
    assert closed.open == 200.0


def test_out_of_order_trade_rejected():
    b = BarBuilder(minutes=5)
    b.on_trade("MNQZ6", ts(10, 3, 0), 100.0, 1)
    with pytest.raises(ValueError, match="out-of-order"):
        b.on_trade("MNQZ6", ts(10, 1, 0), 100.0, 1)


def test_naive_timestamp_rejected():
    b = BarBuilder(minutes=5)
    with pytest.raises(ValueError, match="timezone"):
        b.on_trade("MNQZ6", datetime(2026, 12, 14, 10, 0), 100.0, 1)
