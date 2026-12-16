import pandas as pd, numpy as np, json, glob, os, subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Paths only. Repo-relative defaults; BOOKA_BASE, BOOKA_SCAN, and BOOKA_STATE override them.
_HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("BOOKA_BASE", _HERE)
SCAN = os.environ.get("BOOKA_SCAN", os.path.join(BASE, "scan"))
STATE = os.environ.get("BOOKA_STATE", os.path.join(BASE, "bookA_state.json"))
NY = ZoneInfo("America/New_York")
EQ = 50000.0
CAP = float("inf")  # Kieron removed the 5% total-risk cap on Dec 8, 2026
# ---- added Dec 9, 2026 per Kieron (see doc block below COMPS) ----
# One side per day: strong-confirmation parameters (consolidation range / breakout code kept only for this rule)
RANGE_BARS = 12               # consolidation range length (bars of the rule's timeframe, incl. signal bar)
RANGE_MAX_ATR = 3.0           # range width must be <= 3.0 x ATR(14) to count as a clear sideways range
CONFIRM_WINDOW_BARS = 6       # breakout + 2 follow-through bars must complete within 6 bars after the signal
ONE_SIDE_PER_DAY = True       # one side per market per trading day (17:00-17:00 NY)
STRONG_BREAKOUT_ATR = 0.5     # strong confirmation: breakout close >= 0.5 x ATR beyond the range
STRONG_FOLLOW_BARS = 2        # strong confirmation: 2 consecutive follow-through closes outside the range
NOW_TS = None
SYMS = {'NAS100USD': 'usatechidxusd', 'SPX500USD': 'usa500idxusd', 'US30USD': 'usa30idxusd', 'XAUUSD': 'xauusd'}

COMPS = [
    ('NAS_IBS10_D', 'NAS100USD', 'ibs', {'th': 0.1, 'trend': 'sma200', 'stop_k': 3.0, 'hold': 3, 'xmode': 'hi'}, 0.01),
    ('NAS_BRK5_TP1.5_D', 'NAS100USD', 'donch', {'N': 5, 'tp': 0.015, 'stop_k': 4.0, 'trend': 'none', 'sides': 'long'}, 0.007),
    ('NAS_RSI2_D', 'NAS100USD', 'rsi_mr', {'tf': 'D', 'n': 2, 'lo': 25, 'xl': 70, 'trend': 'd200', 'stop_k': 5.0, 'hold': 0, 'sides': 'both'}, 0.01),
    ('SPX_RSI2_D', 'SPX500USD', 'rsi_mr', {'tf': 'D', 'n': 2, 'lo': 25, 'xl': 70, 'trend': 'tf200', 'stop_k': 3.0, 'hold': 0, 'sides': 'long'}, 0.0085),
    ('NAS_RSI3_4h', 'NAS100USD', 'rsi_mr', {'tf': 240, 'n': 3, 'lo': 5, 'xl': 70, 'trend': 'd200', 'stop_k': 5.0, 'hold': 0, 'sides': 'both'}, 0.0075),
    ('NAS_BRK10_4h', 'NAS100USD', 'ibrk', {'tf': 240, 'N': 10, 'tp_k': 2.5, 'stop_k': 6.0, 'trend': 'none', 'sides': 'both'}, 0.006),
    ('XAU_BRK2_TP1_D', 'XAUUSD', 'donch', {'N': 2, 'tp': 0.01, 'stop_k': 3.0, 'trend': 'none', 'sides': 'both'}, 0.0065),
    ('SPX_BRK5_TP1.5_D', 'SPX500USD', 'donch', {'N': 5, 'tp': 0.015, 'stop_k': 2.0, 'trend': 'none', 'sides': 'long'}, 0.004),
    ('SPX_BB2.5_4h', 'SPX500USD', 'bb_fade', {'tf': 240, 'k': 2.5, 'stop_k': 5.0, 'trend': 'none', 'sides': 'long'}, 0.008),
    ('SPX_IBS10_D', 'SPX500USD', 'ibs', {'th': 0.1, 'trend': 'sma200', 'stop_k': 3.0, 'hold': 1, 'xmode': 'hi'}, 0.0085),
    ('SPX_RSI3_4h', 'SPX500USD', 'rsi_mr', {'tf': 240, 'n': 3, 'lo': 5, 'xl': 70, 'trend': 'none', 'stop_k': 5.0, 'hold': 0, 'sides': 'long'}, 0.01),
    ('NAS_BB2_4h', 'NAS100USD', 'bb_fade', {'tf': 240, 'k': 2.0, 'stop_k': 5.0, 'trend': 'tf200', 'sides': 'long'}, 0.007),
    ('US30_RSI3_D', 'US30USD', 'rsi_mr', {'tf': 'D', 'n': 3, 'lo': 25, 'xl': 50, 'trend': 'tf200', 'stop_k': 3.0, 'hold': 0, 'sides': 'long'}, 0.01),
]
# Kieron approved 1.5x size on Dec 10, 2026 (group chat). Every rule's risk is multiplied by SIZE_MULT.
SIZE_MULT = 1.5
COMPS = [(l, t, f, p, r * SIZE_MULT) for (l, t, f, p, r) in COMPS]


