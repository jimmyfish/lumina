"""
macd_fest_backtest.py
=====================
Python port of the 'macd_fest.mq5' Expert Advisor, intended for FAST vectorized
backtesting (MT5's strategy tester is slow because it re-evaluates indicators
tick-by-tick; here we precompute MACD once per symbol/timeframe and loop bars).

Data source options:
  1) MetaTrader5 python package (pulls history from your running MT5 terminal).
  2) CSV files with columns: time, open, high, low, close, [tick_volume]

Usage:
    python macd_fest_backtest.py

Edit the CONFIG block at the bottom (mirrors the EA inputs).

Notes on fidelity vs. the MQL5 EA:
  * Entries/exits are evaluated on bar close (the EA uses new-bar entries anyway
    via `lastEntryTime != currentBarTime`, so this matches).
  * Per-trade PnL during the bar is approximated using bar OHLC, not tick data.
    Trailing stop / hard SL are checked against the bar's adverse extreme.
  * "Market open / spread" filter is not enforced (no tick-level spread data).
  * Dashboard is replaced by a final stats summary + equity curve CSV.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from typing import Optional

import yaml

import numpy as np
import pandas as pd


# ============================================================================
# MACD (EMA-based, matches MT5's iMACD on PRICE_CLOSE)
# ============================================================================

def ema(arr: np.ndarray, period: int) -> np.ndarray:
    """Exponential moving average matching MT5's EMA (alpha = 2/(N+1)),
    seeded with SMA of first `period` values (MT5 behaviour)."""
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return out
    alpha = 2.0 / (period + 1.0)
    # seed with SMA
    out[period - 1] = arr[:period].mean()
    for i in range(period, n):
        out[i] = out[i - 1] + alpha * (arr[i] - out[i - 1])
    return out


def macd(close: np.ndarray, fast: int, slow: int, signal: int):
    """Returns (macd_line, signal_line, histogram) matching MT5 iMACD."""
    ema_fast = ema(close, fast)
    ema_slow = ema(close, slow)
    macd_line = ema_fast - ema_slow
    # signal is EMA of macd_line, but only over the valid region
    valid_start = slow - 1  # first index where macd_line is not NaN
    sig_input = macd_line[valid_start:]
    sig_raw = ema(sig_input, signal)
    signal_line = np.full_like(macd_line, np.nan)
    signal_line[valid_start:] = sig_raw
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


# ============================================================================
# Config
# ============================================================================

@dataclass
class Config:
    # Strategy
    trade_symbols: list[tuple[str, str]] = field(default_factory=lambda: [
        ("AUDUSD", "H1")
    ])
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    max_open_trades: int = 20          # per symbol/timeframe; 0 = unlimited
    strict_histogram: bool = False

    # Range filter
    use_range_filter: bool = False
    range_mode: str = "HISTOGRAM"      # or "MACD"
    range_min_points: int = 10
    range_max_points: int = 500

    # Risk
    manual_lot_size: float = 0.1
    stop_loss_pct: float = 2.0         # % of balance; 0 = disabled
    target_profit_pct: float = 5.0     # % of balance; 0 = disabled
    min_distance_points: int = 200

    # Exits
    exit_on_reverse: bool = False
    use_trailing: bool = True
    # trailing=true: target_profit_pct activates trailing, let profit ride
    # trailing=false: target_profit_pct closes immediately (hard TP)
    trailing_step_points: int = 20     # close if price drops by this many points from peak

    # Entry
    min_histogram_value: float = 0.0

    # Session filter
    use_session_filter: bool = True
    use_hour_filter: bool = True
    avoid_hours: list[int] = field(default_factory=lambda: [3, 7, 23])

    use_asian_session: bool = True
    asian_start: int = 1
    asian_end: int = 9
    use_european_session: bool = False
    european_start: int = 8
    european_end: int = 16
    use_us_session: bool = False
    us_start: int = 13
    us_end: int = 22

    # Day filter (0=Mon..6=Sun in Python; MT5 uses 0=Sun..6=Sat — we translate)
    use_day_filter: bool = True
    trade_monday: bool = True
    trade_tuesday: bool = True
    trade_wednesday: bool = True
    trade_thursday: bool = True
    trade_friday: bool = False
    trade_sunday: bool = True

    # Account
    initial_balance: float = 10000.0

    # Data source: "mt5", "yfinance", or "auto" (try mt5 first, fallback to yfinance)
    data_source: str = "auto"

    # Backtest date range
    start_date: str = "2025-01-01"
    end_date: str = "2025-12-31"

    @classmethod
    def from_yaml(cls, path: str) -> "Config":
        with open(path, "r") as f:
            raw = yaml.safe_load(f) or {}
        # trade_symbols comes as list of [sym, tf] in YAML; convert to tuples
        if "trade_symbols" in raw:
            raw["trade_symbols"] = [tuple(pair) for pair in raw["trade_symbols"]]
        # Drop unknown keys so old configs don't crash
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        raw = {k: v for k, v in raw.items() if k in valid}
        return cls(**raw)


# ============================================================================
# Data loading
# ============================================================================

TF_MAP_MT5 = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D1": 1440, "W1": 10080, "MN1": 43200,
}


MT5_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mt5_data")


def _mt5_csv_path(symbol: str, tf: str) -> str:
    return os.path.join(MT5_DATA_DIR, f"{symbol}_{tf}.csv")


def load_from_mt5(symbol: str, tf: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Load MT5 data: try cached CSV first, fall back to live MT5 pull + export."""
    csv_path = _mt5_csv_path(symbol, tf)
    if os.path.exists(csv_path):
        full_df = _read_mt5_csv_full(csv_path)
        if len(full_df) > 0:
            csv_start = full_df.index.min()
            csv_end = full_df.index.max()
            # CSV must cover the start; for end, accept if CSV goes up to
            # the requested end OR up to recent data (end may be in the future)
            end_ok = csv_end >= end - timedelta(days=2) or csv_end >= datetime.now() - timedelta(days=7)
            if csv_start <= start and end_ok:
                sliced = full_df.loc[start:end]
                if len(sliced) > 0:
                    print(f"[CSV] loaded {symbol} {tf} from {csv_path}: {len(sliced)} bars")
                    return sliced
            print(f"[CSV] {csv_path} covers {csv_start.date()}..{csv_end.date()}, "
                  f"but requested {start.date()}..{end.date()} — pulling from MT5")

    return _pull_from_mt5_live(symbol, tf, start, end)


