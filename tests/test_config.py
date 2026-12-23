import json
from pathlib import Path

import pytest

import config

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_GLOBS = ("*.py", "*.yml", "*.yaml", "*.md", "*.txt")
SLACK_ID = __import__("re").compile(r"\b[CU][A-Z0-9]{8,}\b")
PRIVATE_NAMES = (
    "markapp-remote-orders",
    "ads-txt-monitor",
    "Sotiris",
    "Giannis",
    "#adstxt-crawler",
    "#project-design",
    "#malaw-legal",
)


def test_load_from_watch_config(watch_config):
    cfg = config.get()
    assert cfg.orders_channel == watch_config["orders_channel"]
    assert cfg.adstxt_orders_workflow == "example/ads-txt/actions/workflows/orders.yml"
    assert "CORDERS001" in cfg.channels


def test_missing_config_raises(monkeypatch):
    monkeypatch.delenv("WATCH_CONFIG", raising=False)
    for name in config._ENV.values():
        monkeypatch.delenv(name, raising=False)
    config.reset()
    with pytest.raises(config.ConfigError, match="missing watch config"):
        config.load()


def test_invalid_json_raises(monkeypatch):
    monkeypatch.setenv("WATCH_CONFIG", "{not json")
    config.reset()
    with pytest.raises(config.ConfigError, match="not valid JSON"):
        config.load()


def test_env_fallback_without_json(monkeypatch, watch_config):
    monkeypatch.delenv("WATCH_CONFIG", raising=False)
    monkeypatch.setenv("WATCH_CHANNELS", ",".join(watch_config["channels"]))
    monkeypatch.setenv("ORDERS_CHANNEL", watch_config["orders_channel"])
    monkeypatch.setenv("RELAY_BOT_ID", watch_config["relay_bot"])
    monkeypatch.setenv("OWNER_SLACK_ID", watch_config["owner"])
    monkeypatch.setenv("ORDERS_REPO", watch_config["orders_repo"])
    monkeypatch.setenv("ADSTXT_CHANNEL", watch_config["adstxt_channel"])
    monkeypatch.setenv("ADSTXT_BOT_ID", watch_config["adstxt_bot"])
    monkeypatch.setenv("ADSTXT_REPO", watch_config["adstxt_repo"])
    config.reset()
    cfg = config.load()
    assert cfg.owner == watch_config["owner"]


def test_public_files_do_not_embed_runtime_ids():
    hits = []
    for pattern in PUBLIC_GLOBS:
        for path in ROOT.rglob(pattern):
            if "tests" in path.parts or path.name.startswith("."):
                continue
            if any(part.startswith(".") for part in path.parts if part not in (".github",)):
                continue
            text = path.read_text()
            if SLACK_ID.search(text):
                hits.append(f"{path.relative_to(ROOT)}: slack id")
            for name in PRIVATE_NAMES:
                if name in text:
                    hits.append(f"{path.relative_to(ROOT)}: {name}")
    assert hits == []
