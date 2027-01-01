"""Shared sizing for paper alerts. Public messages carry percentages only."""
import json
import math
import os
from pathlib import Path


def get_balance() -> float:
    try:
        value = os.environ.get("PAPER_BALANCE")
        if value is None and not os.environ.get("GITHUB_ACTIONS"):
            path = Path(os.environ.get("ACCOUNT_BALANCE_FILE", Path(__file__).with_name("balance.private.json")))
            value = json.loads(path.read_text())["balance"]
        if isinstance(value, bool):
            raise ValueError
        balance = float(value)
        if not math.isfinite(balance) or balance <= 0:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        raise RuntimeError("Cannot size entry. Check the private paper balance.") from None
    return balance


def public_output():
    return bool(os.environ.get("GITHUB_ACTIONS") or os.environ.get("PUBLIC_ALERTS"))


def sizing(size: str, risk: float, balance: float) -> str:
    if public_output():
        return f"risk: {risk:.2%} of paper balance"
    return f"size: {size} | risk: ${balance * risk:,.2f} ({risk:.2%} of ${balance:,.2f})"