def _read_mt5_csv_full(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"])
    df = df.set_index("time")[["open", "high", "low", "close"]]
    return df


def _pull_from_mt5_live(symbol: str, tf: str, start: datetime, end: datetime) -> pd.DataFrame:
    import MetaTrader5 as mt5  # lazy import
    tf_const = {
        "M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15,
        "M30": mt5.TIMEFRAME_M30, "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1, "W1": mt5.TIMEFRAME_W1, "MN1": mt5.TIMEFRAME_MN1,
    }[tf]
    if not mt5.initialize():
        raise RuntimeError(f"MT5 init failed: {mt5.last_error()}")
    rates = mt5.copy_rates_range(symbol, tf_const, start, end)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data for {symbol} {tf}")
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df = df.set_index("time")[["open", "high", "low", "close"]]

    # Export to CSV for future offline use
    os.makedirs(MT5_DATA_DIR, exist_ok=True)
    csv_path = _mt5_csv_path(symbol, tf)
    df.to_csv(csv_path)
    print(f"[MT5] exported {len(df)} bars to {csv_path}")

    return df


def load_from_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"])
    return df.set_index("time")[["open", "high", "low", "close"]]


# yfinance interval mapping. Note yfinance does NOT offer H4 — we resample from H1.
# yfinance intraday history limits (as of writing):
#   1m:  last 7 days
#   2m/5m/15m/30m/90m: last 60 days
#   1h:  last ~730 days
#   1d+: full history
_YF_INTERVAL = {
    "M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "D1": "1d", "W1": "1wk", "MN1": "1mo",
    # H4 handled by resampling H1
}

# Map our plain FX symbols to yfinance's "=X" convention.
def _to_yf_ticker(symbol: str) -> str:
    # already a yfinance ticker? leave it
    if "=" in symbol or "-" in symbol or "." in symbol:
        return symbol
    # 6-char FX like AUDUSD -> AUDUSD=X
    if len(symbol) == 6 and symbol.isalpha():
        return f"{symbol}=X"
    return symbol


def load_from_yfinance(symbol: str, tf: str,
                       start: Optional[datetime] = None,
                       end: Optional[datetime] = None,
                       period: Optional[str] = None) -> pd.DataFrame:
    """Download OHLC from yfinance. For H4, downloads H1 and resamples.
    `period` (e.g. '2y', '60d', 'max') can be used instead of start/end."""
    import yfinance as yf  # lazy import

    ticker = _to_yf_ticker(symbol)

    if tf == "H4":
        base = load_from_yfinance(symbol, "H1", start=start, end=end, period=period)
        # resample to 4h bars
        agg = base.resample("4h", label="left", closed="left").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        ).dropna()
        return agg

    interval = _YF_INTERVAL.get(tf)
    if interval is None:
        raise ValueError(f"Unsupported timeframe for yfinance: {tf}")

    kwargs = dict(interval=interval, auto_adjust=False, progress=False)
    if period is not None:
        kwargs["period"] = period
    else:
        kwargs["start"] = start
        kwargs["end"] = end

    df = yf.download(ticker, **kwargs)
    if df is None or len(df) == 0:
        raise RuntimeError(f"yfinance returned no data for {ticker} {tf}")

    # yfinance sometimes returns a MultiIndex on columns (ticker, field)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.rename(columns={"Open": "open", "High": "high", "Low": "low", "Close": "close"})
    df = df[["open", "high", "low", "close"]].dropna()
    df.index.name = "time"
    # drop tz so everything is naive and comparable
    if df.index.tz is not None:
        df.index = df.index.tz_convert(None)
    return df


