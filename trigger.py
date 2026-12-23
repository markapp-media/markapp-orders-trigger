"""Watch Slack for new activity and wake the private order bot. Logs only "ok" or an error type: never message
content, channel ids or counts.

GitHub runs scheduled workflows late (often every 25-35 min), so each run keeps watching for
WATCH_MINUTES and the next queued run takes over when it ends: continuous coverage, ~1 min latency.

Runtime identifiers (channel IDs, user IDs, private repo names) come from WATCH_CONFIG, not from this file.
"""
import calendar
import re
import json
import os
import time
import urllib.parse
import urllib.request

import config
import guards

LOOKBACK_DAYS = 14
DEFAULT_WINDOW = 15 * 60
CHECK_EVERY = 45
WATCH_MINUTES = float(os.environ.get("WATCH_MINUTES", "50"))
# Named agents with their own Slack bot (secret name). Their channels are the ones that bot is in.
AGENT_TOKENS = ["HARION_DSP_OPS_BOT_TOKEN", "MARKAPP_CREATIVE_BOT_TOKEN", "MALAW_BOT_TOKEN"]


def token(name):
    return os.environ[name].strip().lstrip(chr(0xFEFF)).strip()


def get(url, auth):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {auth}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def since_last_run():
    """Start of the previous successful run, minus a minute of overlap."""
    repo = os.environ["GITHUB_REPOSITORY"]
    url = f"https://api.github.com/repos/{repo}/actions/workflows/trigger.yml/runs?status=success&per_page=1"
    try:
        runs = get(url, token("GITHUB_TOKEN")).get("workflow_runs", [])
        if runs:
            return calendar.timegm(time.strptime(runs[0]["run_started_at"], "%Y-%m-%dT%H:%M:%SZ")) - 60
    except Exception as e:
        print(f"previous run lookup failed ({type(e).__name__}); using default window")
    return time.time() - DEFAULT_WINDOW


def agent_channels(slack):
    """Channels a named agent's bot is a member of (empty list until its channel is set up; None on error)."""
    body = get("https://slack.com/api/users.conversations?" + urllib.parse.urlencode(
        {"types": "public_channel,private_channel", "limit": 200, "exclude_archived": "true"}), slack)
    if not body.get("ok"):
        print("agent bot: slack error")
        return None
    chans = [c["id"] for c in body.get("channels", [])]
    ims = get("https://slack.com/api/users.conversations?" + urllib.parse.urlencode(
        {"types": "im", "limit": 200}), slack)
    return chans + ([c["id"] for c in ims.get("channels", [])] if ims.get("ok") else [])   # DMs need im:read


def agent_hits(cut, setup_asked):
    """Activity in named agents' channels; a token without a channel asks for setup once per run."""
    hits = 0
    for env in AGENT_TOKENS:
        if not os.environ.get(env, "").strip():
            continue
        agent = token(env)
        chans = agent_channels(agent)
        if chans == []:
            if env not in setup_asked:
                setup_asked.add(env)
                hits += 1
            continue
        hits += sum(1 for c in (chans or []) if active(c, cut, agent))
    return hits


# Only activity the order bot acts on wakes it (private repo = billed minutes): a tag of the bot, an order line,
# a relayed order, a reply in an order thread, anything in the orders channel, and posts its checks must see.
ORDER_TEXT = re.compile(r"^\W*(?:harion\s+)?(repo|dsp|creative)\s*:|Requested by <@U", re.I | re.M)
LEAK_HINT = re.compile(r"salar|payroll|ebitda|\bgp\b|gross profit|p\s*&\s*l|\bprofit|\bcash\b|[$€£]\s?\d|\d\s?%", re.I)
ORDER_THREAD = ("Order `ORD-", "Which area is this for")
HANDOFF = ":handshake: Handoff from `ORD-"
WATCHDOG_EVERY = 10 * 60


def billing_url():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    owner = repo.split("/", 1)[0] if repo else ""
    if owner:
        return f"https://github.com/organizations/{owner}/settings/billing"
    return "https://github.com/settings/billing"


