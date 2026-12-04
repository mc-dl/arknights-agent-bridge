# 任务契约（Task Contracts）

每个任务都有稳定的名字、参数契约与证据要求。Agent 应先 `describe`，再 `plan`，最后才 `run --execute`。

| 任务 | 参数 | 需要设备 | 风险 | 证据 |
|---|---|---|---|---|
| `doctor` | 无 | 否 | 只读 | JSON 报告（ADB/MAA/模板） |
| `observe` | 无 | 是 | 只读 | `observation_id` + 截图 |
| `identify-screen` | 无 | 是 | 只读 | 页面名 + 模板打分 |
| `maa-inventory` | 无 | 是 | MAA | callbacks + 仓库 JSON |
| `maa-awards` | 无 | 是 | MAA | callbacks + 领取结果 |
| `copilot-run` | `file`（绝对路径）、`timeout`（默认 300） | 是 | MAA | callbacks + 结算截图 |
| `craft-vol3` | `count`（默认 1） | 是 | 设备 | 加工前后截图 |
| `training-room` | `operator`（必填）、`skill`（`1`/`2`/`3`，默认 `1`）、`materials`（库存 JSON） | 是 | 设备 | 逐步截图 + `badge_score` + 材料预检 |
| `maa-startup` / `maa-close` | 无 | 是 | MAA | callbacks |
| `maa-fight` | `stage`（必填）、`medicine`、`stone`、`times` | 是 | MAA | callbacks + 结算截图 |
| `farm-verified` | `stage`（可选，默认取 memory 的 OS-7）、`count`（1..20，默认 1） | 是（逐局 `--confirm-sanity`） | MAA | 每局 run_id + business_verified + stopped_reason |
| `maa-recruit` | 无（默认 select=[4], confirm=[3,4], times=4） | 是 | MAA | 招募结果 |
| `maa-mall` | 无（默认买招聘许可/龙门币） | 是 | MAA | 购买结果 |
| `maa-evidence` | `run_dir` | 否 | 只读 | chain_completed/错误/时间线 |
| `daily-preview` | `module` ∈ {activity-checkin, free-pull, mastery-start} | 否（预览） | 只读 | pending 证据 JSON |

## 参数约定

- `file` 必须是**绝对路径**：`C:\...\data\copilot\os-ex-8.json`
- `timeout` 是秒；Copilot 作业一般 180–300
- `module` 用小写枚举，见 `describe`
- `maa-inventory`：Depot 扫描（需游戏在**仓库页**）；成功后写 inventory 快照（itemId→数量）。
查看：`tasks inventory --items`（只读，itemId 映射为常用物品名）。

`training-room`：`skill` 支持 `1`/`2`/`3`（默认 `1`），执行前按技能查对应材料表并需显式 `--confirm-training`（`confirm_training=True`）；其中 `skill=1` 坐标与 `MASTERY1` 材料表已真机校准，`skill=2/3` 已预留 `SKILL_STEPS` 与 `SKILL_MATERIALS` 占位结构（标记 TODO，待真机校准后启用实机点击）

## 预检（preflight）

`tasks plan <task> --preflight` 会在不操作游戏的前提下检查：
ADB 是否连上目标串口、MAA GUI 是否在运行、`MaaCore.dll` 是否存在。
返回 `preflight.ok` 与 `warnings[]`；`tasks run --preflight --execute` 未通过会直接 `aborted`，不启动子进程。

## 理智确认

`maa-fight`（明确消耗）与 `copilot-run`（可能消耗）在 `run --execute` 与 `resume --execute` 时都必须显式确认：
CLI 加 `--confirm-sanity`，MCP 传 `confirm_sanity: true`。缺少确认会直接拒绝执行。

## 运行账本约定

```text
data/runs/<run_id>/
  meta.json      # task/params/state/dry_run/steps/outputs
  plan.json      # Agent 预览时的计划
  events.jsonl   # created → state → step → summary
  summary.json   # finish 写入：done / not_done / note
  artifacts/     # stdout.log、截图等
```

状态机：`planned → running → succeeded|failed|aborted|needs_review`。终态运行不重播。

区分两类“失败”：

| 层 | 值 | 含义 |
|---|---|---|
| run 状态 | `failed` | 命令执行了，但退出码非 0 或证据未验证 |
| run 状态 | `aborted` | 预检未通过或目标配置变化，**没有执行**任何输入 |
| run 状态 | `needs_review` | 已执行但结果无法确认（超时/证据缺失），必须人工核对，禁止自动重试 |
| MAA 返回 status | `blocked_gui_running` 等 | 具体阻断原因，附带 `hint` 修复建议 |

## 失败处理

- `state=failed`：读 `artifacts/stdout.log`，区分“环境问题 / 识别问题 / 作业不匹配”
- 可重试的错误（未连上、页面没准备好）：修正后新建 run，不复用旧 run
- 作业干员缺失：换作业，不要伪造成功