# =====================================================================================================
# ADDED RULES (Dec 9, 2026 per Kieron). The 13 rules in COMPS above are unchanged.
#
# Rule 14 (breakout-from-consolidation confirmation on all entries) was REMOVED Dec 9, 2026 per Kieron.
#   Normal entry signals are reported immediately as entry plans, as in the original scanner.
#
# Rule 16 (full-retrace risk check, ICT plus quant) was REMOVED Dec 9, 2026 per Kieron.
#
# Rule 15 (multi-timeframe confirmation) was REMOVED Dec 10, 2026 per Kieron.
#
# One side per market per day (added Dec 9, 2026 per Kieron). Replaces the opposite-direction part of the
#   multiple-positions note below. Trading day = 17:00-17:00 NY (same as the daily bars). Once a market has
#   an open position, or had a trade opened on one side that day (state["day_side"], and any trade this
#   scanner already planned that day in state["day_side_scanner"]), entries on the opposite side are blocked
#   for the rest of that day: "SIGNAL SKIPPED, one side per day". The only exception is STRONG confirmation,
#   which uses the consolidation-range / breakout code kept for this rule only:
#     - Consolidation range: high and low of the last RANGE_BARS (12) bars of the rule's timeframe, before
#       and including the signal bar; valid only if width <= RANGE_MAX_ATR (3.0) x ATR(14).
#     - Breakout: a later bar CLOSES beyond the range in the new direction, by at least
#       STRONG_BREAKOUT_ATR (0.5) x ATR.
#     - Follow-through: the next STRONG_FOLLOW_BARS (2) bars both close outside the range in the new direction.
#     - Window: breakout + follow-through within CONFIRM_WINDOW_BARS (6) bars after the signal.
#   Such an opposite-side signal is reported as "PENDING FLIP (awaiting strong confirmation)" and stored in
#   state["pending_flips"]. Only when strong confirmation completes may it flip and close the opposite
#   position. Otherwise "SIGNAL SKIPPED, one side per day" and the original position is kept. Same-direction positions stay allowed.
#   Old state["pending_entries"] lists from the removed Rule 14 are ignored (left in the file untouched).
#
# Multiple positions per instrument (added Dec 9, 2026 per Kieron).
#   Several open trades on the same instrument are allowed (e.g. two Nasdaq longs), each with its own entry,
#   SL and TP. The scanner never skipped a signal because the instrument already had a position and alert
#   dedupe is by kind + rule + instrument + signal bar, so nothing blocked this. Exit alerts are now also
#   keyed by the position's opened time, so two positions of the same rule are reported separately.
#   TradingView paper nets positions per symbol: a same-direction add stacks into one net position, so its
#   plan says to set its own SL/TP as separate partial-quantity exit orders sized to that trade only.
#   An opposite-direction signal cannot coexist there; it is handled by the one-side-per-day rule above.
#
# Execution procedure (added Dec 9, 2026 per Kieron):
#   1) Before any trade, double-check the direction against the signal and the chart.
#   2) Pre-stage the full order in the TradingView order ticket (direction, size, stop, target), ready but
#      not submitted, one click from execution. One-click chart buy and sell buttons stay disabled.
#   3) When Kieron says "place the trade", re-verify the direction and every parameter immediately before
#      submitting.
#   4) Never place a trade that wasn't pre-staged and double-checked.
#   This scanner never places trades; it only prints plans.
# =====================================================================================================

EXEC_LINE = "Execution: pre-stage in ticket, verify direction vs signal and chart, re-verify on Kieron's go."


def comp_by_label(label):
    return next((c for c in COMPS if c[0] == label), None)


def tf_key(p):
    return "D" if p.get("tf", "D") == "D" else 240


def tf_name(p):
    return "daily" if p.get("tf", "D") == "D" else "4h"


def side_word(side):
    return "long" if side == 1 else "short"


def trading_day(ts):
    """trading-day label for the 17:00-17:00 NY session (18:00 NY roll, same convention as daily_bars)"""
    ts = ny(ts)
    return (ts + pd.Timedelta(hours=6)).tz_localize(None).normalize()


