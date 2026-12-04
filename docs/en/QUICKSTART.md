# Arknights Agent Bridge — quick start (EN)

Windows 10/11 x64, Python 3.12, LDPlayer 9 or BlueStacks 5, MAA (MaaCore).

## 1. Install

```powershell
git clone https://github.com/mc-dl/arknights-agent-bridge
cd arknights-agent-bridge
python -m venv .venv312
.\.venv312\Scripts\pip install -r requirements-windows.lock.txt
copy config.example.json config.local.json   # adb_path / serial / maa_install_dir
```

## 2. Verify (read-only)

```powershell
python ark.py doctor
python ark.py tasks list
python ark.py tasks describe copilot-run
```

## 3. Plan -> run -> evidence

```powershell
python ark.py tasks plan copilot-run --params '@params.json'
python ark.py tasks run  copilot-run --params '@params.json' --execute --confirm-sanity
python ark.py tasks show --run data/runs/<id>
python ark.py tasks resume --run data/runs/<id> --check-only
python ark.py tasks finish --run data/runs/<id> --note "done"
```

`tasks plan` returns `impact` (touches_device / starts_maa / consumes_sanity /
requires_authorization). Tasks that may spend sanity require `--confirm-sanity`
(or MCP `confirm_sanity: true`).

## 4. MCP

```powershell
python -m arkbridge.mcp        # stdio JSON-RPC, 12 tools
python tools/mcp_demo.py       # self-check demo
```

## 5. Skill package

`dist/arknights-agent-bridge-skill-0.1.0.zip` contains SKILL.md, references and
templates; see `skill/SKILL.md`.

Full docs: `docs/agent-integration.md`, `docs/ldplayer-setup.md`,
`skill/references/task-contracts.md`.
