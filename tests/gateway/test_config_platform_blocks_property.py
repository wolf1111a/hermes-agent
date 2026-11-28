"""Property: a saved platform block reads the same outside the gateway as the gateway loads it.

Cron's home-channel reader (``cron.scheduler_delivery_unloaded._saved_home_channel``, also behind the
left-core migrator's ``_merged_platform_block``) reads ``gateway.config_loader.platform_blocks``, the one
normalized view. The corpus draws config.yaml platform sections with the platform's name in mixed case,
its bundled and core-era manifest aliases, duplicate lower/upper keys across ``platforms``,
``gateway.platforms``, ``gateway.<name>`` and a top-level ``<name>:`` block, ``enabled`` on or off and
malformed ``extra`` values, and asserts that the reader's home channel equals ``load_gateway_config()``'s.
A counterexample a reviewer finds joins ``_variants`` / ``_block``.
"""

from __future__ import annotations

import random

import pytest

_CASES = 80
_PLATFORMS = ("telegram", "irc")


def _aliases(name: str) -> list[str]:
    from gateway.config import Platform
    from hermes_cli.left_core_migration import LEFT_CORE
    bundled = [alias for alias, target in Platform._scan_bundled_plugin_platforms()[1].items() if target == name]
    return bundled + [n for f in LEFT_CORE if f.platform == name for n in f.plugin_names]


def _variants(name: str) -> list[str]:
    return [name, name.title(), name.upper(), *_aliases(name), *(a.upper() for a in _aliases(name))]


def _block(rng: random.Random, name: str, i: int) -> dict:
    block: dict = {}
    if rng.random() < 0.6:
        block["home_channel"] = {"platform": name, "chat_id": f"chat-{i}-{rng.randint(0, 99)}", "name": "Home",
                                 **({"thread_id": str(rng.randint(1, 9))} if rng.random() < 0.4 else {})}
    if rng.random() < 0.5:
        block["enabled"] = rng.random() < 0.5
    if rng.random() < 0.3:
        block["extra"] = rng.choice([{}, {"reply_prefix": "x"}, None, "oops"])
    if rng.random() < 0.2:
        block["reply_prefix"] = "y"
    return block


def _config(rng: random.Random, name: str, i: int) -> dict:
    config: dict = {}
    for _ in range(rng.randint(1, 4)):
        where = rng.choice(["platforms", "gateway.platforms", "gateway.<name>", "root"])
        key = rng.choice(_variants(name))
        if where == "platforms":
            config.setdefault("platforms", {})[key] = _block(rng, name, i)
        elif where == "gateway.platforms":
            config.setdefault("gateway", {}).setdefault("platforms", {})[key] = _block(rng, name, i)
        elif where == "gateway.<name>":
            config.setdefault("gateway", {})[key] = _block(rng, name, i)
        else:
            config[rng.choice([name, name, name.title()])] = _block(rng, name, i)
    return config


def _gateway_home(name: str):
    from gateway.config import Platform, load_gateway_config
    platform = load_gateway_config().platforms.get(Platform(name))
    home = platform.home_channel if platform is not None else None
    return (str(home.chat_id), home.thread_id or None) if home is not None and home.chat_id else None


def _cron_home(name: str):
    from cron.scheduler_delivery_unloaded import _saved_home_channel
    home = _saved_home_channel(name)
    return (str(home["chat_id"]), str(home.get("thread_id") or "") or None) if home else None


@pytest.mark.parametrize("name", _PLATFORMS)
def test_cron_reads_the_home_channel_the_gateway_loads(tmp_path, monkeypatch, name):
    import os
    import hermes_yaml as yaml
    for env in [k for k in os.environ if k.startswith(name.upper())]:
        monkeypatch.delenv(env)
    rng = random.Random(f"platform-blocks-{name}")
    failures = []
    known = [  # review counterexamples: a mixed-case key's old home beside a lower-case disable
        {"platforms": {name.title(): {"home_channel": {"platform": name, "chat_id": "old", "name": "Home"}}},
         name: {"enabled": False}},
        {"platforms": {name.upper(): {"home_channel": {"platform": name, "chat_id": "upper", "name": "Home"}},
                       name: {"enabled": True}}},
    ]
    for i in range(_CASES):
        home = tmp_path / f"case{i}"
        home.mkdir()
        config = known[i] if i < len(known) else _config(rng, name, i)
        (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        monkeypatch.setenv("HERMES_HOME", str(home))
        gateway, cron = _gateway_home(name), _cron_home(name)
        if gateway != cron:
            failures.append((i, config, gateway, cron))
    assert not failures, failures[:2]
