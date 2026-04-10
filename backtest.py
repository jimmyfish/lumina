"""
backtest.py
===========
Reusable bar-by-bar backtesting engine.

Strategies plug in by providing three callables:
  - prepare_data(df) -> df   : add indicator columns to OHLC dataframe
  - check_entry(row, ctx)    : return a Trade to open, or None
  - check_exit(trade, row, ctx) : return (exit_price, reason) to close, or None

Example usage:
    from backtest import Backtester, BacktestContext, Trade, SymbolSpec

    def my_prepare(df):
        df["sma"] = df["close"].rolling(20).mean()
        return df.dropna()

    def my_entry(row, ctx):
        if row["close"] > row["sma"]:
            return Trade(...)
        return None

    def my_exit(trade, row, ctx):
        if trade.unrealized_pnl(row["close"]) > 100:
            return (row["close"], "TP")
        return None

    bt = Backtester(initial_balance=10000,
                    prepare_fn=my_prepare,
                    entry_fn=my_entry,
                    exit_fn=my_exit)
    bt.add_data("EURUSD", "H1", df)
    bt.run()
    print(bt.stats())
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Callable, Optional, Protocol

import numpy as np
import pandas as pd


# ============================================================================
# Symbol metadata
# ============================================================================

@dataclass
class SymbolSpec:
    point: float           # e.g. 0.00001 for 5-digit FX
    contract_size: float   # e.g. 100_000 for FX
    quote_currency: str

    def profit_per_lot_per_price_unit(self, price_close: float) -> float:
        if self.quote_currency == "USD":
            return self.contract_size
        return self.contract_size / price_close


DEFAULT_SPECS = {
    "EURUSD": SymbolSpec(1e-5, 100_000, "USD"),
    "GBPUSD": SymbolSpec(1e-5, 100_000, "USD"),
    "AUDUSD": SymbolSpec(1e-5, 100_000, "USD"),
    "NZDUSD": SymbolSpec(1e-5, 100_000, "USD"),
    "USDJPY": SymbolSpec(1e-3, 100_000, "JPY"),
    "USDCHF": SymbolSpec(1e-5, 100_000, "CHF"),
    "USDCAD": SymbolSpec(1e-5, 100_000, "CAD"),
}


def get_spec(symbol: str) -> SymbolSpec:
    if symbol in DEFAULT_SPECS:
        return DEFAULT_SPECS[symbol]
    if symbol.endswith("USD"):
        return SymbolSpec(1e-5, 100_000, "USD")
    if symbol.startswith("USD"):
        return SymbolSpec(1e-5, 100_000, symbol[3:])
    return SymbolSpec(1e-5, 100_000, "USD")


# ============================================================================
# Trade model
# ============================================================================

@dataclass
class Trade:
    symbol: str
    timeframe: str
    direction: int            # +1 buy, -1 sell
    lots: float
    entry_time: pd.Timestamp
    entry_price: float
    spec: SymbolSpec
    max_seen_profit: float = 0.0
    max_seen_price: float = 0.0
    exit_time: Optional[pd.Timestamp] = None
    exit_price: Optional[float] = None
    exit_reason: str = ""
    realized_pnl: float = 0.0

    def unrealized_pnl(self, price: float) -> float:
        delta = (price - self.entry_price) * self.direction
        return delta * self.lots * self.spec.profit_per_lot_per_price_unit(price)

    def pnl_at_price(self, price: float) -> float:
        return self.unrealized_pnl(price)


# ============================================================================
# Bar row passed to strategy functions
# ============================================================================

@dataclass
class BarRow:
    """A single bar with OHLC data and any strategy-computed indicators."""
    ts: pd.Timestamp
    key: tuple[str, str]       # (symbol, timeframe)
    o: float
    h: float
    l: float
    c: float
    indicators: dict           # strategy-specific indicator values


# ============================================================================
# Context exposed to strategy functions
# ============================================================================

@dataclass
class BacktestContext:
    """Read-only snapshot of engine state, passed to entry/exit functions."""
    balance: float
    open_trades: list[Trade]
    last_entry_time: dict[tuple[str, str], pd.Timestamp]
    last_entry_price: dict[tuple[str, str], float]

    def count_trades_for(self, key: tuple[str, str]) -> int:
        return sum(1 for t in self.open_trades if (t.symbol, t.timeframe) == key)


# ============================================================================
# Strategy function type hints
# ============================================================================

# prepare_fn: adds indicator columns to a raw OHLC dataframe, returns cleaned df
PrepareFn = Callable[[pd.DataFrame], pd.DataFrame]

# entry_fn: given a bar and context, return a Trade to open or None
EntryFn = Callable[[BarRow, BacktestContext], Optional[Trade]]

# exit_fn: given an open trade, current bar, and context,
#          return (exit_price, reason) to close, or None to keep open.
#          The function may also update trade.max_seen_profit / max_seen_price.
ExitFn = Callable[[Trade, BarRow, BacktestContext], Optional[tuple[float, str]]]


# ============================================================================
# Indicator utilities (common, strategies can import these)
# ============================================================================

def ema(arr: np.ndarray, period: int) -> np.ndarray:
    """EMA matching MT5's implementation (alpha = 2/(N+1)), seeded with SMA."""
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return out
    alpha = 2.0 / (period + 1.0)
    out[period - 1] = arr[:period].mean()
    for i in range(period, n):
        out[i] = out[i - 1] + alpha * (arr[i] - out[i - 1])
    return out