def bar_label_for(B, i, tf):
    ends = pd.DatetimeIndex(B["end"])
    if tf == "D":
        return f"daily session {pd.Timestamp(B.index[i]).date()} (close 17:00 NY)"
    stt = ny(B["start"].iloc[i])
    return f"4h bar {stt:%Y-%m-%d %H:%M} NY to {ends[i]:%H:%M} NY"


def rule_distances(fam, p, I, i):
    """the rule's own stop / target distances (price units) as computed at bar i"""
    c = float(I["c"][i]); a = float(I["atr"][i])
    if fam == "donch":
        return max(p["stop_k"] * a, c * 0.002), p["tp"] * c
    if fam == "ibrk":
        return p["stop_k"] * a, p["tp_k"] * a
    return p["stop_k"] * a, 0.0


def consolidation_range(I, s):
    if s - RANGE_BARS + 1 < 0:
        return None, None, None, False
    rh = float(np.max(I["h"][s - RANGE_BARS + 1:s + 1]))
    rl = float(np.min(I["l"][s - RANGE_BARS + 1:s + 1]))
    a = float(I["atr"][s])
    ratio = (rh - rl) / a if a > 0 else float("inf")
    return rh, rl, ratio, bool(ratio <= RANGE_MAX_ATR + 1e-12)


def strong_confirm_eval(I, ends, s, side, rh, rl, n_follow):
    """Walk the bars after signal bar s. Returns dict(status, ...) with status in
    pending | confirmed | failed | expired. n_follow = follow-through bars required (1 normal, 2 strong)."""
    n = len(I["c"])
    last_window = s + CONFIRM_WINDOW_BARS
    b = None
    for j in range(s + 1, min(last_window, n - 1) + 1):
        if ends[j] > NOW_TS:
            break
        c = I["c"][j]
        if (side == 1 and c > rh) or (side == -1 and c < rl):
            b = j
            break
    if b is None:
        if n - 1 >= last_window and ends[last_window] <= NOW_TS:
            return {"status": "expired", "breakout": None}
        return {"status": "pending", "breakout": None}
    fts = []
    for k in range(1, n_follow + 1):
        f = b + k
        if f > last_window:
            return {"status": "expired", "breakout": b, "why": "breakout too late for its follow-through inside the window"}
        if f >= n or ends[f] > NOW_TS:
            return {"status": "pending", "breakout": b}
        c = I["c"][f]
        outside = (side == 1 and c > rh) or (side == -1 and c < rl)
        if not outside:
            return {"status": "failed", "breakout": b, "ft": f}
        fts.append(f)
    a_b = float(I["atr"][b])
    beyond = (I["c"][b] - rh) if side == 1 else (rl - I["c"][b])
    strong_bo = bool(beyond >= STRONG_BREAKOUT_ATR * a_b)
    new_ext = None
    if len(fts) >= 1:
        f = fts[0]
        new_ext = bool(I["h"][f] > I["h"][b]) if side == 1 else bool(I["l"][f] < I["l"][b])
    return {"status": "confirmed", "breakout": b, "ft": fts[-1], "fts": fts, "strong_breakout": strong_bo,
            "beyond_atr": beyond / a_b if a_b > 0 else 0.0, "new_extreme": new_ext}


def day_sides(state, now_ts):
    """{instrument: set(sides)} locked for the current trading day"""
    today = trading_day(now_ts)
    out = {}
    for t in state.get("open", []):
        tk = t.get("instrument")
        sd = str(t.get("side", "")).lower()
        if tk and sd in ("long", "short"):
            out.setdefault(tk, set()).add(sd)
    for src in (state.get("day_side", {}) or {}, state.get("day_side_scanner", {}) or {}):
        for tk, v in src.items():
            try:
                if pd.Timestamp(v.get("date")) == today and str(v.get("side", "")).lower() in ("long", "short"):
                    out.setdefault(tk, set()).add(str(v.get("side")).lower())
            except Exception:
                pass
    return out


def opposite_blocked(state, tk, side, now_ts):
    if not ONE_SIDE_PER_DAY:
        return False, []
    locked = day_sides(state, now_ts).get(tk, set())
    opp = "short" if side == 1 else "long"
    return (opp in locked), sorted(locked)


def open_positions(state, tk):
    return [t for t in state.get("open", []) if t.get("instrument") == tk]


