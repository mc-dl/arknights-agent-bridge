# Agent 集成说明：Tool / Task / Skill / MCP

本仓库按 agent 生态的常见分层组织，方便任何 AI Agent（含 DSH、Claude Code、
Cursor 等）直接接入。

## 0. 图示

![五层架构](assets/diagrams/architecture.png)
![Copilot 执行时序](assets/diagrams/sequence.png)
![宣传海报](assets/diagrams/poster.png)

## 1. 分层

```
Agent（模型 + 循环 + 决策）
  └─ Skill（skill/SKILL.md：流程、边界、契约）
       └─ Task（arkbridge/tasks.py：目标 + 参数 + 运行账本）
            └─ Tool（arkbridge/*：ADB/模板/OCR/MaaCore）
                 └─ 环境（模拟器 / 游戏 / MAA）
```

- **Tool 层**：`python -m arkbridge doctor|observe|identify-screen|maa-run|tap-verified|...`
- **Task 层**：`python ark.py tasks list|describe|plan|run|resume|finish|runs`
- **Skill 层**：`skill/SKILL.md` + `skill/references/*` + `skill/templates/*`
- **MCP 层**：`python -m arkbridge.mcp`（stdio JSON-RPC，tools/list + tools/call）

## 1.1 Skill 包（ZIP）

```powershell
python tools/validate_skill.py          # 结构校验
python tools/package_skill.py           # 生成 dist/arknights-agent-bridge-skill-0.1.0.zip
```

ZIP 内容：`SKILL.md` + `references/` + `templates/` + `config.example.json`，可直接交给其他 Agent。

## 2. 给 Agent 的最短路径

```powershell
python ark.py tasks list                     # 看见能力
python ark.py tasks describe copilot-run     # 看见契约
python ark.py tasks plan copilot-run --params '@p.json'   # 预览（不执行）
python ark.py tasks run  copilot-run --params '@p.json' --execute
python ark.py tasks resume --run data/runs/<id>                 # 默认只检查
python ark.py tasks resume --run data/runs/<id> --execute --confirm-sanity  # 真续跑
python ark.py tasks finish --run data/runs/<id> --note "done"
```

`plan --preflight` 会额外检查 ADB 连接、MAA GUI 占用与 MaaCore 文件；
`plan` 会创建 run 目录并返回 `argv` 与 `impact`（是否操作设备/启动 MAA/消耗理智/需要授权）；
`run --preflight --execute` 会先跑环境预检，未通过则以 `aborted` 结束并给出 `hint`；
`run --execute` 才真正启动子进程。
JSON 输出，失败时 `{"error": "...", "detail": "..."}`。

## 2.1 MCP 演示脚本

```powershell
python tools/mcp_demo.py            # initialize -> tools/list -> plan -> run(dry) -> list_runs
```

## 3. MCP 工具

启动：`python -m arkbridge.mcp`（或 `python ark.py mcp`）。

| 工具 | 说明 | 需要 confirm |
|---|---|---|
| `ark_doctor` | 环境自检 | 否 |
| `ark_list_tasks` | 任务列表 | 否 |
| `ark_describe_task` | 任务契约 | 否 |
| `ark_plan_task` | 预览（创建 run；`preflight` 可选） | 否 |
| `ark_run_task` | 执行任务 | 是（`confirm: true`） |
| `ark_resume_task` | 检查/续跑 run | 续跑需 confirm |
| `ark_list_runs` | 运行账本列表 | 否 |
| `ark_observe` | 观察截图 | 否 |
| `ark_identify_screen` | 页面识别 | 否 |
| `ark_show_run` | 单次运行详情 | 否 |
| `ark_evidence` | 读取 MAA run 证据 | 否 |
| `ark_maa_inventory` | MAA 仓库识别 | 是 |
| `ark_copilot_run` | 跑 Copilot 作业（需 confirm + confirm_sanity） | 是 |

示例（stdio 一行一条 JSON）：

```json
{"jsonrpc":"2.0","id":1,"method":"initialize"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"ark_list_tasks","arguments":{}}}
```

## 4. 运行账本（RSI 的“记忆”）

每次 `plan`/`run` 都会在 `data/runs/<run_id>/` 留下：

| 文件 | 内容 |
|---|---|
| `meta.json` | task、params、state、dry_run、steps、outputs |
| `plan.json` | 预览时的计划 |
| `events.jsonl` | created → state → step → summary |
| `summary.json` | finish 写入的 done / not_done / note |
| `artifacts/` | stdout.log、截图等证据 |

状态机：`planned → running → succeeded|failed|aborted|needs_review`；终态不重播。
`needs_review` 表示命令已执行但结果无法确认（如超时、证据缺失），必须人工核对，不能自动重试。
Agent 重连后用 `tasks resume --run <dir> --check-only` 读取
`done_steps / remaining_steps / continue_remaining`，避免重复执行。

## 5. RSI 循环（本仓库的迭代方式）

1. **执行**：Agent 调 task，产生 run 目录与证据
2. **复盘**：把失败阶段、识别锚点、坐标坑写进 `docs/rsi/`
3. **改进**：更新 `arkbridge/` 或 `skill/`，补测试
4. **验证**：`pytest tests` 全绿 + 至少一次实机 run
5. **沉淀**：提交并推送，保留 run_id 作为证据

## 6. 与 MAA 的关系

MAA 负责刷图/招募/基建/作业执行；本仓库提供工具层、任务层、证据与编排。
不替代 MAA，也不重新分发 MAA。
