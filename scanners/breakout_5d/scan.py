#!/usr/bin/env python3
"""5-day breakout alerts for Nasdaq (4% of $50,000) and gold (3% of $50,000).

Levels come from completed 17:00 New York daily bars: the prior 5 daily highs
and lows, the 200-day average, and Wilder ATR(14). The trigger is the latest
hourly close, so a text is an intraday breakout, not a confirmed daily close.

Alert only when the breakout is new: the direction changed, the 5-day level
changed, or price went back inside the 5-day channel and this is the first
breakout of a later trading day. Price back inside [5-day low, 5-day high]
sets insideSinceAlert.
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

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("BREAKOUT5_STATE", HERE / "state.json"))
SCAN = Path(os.environ.get("BREAKOUT5_SCAN", HERE / "scan"))

BOOKS = (
    {"symbol": "NAS100USD", "risk": 2000.0, "risk_pct": 0.04, "account": 50000.0, "lot": "contracts"},
    {"symbol": "XAUUSD", "risk": 1500.0, "risk_pct": 0.03, "account": 50000.0, "lot": "lots"},
)
LEVEL_TOLERANCE = 1e-4


def load_state() -> dict:
    with STATE.open() as handle:
        return json.load(handle)


def save_state(state: dict) -> None:
    if os.environ.get("SCAN_DRY_RUN") == "1":
        print("5-day breakout: dry-run, state not written", file=sys.stderr)
        return
    temporary = STATE.with_suffix(".json.tmp")
    with temporary.open("w") as handle:
        json.dump(state, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, STATE)


def should_alert(instrument: dict, direction: str, level: float, today: str) -> bool:
    """True when this breakout is not the one already texted."""
    last = instrument.get("lastAlert")
    if not last:
        return True
    if str(last.get("direction")) != direction:
        return True
    try:
        previous = float(last.get("level"))
    except (TypeError, ValueError):
        return True
    if abs(previous - float(level)) > LEVEL_TOLERANCE:
        return True
    if instrument.get("insideSinceAlert") and str(last.get("date")) != today:
        return True
    return False


def levels_and_price(hourly: pd.DataFrame, now: pd.Timestamp) -> dict:
    daily = market_data.completed_daily(hourly, now)
    high = daily["h"].to_numpy(float)
    low = daily["l"].to_numpy(float)
    atr = market_data.wilder_atr(daily)
    average = market_data.sma(daily, 200)
    if not pd.notna(average[-1]) or not pd.notna(atr[-1]) or atr[-1] <= 0:
        raise RuntimeError("5-day indicators are not ready")
    return {
        "high": float(high[-5:].max()),
        "low": float(low[-5:].min()),
        "sma": float(average[-1]),
        "atr": float(atr[-1]),
        "daily_through": pd.Timestamp(daily.index[-1]).strftime("%Y-%m-%d"),
        "price": float(hourly["c"].iloc[-1]),
        "price_time": hourly.index[-1],
    }


def direction_of(snapshot: dict) -> str | None:
    price = snapshot["price"]
    if price > snapshot["high"] and price > snapshot["sma"]:
        return "long"
    if price < snapshot["low"] and price < snapshot["sma"]:
        return "short"
    return None


def inside_channel(snapshot: dict) -> bool:
    return snapshot["low"] <= snapshot["price"] <= snapshot["high"]


def alert_text(book: dict, snapshot: dict, direction: str) -> str:
    side = 1 if direction == "long" else -1
    entry = snapshot["price"]
    stop_distance = 2.0 * snapshot["atr"]
    stop = entry - side * stop_distance
    target = entry * (1.0 + side * 0.03)
    units = book["risk"] / stop_distance
    if book["symbol"] == "XAUUSD":
        size = f"{units:.4f} units ({units / 100:.4f} lots, 100 oz = 1 lot)"
    else:
        size = f"{units:.4f} units (about {units:.2f} contracts)"
    pct = book["risk_pct"] * 100
    word = direction.upper()
    when = pd.Timestamp(snapshot["price_time"]).tz_convert(market_data.NY)
    lines = [
        f"5-DAY BREAKOUT: {word} {book['symbol']} (intraday, daily close not confirmed)",
        "   scanner: 5-day breakout",
        f"   instrument: {book['symbol']}",
        f"   direction: {direction}",
        f"   entry: {entry:.3f} (latest hourly close {when:%Y-%m-%d %H:%M} NY)",
        f"   stop loss: {stop:.3f} (2 x daily ATR)",
        f"   take profit: {target:.3f} ({'+' if side == 1 else '-'}3% from entry)",
        f"   size: {size}",
        f"   risk: ${book['risk']:,.0f} ({pct:.0f}% of ${book['account']:,.0f})",
        f"   5-day high: {snapshot['high']:.3f}",
        f"   5-day low: {snapshot['low']:.3f}",
        f"   200-day SMA: {snapshot['sma']:.3f}",
        f"   ATR(14): {snapshot['atr']:.3f}",
        "   note: intraday breakout, not yet confirmed by the daily close",
        f"   daily levels through: {snapshot['daily_through']} (close 17:00 NY)",
        f"   data: {market_data.DATA_SOURCE}",
    ]
    return "\n".join(lines)


def main() -> int:
    dry = os.environ.get("SCAN_DRY_RUN") == "1" or "--dry-run" in sys.argv
    if dry:
        os.environ["SCAN_DRY_RUN"] = "1"
    try:
        symbols = [book["symbol"] for book in BOOKS]
        market_data.download_h1(SCAN, symbols)
        now = pd.Timestamp.now(tz=market_data.NY)
        today = now.strftime("%Y-%m-%d")
        snapshots = {
            book["symbol"]: levels_and_price(market_data.load_hourly(SCAN, book["symbol"]), now)
            for book in BOOKS
        }
    except market_data.NoCurrentData as exc:
        print(exc, file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"SCAN ERROR: 5-day breakout {exc}")
        return 1

    state = load_state()
    instruments = state.setdefault("instruments", {})
    changed = False
    for book in BOOKS:
        symbol = book["symbol"]
        snapshot = snapshots[symbol]
        slot = instruments.setdefault(symbol, {"lastAlert": None, "insideSinceAlert": True})
        if inside_channel(snapshot):
            if not slot.get("insideSinceAlert"):
                slot["insideSinceAlert"] = True
                changed = True
            print(
                f"5-day {symbol}: inside {snapshot['low']:.3f}-{snapshot['high']:.3f} "
                f"at {snapshot['price']:.3f}",
                file=sys.stderr,
            )
            continue
        direction = direction_of(snapshot)
        if direction is None:
            print(
                f"5-day {symbol}: outside the channel but not through the 200-day average "
                f"(price {snapshot['price']:.3f}, SMA {snapshot['sma']:.3f})",
                file=sys.stderr,
            )
            continue
        level = snapshot["high"] if direction == "long" else snapshot["low"]
        if not should_alert(slot, direction, level, today):
            print(
                f"5-day {symbol}: {direction} still the open breakout "
                f"at {level:.3f} from {slot.get('lastAlert', {}).get('date')}",
                file=sys.stderr,
            )
            continue
        print(alert_text(book, snapshot, direction))
        slot["lastAlert"] = {
            "direction": direction,
            "level": round(float(level), 4),
            "date": today,
        }
        slot["insideSinceAlert"] = False
        changed = True

    if changed:
        save_state(state)
    else:
        print("5-day breakout: state unchanged", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SCAN ERROR: 5-day breakout {exc}")
        raise SystemExit(1)
