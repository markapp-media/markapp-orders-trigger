from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIGGER = (ROOT / ".github/workflows/trigger.yml").read_text()
KEEPALIVE = (ROOT / ".github/workflows/keep-alive.yml").read_text()
TESTS = (ROOT / ".github/workflows/tests.yml").read_text()
CHECKOUT_SHA = "actions/checkout@11d5960a326750d5838078e36cf38b85af677262"


def test_trigger_token_is_least_privilege():
    assert "contents: read" in TRIGGER
    assert "actions: write" in TRIGGER
    assert "contents: write" not in TRIGGER
    assert "WATCH_CONFIG" in TRIGGER


def test_keep_alive_is_independent_of_trigger_concurrency():
    assert "group: trigger" in TRIGGER
    assert "group: keep-alive" in KEEPALIVE
    assert "contents: write" in KEEPALIVE
    assert "keep-alive.yml" in TRIGGER


def test_actions_are_pinned_to_commit_shas():
    for text in (TRIGGER, KEEPALIVE, TESTS):
        assert CHECKOUT_SHA in text
        assert "actions/checkout@v" not in text


def test_ci_runs_pytest():
    assert "pytest" in TESTS
    assert "contents: read" in TESTS