def position_notes(tk, side, size, state, strong_used):
    notes = []
    same = [t for t in open_positions(state, tk) if str(t.get("side", "")).lower() == side_word(side)]
    opp = [t for t in open_positions(state, tk) if str(t.get("side", "")).lower() == ("short" if side == 1 else "long")]
    if opp:
        desc = "; ".join(f"{t.get('rule')} {t.get('side')} {t.get('size')} @ {t.get('entry')}" for t in opp)
        notes.append(f"FLIP ({'strong ' if strong_used else ''}confirmation): close the opposite open position on {tk} ({desc}). "
                     f"TradingView paper nets positions per symbol, so both cannot coexist.")
    if same:
        desc = "; ".join(f"{t.get('rule')} {t.get('side')} {t.get('size')} @ {t.get('entry')}" for t in same)
        notes.append(f"SAME-DIRECTION ADD to open {desc}. TradingView paper nets positions per symbol, so set this trade's own "
                     f"SL/TP as separate partial-quantity exit orders sized to this trade only ({size:.4f} units), not the combined position's bracket.")
    return notes


def emit_plan(label, tk, fam, p, risk, side, entry_bar, entry_desc, bar_label, bar_key, state, data,
              lines, new_recs, now_ts, strong_used=False, extra=None):
    """Original 'NEW SETUP' plan (entry = signal bar close, or strong-confirmation bar close for a flip)."""
    B, I = data[tk][tf_key(p)]
    stop_dist, tgt_dist = rule_distances(fam, p, I, entry_bar)
    entry = float(I["c"][entry_bar])
    stop_px = entry - side * stop_dist
    tp_px = (entry + side * tgt_dist) if tgt_dist and tgt_dist > 0 else None
    risk_d = EQ * risk
    size = risk_d / stop_dist if stop_dist > 0 else 0.0
    after = sum(float(t.get("risk_pct", 0) or 0) for t in state.get("open", [])) + risk
    tp_txt = f"take profit {tp_px:.3f}" if tp_px is not None else exit_rule_text(fam, p, side)
    direction = side_word(side)
    opp = [t for t in open_positions(state, tk) if str(t.get("side", "")).lower() == ("short" if side == 1 else "long")]
    keep_txt = " Keep the original position." if opp else ""
    lines.append(
        f"NEW SETUP: rule {label} | {tk} | {direction} | entry {entry:.3f} ({entry_desc}) | "
        f"stop loss {stop_px:.3f} | {tp_txt} | size {size:.4f} OANDA units | "
        f"risk ${risk_d:,.0f} ({risk*100:.2f}% of $50,000) | total open risk after it {after*100:.2f}% (no cap) | "
        f"bar {bar_label} | data: Dukascopy bid hourly, resampled to 17:00 NY daily / 18:00 NY 4h"
    )
    if extra:
        lines.append("   " + extra)
    for nt in position_notes(tk, side, size, state, strong_used):
        lines.append("   " + nt)
    lines.append("   " + EXEC_LINE)
    new_recs.append({"kind": "entry", "rule": label, "instrument": tk, "bar": bar_key})
    ds = state.setdefault("day_side_scanner", {})
    ds[tk] = {"date": str(trading_day(now_ts).date()), "side": direction}
    return True