# ============================================================================
# Symbol metadata (pip value etc.)
# ============================================================================

@dataclass
class SymbolSpec:
    point: float           # e.g. 0.00001 for 5-digit FX
    contract_size: float   # e.g. 100_000 for FX
    quote_currency: str
    # USD value per 1.0 price move of 1 lot. We assume account = USD.
    # For XXXUSD: = contract_size (1 lot of EURUSD = 100k USD exposure, 1.0 move = 100k USD)
    # For USDJPY etc this needs FX conversion — approximated below.

    def profit_per_lot_per_price_unit(self, price_close: float) -> float:
        if self.quote_currency == "USD":
            return self.contract_size
        # USDXXX pair: 1 lot, profit in quote = contract_size * delta, convert to USD
        # approx: usd_profit = (quote_profit) / price_close
        return self.contract_size / price_close


# Reasonable defaults for common FX pairs. Extend as needed, or supply via MT5.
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
    # try to infer
    if symbol.endswith("USD"):
        return SymbolSpec(1e-5, 100_000, "USD")
    if symbol.startswith("USD"):
        return SymbolSpec(1e-5, 100_000, symbol[3:])
    return SymbolSpec(1e-5, 100_000, "USD")


# ============================================================================
# Session / filter helpers
# ============================================================================

def in_session(hour: int, start: int, end: int) -> bool:
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


def session_allowed(cfg: Config, ts: pd.Timestamp) -> bool:
    if not cfg.use_session_filter:
        return True
    hour = ts.hour
    # Python weekday: Mon=0..Sun=6
    wd = ts.weekday()
    if cfg.use_day_filter:
        allowed_map = {
            0: cfg.trade_monday, 1: cfg.trade_tuesday, 2: cfg.trade_wednesday,
            3: cfg.trade_thursday, 4: cfg.trade_friday, 5: False, 6: cfg.trade_sunday,
        }
        if not allowed_map[wd]:
            return False
    if cfg.use_hour_filter and cfg.avoid_hours and hour in cfg.avoid_hours:
        return False
    any_session_enabled = cfg.use_asian_session or cfg.use_european_session or cfg.use_us_session
    if not any_session_enabled:
        return True
    if cfg.use_asian_session and in_session(hour, cfg.asian_start, cfg.asian_end):
        return True
    if cfg.use_european_session and in_session(hour, cfg.european_start, cfg.european_end):
        return True
    if cfg.use_us_session and in_session(hour, cfg.us_start, cfg.us_end):
        return True
    return False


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
# Backtester
# ============================================================================

@dataclass
class StreamRow:
    ts: pd.Timestamp
    key: tuple[str, str]
    o: float
    h: float
    l: float
    c: float
    macd: float
    signal: float
    hist: float
    prev_hist: float
    prev2_hist: float


