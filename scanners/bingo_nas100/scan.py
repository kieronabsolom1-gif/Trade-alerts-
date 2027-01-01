#!/usr/bin/env python3
"""Bingo Nasdaq 100 scanner. Long only, and only after the entry is confirmed.

Two setups: a daily Donchian-55 breakout above the 200-day average, or a 4h
fair-value-gap pullback. Neither is texted on sight. The scanner waits up to
12 hours for a 1h close back above the breakout level or the gap top, with
the 1h EMA20 above the EMA50. A close through the gap, a stop, or 12 hours
cancels it.

Risk is 4.5% of the shared balance. The exit plan is the same hybrid as gold:
half off at 3R, stop to breakeven, trail the rest at 3x daily ATR.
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
PENDING = Path(os.environ.get("BINGO_NAS_PENDING", HERE / "pending.json"))
LOG = Path(os.environ.get("BINGO_NAS_LOG", HERE / "alert_log.txt"))
SCAN = Path(os.environ.get("BINGO_NAS_SCAN", HERE / "scan"))
RISK_PCT = 0.045


def _iso(ts) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def emas(hourly: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    close = hourly.c.astype(float)
    return close.ewm(span=20, adjust=False).mean(), close.ewm(span=50, adjust=False).mean()


def arm_donchian(hourly: pd.DataFrame, daily: pd.DataFrame, now: pd.Timestamp) -> dict | None:
    average = market_data.sma(daily, 200)
    atr = float(market_data.wilder_atr(daily)[-1])
    if not pd.notna(average[-1]) or atr <= 0 or len(daily) < 55:
        return None
    if float(daily.c.iloc[-1]) <= float(average[-1]):
        return None
    level = float(daily.h.iloc[-55:].max())
    window = hourly[hourly.index >= now - pd.Timedelta(hours=12)]
    closed = window[window.index + pd.Timedelta(hours=1) <= now]
    hit = closed[closed.h.astype(float) >= level]
    if hit.empty:
        return None
    armed = hit.index[0]
    day = str(pd.Timestamp(daily.index[-1]).date())
    return {
        "id": f"donch:{level:.1f}:{day}",
        "kind": "donchian",
        "armed_at": _iso(armed),
        "deadline": _iso(armed + pd.Timedelta(hours=12)),
        "confirm_level": level,
        "gap_bottom": None,
        "swing_stop": level - 2 * atr,
        "atr": atr,
        "sma200": float(average[-1]),
        "daily_close": float(daily.c.iloc[-1]),
    }


def arm_fvg(hourly: pd.DataFrame, daily: pd.DataFrame, bars: pd.DataFrame, now: pd.Timestamp) -> dict | None:
    average = market_data.sma(daily, 50)
    atr = float(market_data.wilder_atr(daily)[-1])
    if not pd.notna(average[-1]) or atr <= 0:
        return None
    if float(daily.c.iloc[-1]) <= float(average[-1]):
        return None
    if len(bars) < 14:
        return None
    highs = bars.h.to_numpy(float)
    lows = bars.l.to_numpy(float)
    found = None
    for i in range(max(12, len(bars) - 6), len(bars)):
        if pd.Timestamp(bars["end"].iloc[i]) < now - pd.Timedelta(hours=12):
            continue
        gap = float(lows[i] - highs[i - 2])
        if highs[i - 2] >= lows[i] or gap < 0.1 * atr:
            continue
        entry = float(lows[i])
        stop = float(lows[i - 12:i + 1].min()) - 0.1 * atr
        risk = entry - stop
        if stop >= entry or not (0.3 * atr <= risk <= 3 * atr):
            continue
        armed = pd.Timestamp(bars["end"].iloc[i])
        poc = bingo_lib.point_of_control(hourly, bars.index[i - 12], armed)
        found = {
            "id": f"fvg:{entry:.2f}:{stop:.2f}",
            "kind": "fvg",
            "armed_at": _iso(armed),
            "deadline": _iso(armed + pd.Timedelta(hours=12)),
            "confirm_level": entry,
            "gap_bottom": float(highs[i - 2]),
            "swing_stop": stop,
            "atr": atr,
            "sma50": float(average[-1]),
            "daily_close": float(daily.c.iloc[-1]),
            "grade": bingo_lib.grade("long", entry, poc),
            "poc": poc,
        }
    return found


def review(setup: dict, hourly: pd.DataFrame, ema20: pd.Series, ema50: pd.Series, now: pd.Timestamp):
    """Return ('confirm', time, close), ('cancel', reason), or ('pending', None, None)."""
    armed = pd.Timestamp(setup["armed_at"])
    deadline = pd.Timestamp(setup["deadline"])
    if armed.tzinfo is None:
        armed = armed.tz_localize("UTC")
    if deadline.tzinfo is None:
        deadline = deadline.tz_localize("UTC")
    zone = hourly.index.tz
    armed_local = armed.tz_convert(zone)
    # Include the arming hour for a Donchian poke: its own close can confirm.
    closed = hourly[(hourly.index >= armed_local) & (hourly.index + pd.Timedelta(hours=1) <= now)]
    for ts, row in closed.iterrows():
        close_time = ts + pd.Timedelta(hours=1)
        if close_time > deadline.tz_convert(close_time.tz):
            return "cancel", "12h", None
        if float(row.l) <= float(setup["swing_stop"]):
            return "cancel", "stop", None
        if setup["kind"] == "fvg" and setup.get("gap_bottom") is not None:
            if float(row.c) < float(setup["gap_bottom"]):
                return "cancel", "close below the gap", None
        if bingo_lib.skip_reason(close_time.tz_convert(bingo_lib.CT).to_pydatetime()):
            continue
        fast = float(ema20.loc[ts])
        slow = float(ema50.loc[ts])
        if fast > slow and float(row.c) > float(setup["confirm_level"]):
            return "confirm", ts, float(row.c)
    if now > deadline.tz_convert(now.tz):
        return "cancel", "12h", None
    return "pending", None, None


def alert_text(setup: dict, entry: float, when: pd.Timestamp, balance: float, source: str) -> str:
    atr = float(setup["atr"])
    if setup["kind"] == "donchian":
        stop = entry - 2 * atr
        label = "Donchian-55"
    else:
        stop = float(setup["swing_stop"])
        label = f"4h FVG {setup.get('grade', 'B+')}"
    risk = entry - stop
    target = entry + 3 * risk
    units = balance * RISK_PCT / risk
    when_ct = when.tz_convert(bingo_lib.CT)
    lines = [
        f"BINGO NAS100: LONG confirmed {entry:.1f} ({label})",
        "   " + bingo_lib.GROUP_LINE,
        "   scanner: Bingo NAS100",
        "   direction: long",
        f"   setup: {label}",
        f"   entry: {entry:.3f} (1h close {when_ct:%Y-%m-%d %H:%M} CT, market)",
        "   note: intraday confirmation, 1h EMA20 above EMA50",
        f"   stop loss: {stop:.3f}"
        + (" (2 x daily ATR)" if setup["kind"] == "donchian" else " (swing low)"),
        f"   take profit: {target:.3f} (3R, half off)",
        f"   exit: {bingo_lib.HYBRID_EXIT} ({atr * 3:.3f})",
        f"   size: {units:.2f} units (index points x $1)",
        f"   risk: ${balance * RISK_PCT:,.2f} (4.5% of ${balance:,.2f}, {source})",
        "   R:R: 3.0",
        f"   data: {market_data.DATA_SOURCE}",
    ]
    return "\n".join(lines)


def main() -> int:
    if os.environ.get("SCAN_DRY_RUN") == "1" or "--dry-run" in sys.argv:
        os.environ["SCAN_DRY_RUN"] = "1"
    moment = bingo_lib.now_ct()
    if os.environ.get("BINGO_IGNORE_SCHEDULE") != "1":
        reason = bingo_lib.skip_reason(moment)
        if reason:
            print(f"Bingo NAS100: skip {reason}", file=sys.stderr)
            return 0
    try:
        market_data.download_h1(SCAN, ["NAS100USD"])
        hourly = market_data.load_hourly(SCAN, "NAS100USD")
        now = pd.Timestamp.now(tz=market_data.NY)
        daily = market_data.completed_daily(hourly, now)
        bars = bingo_lib.four_hour_bars(hourly, now)
        ema20, ema50 = emas(hourly)
    except market_data.NoCurrentData as exc:
        print(exc, file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"SCAN ERROR: Bingo NAS100 {exc}")
        return 1

    state = bingo_lib.load_json(PENDING, {"setups": [], "seen": []})
    setups = list(state.get("setups") or [])
    seen = set(state.get("seen") or [])
    known = {item.get("id") for item in setups}
    for candidate in (
        arm_donchian(hourly, daily, now),
        arm_fvg(hourly, daily, bars, now),
    ):
        if candidate and candidate["id"] not in seen and candidate["id"] not in known:
            setups.append(candidate)
            known.add(candidate["id"])

    kept = []
    confirmed = []
    for setup in setups:
        status, when, price = review(setup, hourly, ema20, ema50, now)
        if status == "confirm" and price is not None and price > float(setup["swing_stop"]):
            if setup["kind"] == "donchian":
                risk = 2 * float(setup["atr"])
            else:
                risk = price - float(setup["swing_stop"])
            if risk <= 0:
                seen.add(setup["id"])
                print(f"Bingo NAS100: cancelled {setup['id']} (no risk left)", file=sys.stderr)
                continue
            confirmed.append((setup, when, price))
            seen.add(setup["id"])
        elif status == "cancel":
            seen.add(setup["id"])
            print(f"Bingo NAS100: cancelled {setup['id']} ({when})", file=sys.stderr)
        else:
            kept.append(setup)

    month = moment.strftime("%Y-%m")
    room = 3 - bingo_lib.month_count(LOG, month)
    balance, source = bingo_lib.get_balance()
    sent = 0
    for setup, when, price in confirmed:
        if room <= 0:
            print(f"Bingo NAS100: monthly cap reached, dropped {setup['id']}", file=sys.stderr)
            continue
        close_time = pd.Timestamp(when) + pd.Timedelta(hours=1)
        print(alert_text(setup, float(price), close_time, balance, source))
        bingo_lib.append_log(
            LOG,
            f"{moment.strftime('%Y-%m-%d %H:%M')} CT long {float(price):.2f} {setup['kind']} {setup['id']}",
        )
        room -= 1
        sent += 1
    if sent == 0 and not confirmed:
        print(f"Bingo NAS100: {len(kept)} pending, nothing confirmed", file=sys.stderr)
    state["setups"] = kept
    state["seen"] = sorted(seen)
    bingo_lib.save_json(PENDING, state)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SCAN ERROR: Bingo NAS100 {exc}")
        raise SystemExit(1)
