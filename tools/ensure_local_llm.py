"""Start the configured SSH host's local model when the loopback catalog is down."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shlex
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def model_is_ready(port: int, model: str, timeout: float = 2.0) -> bool:
    url = f"http://127.0.0.1:{port}/v1/models"
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=timeout) as response:
            payload = response.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            return False
        entries = json.loads(payload)["data"]
        return isinstance(entries, list) and any(
            isinstance(entry, dict) and entry.get("id") == model for entry in entries
        )
    except HTTPError as error:
        error.close()
        return False
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return False


GPU_MEMORY_ERROR = re.compile(
    r"cuda out of memory|outofmemoryerror|no available memory for (?:the )?cache blocks"
    r"|free memory[^\n]*(?:less than|insufficient)|insufficient (?:free )?(?:gpu|cuda) memory"
    r"|(?:kv cache|cache blocks)[^\n]*(?:not enough|insufficient|cannot be allocated)",
    re.IGNORECASE,
)


def ensure(args: argparse.Namespace) -> tuple[int, str]:
    if model_is_ready(args.local_port, args.model):
        return 0, f"Local model ready: {args.model} (already running)."
    if not args.ssh_host:
        return 2, "Local model unavailable. Check the SSH tunnel and set --ssh-host or ARK_LOCAL_LLM_SSH_HOST."

    deadline = time.monotonic() + args.timeout
    # Leave a little time for SSH setup and for the server script to print failure logs.
    server_timeout = max(1, args.timeout - min(10, args.timeout // 4))
    remote = shlex.join([
        "env", f"PORT={args.service_port}", f"NAME={args.model}", f"TIMEOUT={server_timeout}",
        "bash", args.start_script,
    ])
    command = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
    ]
    if args.ssh_port is not None:
        command.extend(["-p", str(args.ssh_port)])
    command.extend(["--", args.ssh_host, remote])
    try:
        result = subprocess.run(
            command, capture_output=True, encoding="utf-8", errors="replace",
            timeout=args.timeout, check=False,
        )
    except FileNotFoundError:
        return 2, "OpenSSH client not found. Install ssh and start the local port forward."
    except subprocess.TimeoutExpired:
        if model_is_ready(args.local_port, args.model):
            return 0, f"Local model ready: {args.model}."
        return 3, "Service startup timed out over SSH. Check server startup status and logs."
    except OSError:
        return 2, "Could not run SSH. Check your OpenSSH installation and SSH configuration."

    if result.returncode == 255:
        return 2, "SSH connection failed. Check host, SSH port, key/agent, and host-key trust."
    if result.returncode:
        if GPU_MEMORY_ERROR.search(result.stdout + "\n" + result.stderr):
            return 4, "Insufficient GPU memory reported by the server. Retry when shared GPU memory is available."
        return 3, "Server failed to start the model. Check the remote script path and server startup logs."

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if model_is_ready(args.local_port, args.model, timeout=min(2.0, remaining)):
            return 0, f"Local model ready: {args.model}."
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(1.0, remaining))
    return 5, (
        f"Server reported ready but the local model is unreachable. Check the SSH tunnel "
        f"from 127.0.0.1:{args.local_port} to server port {args.service_port} and the model ID."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-host", default=os.environ.get("ARK_LOCAL_LLM_SSH_HOST", ""),
                        help="SSH host or alias (env: ARK_LOCAL_LLM_SSH_HOST)")
    parser.add_argument("--ssh-port", type=int, default=os.environ.get("ARK_LOCAL_LLM_SSH_PORT"),
                        help="SSH port (env: ARK_LOCAL_LLM_SSH_PORT, default: SSH config)")
    parser.add_argument("--start-script", default=os.environ.get("ARK_LOCAL_LLM_START_SCRIPT", "server/start_local_llm.sh"),
                        help="Remote path, absolute or relative to the SSH login directory")
    parser.add_argument("--local-port", type=int, default=18100)
    parser.add_argument("--service-port", type=int, default=8100)
    parser.add_argument("--model", default="arknights-vl")
    parser.add_argument("--timeout", type=int, default=240, help="Startup timeout in seconds (default: 240)")
    args = parser.parse_args(argv)
    if any(not 1 <= port <= 65535 for port in (args.ssh_port, args.local_port, args.service_port) if port is not None):
        parser.error("ports must be in 1..65535")
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    if args.ssh_host.startswith("-") or any(char.isspace() or ord(char) < 32 for char in args.ssh_host):
        parser.error("--ssh-host must be a single SSH host or alias")
    if not args.start_script or args.start_script.startswith("-"):
        parser.error("--start-script must be a remote script path")
    code, message = ensure(args)
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
