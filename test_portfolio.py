"""Exercise every sizing path without downloading data or sending notifications."""
import os
import unittest
from unittest.mock import patch

import pandas as pd
from scanners.bingo_nas100 import scan as nas
from scanners.bingo_xauusd import scan as gold
from scanners.book_a import scan as book
from scanners.breakout_5d import scan as five
from scanners.gold_20d import scan as twenty
from portfolio import get_balance


def examples():
    now = pd.Timestamp("2026-12-01", tz="UTC")
    data = dict(atr=5, price=100, entry=100, price_time=now, high=95, low=80,
                prior_high=95, prior_low=80, sma=90, daily_through="day", bar="day",
                risk=10, direction="long", grade="B+", stop=90, target=130,
                poc=None, daily_close=95, sma50=90, kind="donchian")
    yield nas.alert_text(data, 100, now), .045
    yield gold.alert_text(data), .0375
    yield twenty.alert_text(data), .05
    for config in five.BOOKS:
        yield five.alert_text(config, data, "long"), config["risk_pct"]
    lines = []
    book.emit_plan("test", "XAUUSD", "donch", dict(stop_k=2, tp=.01), .01, 1,
                   0, "close", "day", "day", {}, {"XAUUSD": {"D": (None, {"atr": [5], "c": [100]})}},
                   lines, [], now)
    yield lines[0], .01


class PortfolioTests(unittest.TestCase):
    def test_all_scanners(self):
        public = []
        for value in (10000, 20000):
            with patch.dict(os.environ, {"PAPER_BALANCE": str(value), "PUBLIC_ALERTS": "", "GITHUB_ACTIONS": ""}):
                for text, rate in examples():
                    self.assertIn(f"${value:,.2f}", text)
                    self.assertIn(f"size: {value * rate / 10:.2f}", text)
                    self.assertIn(f"risk: ${value * rate:,.2f}", text)
                for flag in ("PUBLIC_ALERTS", "GITHUB_ACTIONS"):
                    with patch.dict(os.environ, {flag: "1"}):
                        alerts = list(examples())
                        for text, rate in alerts:
                            self.assertIn(f"{rate:.2%} of paper balance", text)
                            self.assertNotIn("size:", text)
                            self.assertNotIn(f"${value:,.2f}", text)
                        public.append(alerts)
        self.assertTrue(all(messages == public[0] for messages in public))

    def test_invalid_secret(self):
        for value in ("", "0", "-10", "NaN", "inf", "invalid"):
            with patch.dict(os.environ, {"PAPER_BALANCE": value}), self.assertRaises(RuntimeError):
                get_balance()