class Backtester:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.data: dict[tuple[str, str], pd.DataFrame] = {}
        self.specs: dict[str, SymbolSpec] = {}
        self.open_trades: list[Trade] = []
        self.closed_trades: list[Trade] = []
        self.last_entry_time: dict[tuple[str, str], pd.Timestamp] = {}
        self.last_entry_price: dict[tuple[str, str], float] = {}
        self.equity_curve: list[tuple[pd.Timestamp, float]] = []
        self.balance: float = cfg.initial_balance

    def add_data(self, symbol: str, tf: str, df: pd.DataFrame):
        df = df.copy()
        close = df["close"].to_numpy()
        m, s, h = macd(close, self.cfg.macd_fast, self.cfg.macd_slow, self.cfg.macd_signal)
        df["macd"] = m
        df["signal"] = s
        df["hist"] = h
        df["prev_hist"] = df["hist"].shift(1)
        df["prev2_hist"] = df["hist"].shift(2)
        df = df.dropna()
        self.data[(symbol, tf)] = df
        self.specs[symbol] = get_spec(symbol)

    # ---- entry eval ----
    def _count_trades_for_pair(self, key: tuple[str, str]) -> int:
        return sum(1 for t in self.open_trades if (t.symbol, t.timeframe) == key)

    def _try_entry(self, row: StreamRow):
        cfg = self.cfg
        key = row.key
        symbol, tf = key

        if not session_allowed(cfg, row.ts):
            return

        limit = 1000 if cfg.max_open_trades == 0 else cfg.max_open_trades
        if self._count_trades_for_pair(key) >= limit:
            return
        if self.last_entry_time.get(key) == row.ts:
            return

        # MACD reversal logic:
        # histogram < 0 and rising → BUY (bearish territory exhausting, reversal up)
        # histogram > 0 and declining → SELL (bullish territory exhausting, reversal down)
        is_buy = row.hist < 0 and row.hist > row.prev_hist
        is_sell = row.hist > 0 and row.hist < row.prev_hist
        if not (is_buy or is_sell):
            return

        # strict histogram: require 3 consecutive bars confirming reversal
        if cfg.strict_histogram:
            if is_buy:
                if not (row.hist > row.prev_hist > row.prev2_hist):
                    return
            else:
                if not (row.hist < row.prev_hist < row.prev2_hist):
                    return

        # range filter
        if cfg.use_range_filter:
            spec = self.specs[symbol]
            raw = abs(row.hist) if cfg.range_mode == "HISTOGRAM" else abs(row.macd)
            val_pts = raw / spec.point if spec.point > 0 else 0
            if val_pts < cfg.range_min_points or val_pts > cfg.range_max_points:
                return

        # histogram magnitude
        if cfg.min_histogram_value > 0 and abs(row.hist) < cfg.min_histogram_value:
            return

        # min distance from last entry
        entry_price = row.c
        spec = self.specs[symbol]
        last_px = self.last_entry_price.get(key, 0.0)
        if last_px != 0.0:
            if abs(entry_price - last_px) <= cfg.min_distance_points * spec.point:
                return

        direction = 1 if is_buy else -1
        trade = Trade(
            symbol=symbol, timeframe=tf, direction=direction,
            lots=cfg.manual_lot_size, entry_time=row.ts, entry_price=entry_price,
            spec=spec,
        )
        self.open_trades.append(trade)
        self.last_entry_time[key] = row.ts
        self.last_entry_price[key] = entry_price

    # ---- exit eval on a bar ----
    def _manage_exits_for_bar(self, row: StreamRow):
        cfg = self.cfg
        still_open: list[Trade] = []
        for t in self.open_trades:
            if (t.symbol, t.timeframe) != row.key:
                still_open.append(t)
                continue

            # compute adverse & favorable extremes during the bar
            # buy: favorable = high, adverse = low
            if t.direction == 1:
                fav_price, adv_price = row.h, row.l
            else:
                fav_price, adv_price = row.l, row.h

            fav_pnl = t.pnl_at_price(fav_price)
            adv_pnl = t.pnl_at_price(adv_price)

            sl_usd = (cfg.stop_loss_pct / 100.0) * self.balance if cfg.stop_loss_pct > 0 else 0
            tp_usd = (cfg.target_profit_pct / 100.0) * self.balance if cfg.target_profit_pct > 0 else 0
            trail_step_price = cfg.trailing_step_points * t.spec.point

            closed = False
            # 1. Hard stop loss
            if sl_usd > 0 and adv_pnl <= -sl_usd:
                self._close_trade(t, row.ts, adv_price, f"SL -{cfg.stop_loss_pct}% (${sl_usd:.2f})")
                closed = True
            else:
                # update max seen profit and best price
                if fav_pnl > t.max_seen_profit:
                    t.max_seen_profit = fav_pnl
                if t.direction == 1:
                    t.max_seen_price = max(t.max_seen_price, fav_price)
                else:
                    t.max_seen_price = min(t.max_seen_price, fav_price) if t.max_seen_price > 0 else fav_price

                # 2. Target profit: trailing on = activate trail; trailing off = hard close
                if tp_usd > 0 and fav_pnl >= tp_usd:
                    if not cfg.use_trailing:
                        self._close_trade(t, row.ts, fav_price, f"TP {cfg.target_profit_pct}% (${tp_usd:.2f})")
                        closed = True

                # 3. Trailing: activates once profit reaches target_profit_pct
                if not closed and cfg.use_trailing and tp_usd > 0 and t.max_seen_profit >= tp_usd:
                        if t.direction == 1:
                            trail_price = t.max_seen_price - trail_step_price
                            if adv_price <= trail_price:
                                self._close_trade(t, row.ts, row.c, f"Trail {cfg.trailing_step_points}pts")
                                closed = True
                        else:
                            trail_price = t.max_seen_price + trail_step_price
                            if adv_price >= trail_price:
                                self._close_trade(t, row.ts, row.c, f"Trail {cfg.trailing_step_points}pts")
                                closed = True

                if not closed and cfg.exit_on_reverse:
                    # Buy was entered in negative territory; reverse when histogram crosses above zero
                    # Sell was entered in positive territory; reverse when histogram crosses below zero
                    if t.direction == 1 and row.hist > 0 and row.hist < row.prev_hist:
                        self._close_trade(t, row.ts, row.c, "Reverse")
                        closed = True
                    elif t.direction == -1 and row.hist < 0 and row.hist > row.prev_hist:
                        self._close_trade(t, row.ts, row.c, "Reverse")
                        closed = True

            if not closed:
                still_open.append(t)
        self.open_trades = still_open

    def _close_trade(self, t: Trade, ts: pd.Timestamp, price: float, reason: str):
        t.exit_time = ts
        t.exit_price = price
        t.exit_reason = reason
        t.realized_pnl = t.pnl_at_price(price)
        self.balance += t.realized_pnl
        self.closed_trades.append(t)

    # ---- main run ----
    def run(self):
        # Build a merged time-ordered event stream across all (symbol, tf) dataframes.
        events: list[StreamRow] = []
        for key, df in self.data.items():
            for ts, r in df.iterrows():
                events.append(StreamRow(
                    ts=ts, key=key,
                    o=r["open"], h=r["high"], l=r["low"], c=r["close"],
                    macd=r["macd"], signal=r["signal"], hist=r["hist"],
                    prev_hist=r["prev_hist"], prev2_hist=r["prev2_hist"],
                ))
        events.sort(key=lambda e: e.ts)

        # Track last known close per symbol for mark-to-market
        last_close: dict[str, float] = {}

        # Group events by timestamp so we process all symbols at each time step,
        # then record one equity point per timestamp
        i = 0
        while i < len(events):
            # Collect all events at the same timestamp
            ts = events[i].ts
            while i < len(events) and events[i].ts == ts:
                row = events[i]
                self._manage_exits_for_bar(row)
                self._try_entry(row)
                last_close[row.key[0]] = row.c
                i += 1

            # Single equity snapshot after all symbols at this timestamp
            open_pnl = sum(
                t.unrealized_pnl(last_close.get(t.symbol, t.entry_price))
                for t in self.open_trades
            )
            self.equity_curve.append((ts, self.balance + open_pnl))

        # force-close remaining at last bar per key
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


