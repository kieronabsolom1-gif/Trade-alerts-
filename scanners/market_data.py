"""Dukascopy bid hourly bars, rolled into 17:00 New York daily sessions.

Dukascopy's own daily file is a UTC-midnight candle (and it keeps flat weekend
rows). OANDA's daily gold and index sessions close at 17:00 New York, which is
the same roll Book A uses. These scanners download hourly bid bars and build
that session so the daily high, low, and close match a completed OANDA day.
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
DUKA = {
    "SPX500USD": "usa500idxusd",
    "US30USD": "usa30idxusd",
    "XAUUSD": "xauusd",
    "NAS100USD": "usatechidxusd",
}
DATA_SOURCE = "Dukascopy bid hourly, 17:00 New York daily sessions"


class NoCurrentData(RuntimeError):
    """The active month has no hourly records yet."""


def download_h1(scan_dir: Path, symbols: list[str], days: int = 560) -> None:
    """Download hourly bid CSVs. Raises RuntimeError if a symbol fails."""
    scan_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(NY)
    frm = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    to = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    procs = []
    for symbol in symbols:
        code = DUKA[symbol]
        for old in glob.glob(str(scan_dir / f"{code}-h1-*.csv")):
            os.remove(old)
        log_path = scan_dir / f"{code}.log"
        log = open(log_path, "w")
        procs.append((
            symbol,
            log,
            subprocess.Popen(
                [
                    "node", str(ROOT / "scanners/download_h1.cjs"), code, frm, to,
                    str(scan_dir.resolve() / f"{code}-h1-{frm}-{to}.csv"),
                ],
                cwd=ROOT,
                env={k: v for k, v in os.environ.items() if k not in ("PAPER_BALANCE", "NTFY_TOPIC")},
                stdout=log,
                stderr=subprocess.STDOUT,
            ),
        ))
    failed = []
    empty = []
    for symbol, log, proc in procs:
        code = proc.wait()
        log.close()
        if code == 75:
            empty.append(symbol)
        elif code != 0:
            print(symbol, Path(log.name).read_text()[-500:], file=sys.stderr)
            failed.append(symbol)
    if failed:
        raise RuntimeError("Dukascopy download failed for " + ", ".join(failed))
    if empty:
        raise NoCurrentData("No current-month data for " + ", ".join(empty)
                            + ". Retrying next scheduled scan.")


def load_hourly(scan_dir: Path, symbol: str) -> pd.DataFrame:
    code = DUKA[symbol]
    files = sorted(glob.glob(str(scan_dir / f"{code}-h1-*.csv")))
    if not files:
        raise RuntimeError(f"no Dukascopy hourly file for {symbol}")
    df = pd.read_csv(files[-1])
    df.index = pd.to_datetime(df.timestamp, unit="ms", utc=True).dt.tz_convert(NY)
    df = df[["open", "high", "low", "close"]].rename(
        columns={"open": "o", "high": "h", "low": "l", "close": "c"}
    )
    flat = (df.o == df.h) & (df.h == df.l) & (df.l == df.c)
    df = df[~((df.index.hour == 17) & flat)]
    session = (df.index + pd.Timedelta(hours=6)).tz_localize(None)
    df = df[session.day_of_week < 5]
    flat = (df.o == df.h) & (df.h == df.l) & (df.l == df.c)
    df = df[~flat]
    if len(df) < 300:
        raise RuntimeError(f"not enough Dukascopy hourly bars for {symbol}")
    return df


def daily_bars(hourly: pd.DataFrame) -> pd.DataFrame:
    """One row per 17:00 New York session. Index is the session close date."""
    session = (hourly.index + pd.Timedelta(hours=6)).tz_localize(None).normalize()
    bars = hourly.groupby(session).agg({"o": "first", "h": "max", "l": "min", "c": "last"})
    bars = bars[bars.index.day_of_week < 5]
    flat = (bars.o == bars.h) & (bars.h == bars.l) & (bars.l == bars.c)
    bars = bars[~flat].copy()
    bars["end"] = [
        pd.Timestamp(day).tz_localize(NY) + pd.Timedelta(hours=17) for day in bars.index
    ]
    return bars


def completed_daily(hourly: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """Daily sessions whose 17:00 New York close is already in the past."""
    bars = daily_bars(hourly)
    now = pd.Timestamp(now)
    if now.tzinfo is None:
        now = now.tz_localize(NY)
    else:
        now = now.tz_convert(NY)
    done = bars[bars["end"] <= now]
    if len(done) < 205:
        raise RuntimeError("not enough completed daily bars for a 200-day average")
    return done


def wilder_atr(daily: pd.DataFrame, period: int = 14) -> np.ndarray:
    high = daily["h"].to_numpy(float)
    low = daily["l"].to_numpy(float)
    close = daily["c"].to_numpy(float)
    prev = np.concatenate([[close[0]], close[:-1]])
    true_range = np.maximum(high - low, np.maximum(np.abs(high - prev), np.abs(low - prev)))
    return pd.Series(true_range).ewm(alpha=1 / period, adjust=False).mean().to_numpy()


def sma(daily: pd.DataFrame, period: int) -> np.ndarray:
    return pd.Series(daily["c"].to_numpy(float)).rolling(period).mean().to_numpy()
