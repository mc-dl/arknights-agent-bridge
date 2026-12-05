"""Explicitly opted-in OpenAI-compatible chat transport, without SDK dependencies."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener

from .config import Config


class ModelError(RuntimeError):
    """Sanitized provider/transport error; response bodies may contain secrets."""


USER_AGENT = 'arkbridge/0.3 (DeepSeek Harness game operator)'
_SESSION_ID = None


def _session_id() -> str:
    """Stable per-process conversation id (x-opencode-session/routing cache)."""
    global _SESSION_ID
    if _SESSION_ID is None:
        import uuid
        _SESSION_ID = 'arkbridge-' + uuid.uuid4().hex
    return _SESSION_ID


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not forward credentials or screenshot payloads to any redirected URL.
        return None


@dataclass
class ModelConfig:
    base_url: str = field(default_factory=lambda: os.environ.get('ARK_MODEL_BASE_URL', 'https://api.deepseek.com'))
    model_id: str = field(default_factory=lambda: os.environ.get('ARK_MODEL_ID', 'deepseek-flash'))
    api_key_env: str = 'DEEPSEEK_API_KEY'
    timeout: float = 60.0
    max_tokens: int = 2048
    temperature: float = 0.2
    local_endpoint: bool = False
    send_tools: bool = True

    @classmethod
    def from_provider(cls, config: Config, provider: str, *, base_url: str | None = None,
                      model_id: str | None = None, api_key_env: str | None = None,
                      send_tools: bool | None = None) -> ModelConfig:
        if provider == 'local':
            defaults = cls(
                base_url=os.environ.get('ARK_LOCAL_MODEL_BASE_URL') or config.local_base_url or 'http://127.0.0.1:18100/v1',
                model_id=os.environ.get('ARK_LOCAL_MODEL_ID') or config.local_model or 'arknights-vl',
                api_key_env=os.environ.get('ARK_LOCAL_MODEL_API_KEY_ENV', config.local_api_key_env),
                local_endpoint=True,
                send_tools=False,
            )
        elif provider == 'cloud':
            defaults = cls(api_key_env=os.environ.get('ARK_MODEL_API_KEY_ENV', 'DEEPSEEK_API_KEY'))
        else:
            raise ValueError('Model provider must be cloud or local')
        if base_url is not None:
            defaults.base_url = base_url
        if model_id is not None:
            defaults.model_id = model_id
        if api_key_env is not None:
            defaults.api_key_env = api_key_env
        if send_tools is not None:
            defaults.send_tools = send_tools
        return defaults

    def _request_headers(self) -> dict:
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise ValueError('base_url must be an HTTP(S) endpoint without credentials, query or fragment')
        loopback = parsed.hostname in ('localhost', '127.0.0.1', '::1')
        if parsed.scheme == 'http' and not loopback:
            if not self.local_endpoint:
                raise ValueError('Remote model endpoints require HTTPS')
            if self.api_key_env:
                raise ValueError('Non-loopback HTTP local endpoints require no authentication')
        headers = {'Accept': 'application/json', 'User-Agent': USER_AGENT}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env, '')
            if key:
                headers['Authorization'] = 'Bearer ' + key
            elif self.local_endpoint or not loopback:
                raise ModelError(f'Missing model credential environment variable: {self.api_key_env}')
        return headers

    def _opener(self):
        if self.local_endpoint:
            return build_opener(ProxyHandler({}), _NoRedirect())
        return build_opener(_NoRedirect())

    def _endpoint(self, resource: str) -> str:
        base_url = self.base_url.rstrip('/').removesuffix('/chat/completions')
        return f'{base_url}/{resource}'


def probe_local_models(config: ModelConfig) -> dict:
    """Read the model catalog without issuing chat requests or returning response errors."""
    result = {'reachable': False, 'model_id': config.model_id, 'model_ids': []}
    try:
        headers = config._request_headers()
        request = Request(config._endpoint('models'), headers=headers, method='GET')
        with config._opener().open(request, timeout=2.0) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('Model catalog exceeded limit')
        data = json.loads(raw)['data']
        if not isinstance(data, list):
            raise ValueError('Invalid model catalog')
        models = [entry['id'] for entry in data]
        if any(not isinstance(model, str) or not model for model in models):
            raise ValueError('Invalid model ID')
    except (ModelError, HTTPException, OSError, ValueError, TypeError, KeyError):
        result['warning'] = 'Local model catalog unavailable; check endpoint, credentials or SSH tunnel.'
    else:
        result.update(reachable=True, model_ids=models)
        if config.model_id not in models:
            result['warning'] = 'Configured model ID was not advertised by the local endpoint.'
    return result


def image_content(path: str | Path) -> dict:
    path = Path(path)
    payload = path.read_bytes()
    if len(payload) > 20 * 1024 * 1024:
        raise ValueError('Image exceeds 20 MiB request limit')
    mime = mimetypes.guess_type(path.name)[0]
    if mime not in ('image/png', 'image/jpeg', 'image/webp', 'image/gif'):
        raise ValueError('Unsupported image format')
    return {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(payload).decode('ascii')}}


class ModelClient:
    def __init__(self, config: ModelConfig | None = None, *, allow_api: bool = False):
        self.config = config or ModelConfig()
        self.allow_api = allow_api
        self.last_response_metadata = {}

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        self.last_response_metadata = {}
        if not self.allow_api:
            raise PermissionError('Model requests require explicit allow_api=True / CLI --allow-api')
        cfg = self.config
        headers = cfg._request_headers()
        headers.update({'Content-Type': 'application/json', 'x-opencode-session': _session_id()})
        payload = {'model': cfg.model_id, 'messages': messages,
                   'max_tokens': cfg.max_tokens, 'temperature': cfg.temperature, 'stream': False}
        if tools and cfg.send_tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        request = Request(cfg._endpoint('chat/completions'), data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                          headers=headers, method='POST')
        try:
            with cfg._opener().open(request, timeout=cfg.timeout) as response:
                raw = response.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                raise ModelError('Provider response exceeded limit')
            result = json.loads(raw)
            choice = result['choices'][0]
            message = choice['message']
            if not isinstance(message, dict) or message.get('role', 'assistant') != 'assistant':
                raise ValueError('Invalid assistant message')
            self.last_response_metadata = {'finish_reason': choice.get('finish_reason')}
            return message
        except HTTPError as exc:
            raise ModelError(f'Model HTTP request failed (status {exc.code}); provider body omitted') from None
        except (URLError, TimeoutError, OSError):
            raise ModelError('Model connection failed; transport details omitted') from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise ModelError('Provider returned an invalid chat-completions response') from None


# Explicit name for callers configuring a separate local or remote vision endpoint.
OpenAICompatibleClient = ModelClient
