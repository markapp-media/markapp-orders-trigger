import trigger


def test_watchdog_never_posts_to_slack(monkeypatch, capsys):
    run = {"status": "completed", "conclusion": "failure", "updated_at": "2026-12-27T13:00:00Z",
           "jobs_url": "J", "html_url": "U", "run_number": 955}

    def fake_get(url, auth):
        if "runs?" in url:
            return {"workflow_runs": [run]}
        if url.startswith("J"):
            return {"jobs": [{"id": 1, "steps": []}]}
        return [{"message": "usage cap"}]

    posts = []
    monkeypatch.setattr(trigger, "token", lambda name: "x")
    monkeypatch.setattr(trigger, "get", fake_get)
    monkeypatch.setattr(trigger, "post", lambda *a, **k: posts.append(a))
    assert trigger.watchdog(0, "slack") == 1
    assert posts == []
    assert "run 955" in capsys.readouterr().out
