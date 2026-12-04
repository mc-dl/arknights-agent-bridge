"""Explicitly opted-in OpenAI-compatible chat transport, without SDK dependencies."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener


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
        parsed = urlparse(cfg.base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('base_url must be an HTTP(S) endpoint without credentials, query or fragment')
        local = parsed.hostname in ('localhost', '127.0.0.1', '::1')
        if parsed.scheme != 'https' and not local:
            raise ValueError('Remote model endpoints require HTTPS')
        key = os.environ.get(cfg.api_key_env, '')
        if not key and not local:
            raise ModelError(f'Missing model credential environment variable: {cfg.api_key_env}')
        payload = {'model': cfg.model_id, 'messages': messages,
                   'max_tokens': cfg.max_tokens, 'temperature': cfg.temperature, 'stream': False}
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json',
                   'User-Agent': USER_AGENT, 'x-opencode-session': _session_id()}
        if key:
            headers['Authorization'] = 'Bearer ' + key
        url = cfg.base_url.rstrip('/')
        if not url.endswith('/chat/completions'):
            url += '/chat/completions'
        request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), headers=headers, method='POST')
        try:
            with build_opener(_NoRedirect()).open(request, timeout=cfg.timeout) as response:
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
