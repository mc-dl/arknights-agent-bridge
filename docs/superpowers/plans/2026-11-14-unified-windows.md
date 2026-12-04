# Windows unified entry implementation plan

Goal: reuse all four existing projects from one local Windows entry, preserving the source projects and existing game resource boundaries.

Architecture: arkbridge owns configuration, controller lease and reports; maa-arknights supplies its pinned PP-OCRv6 worker and existing finite MaaCore adapter; mastery supplies BlueStacks diagnostics and documented workflows; dataset supplies read-only RAG and exact tables. Full legacy daily V146 remains unavailable until its MuMu-specific lifecycle, missing private contracts and visual resources are ported and validated. Do not bypass those gates.

- [x] Inspect local processes, ADB, paths, source changes and existing tests.
- [x] Verify pinned OCR model fingerprints and worker startup.
- [x] Install bridge in a dedicated .venv with Windows runtime dependencies.
- [x] Add tested unified CLI, read-only integration smoke, isolated MaaCore connection probe and PowerShell entry.
- [x] Execute live screenshot/OCR/RAG/mastery diagnostics and MaaCore probe; save evidence.
- [x] Respect user steering: inventory execution deferred because user is manually operating and explicitly requested read-only checks. Existing execution adapter remains available with --execute.
- [x] Run bridge and dataset tests, document commands and actual limitations.
