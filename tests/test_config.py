"""Config loading: file, environment, keychain and precedence."""

from __future__ import annotations

import json

import pytest

from mmquota.config import Config, ConfigError
from mmquota.thresholds import DEFAULT_THRESHOLDS


def test_config_reads_keys_from_a_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "api_keys": [
                    {"label": "bucket-a", "api_key": "sk-a"},
                    {"label": "bucket-b", "api_key": "sk-b"},
                ]
            }
        )
    )

    config = Config.load(path)

    assert [k.label for k in config.keys] == ["bucket-a", "bucket-b"]
    assert config.keys[0].api_key == "sk-a"


def test_config_reads_thresholds_and_interval(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "api_keys": [{"label": "a", "api_key": "sk-a"}],
                "thresholds": [50, 20, 5],
                "interval_seconds": 30,
            }
        )
    )

    config = Config.load(path)

    assert config.thresholds == (50, 20, 5)
    assert config.interval_seconds == 30


def test_config_falls_back_to_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MINIMAX_API_KEY", "sk-env-a")
    monkeypatch.setenv("MINIMAX_API_KEY_2", "sk-env-b")

    config = Config.load(tmp_path / "missing.json")

    assert [k.label for k in config.keys] == ["bucket-a", "bucket-b"]
    assert config.keys[1].api_key == "sk-env-b"


def test_config_prefers_the_file_over_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MINIMAX_API_KEY", "sk-env-a")
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"api_keys": [{"label": "from-file", "api_key": "sk-file"}]})
    )

    config = Config.load(path)

    assert config.keys[0].label == "from-file"


def test_config_uses_default_thresholds_when_absent(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_keys": [{"label": "a", "api_key": "sk-a"}]}))

    config = Config.load(path)

    assert config.thresholds == DEFAULT_THRESHOLDS


def test_config_clamps_a_too_short_interval(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "api_keys": [{"label": "a", "api_key": "sk-a"}],
                "interval_seconds": 1,
            }
        )
    )

    config = Config.load(path)

    assert config.interval_seconds == 15


def test_config_rejects_malformed_json(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json")

    with pytest.raises(ConfigError):
        Config.load(path)


def test_key_from_keychain_is_resolved(monkeypatch):
    from mmquota import config as config_module

    monkeypatch.setattr(
        config_module, "keychain_read", lambda service, account: "sk-from-keychain"
    )
    key = config_module.KeyConfig(
        label="bucket-a", keychain_service="minimax-quota"
    )

    assert key.resolve() == "sk-from-keychain"


def test_key_without_a_source_resolves_to_none():
    from mmquota.config import KeyConfig

    assert KeyConfig(label="bucket-a").resolve() is None
