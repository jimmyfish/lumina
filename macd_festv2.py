"""
macd_festv2.py
==============
MACD Fest strategy using the reusable backtest engine.

The strategy logic (entry/exit) is isolated into standalone functions
that plug into backtest.Backtester. To create a different strategy,
copy the pattern: define prepare_data, check_entry, check_exit.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import yaml
import numpy as np
import pandas as pd

from backtest import (
    Backtester, BacktestContext, BarRow, Trade,
    SymbolSpec, get_spec, compute_macd,
)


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
    max_open_trades: int = 20
    strict_histogram: bool = False

    # Range filter
    use_range_filter: bool = False
    range_mode: str = "HISTOGRAM"
    range_min_points: int = 10
    range_max_points: int = 500

    # Risk
    manual_lot_size: float = 0.1
    stop_loss_pct: float = 2.0
    target_profit_pct: float = 5.0
    min_distance_points: int = 200

    # Exits
    exit_on_reverse: bool = False
    use_trailing: bool = True
    trailing_step_points: int = 20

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

    # Day filter (0=Mon..6=Sun in Python)
    use_day_filter: bool = True
    trade_monday: bool = True
    trade_tuesday: bool = True
    trade_wednesday: bool = True
    trade_thursday: bool = True
    trade_friday: bool = False
    trade_sunday: bool = True

    # Account
    initial_balance: float = 10000.0

    # Data source: "mt5", "yfinance", or "auto"
    data_source: str = "auto"

    # Backtest date range
    start_date: str = "2025-01-01"
    end_date: str = "2025-12-31"

    @classmethod
    def from_yaml(cls, path: str) -> "Config":
        with open(path, "r") as f:
            raw = yaml.safe_load(f) or {}
        if "trade_symbols" in raw:
            raw["trade_symbols"] = [tuple(pair) for pair in raw["trade_symbols"]]
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        raw = {k: v for k, v in raw.items() if k in valid}
        return cls(**raw)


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
# MACD Fest Strategy: prepare, entry, exit
# ============================================================================

def make_prepare_fn(cfg: Config):
    """Returns a prepare function that adds MACD indicators to the dataframe."""
    def prepare_data(df: pd.DataFrame) -> pd.DataFrame:
        close = df["close"].to_numpy()
        m, s, h = compute_macd(close, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
        df["macd"] = m
        df["signal"] = s
        df["hist"] = h
        df["prev_hist"] = df["hist"].shift(1)
        df["prev2_hist"] = df["hist"].shift(2)
        return df.dropna()
    return prepare_data


def make_entry_fn(cfg: Config):
    """Returns the MACD Fest entry function.

    MACD reversal logic:
      - histogram < 0 and rising -> BUY (bearish exhaustion, reversal up)
      - histogram > 0 and declining -> SELL (bullish exhaustion, reversal down)
    """
    def check_entry(row: BarRow, ctx: BacktestContext) -> Optional[Trade]:
        key = row.key
        symbol, tf = key

        if not session_allowed(cfg, row.ts):
            return None

        limit = 1000 if cfg.max_open_trades == 0 else cfg.max_open_trades
        if ctx.count_trades_for(key) >= limit:
            return None
        if ctx.last_entry_time.get(key) == row.ts:
            return None

        ind = row.indicators
        hist = ind["hist"]
        prev_hist = ind["prev_hist"]
        prev2_hist = ind["prev2_hist"]

        is_buy = hist < 0 and hist > prev_hist
        is_sell = hist > 0 and hist < prev_hist
        if not (is_buy or is_sell):
            return None

        # strict histogram: 3 consecutive bars confirming reversal
        if cfg.strict_histogram:
            if is_buy and not (hist > prev_hist > prev2_hist):
                return None
            if is_sell and not (hist < prev_hist < prev2_hist):
                return None

        # range filter
        if cfg.use_range_filter:
            spec = get_spec(symbol)
            raw = abs(hist) if cfg.range_mode == "HISTOGRAM" else abs(ind["macd"])
            val_pts = raw / spec.point if spec.point > 0 else 0
            if val_pts < cfg.range_min_points or val_pts > cfg.range_max_points:
                return None

        # histogram magnitude
        if cfg.min_histogram_value > 0 and abs(hist) < cfg.min_histogram_value:
            return None

        # min distance from last entry
        entry_price = row.c
        spec = get_spec(symbol)
        last_px = ctx.last_entry_price.get(key, 0.0)
        if last_px != 0.0:
            if abs(entry_price - last_px) <= cfg.min_distance_points * spec.point:
                return None

        direction = 1 if is_buy else -1
        return Trade(
            symbol=symbol, timeframe=tf, direction=direction,
            lots=cfg.manual_lot_size, entry_time=row.ts, entry_price=entry_price,
            spec=spec,
        )
    return check_entry


def make_exit_fn(cfg: Config):
    """Returns the MACD Fest exit function.

    Handles: stop loss, take profit, trailing stop, reverse-on-signal.
    """
    def check_exit(trade: Trade, row: BarRow, ctx: BacktestContext) -> Optional[tuple[float, str]]:
        # adverse & favorable price during the bar
        if trade.direction == 1:
            fav_price, adv_price = row.h, row.l
        else:
            fav_price, adv_price = row.l, row.h

        fav_pnl = trade.pnl_at_price(fav_price)
        adv_pnl = trade.pnl_at_price(adv_price)

        sl_usd = (cfg.stop_loss_pct / 100.0) * ctx.balance if cfg.stop_loss_pct > 0 else 0
        tp_usd = (cfg.target_profit_pct / 100.0) * ctx.balance if cfg.target_profit_pct > 0 else 0
        trail_step_price = cfg.trailing_step_points * trade.spec.point

        # 1. Hard stop loss
        if sl_usd > 0 and adv_pnl <= -sl_usd:
            return (adv_price, f"SL -{cfg.stop_loss_pct}% (${sl_usd:.2f})")

        # Update max seen profit / price (mutates trade in-place for trailing)
        if fav_pnl > trade.max_seen_profit:
            trade.max_seen_profit = fav_pnl
        if trade.direction == 1:
            trade.max_seen_price = max(trade.max_seen_price, fav_price)
        else:
            trade.max_seen_price = (
                min(trade.max_seen_price, fav_price)
                if trade.max_seen_price > 0
                else fav_price
            )

        # 2. Hard take profit (trailing off)
        if tp_usd > 0 and fav_pnl >= tp_usd and not cfg.use_trailing:
            return (fav_price, f"TP {cfg.target_profit_pct}% (${tp_usd:.2f})")

        # 3. Trailing stop (activates once profit hits target_profit_pct)
        if cfg.use_trailing and tp_usd > 0 and trade.max_seen_profit >= tp_usd:
            if trade.direction == 1:
                trail_price = trade.max_seen_price - trail_step_price
                if adv_price <= trail_price:
                    return (row.c, f"Trail {cfg.trailing_step_points}pts")
            else:
                trail_price = trade.max_seen_price + trail_step_price
                if adv_price >= trail_price:
                    return (row.c, f"Trail {cfg.trailing_step_points}pts")

        # 4. Exit on reverse signal
        if cfg.exit_on_reverse:
            ind = row.indicators
            hist = ind["hist"]
            prev_hist = ind["prev_hist"]
            if trade.direction == 1 and hist > 0 and hist < prev_hist:
                return (row.c, "Reverse")
            if trade.direction == -1 and hist < 0 and hist > prev_hist:
                return (row.c, "Reverse")

        return None
    return check_exit


# ============================================================================
# Data loading
# ============================================================================

MT5_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mt5_data")


def _mt5_csv_path(symbol: str, tf: str) -> str:
    return os.path.join(MT5_DATA_DIR, f"{symbol}_{tf}.csv")


def load_from_mt5(symbol: str, tf: str, start: datetime, end: datetime) -> pd.DataFrame:
    csv_path = _mt5_csv_path(symbol, tf)
    if os.path.exists(csv_path):
        full_df = _read_mt5_csv_full(csv_path)
        if len(full_df) > 0:
            csv_start = full_df.index.min()
            csv_end = full_df.index.max()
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
    import MetaTrader5 as mt5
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
    os.makedirs(MT5_DATA_DIR, exist_ok=True)
    csv_path = _mt5_csv_path(symbol, tf)
    df.to_csv(csv_path)
    print(f"[MT5] exported {len(df)} bars to {csv_path}")
    return df


def load_from_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"])
    return df.set_index("time")[["open", "high", "low", "close"]]


_YF_INTERVAL = {
    "M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "D1": "1d", "W1": "1wk", "MN1": "1mo",
}


def _to_yf_ticker(symbol: str) -> str:
    if "=" in symbol or "-" in symbol or "." in symbol:
        return symbol
    if len(symbol) == 6 and symbol.isalpha():
        return f"{symbol}=X"
    return symbol


def load_from_yfinance(symbol: str, tf: str,
                       start: Optional[datetime] = None,
                       end: Optional[datetime] = None,
                       period: Optional[str] = None) -> pd.DataFrame:
    import yfinance as yf
    ticker = _to_yf_ticker(symbol)
    if tf == "H4":
        base = load_from_yfinance(symbol, "H1", start=start, end=end, period=period)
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
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns={"Open": "open", "High": "high", "Low": "low", "Close": "close"})
    df = df[["open", "high", "low", "close"]].dropna()
    df.index.name = "time"
    if df.index.tz is not None:
        df.index = df.index.tz_convert(None)
    return df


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

    # Build strategy functions from config
    prepare_fn = make_prepare_fn(cfg)
    entry_fn = make_entry_fn(cfg)
    exit_fn = make_exit_fn(cfg)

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

        bt = Backtester(
            initial_balance=cfg.initial_balance,
            prepare_fn=prepare_fn,
            entry_fn=entry_fn,
            exit_fn=exit_fn,
        )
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

    print_stats_for("COMBINED", all_closed_trades)

    if "--no-report" not in sys.argv:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_dir = os.path.join("reports", ts)
        os.makedirs(report_dir, exist_ok=True)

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

        combined_pnls = np.array([t.realized_pnl for t in all_closed_trades])
        combined_wins = combined_pnls[combined_pnls > 0]
        combined_losses = combined_pnls[combined_pnls < 0]
        gw = combined_wins.sum()
        gl = -combined_losses.sum()

        # Compute drawdown from equity curve
        eq_series = equity_df["equity"]
        running_max = eq_series.cummax()
        dd = (eq_series - running_max).min()
        dd_pct_series = ((eq_series - running_max) / running_max.replace(0, np.nan)) * 100
        dd_pct = dd_pct_series.min()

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
                "max_drawdown": round(float(dd), 2),
                "max_drawdown_%": round(float(dd_pct), 2) if not np.isnan(dd_pct) else 0.0,
            },
        }
        with open(os.path.join(report_dir, "report.json"), "w") as f:
            json.dump(report_json, f, default=str)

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
