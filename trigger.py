"""Watch Slack for new activity and wake the private order bot. Logs only "ok" or an error type: never message
content, channel ids or counts.

GitHub runs scheduled workflows late (often every 25-35 min), so each run keeps watching for
WATCH_MINUTES and the next queued run takes over when it ends: continuous coverage, ~1 min latency.
"""
import calendar
import re
import json
import os
import time
import urllib.parse
import urllib.request

import guards

CHANNELS = ["C0C9KKMG53M", "C092GNL0E6A", "C0C6ECNBTQU", "C0C6EKFJ7UL", "C0C6PSH3WVB", "C0C9FU3TPCY",
            "C0C7P1Z52A3", "C0CBY3XEA3F",
            "C0CCNQRRW2Y"]   # #project-design: C-level command room (Sotiris + Chris), 27 Oct 2026
TARGET = "markapp-media/markapp-remote-orders"
LOOKBACK_DAYS = 14
DEFAULT_WINDOW = 15 * 60
CHECK_EVERY = 45
WATCH_MINUTES = float(os.environ.get("WATCH_MINUTES", "50"))
# Named agents with their own Slack bot (secret name). Their channels are the ones that bot is in.
AGENT_TOKENS = ["HARION_DSP_OPS_BOT_TOKEN", "MARKAPP_CREATIVE_BOT_TOKEN", "MALAW_BOT_TOKEN"]


def token(name):
    return os.environ[name].strip().lstrip(chr(0xFEFF))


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
ORDERS_CHANNEL = "C0C9KKMG53M"
RELAY_BOT = "U0CA095JWQ5"
ORDER_TEXT = re.compile(r"^\W*(?:harion\s+)?(repo|dsp|creative)\s*:|Requested by <@U", re.I | re.M)
LEAK_HINT = re.compile(r"salar|payroll|ebitda|\bgp\b|gross profit|p\s*&\s*l|\bprofit|\bcash\b|[$€£]\s?\d|\d\s?%", re.I)
ORDER_THREAD = ("Order `ORD-", "Which area is this for")
HANDOFF = ":handshake: Handoff from `ORD-"
OWNER = "U0927E76VLP"
# Owner-only agent rooms where the owner talks to the agent without tagging it (maLAW's #malaw-legal, 27 Oct 2026):
# any message of his there, top-level or in a thread, wakes the bot.
OWNER_ROOMS = {"C0CC98EV7BP"}
WATCHDOG_EVERY = 10 * 60
BILLING = "https://github.com/organizations/markapp-media/settings/billing"


