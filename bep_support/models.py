"""models.py — data shapes shared by the strategy, engine and report."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class Candle:
    ts: datetime
    open: float
    high: float
    low: float
    close: float

    @property
    def hhmm(self) -> str:
        return self.ts.strftime("%H:%M")


@dataclass
class Trade:
    date: str
    strike: int
    option_type: str          # "CE" | "PE"
    bep: float
    signal_time: str
    signal_close: float
    entry_type: str           # "next_open" | "pullback"
    entry_time: str
    entry_price: float
    initial_sl: float         # candle-close SL level (BEP - buffer)
    hard_sl: float            # intrabar max-SL level (entry - max_sl)
    target: float
    exit_time: Optional[str] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None   # target | sl_close | max_sl | trail_sl | eod
    trailed: bool = False
    points: Optional[float] = None
    pnl: Optional[float] = None

    def close(self, when: str, price: float, reason: str, lot_size: int):
        self.exit_time = when
        self.exit_price = round(price, 2)
        self.exit_reason = reason
        self.points = round(self.exit_price - self.entry_price, 2)
        self.pnl = round(self.points * lot_size, 2)


@dataclass
class Event:
    """A signal that did NOT turn into a trade, or a state change worth logging."""
    date: str
    strike: int
    option_type: str
    time: str
    kind: str        # signal | ignored_gap | no_pullback | opened_below_sl | entry | exit
    detail: str


@dataclass
class DayData:
    """Everything the engine needs for one trading day."""
    date: str
    expiry: str
    underlying_open: Optional[float]
    beps: dict = field(default_factory=dict)      # strike -> BEP
    candles: dict = field(default_factory=dict)   # (strike, "CE"/"PE") -> [Candle]
    errors: list = field(default_factory=list)
