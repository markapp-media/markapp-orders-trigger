import calendar
import time

import config
import guards


def t(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M"))


def run_at(s):
    return {"created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t(s)))}


def test_the_crawl_is_never_started_by_the_guard():   # on request only since 13 Nov 2026
    assert "adstxt.yml" not in guards.missed(lambda wf: [], t("2026-11-04 03:31"))


def test_weekly_jobs_only_on_their_day():
    none = lambda wf: []   # noqa: E731
    assert "ssp-db.yml" in guards.missed(none, t("2026-11-03 23:40"))              # Tuesday night
    assert "ssp-db.yml" not in guards.missed(none, t("2026-11-04 23:40"))          # Wednesday night
    assert "store-sweep.yml" in guards.missed(none, t("2026-11-08 10:00"))         # Sunday


def test_missed_when_a_run_already_started():
    now = t("2026-11-03 23:40")
    recent = [run_at("2026-11-03 22:00")]
    assert "ssp-db.yml" not in guards.missed(lambda wf: recent, now)


def test_unanswered_tags(monkeypatch):
    now = t("2026-11-04 12:00")
    bot = config.get().adstxt_bot
    tag = f"<@{bot}>"
    hist = {"ok": True, "messages": [
        {"ts": str(now - 600), "user": "U1", "text": f"{tag} find a.com, 1"},                       # no answer
        {"ts": str(now - 900), "user": "U1", "text": f"{tag} find b.com, 2", "reply_count": 1,
         "latest_reply": str(now - 800)},                                                           # answered
        {"ts": str(now - 60), "user": "U1", "text": f"{tag} find c.com, 3"},                        # too fresh
    ]}
    replies = {"ok": True, "messages": [hist["messages"][1], {"ts": str(now - 800), "user": bot, "text": "ok"}]}
    monkeypatch.setattr(guards, "_slack", lambda m, s, **p: hist if m == "conversations.history" else replies)
    late = guards.unanswered("x", now)
    assert [round(a) for a, _, _ in late] == [600]


def test_order_words_and_alias_tags_count():
    alias = config.get().adstxt_aliases[0]
    assert guards.for_bot(f"<@{alias}> find\na.com, 1, RESELLER")
    assert guards.for_bot("find\nexample.com, C-1035, RESELLER")
    assert not guards.for_bot("den ton ekanes tag") and not guards.for_bot("<@UOTHER0001> find it")