def post(channel, text, auth):
    req = urllib.request.Request("https://slack.com/api/chat.postMessage", method="POST",
                                 data=json.dumps({"channel": channel, "text": text}).encode(),
                                 headers={"Authorization": f"Bearer {auth}", "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def watchdog(cut, slack):
    """Order-bot runs that GitHub never started at all (spending limit, billing, outage). The bot can't report
    these itself, so the owner gets a DM. Stateless: a run is reported by the check whose window holds its end."""
    cfg = config.get()
    gh = token("DISPATCH_TOKEN")
    runs = get(f"https://api.github.com/repos/{cfg.orders_repo}/actions/workflows/orders.yml/runs?per_page=20", gh)
    bad = []
    for r in runs.get("workflow_runs", []):
        if r.get("status") != "completed" or r.get("conclusion") not in ("failure", "startup_failure"):
            continue
        if calendar.timegm(time.strptime(r["updated_at"], "%Y-%m-%dT%H:%M:%SZ")) <= cut:
            continue
        jobs = get(f"{r['jobs_url']}?per_page=50", gh).get("jobs", [])
        if any(s.get("conclusion") and s.get("name") != "Set up job" for j in jobs for s in j.get("steps") or []):
            continue    # it ran and failed by itself: a normal failure, not a start problem
        reason = "GitHub could not start the workflow"
        for j in jobs[:1]:
            notes = get(f"https://api.github.com/repos/{cfg.orders_repo}/check-runs/{j['id']}/annotations", gh)
            reason = next((a["message"] for a in notes if a.get("message")), reason)
        bad.append(f"• <{r['html_url']}|run {r['run_number']}>: {reason[:200]}")
    if bad:
        post(cfg.owner, ":hourglass: *GitHub did not start the order bot*. Slack orders wait until this is fixed.\n"
             + "\n".join(bad[:5]) + f"\nUsually the Actions spending limit: {billing_url()}", slack)
    return len(bad)


BOT_IDS = {}


def bot_id(slack):
    if slack not in BOT_IDS:
        BOT_IDS[slack] = get("https://slack.com/api/auth.test", slack).get("user_id") or "?"
    return BOT_IDS[slack]


def order_like(text, me):
    text = text or ""
    aliases = config.get().aliases
    return f"<@{me}" in text or any(f"<@{a}" in text for a in aliases) or bool(ORDER_TEXT.search(text))


def wakes(m, me, channel):
    cfg = config.get()
    if channel in cfg.owner_rooms:
        return m.get("user") == cfg.owner and not m.get("bot_id") and m.get("subtype") in (None, "file_share", "thread_broadcast")
    if channel and channel.startswith("D"):
        return not m.get("bot_id") and m.get("subtype") in (None, "file_share")   # a person writing to an agent bot
    if HANDOFF in (m.get("text") or "") and m.get("bot_id"):
        return True     # one order handing work to another agent/repo
    if m.get("user") == cfg.relay_bot:
        return order_like(m.get("text"), me)
    if m.get("bot_id") or m.get("subtype") not in (None, "file_share", "thread_broadcast"):
        return False
    return (channel == cfg.orders_channel or order_like(m.get("text"), me) or bool(m.get("files"))
            or bool(LEAK_HINT.search(m.get("text") or "")))


def thread_wakes(channel, ts, cut, slack, me):
    """A new reply counts when the thread is an order (the bot asked or acked in it) or the reply itself would."""
    q = urllib.parse.urlencode({"channel": channel, "ts": ts, "limit": 200})
    body = get(f"https://slack.com/api/conversations.replies?{q}", slack)
    msgs = body.get("messages", []) if body.get("ok") else []
    fresh = [m for m in msgs[1:] if float(m["ts"]) > cut]
    cfg = config.get()
    if any(k in (m.get("text") or "") for m in msgs for k in ORDER_THREAD):
        return any(not m.get("bot_id") or m.get("user") == cfg.relay_bot for m in fresh)
    return any(wakes(m, me, channel if channel in cfg.owner_rooms else None) for m in fresh)


def extra_rooms(slack):
    """Other private channels the order bot is in. Watched for tags/order lines only."""
    cfg = config.get()
    try:
        return [c for c in (agent_channels(slack) or []) if c not in cfg.channels and c.startswith(("C", "G"))
                and c not in cfg.ignored]
    except Exception as e:
        print(f"extra rooms lookup failed ({type(e).__name__})")
        return []


def active(channel, cut, slack, strict=False):
    q = urllib.parse.urlencode({"channel": channel, "oldest": f"{time.time() - LOOKBACK_DAYS * 86400:.0f}", "limit": 200})
    body = get(f"https://slack.com/api/conversations.history?{q}", slack)
    if not body.get("ok"):
        print("slack error")
        return False
    me = bot_id(slack)
    for m in body.get("messages", []):
        if float(m["ts"]) > cut and (order_like(m.get("text"), me) and not m.get("bot_id") if strict
                                     else wakes(m, me, channel)):
            return True
        if float(m.get("latest_reply", 0)) > cut and thread_wakes(channel, m["ts"], cut, slack, me):
            return True
    return False


ADSTXT_ORDER = re.compile(r"(?i)^\W*(find|scan|crawl|fill|lookup)\b")


def for_adstxt(text):
    """Tags the ads-txt crawler bot (or its look-alike) anywhere, or tags nobody and starts with an order word."""
    text = text or ""
    cfg = config.get()
    if any(f"<@{u}" in text for u in (cfg.adstxt_bot, *cfg.adstxt_aliases)):
        return True
    return "<@" not in text and bool(ADSTXT_ORDER.match(text))


def adstxt_tagged(cut, slack):
    cfg = config.get()
    q = urllib.parse.urlencode({"channel": cfg.adstxt_channel, "oldest": f"{time.time() - 7 * 86400:.0f}", "limit": 200})
    body = get(f"https://slack.com/api/conversations.history?{q}", slack)
    if not body.get("ok"):
        return False
    for m in body.get("messages", []):
        if float(m["ts"]) > cut and not m.get("bot_id") and for_adstxt(m.get("text")):
            return True
        if float(m.get("latest_reply", 0)) > cut:
            r = get("https://slack.com/api/conversations.replies?" + urllib.parse.urlencode(
                {"channel": cfg.adstxt_channel, "ts": m["ts"], "limit": 200}), slack)
            if any(float(x["ts"]) > cut and not x.get("bot_id") and for_adstxt(x.get("text"))
                   for x in (r.get("messages") or [])[1:]):
                return True
    return False


def wake_adstxt():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{config.get().adstxt_orders_workflow}/dispatches",
        data=json.dumps({"ref": "main"}).encode(),
        headers={"Authorization": f"Bearer {token('DISPATCH_TOKEN')}", "Accept": "application/vnd.github+json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def wake():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{config.get().orders_repo}/dispatches",
        data=json.dumps({"event_type": "slack"}).encode(),
        headers={"Authorization": f"Bearer {token('DISPATCH_TOKEN')}", "Accept": "application/vnd.github+json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def main():
    config.get()    # fail fast if WATCH_CONFIG is missing
    slack = token("SLACK_BOT_TOKEN")
    cut = since_last_run()
    stop = time.time() + WATCH_MINUTES * 60
    checks = woke = stalled = 0
    setup_asked = set()
    extra = extra_rooms(slack)
    wd_cut, wd_next = cut, 0
    g_cut, g_next = cut, 0
    cfg = config.get()
    while True:
        started = time.time()
        try:
            hits = (sum(1 for c in cfg.channels if active(c, cut, slack)) + agent_hits(cut, setup_asked)
                    + sum(1 for c in extra if active(c, cut, slack, strict=True)))
            if hits:
                wake()
                woke += 1
            try:
                if adstxt_tagged(cut, slack):
                    wake_adstxt()
            except Exception as e:
                print(f"::warning::adstxt wake failed ({type(e).__name__} {getattr(e, 'code', '')})")
            cut = started - 10
        except Exception as e:
            print(f"check failed ({type(e).__name__}); retrying next round")
        if started >= wd_next:
            try:
                stalled += watchdog(wd_cut, slack)
                wd_cut, wd_next = started - 10, started + WATCHDOG_EVERY
            except Exception as e:
                print(f"watchdog failed ({type(e).__name__})")
        if started >= g_next:   # ads-txt monitor early warnings (guards.py)
            guards.run(slack, token("DISPATCH_TOKEN"), wake_adstxt, g_cut)
            g_cut, g_next = started - 10, started + guards.GUARD_EVERY
        checks += 1
        if time.time() + CHECK_EVERY >= stop:
            break
        time.sleep(CHECK_EVERY)
    print("ok")


if __name__ == "__main__":
    main()
