# Trade alerts

Book A checks NAS100, SPX500, US30, and gold once an hour while the market is open, then sends each new alert to your phone. The check runs on GitHub, so alerts still arrive when your computer and your AI assistant are off.

Trading rules are unchanged. This repo only runs the existing scanner and delivers what it prints.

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

A full Book A download and rule check took about 3 seconds on a test run. GitHub also spends time checking out the repo and installing Python and Node. With those caches warm, plan on about 1–2 minutes per scan. The schedule starts about 122 runs a week, and about 119 of those download data (roughly 520 downloading runs a month). 520 × 2 minutes is about 1,040 minutes. Runs that exit because the market is closed add only a little.

Each run stops itself after 8 minutes, so one stuck download cannot use the whole month.

## Adding another scanner

Each book is a folder under `scanners/` with a `scan.py`. The hourly job runs every one of those, in alphabetical order, and texts whatever new lines it prints. Indented lines stay with the alert above them. Book A is `scanners/book_a/`. Its state file is `scanners/book_a/bookA_state.json`, which GitHub commits back only when a scan changes it.

A gold and Nasdaq book can live at `scanners/gold_nasdaq/scan.py` with its own state file in that folder. No workflow change is required.

Book A paths default to that folder. `BOOKA_BASE`, `BOOKA_SCAN`, and `BOOKA_STATE` override them. `BOOKA_STATE` still replaces the state-file path on its own.
