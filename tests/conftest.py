import json

import pytest

import config

FAKE_CONFIG = {
    "channels": ["CORDERS001", "COTHER0001"],
    "orders_channel": "CORDERS001",
    "relay_bot": "URELAY0001",
    "owner": "UOWNER0001",
    "orders_repo": "example/orders",
    "adstxt_channel": "CADSTXT001",
    "adstxt_bot": "UADSTXT001",
    "adstxt_repo": "example/ads-txt",
    "owner_rooms": ["COWNROOM01"],
    "aliases": ["UALIAS0001"],
    "ignored": ["CIGNORE001"],
    "adstxt_aliases": ["UALIASAD01"],
}


@pytest.fixture(autouse=True)
def watch_config(monkeypatch):
    monkeypatch.setenv("WATCH_CONFIG", json.dumps(FAKE_CONFIG))
    config.reset()
    yield FAKE_CONFIG
    config.reset()