def process_signals(data, state, lines, new_recs, now_ts, seen):
    global NOW_TS
    NOW_TS = now_ts
    changed = False
    flips = state.get("pending_flips", [])
    flip_keys = {(q.get("rule"), q.get("instrument"), q.get("signal_bar")) for q in flips}
    window_start = now_ts - pd.Timedelta(hours=6)

    # ---- 1) new raw signals ----
    for label, tk, fam, p, risk in COMPS:
        tf = p.get("tf", "D")
        B, I = data[tk][tf_key(p)]
        ends = pd.DatetimeIndex(B["end"])
        closed = [i for i in range(len(B)) if ends[i] <= now_ts and ends[i] > window_start]
        if not closed:
            continue
        i = closed[-1]
        D, di = data[tk]["D"]
        dlist = list(D.index)
        if tf == "D":
            prev = i - 1
        else:
            sess = B.index[i][0]
            dpos = dlist.index(sess) if sess in dlist else len(dlist)
            prev = dpos - 1
        bar_label = bar_label_for(B, i, tf)
        if prev < 0:
            continue
        dctx = (di["c"][prev], di["sma50"][prev], di["sma200"][prev])
        sg = signal(fam, p, I, i, dctx)
        if sg is None:
            continue
        side = sg[0]
        bar_key = str(ends[i])
        direction = side_word(side)
        if ("entry", label, tk, bar_key) in seen or ("skipped", label, tk, bar_key) in seen \
                or ("pending_flip", label, tk, bar_key) in seen or (label, tk, bar_key) in flip_keys:
            continue
        blocked, locked = opposite_blocked(state, tk, side, now_ts)
        open_risk = sum(float(t.get("risk_pct", 0) or 0) for t in state.get("open", []))
        if open_risk + risk > CAP + 1e-12:
            lines.append(f"SKIPPED (5% cap): {label} {tk} {direction}, bar {bar_label}; rule risk {risk*100:.2f}% would put total open risk at {open_risk*100 + risk*100:.2f}% (open now {open_risk*100:.2f}%).")
            new_recs.append({"kind": "skipped", "rule": label, "instrument": tk, "bar": bar_key})
            continue
        if blocked:
            # one side per day: opposite-side signal must earn STRONG confirmation
            rh, rl, ratio, valid = consolidation_range(I, i)
            opp = [t for t in open_positions(state, tk) if str(t.get("side", "")).lower() == ("short" if side == 1 else "long")]
            keep_txt = " Keep the original position." if opp else ""
            new_recs.append({"kind": "pending_flip", "rule": label, "instrument": tk, "bar": bar_key})
            if not valid:
                lines.append(f"SIGNAL SKIPPED, one side per day: {label} {tk} {direction}, signal bar {bar_label}; {tk} is locked "
                             f"{'/'.join(locked)} today and there is no clear consolidation range for a strong confirmation "
                             f"(12-bar range {ratio:.2f}xATR, max {RANGE_MAX_ATR:g}xATR).{keep_txt}")
                continue
            flips.append({"rule": label, "instrument": tk, "side": direction, "signal_bar": bar_key,
                          "signal_bar_label": bar_label, "signal_close": float(I["c"][i]), "atr": float(I["atr"][i]),
                          "range_high": rh, "range_low": rl, "range_width_atr": ratio, "locked": locked,
                          "created": str(now_ts)})
            changed = True
            lines.append(f"PENDING FLIP (awaiting strong confirmation): {label} {tk} {direction} | signal bar {bar_label} | "
                         f"signal close {float(I['c'][i]):.3f} | consolidation range {rl:.3f}-{rh:.3f} ({ratio:.2f}xATR) | "
                         f"{tk} is locked {'/'.join(locked)} today; needs a {tf_name(p)} close {'above' if side == 1 else 'below'} "
                         f"{(rh if side == 1 else rl):.3f} by >= {STRONG_BREAKOUT_ATR:g}xATR, then {STRONG_FOLLOW_BARS} closes outside, "
                         f"within {CONFIRM_WINDOW_BARS} {tf_name(p)} bars.{keep_txt}")
            continue
        # normal entry: reported immediately (original behaviour)
        emit_plan(label, tk, fam, p, risk, side, i, "Dukascopy bid close of signal bar", bar_label, bar_key,
                  state, data, lines, new_recs, now_ts)

    # ---- 2) pending flips (one side per day, strong confirmation) ----
    still = []
    for q in flips:
        comp = comp_by_label(q.get("rule"))
        tk = q.get("instrument")
        if comp is None or tk not in data:
            still.append(q)
            continue
        label, _, fam, p, risk = comp
        side = 1 if q.get("side") == "long" else -1
        B, I = data[tk][tf_key(p)]
        ends = pd.DatetimeIndex(B["end"])
        idx = [k for k in range(len(B)) if str(ends[k]) == q.get("signal_bar")]
        if not idx:
            still.append(q)
            continue
        s_ = idx[0]
        rh, rl = float(q["range_high"]), float(q["range_low"])
        blocked, locked = opposite_blocked(state, tk, side, now_ts)
        opp = [t for t in open_positions(state, tk) if str(t.get("side", "")).lower() == ("short" if side == 1 else "long")]
        keep_txt = " Keep the original position." if opp else ""
        tag = f"{label} {tk} {side_word(side)} (signal bar {q.get('signal_bar_label')})"
        if not blocked:
            # the opposite lock is gone (new trading day / position closed): treat as a normal entry at the signal close
            lines.append(f"PENDING FLIP RELEASED: {tag}; {tk} is no longer locked against this side.")
            emit_plan(label, tk, fam, p, risk, side, s_, "Dukascopy bid close of signal bar", q.get("signal_bar_label"),
                      q["signal_bar"], state, data, lines, new_recs, now_ts)
            changed = True
            continue
        r = strong_confirm_eval(I, ends, s_, side, rh, rl, STRONG_FOLLOW_BARS)
        if r["status"] == "pending":
            still.append(q)
            continue
        if r["status"] == "confirmed" and r.get("strong_breakout"):
            fi = r["ft"]
            bo_label = bar_label_for(B, r["breakout"], p.get("tf", "D"))
            ft_label = bar_label_for(B, fi, p.get("tf", "D"))
            extra = (f"STRONG confirmation (one side per day): breakout close on {bo_label} ({r['beyond_atr']:.2f}xATR beyond range "
                     f"{rl:.3f}-{rh:.3f}), {STRONG_FOLLOW_BARS} follow-through closes outside, last on {ft_label}")
            emit_plan(label, tk, fam, p, risk, side, fi, "Dukascopy bid close of strong-confirmation bar", ft_label,
                      q["signal_bar"], state, data, lines, new_recs, now_ts, strong_used=True, extra=extra)
            changed = True
            continue
        if r["status"] == "confirmed":
            why = f"breakout closed only {r['beyond_atr']:.2f}xATR beyond the range (strong needs {STRONG_BREAKOUT_ATR:g}xATR)"
        elif r["status"] == "failed":
            why = "a follow-through bar closed back inside the range"
        else:
            why = r.get("why", f"no strong breakout within {CONFIRM_WINDOW_BARS} bars")
        lines.append(f"SIGNAL SKIPPED, one side per day: {tag}; {why}, and {tk} is locked {'/'.join(locked)} today.{keep_txt}")
        new_recs.append({"kind": "skipped", "rule": label, "instrument": tk, "bar": q["signal_bar"], "why": "one side per day"})
        changed = True
    if len(still) != len(flips):
        changed = True
    if still or "pending_flips" in state:
        if state.get("pending_flips") != still:
            changed = True
        state["pending_flips"] = still
    return changed

