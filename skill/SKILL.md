---
name: arknights-agent-bridge
description: 在 Windows 上用 MAA / ADB / 雷电或蓝叠模拟器操作《明日方舟》：环境自检、页面识别、证据门控点击、加工站合成、Copilot 作业执行。给 AI Agent 用的任务层与工具层。
version: "0.1.0"
---

# 明日方舟 Agent Bridge（工具 + 任务层）

本仓库给 AI Agent 提供两层能力：

- **Tool 层**：`python -m arkbridge ...`，ADB/模板/OCR/MaaCore 的底层原语
- **Task 层**：`python ark.py tasks ...`，稳定目标（goal）+ 契约 + 运行账本

Agent 应优先用 **Task 层**；只有需要自定义步骤时才落到 Tool 层。

## 何时用

- 用户要求“帮我打某关/跑作业/合成材料/识别当前页面/检查环境”
- 需要把一次操作做成**可复现、可续跑、有证据**的运行
- 需要把 MAA 能力包装成 Agent 可调用的任务

不适用：充值、消费黄票/源石等氪金资源；这些必须交回用户。

## 首次使用

```powershell
python ark.py doctor                      # 环境自检，只读
python -m arkbridge tasks list            # 看有哪些任务
python -m arkbridge tasks describe <name> # 看参数与证据
```

把本机配置写进 `config.local.json`（字段见 `docs/ldplayer-setup.md` 与 `config.example.json`）：
`adb_path`、`serial`、`maa_install_dir`、`ldplayer_path`、`ldplayer_index`。

## 核验与产出（2026-11-30）

- **先看现状**：`python -m arkbridge tasks briefing` 一次拿到今日进度、库存快照、
  `needs_review`、锁/ADB/GUI 状态、当日掉落摘要（明细用 `tasks drops --today`）。
- **业务核验口径**：`business_verified` 只认结算页（"行动结束"模板 + 星数 + stage/times 绑定）；
  关卡页历史三星、after 截图、`times>1` 采集不足都不提升。强核验请用 `times=1` 单局。
- **掉落**：每次战斗中 MaaCore 的 StageDrops 会写入 `artifacts/drops.json`；
  `tasks drops --run <dir>` 看单局，`tasks drops --today` 看当日汇总。
- **弹窗**：同步弹窗/活动公告会在执行前自动识别并关闭（持控制器租约）；
  开战前若停在结算页会自动点掉再开始。

## 常用任务（新增）

- `farm-verified`：单局循环刷取（`stage`、`count` 1..20）；逐局 `times=1` 核验，
  任一局失败/未核验立即停止；耗理智，需 `--confirm-sanity`。
- `training-room`：技能专精（`operator`、`skill`、`materials`）；先材料预检，
  再按固定步骤点「上箭头」开启；已训练中 → `blocked/already_training`；耗材料，需 `--confirm-training`。
- `training-status`：只读核验专精是否完成（导航 + 截图 + 徽标/文本/头像三校验）；
  前置：游戏停在**主界面**；非目标页返回 `unknown`。
- `tasks inventory --items`：查看 Depot 扫描的库存快照（itemId→名称），用于专精/合成前核对材料。

## 标准流程

1. **查任务**：`tasks list` / `tasks describe <name>`
2. **预览**：`tasks plan <name> --params '@params.json'`
   —— 只创建 run 目录和计划，不执行任何输入
3. **执行**：`tasks run <name> --params '@params.json' --execute --confirm-sanity`
   —— 需用户明确授权（理智任务必须加 `--confirm-sanity`）；游戏页面要提前准备好
4. **看证据**：run 目录里的 `meta.json` / `events.jsonl` / `summary.json` / `artifacts/`；
   状态 `needs_review` 表示已执行但结果不明，必须人工核对，不能自动重跑
5. **续跑**：`tasks resume --run <run_dir> --check-only`
   —— 返回 `continue_remaining` 才去掉 `--check-only`
6. **收尾**：`tasks finish --run <run_dir> --note "..."`

## 安全边界

- 默认 **dry-run**：不加 `--execute` 不会操作游戏
- `tap-verified` / `batch-verified` 需要截图 hash 一致与控制租约，防止坐标漂移误点
- MAA 执行前要确认 MAA GUI 未占用 ADB；执行后检查 callbacks 与结算
- 理智、源石、抽卡、购买：按用户设定执行，不自行扩大预算

## 证据要求

一次任务完成必须有：退出码 0 + `artifacts/stdout.log` + 游戏内结算/识别结果。
缺少证据时只能说“未验证”，不能说“已完成”。

## 参考

- 任务契约：`references/task-contracts.md`
- 能力地图：`references/capability-map.md`
- 接入细节：`references/runtime-integration.md`
- 雷电模拟器 + MAA：`docs/ldplayer-setup.md`
- 实战记录：`docs/rsi/next-session-runbook.md`
