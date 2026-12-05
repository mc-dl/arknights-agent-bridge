import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import pytest

from arkbridge.__main__ import main
from arkbridge.config import Config
from arkbridge.model import ModelClient, ModelConfig


def test_local_http_sends_image_chat_without_cloud_credentials(monkeypatch):
    # The test asserts that config-file values are used, so ambient ARK_LOCAL_MODEL_*
    # overrides (e.g. a developer pointing at a real SSH tunnel) must be cleared first.
    for name in ("ARK_LOCAL_MODEL_BASE_URL", "ARK_LOCAL_MODEL_ID", "ARK_LOCAL_MODEL_API_KEY_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    config = ModelConfig.from_provider(
        Config(local_base_url="http://local.example:8100/v1", local_model="arknights-vl"),
        "local",
    )
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}
    messages = [{"role": "user", "content": [image]}]
    with patch("arkbridge.model.build_opener") as build:
        opener = build.return_value
        opener.open.return_value.__enter__.return_value.read.return_value = (
            b'{"choices":[{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}'
        )
        assert ModelClient(config, allow_api=True).complete(messages, tools=[{"type": "function"}])["content"] == "ok"
        request = opener.open.call_args.args[0]
        assert request.full_url == "http://local.example:8100/v1/chat/completions"
        assert not request.has_header("Authorization")
        payload = json.loads(request.data)
        assert payload["model"] == "arknights-vl"
        assert payload["messages"] == messages
        assert "tools" not in payload


@pytest.mark.parametrize("provider_args, env_provider, expected", [
    (["--provider", "local"], "cloud", ("http://127.0.0.1:18100/v1", "arknights-vl", "", False)),
    ([], "local", ("http://127.0.0.1:18100/v1", "arknights-vl", "", False)),
    (["--provider", "local", "--model", "override", "--model-tools"], "cloud",
     ("http://127.0.0.1:18100/v1", "override", "", True)),
    ([], "cloud", ("https://cloud.example/v1", "cloud-model", "DEEPSEEK_API_KEY", True)),
])
def test_ask_provider_selection(tmp_path, monkeypatch, provider_args, env_provider, expected):
    monkeypatch.setenv("ARK_MODEL_PROVIDER", env_provider)
    monkeypatch.setenv("ARK_MODEL_BASE_URL", "https://cloud.example/v1")
    monkeypatch.setenv("ARK_MODEL_ID", "cloud-model")
    for name in ("ARK_MODEL_API_KEY_ENV", "ARK_LOCAL_MODEL_BASE_URL", "ARK_LOCAL_MODEL_ID",
                 "ARK_LOCAL_MODEL_API_KEY_ENV"):
        monkeypatch.delenv(name, raising=False)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({
        "local_base_url": "http://127.0.0.1:18100/v1",
        "local_model": "arknights-vl",
    }))
    with (patch("arkbridge.__main__.ModelClient") as client,
          patch("arkbridge.__main__.Agent") as agent,
          patch("arkbridge.__main__.save_trace", return_value="fixture.json"),
          contextlib.redirect_stdout(io.StringIO())):
        agent.return_value.run.return_value = {"status": "completed"}
        assert main(["--config", str(config_path), "ask", "fixture", "--allow-api", *provider_args]) == 0
        actual = client.call_args.args[0]
        assert (actual.base_url, actual.model_id, actual.api_key_env, actual.send_tools) == expected


@pytest.mark.parametrize("server_up", [True, False])
def test_doctor_model_catalog_is_read_only_and_advisory(tmp_path, monkeypatch, server_up):
    monkeypatch.setenv("ARK_LOCAL_MODEL_BASE_URL", "http://127.0.0.1:18100/v1")
    monkeypatch.setenv("ARK_LOCAL_MODEL_ID", "arknights-vl")
    monkeypatch.delenv("ARK_LOCAL_MODEL_API_KEY_ENV", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"adb_path": "missing.exe"}))
    out = io.StringIO()
    with (patch("arkbridge.model.build_opener") as build,
          patch("arkbridge.doctor.admission_report", return_value={}),
          contextlib.redirect_stdout(out)):
        opener = build.return_value
        if server_up:
            opener.open.return_value.__enter__.return_value.read.return_value = b'{"data":[{"id":"arknights-vl"}]}'
        else:
            opener.open.side_effect = URLError("private transport details")
        assert main(["--config", str(config_path), "doctor"]) == 0
        request = opener.open.call_args.args[0]
        assert request.get_method() == "GET"
        assert request.full_url == "http://127.0.0.1:18100/v1/models"
        assert not request.has_header("Authorization")
        assert opener.open.call_args.kwargs["timeout"] == 2.0
    result = json.loads(out.getvalue())
    assert result["api_called"] is False
    assert result["game_input_executed"] is False
    check = result["model"]["local"]
    assert check["reachable"] is server_up
    assert check["model_id"] == "arknights-vl"
    assert check["model_ids"] == (["arknights-vl"] if server_up else [])
    assert ("warning" in check) is not server_up
    assert "private transport details" not in out.getvalue()


def test_local_http_rejects_credentials_outside_loopback():
    config = ModelConfig(base_url="http://local.example/v1", api_key_env="FIXTURE_KEY", local_endpoint=True)
    with pytest.raises(ValueError, match="require no authentication"):
        ModelClient(config, allow_api=True).complete([])


def test_example_config_loads_as_optional_local_settings():
    config = Config.load(Path(__file__).resolve().parents[1] / "config.example.json")
    assert (config.local_base_url, config.local_model, config.local_api_key_env) == ("", "", "")