def market_closed(now):
    wd = now.weekday()
    h = now.hour + now.minute / 60.0
    if wd == 5:
        return True
    if wd == 4 and h >= 17:
        return True
    if wd == 6 and h < 18:
        return True
    return False

def download():
    os.makedirs(SCAN, exist_ok=True)
    frm = (datetime.now(NY) - timedelta(days=560)).strftime("%Y-%m-%d")
    to = (datetime.now(NY) + timedelta(days=1)).strftime("%Y-%m-%d")
    procs = []
    for code in SYMS.values():
        for old in glob.glob(f"{SCAN}/{code}-h1-*.csv"):
            os.remove(old)
        procs.append(subprocess.Popen(
            ["npx", "-y", "dukascopy-node", "-i", code, "-from", frm, "-to", to, "-t", "h1", "-p", "bid", "-f", "csv", "-dir", SCAN],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    return all(p.wait() == 0 for p in procs)

def load_hourly(tk):
    fs = sorted(glob.glob(f"{SCAN}/{SYMS[tk]}-h1-*.csv"))
    if not fs:
        return None
    df = pd.read_csv(fs[-1])
    df.index = pd.to_datetime(df.timestamp, unit="ms", utc=True).dt.tz_convert("America/New_York")
    df = df[["open", "high", "low", "close"]].rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})
    flat = (df.o == df.h) & (df.h == df.l) & (df.l == df.c)
    df = df[~((df.index.hour == 17) & flat)]
    sd = (df.index + pd.Timedelta(hours=6)).tz_localize(None).normalize()
    df = df[sd.dayofweek < 5]
    flat = (df.o == df.h) & (df.h == df.l) & (df.l == df.c)
    return df[~flat]

def daily_bars(df):
    sd = (df.index + pd.Timedelta(hours=6)).tz_localize(None).normalize()
    b = df.groupby(sd).agg({"o": "first", "h": "max", "l": "min", "c": "last"})
    b = b[b.index.dayofweek < 5]
    flat = (b.o == b.h) & (b.h == b.l) & (b.l == b.c)
    b = b[~flat].copy()
    b["end"] = [pd.Timestamp(d).tz_localize("America/New_York") + pd.Timedelta(hours=17) for d in b.index]
    return b

def h4_bars(df):
    st = df.index
    sd = (st + pd.Timedelta(hours=6)).tz_localize(None).normalize()
    k = ((st.hour - 18) % 24) // 4
    key = pd.MultiIndex.from_arrays([sd, k], names=["sd", "k"])
    b = df.groupby(key).agg({"o": "first", "h": "max", "l": "min", "c": "last"}).copy()
    b["start"] = pd.Series(st, index=key).groupby(level=[0, 1]).min().values
    ends = []
    for (s, kk) in b.index:
        s = pd.Timestamp(s)
        sess_start = (s - pd.Timedelta(days=1) + pd.Timedelta(hours=18)).tz_localize("America/New_York")
        if kk == 5:
            e = s.tz_localize("America/New_York") + pd.Timedelta(hours=17)
        else:
            e = sess_start + pd.Timedelta(hours=4 * (int(kk) + 1))
        ends.append(e)
    b["end"] = ends
    flat = (b.o == b.h) & (b.h == b.l) & (b.l == b.c)
    return b[~flat]

