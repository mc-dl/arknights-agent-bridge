# Arknights Hybrid Bridge Implementation Plan

> **For agentic workers:** Use subagent-driven development for the already delegated independent modules; integrate and verify in this session.

**Goal:** Deliver a usable Windows read-only bridge for DeepSeek, existing RAG, game data and BlueStacks observations.

**Architecture:** External projects stay in place. A standard-library Python dispatcher exposes seven bounded read-only tools. Device input methods remain outside the model tool registry; existing MAA admission requirements are reported rather than bypassed.

**Tech Stack:** Python 3.11+, unittest, SQLite FTS5, subprocess ADB, urllib chat completions.

**Spec:** external/arknights-dataset/docs/2026-11-06-hybrid-agent-design.md (approved by “继续执行目标”).

## Global Constraints

- No passwords or API keys in configuration, logs or datasets.
- No paid API calls during verification; CLI calls require `--allow-api`.
- Static facts are separate from account observations and completion evidence.
- BlueStacks uses Android guest screenshot pixels, never Windows desktop coordinates.
- No automatic game inputs, model deployment or live account resource use in this first phase.

### Task 1: Read-only knowledge and deterministic mastery planning

Files: `arkbridge/knowledge.py`, `tests/test_knowledge.py`; owner knowledge.

- [x] Write failing tests for exact IDs, read-only RAG, shared stock, recipe rounding, reservations and cycles.
- [x] Implement `Knowledge.search`, `lookup`, `plan_mastery` against the existing dataset.
- [x] Run `python -m unittest discover -s tests -p test_knowledge.py -v`.

### Task 2: Observations, controller ownership and evidence-backed state

Files: `arkbridge/device.py`, `arkbridge/state.py`, corresponding tests; owner local_corpus.

- [x] Write failing tests for PNG byte capture, coordinate bounds, exclusive lock, server game day, evidence and timestamp ordering.
- [x] Implement `Device.capture/tap/drag`, `ControllerLock`, `StateStore`; keep all input methods unexposed.
- [x] Run device/state tests with fake subprocess, without live inputs.

### Task 3: API protocol and bounded model loop

Files: `arkbridge/model.py`, `arkbridge/agent.py`, `tests/test_agent.py`, `docs/model-api.md`; owner training_tools.

- [x] Test explicit opt-in, local HTTP payload, preserved reasoning/tool history, disallowed shell, visual proposal coordinates.
- [x] Supply requested screenshots as image messages after tool results, test missing images and tool limits.
- [x] Run model/agent tests with offline clients and local HTTP only.

### Task 4: Configuration, tool dispatcher, MAA admission and CLI

Files: `arkbridge/config.py`, `bridge.py`, `maa.py`, `__main__.py`, `config.example.json`, `tests/test_bridge.py`; owner root.

- [x] Write tests asserting unknown tools/arguments are rejected, capture is locked, images are registered, source MAA cannot be marked ready without BlueStacks adaptation, configuration resolves relative paths.
- [x] Run `python -m unittest discover -s tests -p test_bridge.py -v` and confirm missing implementation failure.
- [x] Implement `Bridge.schemas/call/image_path`, read-only MAA report and CLI commands `doctor/tools/search/lookup/plan-mastery/observe/state/ask/demo`.
- [x] Run the full unittest suite and offline demo; verify a real search, exact plan and live capture if device is available.

### Task 5: User documentation and evidence

Files: `README.md`, `docs/verification-2026-11-06.json`, `.gitignore`, `pyproject.toml`.

- [x] Document copy-paste Windows commands, API env variables, remote optional vision endpoint and measured limitations.
- [x] Save real doctor/search/material plan/capture results without secrets. Inspect the screenshot if one was captured.
- [x] Review implementation and rerun tests after any fixes. Report implemented scope separately from future execution workflows.

Final verification: 68 tests passed on 2026-11-06; see docs/verification-2026-11-06.json. Finite MAA inventory/awards adapter added with preview default, global/local controller lease, isolated credential-free worker and before/after captures; real DLL execution remains unverified.
