"""Contract selection and bar building. Pure logic, no network.

The live Tradovate WebSocket feed is not in this module yet. It needs
verified protocol details and demo credentials, so it comes separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

# CME equity index quarterly month codes.
QUARTER_CODES = {3: "H", 6: "M", 9: "U", 12: "Z"}
ROLL_DAYS_BEFORE_EXPIRY = 8


def third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (4 - first.weekday()) % 7  # Friday is weekday 4
    return first + timedelta(days=offset + 14)


def contract_symbol(root: str, year: int, month: int) -> str:
    # Single-digit year, e.g. MNQZ6. Ambiguous across decades, so keep an eye on it.
    return f"{root}{QUARTER_CODES[month]}{year % 10}"


def front_month(today: date, root: str = "MNQ", roll_days: int = ROLL_DAYS_BEFORE_EXPIRY) -> str:
    """Return the contract to trade on `today`.

    A contract stays front month until `roll_days` before its expiry, then
    the next quarter takes over.
    """
    year = today.year
    while True:
        for month in sorted(QUARTER_CODES):
            roll_date = third_friday(year, month) - timedelta(days=roll_days)
            if today < roll_date:
                return contract_symbol(root, year, month)
        year += 1


@dataclass
class Bar:
    symbol: str
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


class BarBuilder:
    """Aggregates trades into fixed-interval bars aligned to UTC epoch boundaries.

    A contract change drops the partial bar rather than stitching two
    contracts together. Feed it trades in time order.
    """

    def __init__(self, minutes: int = 5) -> None:
        self._interval_s = minutes * 60
        self._current: Bar | None = None
        self._last_ts: datetime | None = None

    def on_trade(self, symbol: str, ts: datetime, price: float, size: int) -> Bar | None:
        if ts.tzinfo is None:
            raise ValueError("trade timestamps must be timezone-aware")
        if self._last_ts is not None and ts < self._last_ts:
            raise ValueError("out-of-order trade")
        self._last_ts = ts

        if self._current is not None and symbol != self._current.symbol:
            self._current = None  # roll: discard the partial bar from the old contract

        start = self._floor(ts)
        closed: Bar | None = None
        if self._current is not None and start != self._current.start:
            closed = self._current
            self._current = None

        if self._current is None:
            self._current = Bar(symbol, start, price, price, price, price, size)
        else:
            bar = self._current
            bar.high = max(bar.high, price)
            bar.low = min(bar.low, price)
            bar.close = price
            bar.volume += size
        return closed

    def _floor(self, ts: datetime) -> datetime:
        secs = int(ts.timestamp()) // self._interval_s * self._interval_s
        return datetime.fromtimestamp(secs, tz=ts.tzinfo)