def post(channel, text, auth):
    req = urllib.request.Request("https://slack.com/api/chat.postMessage", method="POST",
                                 data=json.dumps({"channel": channel, "text": text}).encode(),
                                 headers={"Authorization": f"Bearer {auth}", "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def watchdog(cut, slack):
    """Order-bot runs that GitHub never started at all (spending limit, billing, outage). The bot can't report
    these itself, so the owner gets a DM. Stateless: a run is reported by the check whose window holds its end."""
    gh = token("DISPATCH_TOKEN")
    runs = get(f"https://api.github.com/repos/{TARGET}/actions/workflows/orders.yml/runs?per_page=20", gh)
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
            notes = get(f"https://api.github.com/repos/{TARGET}/check-runs/{j['id']}/annotations", gh)
            reason = next((a["message"] for a in notes if a.get("message")), reason)
        bad.append(f"• <{r['html_url']}|run {r['run_number']}>: {reason[:200]}")
    if bad:
        # Owner order 27 Dec 2026 ("stop sending me these alerts") and team rule 4 (results only, never alerts):
        # stalled runs go to the run log only, never to Slack. The Chief of Staff watches the cap.
        print(f"::warning::GitHub did not start {len(bad)} order-bot run(s) (usually the Actions usage cap): "
              + "; ".join(b.split('|')[-1].split('>')[0] for b in bad[:5]))
    return len(bad)
BOT_IDS = {}


def bot_id(slack):
    if slack not in BOT_IDS:
        BOT_IDS[slack] = get("https://slack.com/api/auth.test", slack).get("user_id") or "?"
    return BOT_IDS[slack]


ALIASES = ("U0CBN2FBQ6T",)


def order_like(text, me):
    text = text or ""
    return f"<@{me}" in text or any(f"<@{a}" in text for a in ALIASES) or bool(ORDER_TEXT.search(text))


def wakes(m, me, channel):
    if channel in OWNER_ROOMS:
        return m.get("user") == OWNER and not m.get("bot_id") and m.get("subtype") in (None, "file_share", "thread_broadcast")
    if channel and channel.startswith("D"):
        return not m.get("bot_id") and m.get("subtype") in (None, "file_share")   # a person writing to an agent bot
    if HANDOFF in (m.get("text") or "") and m.get("bot_id"):
        return True     # one order handing work to another agent/repo (posted by MarkApp Orders)
    if m.get("user") == RELAY_BOT:
        return order_like(m.get("text"), me)
    if m.get("bot_id") or m.get("subtype") not in (None, "file_share", "thread_broadcast"):
        return False
    return (channel == ORDERS_CHANNEL or order_like(m.get("text"), me) or bool(m.get("files"))
            or bool(LEAK_HINT.search(m.get("text") or "")))


def thread_wakes(channel, ts, cut, slack, me):
    """A new reply counts when the thread is an order (the bot asked or acked in it) or the reply itself would."""
    q = urllib.parse.urlencode({"channel": channel, "ts": ts, "limit": 200})
    body = get(f"https://slack.com/api/conversations.replies?{q}", slack)
    msgs = body.get("messages", []) if body.get("ok") else []
    fresh = [m for m in msgs[1:] if float(m["ts"]) > cut]
    if any(k in (m.get("text") or "") for m in msgs for k in ORDER_THREAD):
        return any(not m.get("bot_id") or m.get("user") == RELAY_BOT for m in fresh)
    return any(wakes(m, me, channel if channel in OWNER_ROOMS else None) for m in fresh)


def extra_rooms(slack):
    """Other private channels MarkApp Orders is in (e.g. a room between Sotiris and Chris, which the bot treats as a
    C-level command room). Watched for tags/order lines only."""
    try:
        return [c for c in (agent_channels(slack) or []) if c not in CHANNELS and c.startswith(("C", "G"))
                and c not in IGNORED]
    except Exception as e:
        print(f"extra rooms lookup failed ({type(e).__name__})")
        return []


IGNORED = {"C0CB0G32T40", "C0ATTQ5718A"}   # private agenda rooms the bot never takes orders in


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


# #adstxt-crawler: a tag of the adstxt-crawler bot (top level or in a thread) starts that repo's orders run
# directly (Sotiris 4 Nov 2026: Giannis's finds waited hours while GitHub skipped the repo's own schedule).
ADSTXT_CHANNEL, ADSTXT_BOT = "C0C6PSH3WVB", "U0C6ZR34WJ0"
ADSTXT_ORDERS = "markapp-media/ads-txt-monitor/actions/workflows/orders.yml"


ADSTXT_ALIASES = ("U0C6ENRTSAK",)   # an older app named 'adstxtcrawler' that people tag by mistake (6 Nov 2026)
ADSTXT_ORDER = re.compile(r"(?i)^\W*(find|scan|crawl|fill|lookup)\b")


def for_adstxt(text):
    """Tags the adstxt-crawler bot (or its look-alike) anywhere, or tags nobody and starts with an order word."""
    text = text or ""
    if any(f"<@{u}" in text for u in (ADSTXT_BOT, *ADSTXT_ALIASES)):
        return True
    return "<@" not in text and bool(ADSTXT_ORDER.match(text))


def adstxt_tagged(cut, slack):
    q = urllib.parse.urlencode({"channel": ADSTXT_CHANNEL, "oldest": f"{time.time() - 7 * 86400:.0f}", "limit": 200})
    body = get(f"https://slack.com/api/conversations.history?{q}", slack)
    if not body.get("ok"):
        return False
    for m in body.get("messages", []):
        if float(m["ts"]) > cut and not m.get("bot_id") and for_adstxt(m.get("text")):
            return True
        if float(m.get("latest_reply", 0)) > cut:
            r = get("https://slack.com/api/conversations.replies?" + urllib.parse.urlencode(
                {"channel": ADSTXT_CHANNEL, "ts": m["ts"], "limit": 200}), slack)
            if any(float(x["ts"]) > cut and not x.get("bot_id") and for_adstxt(x.get("text"))
                   for x in (r.get("messages") or [])[1:]):
                return True
    return False


def wake_adstxt():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{ADSTXT_ORDERS}/dispatches", data=json.dumps({"ref": "main"}).encode(),
        headers={"Authorization": f"Bearer {token('DISPATCH_TOKEN')}", "Accept": "application/vnd.github+json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def wake():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{TARGET}/dispatches",
        data=json.dumps({"event_type": "slack"}).encode(),
        headers={"Authorization": f"Bearer {token('DISPATCH_TOKEN')}", "Accept": "application/vnd.github+json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def main():
    slack = token("SLACK_BOT_TOKEN")
    cut = since_last_run()
    stop = time.time() + WATCH_MINUTES * 60
    checks = woke = stalled = 0
    setup_asked = set()
    extra = extra_rooms(slack)
    wd_cut, wd_next = cut, 0
    g_cut, g_next = cut, 0
    while True:
        started = time.time()
        try:
            hits = (sum(1 for c in CHANNELS if active(c, cut, slack)) + agent_hits(cut, setup_asked)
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
        if started >= g_next:   # ads-txt-monitor early warnings (guards.py)
            guards.run(slack, token("DISPATCH_TOKEN"), wake_adstxt, g_cut)
            g_cut, g_next = started - 10, started + guards.GUARD_EVERY
        checks += 1
        if time.time() + CHECK_EVERY >= stop:
            break
        time.sleep(CHECK_EVERY)
    print("ok")


if __name__ == "__main__":
    main()
