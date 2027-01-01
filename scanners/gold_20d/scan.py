#!/usr/bin/env python3
"""Gold 20-day breakout alerts. Completed 17:00 New York daily bars only.

Long when the latest completed daily close is above the prior 20 daily highs
and above the 200-day average of daily closes. Short is the mirror image.
Stop is 2 x Wilder ATR(14). Target is 2R. Risk is 5% of the shared balance.

One alert per completed daily close. Re-running the same bar does not text again.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

_SCANNERS = Path(__file__).resolve().parents[1]
if str(_SCANNERS) not in sys.path:
    sys.path.insert(0, str(_SCANNERS))

import market_data
from portfolio import get_balance, sizing

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("GOLD20_STATE", HERE / "state.json"))
SCAN = Path(os.environ.get("GOLD20_SCAN", HERE / "scan"))
RISK_PCT = 0.05
OZ_PER_LOT = 100.0


def load_state() -> dict:
    if not STATE.exists():
        return {"last_bar": None, "last_alert": None}
    with STATE.open() as handle:
        return json.load(handle)


def save_state(state: dict) -> None:
    if os.environ.get("SCAN_DRY_RUN") == "1":
        print("Gold 20-day: dry-run, state not written", file=sys.stderr)
        return
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".json.tmp")
    with temporary.open("w") as handle:
        json.dump(state, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, STATE)


def evaluate(daily: pd.DataFrame) -> dict | None:
    """Signal on the latest completed bar, or None when that bar is not a breakout."""
    close = daily["c"].to_numpy(float)
    high = daily["h"].to_numpy(float)
    low = daily["l"].to_numpy(float)
    atr = market_data.wilder_atr(daily)
    average = market_data.sma(daily, 200)
    index = len(daily) - 1
    if index < 200 or not pd.notna(average[index]) or not pd.notna(atr[index]) or atr[index] <= 0:
        raise RuntimeError("Gold 20-day indicators are not ready")
    prior_high = float(high[index - 20:index].max())
    prior_low = float(low[index - 20:index].min())
    last_close = float(close[index])
    last_average = float(average[index])
    direction = None
    if last_close > prior_high and last_close > last_average:
        direction = "long"
    elif last_close < prior_low and last_close < last_average:
        direction = "short"
    bar_day = pd.Timestamp(daily.index[index]).strftime("%Y-%m-%d")
    return {
        "bar": bar_day,
        "direction": direction,
        "entry": last_close,
        "prior_high": prior_high,
        "prior_low": prior_low,
        "sma": last_average,
        "atr": float(atr[index]),
    }


def alert_text(signal: dict) -> str:
    side = 1 if signal["direction"] == "long" else -1
    entry = signal["entry"]
    stop_distance = 2.0 * signal["atr"]
    stop = entry - side * stop_distance
    target = entry + side * 2.0 * stop_distance
    balance = get_balance()
    risk_usd = balance * RISK_PCT
    units = risk_usd / stop_distance
    lots = units / OZ_PER_LOT
    word = signal["direction"].upper()
    lines = [
        f"GOLD 20-DAY: {word} XAUUSD",
        "   scanner: Gold 20-day breakout",
        f"   direction: {signal['direction']}",
        f"   entry: {entry:.3f} (completed daily close)",
        f"   stop loss: {stop:.3f} (2 x ATR)",
        f"   take profit: {target:.3f} (2R)",
        "   " + sizing(f"{units:.4f} units ({lots:.4f} lots, 100 oz = 1 lot)", RISK_PCT, balance),
        f"   20-day high: {signal['prior_high']:.3f}",
        f"   20-day low: {signal['prior_low']:.3f}",
        f"   200-day SMA: {signal['sma']:.3f}",
        f"   ATR(14): {signal['atr']:.3f}",
        f"   bar: daily session {signal['bar']} (close 17:00 NY)",
        f"   data: {market_data.DATA_SOURCE}",
    ]
    return "\n".join(lines)


def main() -> int:
    dry = os.environ.get("SCAN_DRY_RUN") == "1" or "--dry-run" in sys.argv
    if dry:
        os.environ["SCAN_DRY_RUN"] = "1"
    try:
        market_data.download_h1(SCAN, ["XAUUSD"])
        hourly = market_data.load_hourly(SCAN, "XAUUSD")
        now = pd.Timestamp.now(tz=market_data.NY)
        daily = market_data.completed_daily(hourly, now)
        signal = evaluate(daily)
    except market_data.NoCurrentData as exc:
        print(exc, file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"SCAN ERROR: Gold 20-day {exc}")
        return 1

    state = load_state()
    if state.get("last_bar") == signal["bar"]:
        print(f"Gold 20-day: already evaluated {signal['bar']}", file=sys.stderr)
        return 0

    state["last_bar"] = signal["bar"]
    if signal["direction"]:
        print(alert_text(signal))
        state["last_alert"] = {
            "bar": signal["bar"],
            "direction": signal["direction"],
            "entry": round(signal["entry"], 3),
        }
    else:
        print(
            f"Gold 20-day: no breakout on {signal['bar']} "
            f"(close {signal['entry']:.3f}, 20d {signal['prior_low']:.3f}-{signal['prior_high']:.3f}, "
            f"SMA {signal['sma']:.3f})",
            file=sys.stderr,
        )
    save_state(state)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SCAN ERROR: Gold 20-day {exc}")
        raise SystemExit(1)
