#!/usr/bin/env python3
"""Bingo XAUUSD B+ scanner. Limit entry in a 4h fair-value gap.

Longs only after a completed daily close above the 50-day average. Shorts
only after a close below it. Stop goes beyond the recent swing. Risk is
3.75% of the shared balance. Half the position is planned off at 3R.

A setup on the discount side of the swing's point of control is tagged A+.
Anything else that still has at least 3R is B+. We text B+ or better only.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

_SCANNERS = Path(__file__).resolve().parents[1]
if str(_SCANNERS) not in sys.path:
    sys.path.insert(0, str(_SCANNERS))

import bingo_lib
import market_data

HERE = Path(__file__).resolve().parent
SEEN = Path(os.environ.get("BINGO_XAU_SEEN", HERE / "seen.json"))
LOG = Path(os.environ.get("BINGO_XAU_LOG", HERE / "alert_log.txt"))
SCAN = Path(os.environ.get("BINGO_XAU_SCAN", HERE / "scan"))
HISTORY = HERE / "htf_log.csv"
RISK_PCT = 0.0375


def setup_keys(direction: str, entry: float, stop: float) -> list[str]:
    return [
        f"{direction}@{round(entry, 1)}",
        f"{direction}:{entry:.2f}:{stop:.2f}",
    ]


def find_setup(hourly: pd.DataFrame, daily: pd.DataFrame, bars: pd.DataFrame) -> dict | None:
    atr_values = market_data.wilder_atr(daily)
    average = market_data.sma(daily, 50)
    last_close = float(daily.c.iloc[-1])
    last_average = float(average[-1])
    atr = float(atr_values[-1])
    if not pd.notna(last_average) or atr <= 0:
        raise RuntimeError("Gold 50-day average or ATR is not ready")
    if last_close > last_average:
        direction = "long"
    elif last_close < last_average:
        direction = "short"
    else:
        return None
    if len(bars) < 14:
        return None
    highs = bars.h.to_numpy(float)
    lows = bars.l.to_numpy(float)
    latest = hourly.iloc[-1]
    found = None
    for i in range(max(12, len(bars) - 6), len(bars)):
        if direction == "long":
            gap = float(lows[i] - highs[i - 2])
            if highs[i - 2] >= lows[i] or gap < 0.1 * atr:
                continue
            entry = float(lows[i])
            stop = float(lows[i - 12:i + 1].min()) - 0.1 * atr
            if stop >= entry:
                continue
        else:
            gap = float(lows[i - 2] - highs[i])
            if lows[i - 2] <= highs[i] or gap < 0.1 * atr:
                continue
            entry = float(highs[i])
            stop = float(highs[i - 12:i + 1].max()) + 0.1 * atr
            if stop <= entry:
                continue
        risk = abs(entry - stop)
        if not (0.3 * atr <= risk <= 3 * atr):
            continue
        side = 1 if direction == "long" else -1
        target = entry + side * 3 * risk
        if direction == "long" and (float(latest.l) <= stop or float(latest.c) >= target):
            continue
        if direction == "short" and (float(latest.h) >= stop or float(latest.c) <= target):
            continue
        poc = bingo_lib.point_of_control(hourly, bars.index[i - 12], bars["end"].iloc[i])
        found = {
            "direction": direction,
            "entry": entry,
            "stop": stop,
            "target": target,
            "risk": risk,
            "atr": atr,
            "sma50": last_average,
            "daily_close": last_close,
            "grade": bingo_lib.grade(direction, entry, poc),
            "poc": poc,
            "bar": str(bars.index[i]),
        }
    return found


def alert_text(setup: dict, balance: float, source: str) -> str:
    risk_usd = balance * RISK_PCT
    ounces = risk_usd / setup["risk"]
    word = setup["direction"].upper()
    history = bingo_lib.best_history(HISTORY, setup["direction"], setup["entry"], setup["stop"])
    lines = [
        f"BINGO XAUUSD: {word} limit {setup['entry']:.2f} ({setup['grade']})",
        "   " + bingo_lib.GROUP_LINE,
        "   scanner: Bingo XAUUSD B+",
        f"   direction: {setup['direction']}",
        f"   grade: {setup['grade']}"
        + (f" (POC {setup['poc']:.2f})" if setup["poc"] is not None else ""),
        f"   entry: {setup['entry']:.3f} (4h FVG limit)",
        f"   stop loss: {setup['stop']:.3f} (beyond the swing)",
        f"   take profit: {setup['target']:.3f} (3R, half off)",
        f"   exit: {bingo_lib.HYBRID_EXIT} ({setup['atr'] * 3:.3f})",
        f"   size: {ounces:.2f} oz ({ounces / 100:.3f} lots, 100 oz = 1 lot)",
        f"   risk: ${risk_usd:,.2f} (3.75% of ${balance:,.2f}, {source})",
        f"   daily close {setup['daily_close']:.3f} vs 50-day SMA {setup['sma50']:.3f}",
        "   R:R: 3.0",
        f"   4h bar: {setup['bar']}",
        f"   data: {market_data.DATA_SOURCE}",
    ]
    if history:
        lines.append("   " + history)
    return "\n".join(lines)


def main() -> int:
    if os.environ.get("SCAN_DRY_RUN") == "1" or "--dry-run" in sys.argv:
        os.environ["SCAN_DRY_RUN"] = "1"
    moment = bingo_lib.now_ct()
    if os.environ.get("BINGO_IGNORE_SCHEDULE") != "1":
        reason = bingo_lib.skip_reason(moment)
        if reason:
            print(f"Bingo XAUUSD: skip {reason}", file=sys.stderr)
            return 0
    month = moment.strftime("%Y-%m")
    if bingo_lib.month_count(LOG, month) >= 3:
        print(f"Bingo XAUUSD: monthly cap reached ({month})", file=sys.stderr)
        return 0
    try:
        market_data.download_h1(SCAN, ["XAUUSD"])
        hourly = market_data.load_hourly(SCAN, "XAUUSD")
        now = pd.Timestamp.now(tz=market_data.NY)
        daily = market_data.completed_daily(hourly, now)
        bars = bingo_lib.four_hour_bars(hourly, now)
        setup = find_setup(hourly, daily, bars)
    except market_data.NoCurrentData as exc:
        print(exc, file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"SCAN ERROR: Bingo XAUUSD {exc}")
        return 1
    if setup is None:
        print("Bingo XAUUSD: no B+ 4h FVG in the daily trend", file=sys.stderr)
        return 0
    seen = set(bingo_lib.load_json(SEEN, []))
    keys = setup_keys(setup["direction"], setup["entry"], setup["stop"])
    if seen.intersection(keys):
        print(f"Bingo XAUUSD: already seen {keys[0]}", file=sys.stderr)
        return 0
    balance, source = bingo_lib.get_balance()
    print(alert_text(setup, balance, source))
    seen.update(keys)
    bingo_lib.save_json(SEEN, sorted(seen))
    bingo_lib.append_log(
        LOG,
        f"{moment.strftime('%Y-%m-%d %H:%M')} CT {setup['direction']} "
        f"{setup['entry']:.2f} stop {setup['stop']:.2f} {setup['grade']}",
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SCAN ERROR: Bingo XAUUSD {exc}")
        raise SystemExit(1)
