"""Shared clock, balance, and bar helpers for Bingo's scanners.

Hourly candles stay timezone-aware (Dukascopy timestamps are UTC). Session
days and 4h buckets are built in America/New_York with wall-clock hours.
Nothing here strips the timezone and then adds a fixed number of hours, which
is the gap in the old Nasdaq script around the Chicago/New York changeover.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import market_data

CT = ZoneInfo("America/Chicago")
NY = market_data.NY
SCANNERS = Path(__file__).resolve().parent
BALANCE_PATH = Path(os.environ.get("ACCOUNT_BALANCE_FILE", SCANNERS / "account_balance.json"))
NEWS_PATH = Path(os.environ.get("USD_NEWS_CALENDAR", SCANNERS / "usd_news_calendar.csv"))
FALLBACK_BALANCE = 24959.42
GROUP_LINE = "Setup found — check with the group (Market Condition & open positions) before staging."
HYBRID_EXIT = "half off at 3R, stop to breakeven, trail the rest at 3x daily ATR"


def dry_run() -> bool:
    return os.environ.get("SCAN_DRY_RUN") == "1"


def now_ct() -> datetime:
    return datetime.now(CT)


def get_balance() -> tuple[float, str]:
    try:
        data = json.loads(BALANCE_PATH.read_text())
        return float(data["balance"]), "account_balance.json"
    except Exception:
        return FALLBACK_BALANCE, "fallback $24,959.42"


def news_on(day) -> str | None:
    """Event names when `day` (a date or YYYY-MM-DD) is a high-impact USD day."""
    key = str(day)[:10]
    if not NEWS_PATH.exists():
        return None
    hits = []
    for line in NEWS_PATH.read_text().splitlines()[1:]:
        parts = line.split(",")
        if parts and parts[0] == key and len(parts) > 1:
            hits.append(parts[1])
    if not hits:
        return None
    return ", ".join(dict.fromkeys(hits))


def skip_reason(moment: datetime) -> str | None:
    """Quiet window, weekend, 4–5pm CT break, or a high-impact USD news day."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=CT)
    else:
        moment = moment.astimezone(CT)
    weekday = moment.weekday()
    minutes = moment.hour * 60 + moment.minute
    if weekday == 5 or (weekday == 6 and minutes < 17 * 60) or (weekday == 4 and minutes >= 16 * 60):
        return "weekend (market closed)"
    if minutes >= 22 * 60 or minutes < 3 * 60 + 30:
        return "quiet hours 10:00 PM-3:30 AM CT"
    if 16 * 60 <= minutes < 17 * 60:
        return "4:00-5:00 PM CT break"
    events = news_on(moment.date())
    if events:
        return f"high-impact USD news ({events})"
    return None


def month_count(path: Path, month: str) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text().splitlines() if line.startswith(month))


def append_log(path: Path, line: str) -> None:
    if dry_run():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(line.rstrip() + "\n")


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def save_json(path: Path, data) -> None:
    if dry_run():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temporary, path)


def four_hour_bars(hourly: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """Closed 4h buckets aligned to 18:00 New York (18, 22, 02, 06, 10, 14)."""
    if hourly.empty:
        return hourly
    now = pd.Timestamp(now)
    if now.tzinfo is None:
        now = now.tz_localize(NY)
    else:
        now = now.tz_convert(NY)
    starts = []
    for ts in hourly.index:
        bucket = ((int(ts.hour) - 18) % 24) // 4
        start_hour = (18 + bucket * 4) % 24
        # Wall-clock hour, not "add N hours" to a naive clock. That keeps the
        # bucket on 18:00 New York across daylight-saving days.
        start = ts.replace(hour=start_hour, minute=0, second=0, microsecond=0)
        if start > ts:
            yesterday = ts - pd.Timedelta(days=1)
            start = yesterday.replace(hour=start_hour, minute=0, second=0, microsecond=0)
        starts.append(start)
    frame = hourly.copy()
    frame["bucket"] = starts
    bars = frame.groupby("bucket").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
    counts = frame.groupby("bucket").size()
    bars = bars[counts >= 3].copy()
    bars["end"] = [start + pd.Timedelta(hours=4) for start in bars.index]
    return bars[bars["end"] <= now]


def point_of_control(hourly: pd.DataFrame, start, end) -> float | None:
    """Price bin where the swing spent the most range. No volume feed required."""
    window = hourly[(hourly.index >= start) & (hourly.index < end)]
    if len(window) < 3:
        return None
    lo = float(window.l.min())
    hi = float(window.h.max())
    if hi <= lo:
        return lo
    bins = 20
    edges = np.linspace(lo, hi, bins + 1)
    weights = np.zeros(bins)
    for low, high in zip(window.l.to_numpy(float), window.h.to_numpy(float)):
        for i in range(bins):
            overlap = min(high, edges[i + 1]) - max(low, edges[i])
            if overlap > 0:
                weights[i] += overlap
    slot = int(weights.argmax())
    return float((edges[slot] + edges[slot + 1]) / 2.0)


def grade(direction: str, entry: float, poc: float | None) -> str:
    """A+ when the limit is on the discount side of the swing POC. Otherwise B+."""
    if poc is None:
        return "B+"
    if direction == "long" and entry < poc:
        return "A+"
    if direction == "short" and entry > poc:
        return "A+"
    return "B+"


def best_history(log_path: Path, side: str, entry: float, stop: float) -> str | None:
    """Short win-rate line from the S2a 3R log, same idea as routine_scan.py."""
    if not log_path.exists():
        return None
    trades = pd.read_csv(log_path, parse_dates=["entry_time"])
    if "R" not in trades.columns or len(trades) < 30:
        return None
    trades["win"] = trades.R > 0
    trades["riskpct"] = (trades.entry - trades.stop).abs() / trades.entry * 100
    code = "L" if side == "long" else "S"
    risk = abs(entry - stop) / entry * 100 if entry else 0
    subsets = [("all", trades.index == trades.index), ("side=" + code, trades.side == code)]
    for quantile in (0.33, 0.5, 0.67):
        cut = trades.riskpct.quantile(quantile)
        mask = trades.riskpct <= cut if risk <= cut else trades.riskpct > cut
        label = f"risk {'<=' if risk <= cut else '>'}{cut:.2f}%"
        subsets.append((label, mask))
        subsets.append((f"side={code} & {label}", mask & (trades.side == code)))
    best = None
    for name, mask in subsets:
        count = int(mask.sum())
        if count < 30:
            continue
        win = float(trades.loc[mask, "win"].mean() * 100)
        if best is None or win > best[1]:
            best = (name, win, count)
    if best is None:
        return None
    return f"history: {best[0]} win {best[1]:.1f}% over {best[2]} S2a 3R trades"
