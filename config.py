"""Runtime identifiers for the public watcher.

Channel IDs, user IDs, and private repository names are required at runtime and
must not live in this public repository. Supply them as the WATCH_CONFIG secret
(JSON object). Individual environment variables with the same keys in
UPPER_SNAKE_CASE are accepted as a fallback for local tests.
"""
import json
import os
from dataclasses import dataclass


REQUIRED = (
    "channels",
    "orders_channel",
    "relay_bot",
    "owner",
    "orders_repo",
    "adstxt_channel",
    "adstxt_bot",
    "adstxt_repo",
)
OPTIONAL_LISTS = ("owner_rooms", "aliases", "ignored", "adstxt_aliases")

_ENV = {
    "channels": "WATCH_CHANNELS",
    "orders_channel": "ORDERS_CHANNEL",
    "relay_bot": "RELAY_BOT_ID",
    "owner": "OWNER_SLACK_ID",
    "orders_repo": "ORDERS_REPO",
    "adstxt_channel": "ADSTXT_CHANNEL",
    "adstxt_bot": "ADSTXT_BOT_ID",
    "adstxt_repo": "ADSTXT_REPO",
    "owner_rooms": "OWNER_ROOMS",
    "aliases": "BOT_ALIASES",
    "ignored": "IGNORED_CHANNELS",
    "adstxt_aliases": "ADSTXT_ALIASES",
}

_cached = None


class ConfigError(RuntimeError):
    """Raised when required runtime identifiers are missing or invalid."""


@dataclass(frozen=True)
class WatchConfig:
    channels: tuple
    orders_channel: str
    relay_bot: str
    owner: str
    orders_repo: str
    adstxt_channel: str
    adstxt_bot: str
    adstxt_repo: str
    owner_rooms: frozenset
    aliases: tuple
    ignored: frozenset
    adstxt_aliases: tuple

    @property
    def adstxt_orders_workflow(self):
        return f"{self.adstxt_repo}/actions/workflows/orders.yml"


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def _as_str(value):
    return str(value).strip() if value is not None else ""


def _from_env():
    data = {}
    blob = os.environ.get("WATCH_CONFIG", "").strip().lstrip("\ufeff")
    if blob:
        try:
            parsed = json.loads(blob)
        except json.JSONDecodeError as e:
            raise ConfigError("WATCH_CONFIG is not valid JSON") from e
        if not isinstance(parsed, dict):
            raise ConfigError("WATCH_CONFIG must be a JSON object")
        data.update(parsed)
    for key, env_name in _ENV.items():
        if key not in data or data[key] in (None, "", []):
            raw = os.environ.get(env_name, "").strip()
            if raw:
                data[key] = raw
    return data


def load():
    data = _from_env()
    channels = tuple(_as_list(data.get("channels")))
    missing = [k for k in REQUIRED if k != "channels" and not _as_str(data.get(k))]
    if not channels:
        missing.insert(0, "channels")
    if missing:
        raise ConfigError("missing watch config: " + ",".join(missing))
    return WatchConfig(
        channels=channels,
        orders_channel=_as_str(data.get("orders_channel")),
        relay_bot=_as_str(data.get("relay_bot")),
        owner=_as_str(data.get("owner")),
        orders_repo=_as_str(data.get("orders_repo")),
        adstxt_channel=_as_str(data.get("adstxt_channel")),
        adstxt_bot=_as_str(data.get("adstxt_bot")),
        adstxt_repo=_as_str(data.get("adstxt_repo")),
        owner_rooms=frozenset(_as_list(data.get("owner_rooms"))),
        aliases=tuple(_as_list(data.get("aliases"))),
        ignored=frozenset(_as_list(data.get("ignored"))),
        adstxt_aliases=tuple(_as_list(data.get("adstxt_aliases"))),
    )


def get():
    global _cached
    if _cached is None:
        _cached = load()
    return _cached


def reset():
    global _cached
    _cached = None
