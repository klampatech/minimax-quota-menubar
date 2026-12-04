"""Config: the proxy as a quota source."""

from __future__ import annotations

import json

from mmquota.config import Config


def test_config_supports_the_proxy_source(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "source": "proxy",
                "proxy_url": "http://127.0.0.1:8789",
                "key_labels": ["bucket-a", "bucket-b"],
            }
        )
    )

    config = Config.load(path)

    assert config.source == "proxy"
    assert config.proxy_url == "http://127.0.0.1:8789"
    assert config.key_labels == ("bucket-a", "bucket-b")


def test_config_defaults_to_the_direct_api_source(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_keys": [{"label": "a", "api_key": "sk-a"}]}))

    config = Config.load(path)

    assert config.source == "api"


def test_config_defaults_to_the_local_proxy_when_asked(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"source": "proxy"}))

    config = Config.load(path)

    assert config.proxy_url == "http://127.0.0.1:8789"