# ============================================================================
# HTML report viewer
# ============================================================================

# ============================================================================
# Entry point
# ============================================================================

def main():
    # parse -c / --config flag
    yaml_path = None
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg in ("-c", "--config") and i < len(sys.argv) - 1:
            yaml_path = sys.argv[i + 1]
            break
    if yaml_path is None:
        yaml_path = os.path.join(os.path.dirname(__file__) or ".", "fest.yaml")

    if os.path.exists(yaml_path):
        print(f"Loading config from {yaml_path}")
        cfg = Config.from_yaml(yaml_path)
    else:
        if yaml_path != os.path.join(os.path.dirname(__file__) or ".", "fest.yaml"):
            print(f"Config file not found: {yaml_path}")
            return
        print("No fest.yaml found, using defaults")
        cfg = Config()

    # CLI overrides
    if "--yf" in sys.argv:
        cfg.data_source = "yfinance"
    elif "--mt5" in sys.argv:
        cfg.data_source = "mt5"

    # --symbols AUDUSD,NZDUSD --timeframe H1,M30
    # Creates all combinations: AUDUSD/H1, AUDUSD/M30, NZDUSD/H1, NZDUSD/M30
    args = sys.argv[1:]
    cli_symbols = None
    cli_timeframes = None
    for i, arg in enumerate(args):
        if arg == "--symbols" and i + 1 < len(args):
            cli_symbols = [s.strip() for s in args[i + 1].split(",")]
        if arg == "--timeframe" and i + 1 < len(args):
            cli_timeframes = [t.strip() for t in args[i + 1].split(",")]

    if cli_symbols or cli_timeframes:
        symbols = cli_symbols or [s for s, _ in cfg.trade_symbols]
        timeframes = cli_timeframes or list(dict.fromkeys(t for _, t in cfg.trade_symbols))
        cfg.trade_symbols = [(s, t) for s in symbols for t in timeframes]

    start = datetime.strptime(cfg.start_date, "%Y-%m-%d")
    end = datetime.strptime(cfg.end_date, "%Y-%m-%d")

    def load_data(symbol, tf):
        src = cfg.data_source.lower()
        if src == "mt5":
            try:
                df = load_from_mt5(symbol, tf, start, end)
                print(f"[MT5] loaded {symbol} {tf}: {len(df)} bars "
                      f"({df.index.min()} -> {df.index.max()})")
                return df, "MT5"
            except Exception as e:
                print(f"SKIP {symbol} {tf}: MT5 failed: {e}")
        elif src == "yfinance":
            try:
                df = load_from_yfinance(symbol, tf, start=start, end=end)
                print(f"[YF]  loaded {symbol} {tf}: {len(df)} bars "
                      f"({df.index.min()} -> {df.index.max()})")
                return df, "YF"
            except Exception as e:
                print(f"SKIP {symbol} {tf}: yfinance failed: {e}")
        else:
            try:
                df = load_from_mt5(symbol, tf, start, end)
                print(f"[MT5] loaded {symbol} {tf}: {len(df)} bars "
                      f"({df.index.min()} -> {df.index.max()})")
                return df, "MT5"
            except Exception as e:
                print(f"[MT5] {symbol} {tf} failed: {e} — falling back to yfinance")
                try:
                    df = load_from_yfinance(symbol, tf, start=start, end=end)
                    print(f"[YF]  loaded {symbol} {tf}: {len(df)} bars "
                          f"({df.index.min()} -> {df.index.max()})")
                    return df, "YF"
                except Exception as e2:
                    print(f"SKIP {symbol} {tf}: yfinance also failed: {e2}")
        return None, None

    def print_stats_for(label, trade_list):
        if not trade_list:
            print(f"\n=== {label} === (no trades)")
            return
        pnls = np.array([t.realized_pnl for t in trade_list])
        wins = pnls[pnls > 0]
        losses = pnls[pnls < 0]
        gross_win = wins.sum()
        gross_loss = -losses.sum()
        bal = cfg.initial_balance
        eq_pts = []
        for t in sorted(trade_list, key=lambda t: t.exit_time):
            bal += t.realized_pnl
            eq_pts.append((t.exit_time, bal))
        eq = pd.Series({ts: v for ts, v in eq_pts}).sort_index() if eq_pts else pd.Series(dtype=float)
        running_max = eq.cummax() if len(eq) else eq
        dd = (eq - running_max).min() if len(eq) else 0.0
        dd_pct_series = ((eq - running_max) / running_max.replace(0, np.nan)) * 100 if len(eq) else pd.Series(dtype=float)
        dd_pct = dd_pct_series.min() if len(dd_pct_series) else 0.0
        print(f"\n=== {label} ===")
        for k, v in {
            "trades": len(trade_list),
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
        }.items():
            print(f"  {k:>16}: {v}")

    # Run each symbol/timeframe as independent backtest
    all_closed_trades = []
    all_equity_points = []
    data_sources_used = {}

    for sym, tf in cfg.trade_symbols:
        df, used = load_data(sym, tf)
        if df is None:
            continue

        bt = Backtester(cfg)
        bt.add_data(sym, tf, df)
        bt.run()

        data_sources_used[f"{sym}_{tf}"] = used
        src = used or "?"
        print_stats_for(f"{sym} {tf} [{src}]", bt.closed_trades)

        all_closed_trades.extend(bt.closed_trades)
        all_equity_points.extend(bt.equity_curve)

    if not all_closed_trades:
        print("\nNo trades across all pairs.")
        return

    # Combined stats from all independent runs
    print_stats_for("COMBINED", all_closed_trades)

    if "--no-report" not in sys.argv:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_dir = os.path.join("reports", ts)
        os.makedirs(report_dir, exist_ok=True)

        # Merge trades
        all_trades_rows = []
        for t in all_closed_trades:
            all_trades_rows.append({
                "symbol": t.symbol, "tf": t.timeframe,
                "dir": "BUY" if t.direction == 1 else "SELL",
                "lots": t.lots,
                "entry_time": t.entry_time, "entry_price": t.entry_price,
                "exit_time": t.exit_time, "exit_price": t.exit_price,
                "pnl": round(t.realized_pnl, 2), "reason": t.exit_reason,
            })
        trades_df = pd.DataFrame(all_trades_rows)

        # Merge equity curves sorted by time
        eq_sorted = sorted(all_equity_points, key=lambda x: x[0])
        equity_df = pd.DataFrame(eq_sorted, columns=["time", "equity"]).set_index("time")

        trades_path = os.path.join(report_dir, "trades.csv")
        equity_path = os.path.join(report_dir, "equity.csv")
        trades_df.to_csv(trades_path, index=False)
        equity_df.to_csv(equity_path)
        config_path = os.path.join(report_dir, "config.yaml")
        with open(config_path, "w") as f:
            cfg_dict = asdict(cfg)
            cfg_dict["trade_symbols"] = [list(pair) for pair in cfg_dict["trade_symbols"]]
            yaml.dump(cfg_dict, f, default_flow_style=False, sort_keys=False)

        # Combined stats for report
        combined_pnls = np.array([t.realized_pnl for t in all_closed_trades])
        combined_wins = combined_pnls[combined_pnls > 0]
        combined_losses = combined_pnls[combined_pnls < 0]
        gw = combined_wins.sum()
        gl = -combined_losses.sum()
        report_json = {
            "ts": ts,
            "data_sources": data_sources_used,
            "trades": trades_df.to_dict(orient="records"),
            "equity": {
                "time": equity_df.index.astype(str).tolist(),
                "value": equity_df["equity"].tolist(),
            },
            "config": cfg_dict,
            "stats": {
                "trades": len(all_closed_trades),
                "wins": int((combined_pnls > 0).sum()),
                "losses": int((combined_pnls < 0).sum()),
                "win_rate_%": round(100.0 * (combined_pnls > 0).mean(), 2),
                "net_pnl": round(combined_pnls.sum(), 2),
                "gross_win": round(gw, 2),
                "gross_loss": round(gl, 2),
                "profit_factor": round(gw / gl, 2) if gl > 0 else float("inf"),
                "avg_trade": round(combined_pnls.mean(), 2),
                "best": round(combined_pnls.max(), 2),
                "worst": round(combined_pnls.min(), 2),
            },
        }
        with open(os.path.join(report_dir, "report.json"), "w") as f:
            json.dump(report_json, f, default=str)

        # Update top-level manifest
        base = "reports"
        manifest = sorted(
            [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)) and d != "_viewer"],
            reverse=True,
        )
        with open(os.path.join(base, "reports.json"), "w") as f:
            json.dump(manifest, f)

        print(f"\nWrote {trades_path} ({len(trades_df)} rows), {equity_path}, and {config_path}")


if __name__ == "__main__":
    main()