def indicators(b):
    o, h, l, c = (b[x].values.astype(float) for x in "ohlc")
    pc = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = {"o": o, "h": h, "l": l, "c": c,
           "atr": pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().values}
    d = c - pc
    d[0] = 0.0
    for n in (2, 3):
        up = pd.Series(np.maximum(d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
        dn = pd.Series(np.maximum(-d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
        with np.errstate(divide="ignore", invalid="ignore"):
            out[f"rsi{n}"] = np.where(dn == 0, 100.0, 100 - 100 / (1 + up / dn))
    cs = pd.Series(c)
    out["sma20"] = cs.rolling(20).mean().values
    out["std20"] = cs.rolling(20).std().values
    out["sma50"] = cs.rolling(50).mean().values
    out["sma200"] = cs.rolling(200).mean().values
    return out

def signal(fam, p, I, i, dctx):
    c = I["c"][i]
    a = I["atr"][i]
    if i < 30 or not np.isfinite(a):
        return None
    tr = p.get("trend", "none")
    up = dn = True
    if tr in ("tf200", "sma200"):
        m = I["sma200"][i]
        if not np.isfinite(m):
            return None
        up, dn = c > m, c < m
    elif tr in ("d50", "d200"):
        if dctx is None:
            return None
        m = dctx[1 if tr == "d50" else 2]
        if m is None or not np.isfinite(m):
            return None
        up, dn = dctx[0] > m, dctx[0] < m
    sides = p.get("sides", "both")
    side = 0
    if fam in ("donch", "ibrk"):
        N = p["N"]
        if i < N:
            return None
        hh = I["h"][i - N:i].max()
        ll = I["l"][i - N:i].min()
        if sides != "short" and c > hh and up:
            side = 1
        elif sides != "long" and c < ll and dn:
            side = -1
        if not side:
            return None
        if fam == "donch":
            return (side, max(p["stop_k"] * a, c * 0.002), p["tp"] * c)
        return (side, p["stop_k"] * a, p["tp_k"] * a)
    if fam == "ibs":
        h, l = I["h"][i], I["l"][i]
        if h <= l:
            return None
        x = (c - l) / (h - l)
        if x < p["th"] and up:
            side = 1
        elif x > 1 - p["th"] and dn:
            side = -1
        return (side, p["stop_k"] * a, 0.0) if side else None
    if fam == "rsi_mr":
        r = I[f"rsi{p['n']}"][i]
        if sides in ("both", "long") and r < p["lo"] and up:
            side = 1
        elif sides in ("both", "short") and r > 100 - p["lo"] and dn:
            side = -1
        return (side, p["stop_k"] * a, 0.0) if side else None
    if fam == "bb_fade":
        m, sd = I["sma20"][i], I["std20"][i]
        if not np.isfinite(m):
            return None
        if sides in ("both", "long") and c < m - p["k"] * sd and up:
            side = 1
        elif sides in ("both", "short") and c > m + p["k"] * sd and dn:
            side = -1
        return (side, p["stop_k"] * a, 0.0) if side else None
    return None

def exit_sig(fam, p, I, i, side):
    c = I["c"][i]
    if fam == "rsi_mr":
        r = I[f"rsi{p['n']}"][i]
        return bool((side == 1 and r > p["xl"]) or (side == -1 and r < 100 - p["xl"]))
    if fam == "bb_fade":
        m = I["sma20"][i]
        return bool(np.isfinite(m) and ((side == 1 and c > m) or (side == -1 and c < m)))
    if fam == "ibs" and p.get("xmode") == "hi" and i > 0:
        return bool((side == 1 and c > I["h"][i - 1]) or (side == -1 and c < I["l"][i - 1]))
    return False

def exit_rule_text(fam, p, side):
    tfname = "daily" if p.get("tf", "D") == "D" else "4h"
    if fam == "rsi_mr":
        lvl = p["xl"] if side == 1 else 100 - p["xl"]
        return f"no fixed target; exit when RSI({p['n']}) {'>' if side == 1 else '<'} {lvl:g} on a closed {tfname} bar (or stop)"
    if fam == "bb_fade":
        return "no fixed target; exit when a closed 4h close is back beyond the 20-bar middle band (or stop)"
    if fam == "ibs":
        which = "above the prior day's high" if side == 1 else "below the prior day's low"
        return f"no fixed target; exit when a daily close is {which}, or after {p['hold']} day(s) (or stop)"
    return "stop"

def load_state():
    if not os.path.exists(STATE):
        st = {"open": [], "alerted": []}
        with open(STATE, "w") as f:
            json.dump(st, f, indent=2)
        return st
    with open(STATE) as f:
        return json.load(f)

def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, STATE)

def ny(ts):
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("America/New_York")

def main():
    now = datetime.now(NY)
    if os.environ.get("BOOKA_NOW"):  # test hook only: pretend the scan runs at this NY time
        now = pd.Timestamp(os.environ["BOOKA_NOW"]).tz_localize("America/New_York").to_pydatetime()
    now_ts = pd.Timestamp(now)
    if market_closed(now):
        return
    if not download():
        print("SCAN ERROR: Dukascopy download failed")
        return
    data = {}
    for tk in SYMS:
        h = load_hourly(tk)
        if h is None or len(h) < 300:
            print(f"SCAN ERROR: no Dukascopy hourly data for {tk}")
            return
        D = daily_bars(h)
        F = h4_bars(h)
        data[tk] = {"h": h, "D": (D, indicators(D)), 240: (F, indicators(F))}

    floor_hour = now_ts.floor("h")
    expected_start = floor_hour - pd.Timedelta(hours=1)
    if expected_start.hour == 17:
        expected_start = expected_start - pd.Timedelta(hours=1)
    for tk, dd in data.items():
        if dd["h"].index[-1] < expected_start - pd.Timedelta(minutes=1):
            return  # stale

    state = load_state()
    open_trades = state.get("open", [])
    alerted = state.get("alerted", [])
    seen = {(a.get("kind"), a.get("rule"), a.get("instrument"), a.get("bar")) for a in alerted}
    seen |= {(a.get("kind"), a.get("rule"), a.get("instrument"), a.get("bar"), a.get("opened")) for a in alerted if "opened" in a}
    open_risk = sum(float(t.get("risk_pct", 0) or 0) for t in open_trades)

    lines = []
    new_recs = []
    changed = process_signals(data, state, lines, new_recs, now_ts, seen)

    for t in open_trades:
        rule = str(t.get("rule", ""))
        tk = t.get("instrument")
        side_s = str(t.get("side", "")).lower()
        side = 1 if side_s == "long" else -1
        if tk not in data:
            continue
        opened = pd.Timestamp(t.get("opened"))
        if opened.tzinfo is None:
            opened = opened.tz_localize("America/Chicago")
        opened = opened.tz_convert("America/New_York")
        h = data[tk]["h"]
        hh = h[h.index + pd.Timedelta(hours=1) > opened]
        stop = t.get("stop")
        target = t.get("target")
        hit, hit_time = None, None
        for ts, row in hh.iterrows():
            if side == 1:
                stop_hit = stop is not None and row.l <= float(stop)
                tgt_hit = target is not None and row.h >= float(target)
            else:
                stop_hit = stop is not None and row.h >= float(stop)
                tgt_hit = target is not None and row.l <= float(target)
            if stop_hit or tgt_hit:
                hit = "stop loss" if stop_hit else "take profit"
                hit_time = ts
                break
        external = ("NOT a Book A rule" in rule) or ("separate" in rule.lower())
        ind_exit = None
        if hit is None and not external:
            comp = next((c for c in COMPS if c[0] == rule), None)
            if comp is not None:
                label, ctk, fam, p, risk = comp
                tf = p.get("tf", "D")
                B, I = data[ctk]["D" if tf == "D" else 240]
                ends = pd.DatetimeIndex(B["end"])
                for i in range(1, len(B)):
                    if ends[i] <= opened or ends[i] > now_ts:
                        continue
                    if exit_sig(fam, p, I, i, side):
                        ind_exit = (ends[i], "indicator exit: " + exit_rule_text(fam, p, side))
                        break
                if ind_exit is None and fam == "ibs":
                    # time limit counted in daily sessions after entry
                    sessions = [e for e in pd.DatetimeIndex(data[ctk]["D"][0]["end"]) if opened < e <= now_ts]
                    if len(sessions) >= int(p["hold"]):
                        ind_exit = (sessions[int(p["hold"]) - 1], f"time limit: {p['hold']} day(s)")
        if hit or ind_exit:
            bar = str(hit_time if hit else ind_exit[0])
            pos_id = str(t.get("opened", ""))  # multiple positions per instrument: key exits per position
            if ("exit", rule, tk, bar) in seen or ("exit", rule, tk, bar, pos_id) in seen:
                continue
            px = float(h.c.iloc[-1])
            why = hit if hit else ind_exit[1]
            lines.append(
                f"EXIT TRIGGERED: {rule} | {tk} | {side_s} | entry {t.get('entry')} | stop {stop} | target {target} | "
                f"reason: {why} | latest price {px:.3f} | size {t.get('size')} | risk {float(t.get('risk_pct', 0) or 0)*100:.2f}% | "
                f"bar {bar} | data: Dukascopy bid hourly"
            )
            new_recs.append({"kind": "exit", "rule": rule, "instrument": tk, "bar": bar, "opened": pos_id})

    if new_recs or changed:
        state.setdefault("alerted", [])
        state["alerted"].extend(new_recs)
        save_state(state)
    if lines:
        print("\n".join(lines))

if __name__ == "__main__":
    main()