def compute_macd(close: np.ndarray, fast: int, slow: int, signal: int):
    """Returns (macd_line, signal_line, histogram) matching MT5 iMACD."""
    ema_fast = ema(close, fast)
    ema_slow = ema(close, slow)
    macd_line = ema_fast - ema_slow
    valid_start = slow - 1
    sig_input = macd_line[valid_start:]
    sig_raw = ema(sig_input, signal)
    signal_line = np.full_like(macd_line, np.nan)
    signal_line[valid_start:] = sig_raw
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


# ============================================================================
# Backtester engine
# ============================================================================

class Backtester:
    def __init__(
        self,
        initial_balance: float,
        prepare_fn: PrepareFn,
        entry_fn: EntryFn,
        exit_fn: ExitFn,
    ):
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.prepare_fn = prepare_fn
        self.entry_fn = entry_fn
        self.exit_fn = exit_fn

        self.data: dict[tuple[str, str], pd.DataFrame] = {}
        self.specs: dict[str, SymbolSpec] = {}
        self.open_trades: list[Trade] = []
        self.closed_trades: list[Trade] = []
        self.last_entry_time: dict[tuple[str, str], pd.Timestamp] = {}
        self.last_entry_price: dict[tuple[str, str], float] = {}
        self.equity_curve: list[tuple[pd.Timestamp, float]] = []

    def add_data(self, symbol: str, tf: str, df: pd.DataFrame):
        """Add OHLC data for a symbol/timeframe. Runs prepare_fn to add indicators."""
        df = self.prepare_fn(df.copy())
        self.data[(symbol, tf)] = df
        self.specs[symbol] = get_spec(symbol)

    def _make_context(self) -> BacktestContext:
        return BacktestContext(
            balance=self.balance,
            open_trades=list(self.open_trades),
            last_entry_time=dict(self.last_entry_time),
            last_entry_price=dict(self.last_entry_price),
        )

    def _make_bar_row(self, ts: pd.Timestamp, key: tuple[str, str],
                      row: pd.Series) -> BarRow:
        # Everything beyond OHLC goes into indicators
        indicators = {
            col: row[col]
            for col in row.index
            if col not in ("open", "high", "low", "close")
        }
        return BarRow(
            ts=ts, key=key,
            o=row["open"], h=row["high"], l=row["low"], c=row["close"],
            indicators=indicators,
        )

    def _close_trade(self, t: Trade, ts: pd.Timestamp, price: float, reason: str):
        t.exit_time = ts
        t.exit_price = price
        t.exit_reason = reason
        t.realized_pnl = t.pnl_at_price(price)
        self.balance += t.realized_pnl
        self.closed_trades.append(t)

    def run(self):
        """Run the backtest across all added data."""
        # Build time-ordered event stream
        events: list[tuple[pd.Timestamp, tuple[str, str], pd.Series]] = []
        for key, df in self.data.items():
            for ts, row in df.iterrows():
                events.append((ts, key, row))
        events.sort(key=lambda e: e[0])

        last_close: dict[str, float] = {}

        i = 0
        while i < len(events):
            ts = events[i][0]
            # Process all events at the same timestamp
            while i < len(events) and events[i][0] == ts:
                ev_ts, key, row_data = events[i]
                bar = self._make_bar_row(ev_ts, key, row_data)
                ctx = self._make_context()

                # --- exits ---
                still_open: list[Trade] = []
                for t in self.open_trades:
                    if (t.symbol, t.timeframe) != key:
                        still_open.append(t)
                        continue
                    result = self.exit_fn(t, bar, ctx)
                    if result is not None:
                        exit_price, reason = result
                        self._close_trade(t, ev_ts, exit_price, reason)
                    else:
                        still_open.append(t)
                self.open_trades = still_open

                # --- entry ---
                ctx = self._make_context()  # refresh after exits
                trade = self.entry_fn(bar, ctx)
                if trade is not None:
                    self.open_trades.append(trade)
                    self.last_entry_time[key] = ev_ts
                    self.last_entry_price[key] = trade.entry_price

                last_close[key[0]] = bar.c
                i += 1

            # Equity snapshot
            open_pnl = sum(
                t.unrealized_pnl(last_close.get(t.symbol, t.entry_price))
                for t in self.open_trades
            )
            self.equity_curve.append((ts, self.balance + open_pnl))

        # Force-close remaining trades at end of data
        for key, df in self.data.items():
            last = df.iloc[-1]
            ts = df.index[-1]
            for t in list(self.open_trades):
                if (t.symbol, t.timeframe) == key:
                    self._close_trade(t, ts, last["close"], "EndOfData")
                    self.open_trades.remove(t)

    # ---- reporting ----
    def stats(self) -> dict:
        trades = self.closed_trades
        if not trades:
            return {"trades": 0, "net_pnl": 0.0}
        pnls = np.array([t.realized_pnl for t in trades])
        wins = pnls[pnls > 0]
        losses = pnls[pnls < 0]
        gross_win = wins.sum()
        gross_loss = -losses.sum()
        eq = pd.Series({ts: v for ts, v in self.equity_curve}).sort_index()
        running_max = eq.cummax()
        dd = (eq - running_max).min()
        dd_pct_series = ((eq - running_max) / running_max.replace(0, np.nan)) * 100
        dd_pct = dd_pct_series.min()
        return {
            "trades": len(trades),
            "wins": int((pnls > 0).sum()),
            "losses": int((pnls < 0).sum()),
            "win_rate_%": round(100.0 * (pnls > 0).mean(), 2),
            "net_pnl": round(pnls.sum(), 2),
            "gross_win": round(gross_win, 2),
            "gross_loss": round(gross_loss, 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else float("inf"),
            "avg_trade": round(pnls.mean(), 2),
            "best": round(pnls.max(), 2),
            "worst": round(pnls.min(), 2),
            "max_drawdown": round(float(dd), 2),
            "max_drawdown_%": round(float(dd_pct), 2) if not np.isnan(dd_pct) else 0.0,
        }

    def trades_df(self) -> pd.DataFrame:
        rows = []
        for t in self.closed_trades:
            rows.append({
                "symbol": t.symbol, "tf": t.timeframe,
                "dir": "BUY" if t.direction == 1 else "SELL",
                "lots": t.lots,
                "entry_time": t.entry_time, "entry_price": t.entry_price,
                "exit_time": t.exit_time, "exit_price": t.exit_price,
                "pnl": round(t.realized_pnl, 2), "reason": t.exit_reason,
            })
        return pd.DataFrame(rows)

    def equity_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.equity_curve, columns=["time", "equity"]).set_index("time")
