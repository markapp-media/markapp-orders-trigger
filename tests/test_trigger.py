import calendar
import time
import urllib.error

import config
import trigger


def test_token_strips_bom_and_whitespace(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "\ufeff  xoxb-test  ")
    assert trigger.token("SLACK_BOT_TOKEN") == "xoxb-test"


def test_order_like_matches_bot_alias_and_order_lines():
    me = "UBOT000001"
    alias = config.get().aliases[0]
    assert trigger.order_like(f"please <@{me}> look", me)
    assert trigger.order_like(f"<@{alias}> ping", me)
    assert trigger.order_like("repo: example/app", me)
    assert trigger.order_like("dsp: 123", me)
    assert trigger.order_like("creative: banner", me)
    assert trigger.order_like("Requested by <@U123>", me)
    assert not trigger.order_like("hello there", me)


def test_wakes_on_orders_channel_and_owner_room():
    cfg = config.get()
    me = "UBOT000001"
    human = {"user": "UHUMAN001", "text": "hello", "subtype": None}
    assert trigger.wakes(human, me, cfg.orders_channel)
    owner_msg = {"user": cfg.owner, "text": "status?", "subtype": None}
    assert trigger.wakes(owner_msg, me, next(iter(cfg.owner_rooms)))
    other = {"user": "UHUMAN001", "text": "status?", "subtype": None}
    assert not trigger.wakes(other, me, next(iter(cfg.owner_rooms)))


def test_wakes_ignores_unrelated_bot_posts():
    me = "UBOT000001"
    bot_msg = {"bot_id": "B1", "user": "UOTHERBOT", "text": "noise", "subtype": None}
    assert not trigger.wakes(bot_msg, me, "COTHER0001")


def test_relay_bot_wakes_only_on_order_like_text():
    cfg = config.get()
    me = "UBOT000001"
    relay_order = {"user": cfg.relay_bot, "text": "repo: example/app", "bot_id": "B2"}
    relay_chat = {"user": cfg.relay_bot, "text": "standup notes", "bot_id": "B2"}
    assert trigger.wakes(relay_order, me, "COTHER0001")
    assert not trigger.wakes(relay_chat, me, "COTHER0001")


def test_for_adstxt_alias_and_order_words():
    cfg = config.get()
    assert trigger.for_adstxt(f"<@{cfg.adstxt_bot}> find a.com")
    assert trigger.for_adstxt(f"<@{cfg.adstxt_aliases[0]}>")
    assert trigger.for_adstxt("scan example.com")
    assert not trigger.for_adstxt("<@UOTHER0001> find a.com")
    assert not trigger.for_adstxt("please look at this")


def test_since_last_run_uses_previous_success(monkeypatch):
    started = "2026-12-23T01:00:00Z"
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/trigger")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_test")
    monkeypatch.setattr(trigger, "get", lambda url, auth: {"workflow_runs": [{"run_started_at": started}]})
    expected = calendar.timegm(time.strptime(started, "%Y-%m-%dT%H:%M:%SZ")) - 60
    assert trigger.since_last_run() == expected


def test_since_last_run_falls_back_on_error(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/trigger")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_test")

    def boom(url, auth):
        raise urllib.error.URLError("nope")

    monkeypatch.setattr(trigger, "get", boom)
    before = time.time() - trigger.DEFAULT_WINDOW
    got = trigger.since_last_run()
    after = time.time() - trigger.DEFAULT_WINDOW
    assert before - 1 <= got <= after + 1


def test_billing_url_uses_repository_owner(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/trigger")
    assert trigger.billing_url() == "https://github.com/organizations/example/settings/billing"
