# markapp-orders-trigger

A run starts every 20 minutes and watches for about 50 minutes, checking every 45 seconds for new Slack activity that should wake the private order bot. Each finished run starts the next one, so coverage does not depend on GitHub's scheduler. The schedule is a backup that restarts a broken chain.

This repository contains no business logic or order data. Logs say only `ok` or an error type (no message content, channel ids, or counts). All order work happens in the private bot repo.

Public on purpose: GitHub Actions minutes are free for public repos. The trigger workflow runs only on schedule and manual dispatch, never on pull requests. Pull requests run the unit tests in `.github/workflows/tests.yml`.

## Secrets

Encrypted repository secrets used by `.github/workflows/trigger.yml`:

- `SLACK_BOT_TOKEN`
- `HARION_DSP_OPS_BOT_TOKEN`
- `MARKAPP_CREATIVE_BOT_TOKEN`
- `MALAW_BOT_TOKEN`
- `DISPATCH_TOKEN`
- `WATCH_CONFIG` — JSON object with the runtime identifiers that used to be hard-coded in `trigger.py` and `guards.py`

`WATCH_CONFIG` keys (values stay in the secret, not in this repo):

- `channels` — Slack channel IDs the order bot watches
- `orders_channel` — channel where any human post wakes the bot
- `relay_bot` — Slack user ID of the relay bot
- `owner` — Slack user ID that receives watchdog and guard DMs
- `orders_repo` — private order-bot repository (`owner/name`)
- `adstxt_channel` — Slack channel ID for ads-txt crawler requests
- `adstxt_bot` — Slack user ID of the ads-txt crawler bot
- `adstxt_repo` — ads-txt monitor repository (`owner/name`)
- `owner_rooms` — optional list of owner-only channel IDs
- `aliases` — optional list of alternate Slack user IDs that count as a tag of the order bot
- `ignored` — optional list of channel IDs the bot never takes orders in
- `adstxt_aliases` — optional list of look-alike crawler bot user IDs

Add `WATCH_CONFIG` before deploying a revision that reads it. The workflow on `main` keeps using the previous hard-coded identifiers until that revision is merged.

The same keys can be supplied as environment variables (`WATCH_CHANNELS`, `ORDERS_CHANNEL`, `RELAY_BOT_ID`, `OWNER_SLACK_ID`, `ORDERS_REPO`, `ADSTXT_CHANNEL`, `ADSTXT_BOT_ID`, `ADSTXT_REPO`, `OWNER_ROOMS`, `BOT_ALIASES`, `IGNORED_CHANNELS`, `ADSTXT_ALIASES`) for local tests.

## Keep-alive

GitHub disables scheduled workflows in a public repository after 60 days without activity. `last_alive.txt` is updated at least every 7 days by `.github/workflows/keep-alive.yml`. That workflow has its own concurrency group, so it is not cancelled when a scheduled Trigger run waits behind the 50-minute watcher chain. After a successful watch on `main`, Trigger also starts Keep alive when `last_alive.txt` is stale.

## Guards (`guards.py`, every 5 minutes)

- A tag of the ads-txt crawler bot that the bot has not answered after 5 minutes wakes it again; after 15 minutes the owner gets one DM with the link.
- A scheduled ads-txt monitor job that GitHub has not started by its deadline is started here (Wednesday sellers.json read, Saturday CTV stores, Sunday store sweep). The crawl itself runs on request only.
- A failed ads-txt monitor run reaches the owner as one DM with the run link.
- Each Trigger run starts the next one when it ends, so the watcher never depends on GitHub's scheduler.

## Tests

```
python3 -m pip install pytest
python3 -m pytest -q
```
