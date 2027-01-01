# Trade alerts

Three scanners check the markets once an hour while they are open, then send each new alert to your phone. The check runs on GitHub, so alerts still arrive when your computer and your AI assistant are off.

* **Book A** watches NAS100, SPX500, US30, and gold.
* **Gold 20-day** watches for a completed daily gold breakout.
* **5-day breakout** watches Nasdaq and gold during the day, before the daily bar has closed.
* **Bingo gold** watches for a 4h gold pullback, longs above the 50-day average and shorts below it.
* **Bingo Nasdaq** watches for a Nasdaq breakout or pullback, and texts only after a 1h confirmation.

Book A's trading rules are unchanged. If one scanner fails, the others still run.

## Put the alerts on your phone

1. Install the free **ntfy** app from the App Store (iPhone) or Google Play (Android).
2. Open the app and tap **+** (subscribe to a topic).
3. Leave the server as **ntfy.sh**.
4. Paste this topic name:

   `booka4c50c9f93a654cd5301ea65ef37946b3`

5. Tap **Subscribe**.
6. When the phone asks to allow notifications, tap **Allow**.

You should see a message titled **TEST: Book A alerts**. That message only confirms the phone is connected. Real alerts are entry plans, exits, and skipped signals, and they include the full plan text.

This repository is **public**. The topic above is written in the repo, so anyone who can open the repo can subscribe and read the same alerts, and the open trades are in the repo too. Use a private topic (next section) and make the repository private when you can.

## Run a scan yourself

1. Open this repository on GitHub.
2. Click the **Actions** tab.
3. Click **Scan and alert** on the left.
4. Click **Run workflow**, leave the branch on **main**, then click the green **Run workflow** button.
5. Refresh the page after a couple of minutes. A green check means the scan finished.

If there was something new, it shows up on your phone. If nothing changed, the phone stays quiet. That is normal. The same alert is never sent twice.

## Use a private topic

1. In the ntfy app, subscribe to a new topic you make up. Use letters and numbers only, up to 64 characters, with no spaces. Underscores and hyphens are allowed. A long random name is best.
2. On GitHub open **Settings → Secrets and variables → Actions**.
3. Click **New repository secret**.
4. Name it exactly `NTFY_TOPIC`.
5. Paste the new topic as the value and save.
6. Delete the old subscription in the app.

The next scan uses the secret and stops using the public topic. To hide the old topic name, past alerts, and open trades, make the repository private under **Settings → General → Change repository visibility**.

## How often it runs

Automatically, at 5 minutes past the hour, from Sunday 5:00pm to Friday 5:00pm New York time. GitHub's clock is UTC, so the schedule is written to cover both winter and summer time:

- Sunday 21:05, 22:05, and 23:05 UTC
- Monday through Thursday, every hour at :05 UTC
- Friday 00:05 through 22:05 UTC

The **Run workflow** button works at any time. If the market is already closed, the scan finishes without sending anything. The scanner stays quiet on Saturday, after 5:00pm New York on Friday, and before 6:00pm New York on Sunday. A few automatic runs at the edges of the schedule hit that closed window and finish immediately.

## GitHub minutes

A private repository on GitHub's free plan includes about **2,000 minutes a month**. This workflow should use **about 1,000 minutes a month**, leaving headroom.

The first GitHub run, with only Book A and a cold install, finished in about 30 seconds. Five scanners now share that hourly job. A warm run is still about a minute, because the extra scanners reuse the same hourly download. About 520 downloading runs a month at one minute each is roughly 500–700 minutes, inside the 2,000. If setup is slower, 1,200 minutes is a safe ceiling. Runs at the edges that find the market already closed add only a little.

Each run stops itself after 8 minutes, so one stuck download cannot use the whole month.

## Adding another scanner

Each book is a folder under `scanners/` with a `scan.py`. The hourly job runs every one of those, in alphabetical order, and texts whatever new lines it prints. Indented lines stay with the alert above them. One scanner crashing does not stop the others. GitHub commits a state file only when that scan changed it.

* Book A is `scanners/book_a/`. Its state file is `scanners/book_a/bookA_state.json`.
* Gold 20-day is `scanners/gold_20d/`.
* The Nasdaq and gold 5-day breakout is `scanners/breakout_5d/`.
* Bingo gold is `scanners/bingo_xauusd/`. Bingo Nasdaq is `scanners/bingo_nas100/`.

The weekday noon all-clear note was not added. It calls `hybrid_s2a.py` and reads that script's trade file and results file, and those were not included. Bingo can keep running that report where it already lives.

Another book is another folder with a `scan.py`. No workflow change is required.

Book A paths default to its folder. `BOOKA_BASE`, `BOOKA_SCAN`, and `BOOKA_STATE` override them. `BOOKA_STATE` still replaces the state-file path on its own.

## Shared paper balance

All five scanners size new entries from the same GitHub Actions secret, `PAPER_BALANCE`.
Update it to the TradingView paper account balance in USD after realized changes.
This is a snapshot. There is no automatic TradingView connection in this workflow.
The old account_balance.json is historical only. Each strategy keeps its own percentage.
For local dry runs, set PAPER_BALANCE or use an ignored scanners/balance.private.json
with a positive numeric balance field. Keep local output private. Notifications and
Actions show percentages only because position sizes can reveal the balance.
Run `python -m unittest test_portfolio` to test sizing without sending alerts.
