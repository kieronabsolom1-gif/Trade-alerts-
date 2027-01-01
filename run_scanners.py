#!/usr/bin/env python3
"""Run every scanners/*/scan.py and push each new alert to ntfy.sh.

Drop a folder in scanners/ with a scan.py to add another book. Folders run
in alphabetical order. Book A is scanners/book_a/.

Whatever the scanner prints is the alert list. Indented lines stay with the
alert above them. The scanner records sent alerts in its state file, so a
line that already went out is not printed again and is not sent again.

The topic is the NTFY_TOPIC environment variable when that is set (the
GitHub Actions secret). Otherwise messages go to DEFAULT_TOPIC.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCANNERS = ROOT / "scanners"

# Built-in topic used only when NTFY_TOPIC is unset. This repo is public,
# so the name is visible until a secret replaces it.
DEFAULT_TOPIC = "booka4c50c9f93a654cd5301ea65ef37946b3"

TEST_TITLE = "TEST: Book A alerts"
TEST_BODY = (
    "TEST: Book A phone alerts are connected.\n"
    "This is the only test message. Real alerts are entry plans, exits, and skipped signals."
)


def display_name(folder: str) -> str:
    return folder.replace("_", " ").replace("-", " ").title()


def iter_scanners():
    if not SCANNERS.is_dir():
        return
    for folder in sorted(p for p in SCANNERS.iterdir() if p.is_dir()):
        script = folder / "scan.py"
        if script.is_file():
            yield display_name(folder.name), script


def split_alerts(text: str) -> list[str]:
    """Group scanner stdout into alerts. Indented lines continue the previous alert."""
    groups: list[list[str]] = []
    for line in text.splitlines():
        if line.strip() == "":
            continue
        if line[:1] in (" ", "\t") and groups:
            groups[-1].append(line)
        else:
            groups.append([line])
    return ["\n".join(lines) for lines in groups]


def title_priority_tags(name: str, text: str) -> tuple[str, str, str]:
    first = text.splitlines()[0].strip()
    parts = [part.strip() for part in first.split("|")]

    def clip(title: str) -> str:
        return title if len(title) <= 180 else title[:177] + "..."

    if first.startswith(("GOLD 20-DAY:", "5-DAY BREAKOUT:", "BINGO ")):
        tag = "chart_with_downwards_trend" if "SHORT" in first else "chart_with_upwards_trend"
        return clip(first), "high", tag
    if first.startswith("NEW SETUP:") and len(parts) >= 3:
        rule = parts[0].split()[-1]
        return (
            clip(f"{name}: entry {parts[1]} {parts[2]} ({rule})"),
            "high",
            "chart_with_upwards_trend",
        )
    if first.startswith("EXIT TRIGGERED:") and len(parts) >= 3:
        rule = parts[0].split(":", 1)[1].strip()
        return (
            clip(f"{name}: exit {parts[1]} {parts[2]} ({rule})"),
            "high",
            "chart_with_downwards_trend",
        )
    if first.startswith("PENDING FLIP RELEASED:"):
        return clip(f"{name}: flip released"), "default", "arrow_right"
    if first.startswith("PENDING FLIP"):
        return clip(f"{name}: pending flip"), "default", "hourglass_flowing_sand"
    if first.startswith("SIGNAL SKIPPED") or first.startswith("SKIPPED"):
        return clip(f"{name}: signal skipped"), "low", "no_entry_sign"
    if first.startswith("SCAN ERROR"):
        return clip(f"{name}: scan error"), "urgent", "warning"
    return clip(f"{name}: {first[:120]}"), "default", "bell"


def resolve_topic() -> tuple[str, str]:
    secret = os.environ.get("NTFY_TOPIC", "").strip()
    if secret:
        return secret, "secret"
    return DEFAULT_TOPIC, "fallback"


def send_ntfy(topic: str, title: str, body: str, priority: str, tags: str) -> None:
    title_header = title.encode("latin-1", "replace").decode("latin-1")
    request = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        method="POST",
        headers={
            "Title": title_header,
            "Priority": priority,
            "Tags": tags,
            "Content-Type": "text/plain; charset=utf-8",
        },
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                if response.status >= 300:
                    raise RuntimeError(f"ntfy returned HTTP {response.status}")
                return
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"ntfy send failed: {last_error}")


def notify_alerts(topic: str, name: str, output: str) -> int:
    alerts = split_alerts(output)
    for index, alert in enumerate(alerts):
        title, priority, tags = title_priority_tags(name, alert)
        print(f"notify: {title}", flush=True)
        send_ntfy(topic, title, alert, priority, tags)
        if index + 1 < len(alerts):
            time.sleep(0.4)
    return len(alerts)


def snapshot_state(folder: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in folder.glob("*.json")}


def restore_state(snapshot: dict[Path, bytes]) -> None:
    for path, data in snapshot.items():
        path.write_bytes(data)


def run_scanners(topic: str, notify: bool = True) -> int:
    found = list(iter_scanners())
    if not found:
        print("No scanners found under scanners/*/scan.py", file=sys.stderr)
        return 1
    failed = False
    for name, script in found:
        print(f"=== {name} ({script.relative_to(ROOT)}) ===", flush=True)
        before = snapshot_state(script.parent)
        command = [sys.executable, str(script)]
        env = os.environ.copy()
        if notify:
            env["PUBLIC_ALERTS"] = "1"
        else:
            command.append("--dry-run")
            env["SCAN_DRY_RUN"] = "1"
            # Book A records alerts inside its own script and does not read
            # SCAN_DRY_RUN. A dry-run uses a copy so the live file stays put.
            if script.parent.name == "book_a":
                scratch = Path(tempfile.mkdtemp(prefix="booka-dry-"))
                live = script.parent / "bookA_state.json"
                if live.exists():
                    shutil.copy(live, scratch / "bookA_state.json")
                env["BOOKA_STATE"] = str(scratch / "bookA_state.json")
                env["BOOKA_SCAN"] = str(scratch / "scan")
        try:
            proc = subprocess.run(
                command,
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
        except Exception as exc:
            print(f"SCAN ERROR: {name} failed to start: {exc}", file=sys.stderr, flush=True)
            failed = True
            continue
        if proc.stdout and not notify:
            sys.stdout.write(proc.stdout)
            if not proc.stdout.endswith("\n"):
                sys.stdout.write("\n")
            sys.stdout.flush()
        if proc.stderr:
            sys.stderr.write(proc.stderr)
            if not proc.stderr.endswith("\n"):
                sys.stderr.write("\n")
        sent = 0
        delivered = False
        try:
            if notify:
                sent = notify_alerts(topic, name, proc.stdout)
            else:
                sent = len(split_alerts(proc.stdout))
                print(f"dry-run: {sent} alert(s) not sent", flush=True)
            delivered = True
        except Exception as exc:
            print(f"ALERT SEND FAILED for {name}: {exc}", file=sys.stderr, flush=True)
            restore_state(before)
            failed = True
        print(f"{name}: {sent} alert(s) {'sent' if notify else 'found'}", flush=True)
        if proc.returncode != 0:
            print(f"{name} exited {proc.returncode}", file=sys.stderr, flush=True)
            failed = True
            # A crash before any text must not keep a half-written dedup.
            # Alerts that were already delivered keep their state.
            if sent == 0 or not delivered:
                restore_state(before)
            if notify and sent == 0:
                tail = (proc.stderr or "").strip()[-1200:]
                body = f"SCAN ERROR: {name} exited {proc.returncode}"
                if tail:
                    body = body + "\n" + tail
                try:
                    send_ntfy(topic, f"{name}: scan error", body, "urgent", "warning")
                except Exception as exc:
                    print(f"Could not send the crash notice: {exc}", file=sys.stderr)
                    failed = True
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    topic, source = resolve_topic()
    if source == "secret":
        print("ntfy topic: NTFY_TOPIC secret", flush=True)
    else:
        print("ntfy topic: built-in fallback", flush=True)
    if "--test" in argv:
        send_ntfy(topic, TEST_TITLE, TEST_BODY, "default", "white_check_mark")
        print("TEST notification sent", flush=True)
        return 0
    dry = "--dry-run" in argv
    if dry:
        os.environ["SCAN_DRY_RUN"] = "1"
        print("dry-run: scanners will not text and will not write state", flush=True)
    return run_scanners(topic, notify=not dry)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:
        print(f"ALERT SEND FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
