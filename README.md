<div align="center">

<img src="./docs/assets/logo.png" alt="Arknights Agent Bridge logo" width="200" />

# Arknights Agent Bridge

**让 Agent 安全地驱动明日方舟：规则、MaaCore、证据、授权，一条链。**

基于 **规则 + MaaCore + ADB** 的确定性 Agent 工具桥：Task / Skill / Tool / MCP 四层，全部动作可预览、可审计、可恢复。

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D4)
![MCP](https://img.shields.io/badge/MCP-stdio-6f42c1)
![Status](https://img.shields.io/badge/Status-Beta-orange)
[![License](https://img.shields.io/badge/License-MIT-blue)](./LICENSE)

[快速开始](#快速开始) · [Agent 接入](#agent-接入) · [任务清单](#任务清单) · [安全边界](#安全边界) · [英文快速开始](./docs/en/QUICKSTART.md) · [问题反馈](https://github.com/mc-dl/arknights-agent-bridge/issues)

</div>

> **仓库定位**：本仓库专注于 **规则 + MaaCore + ADB** 的确定性自动化工具链与 Agent 接入协议。早期的多模态模型（VLM / ChartQA）微调实验、数据集与过程日志已独立拆分至归档仓库 [`arknights-vlm-experiments`](https://github.com/mc-dl/arknights-vlm-experiments)，以保持本仓库简洁可维护。

## 项目介绍

Arknights Agent Bridge 把「看懂页面 → 决定任务 → 执行 → 核验证据」拆成可检查的四层：

- **Tool**：ADB 设备层、截图完整性校验、模板匹配、OCR、MaaCore 子进程。
- **Task**：任务注册表（`arkbridge/tasks.py`）+ 运行账本（`data/runs/<run_id>/`），每个任务声明参数、影响面（是否触设备/启 MAA/耗理智）与证据要求。
- **Skill**：`skill/SKILL.md` 与任务契约，告诉 Agent 何时用哪个任务、失败怎么复核。
- **MCP**：`python -m arkbridge mcp` 以 JSON-RPC stdio 暴露工具，任何支持 MCP 的宿主都能接入。

它不内置微调权重、不绑定特定 Agent：任何支持 CLI 或 MCP 的上层 Agent 都可以调用同一套确定性任务与证据接口。

## 亮点功能

- **可预览**：`tasks plan` 只生成 argv、影响面与 preflight，不发任何输入。
- **可审计**：每个 run 有 `meta/plan/events/summary/artifacts`，MaaCore 证据拆成 `chain_verified`（链完成）与 `business_verified`（业务达成），不混为一谈。
- **可恢复**：状态机 `planned → running → succeeded|failed|aborted|needs_review`；`needs_review` 表示“已派发但结果未知”，`tasks recover` 只读复核事实/推断/未知，禁止自动重放。
- **技能专精**：`training-room` 先材料预检，再按固定步骤开启专精，末帧以「训练中」徽标判定；已在训练中会 `blocked/already_training`，不误点。
- **逐局核验刷取**：`farm-verified` 按 `times=1` 循环，任一局非 `business_verified` 立即停止，适合活动材料关。
- **授权边界**：耗理智任务必须 `--confirm-sanity`；MCP 支持 `ARKBRIDGE_MCP_MODE=read_only|preview|execute`，只读宿主无法调用执行工具。
- **配置绑定**：`target.json` 记录 adb/serial/雷电实例/MAA/输出目录指纹，续跑时不一致即 `aborted`。
- **真机验收**：`inventory` / `awards` / `fight` / `copilot` / `startup` / `close` 均在模拟器实机验证，详见 [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)。

## 快速开始

### 1. 准备环境

- Windows 10/11 + 雷电模拟器 9 或蓝叠模拟器（如 `emulator-5554` / `127.0.0.1:5555`）
- 明日方舟国服，已登录并停在游戏内页面
- MAA（含 MaaCore），建议开启**截图增强**
- Python 3.11+

### 2. 安装与配置

```powershell
git clone https://github.com/mc-dl/arknights-agent-bridge.git
cd arknights-agent-bridge
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .

copy config.example.json config.local.json
# 修改 config.local.json：adb_path / serial / maa_install_dir / output_dir
```

### 3. 自检

```powershell
.venv\Scripts\python.exe ark.py doctor
.venv\Scripts\python.exe ark.py tasks list
```

### 4. 第一个任务（只读）

```powershell
# 预览：不执行任何输入
.venv\Scripts\python.exe ark.py tasks plan maa-inventory --preflight

# 执行：仓库识别，不耗理智
.venv\Scripts\python.exe ark.py tasks run maa-inventory --execute --preflight
```

> 雷电模拟器的安装、分辨率与「截图增强」配置见 [`docs/ldplayer-setup.md`](docs/ldplayer-setup.md)。

## 本地模型服务

Windows PowerShell 中先启动隧道并保持窗口运行。将 `<server>` 替换为你的 SSH 主机名或别名。

```powershell
ssh -N -L 18100:127.0.0.1:8100 "<server>"
```

在另一个窗口运行 `python ark.py ask "你好" --provider local --allow-api`，默认连接 `http://127.0.0.1:18100/v1` 的 `arknights-vl`，无需密钥。可加 `--screenshot` 发送当前画面。设置 `$env:ARK_MODEL_PROVIDER = "local"` 后，`python ark.py doctor` 会检查本地模型列表。更多选项见 [模型接口文档](docs/model-api.md)。

## Agent 接入

### MCP（推荐）

```powershell
.venv\Scripts\python.exe -m arkbridge mcp
```

宿主发送标准 JSON-RPC：`initialize` → `tools/list` → `tools/call`。
工具包括 `ark_doctor`、`ark_briefing`、`ark_plan_task`、`ark_run_task`、`ark_show_run`、`ark_evidence`、`ark_recover`、`ark_resume_task`、`ark_observe`、`ark_copilot_run` 等。

只读宿主模式：

```powershell
$env:ARKBRIDGE_MCP_MODE = 'read_only'
.venv\Scripts\python.exe -m arkbridge mcp
```

### CLI / Skill

- 操作说明与路由：[`skill/SKILL.md`](skill/SKILL.md)
- 任务契约：[`skill/references/task-contracts.md`](skill/references/task-contracts.md)
- 集成指南：[`docs/agent-integration.md`](docs/agent-integration.md)
- 架构与方案对比：[`docs/COMPARISON.md`](docs/COMPARISON.md)
- 可分发 Skill 包：`dist/arknights-agent-bridge-skill-0.1.0.zip`

## 任务清单

| 任务 | 作用 | 消耗 | 备注 |
| --- | --- | --- | --- |
| `maa-inventory` | 仓库识别 | 无 | 可在任意页面触发导航 |
| `maa-awards` | 领取任务奖励 | 无 | 会改变账号状态 |
| `maa-fight` | 指定关卡作战 | 理智 | 必须 `--confirm-sanity` |
| `copilot-run` | 执行本地作业 JSON | 理智 | 需停在关卡详情页 |
| `maa-startup` / `maa-close` | 启动/关闭游戏 | 无 | StartUp/CloseDown |
| `maa-recruit` / `maa-mall` | 公开招募 / 信用商店 | 许可/信用 | 默认不跑，需显式授权 |
| `craft-vol3` | 加工站合成技巧概要·卷3 | 材料 | `danger=device`，count 1..99 |
| `training-room` | 基建训练室技能专精 | 材料 | 先预检材料，末帧核验「训练中」 |
| `daily-safe` | 零资源安全日常宏 | 无 | 组合只读/领奖步骤 |
| `observe` / `identify-screen` | 截图与页面识别 | 无 | 只读设备 |
| `recover` | 复核 `needs_review` | 无 | 只读，不改状态 |

完整参数请运行：`python ark.py tasks describe <name>`。

## 安全边界

1. **默认预览**：所有变更类任务默认 dry-run，必须显式 `--execute`。
2. **理智授权**：`maa-fight` / `copilot-run` 首次执行与续跑都要求 `--confirm-sanity`。
3. **能力模式**：MCP `read_only` 只暴露查询/计划/复核；执行工具在派发前被 403 拒绝。
4. **fail-closed**：GUI 状态未知、wrapper 缺失、`controller.lock` 存在都会阻塞 preflight。
5. **未知不重试**：超时/强杀 → `needs_review`，控制器锁保留，人工核对后再决定。
6. **不自动清锁**：`recover` 只读；清锁必须人工确认进程树已退出。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `arkbridge/` | 核心库：设备层、页面识别、MaaCore runner、Task 注册表、账本、证据、记忆、MCP server |
| `skill/` | Skill 包（SKILL.md、任务契约、接入说明、模板） |
| `playbooks/` | 可复用的游戏操作 SOP、UI 坐标参考与辅助脚本 |
| `flows/` | 确定性加工站/专精/领奖流程 JSON |
| `data/templates/` | 页面识别、弹窗关闭与按钮匹配模板 |
| `data/copilot/` | MAA 作业 JSON 预设 |
| `data/kb/` | 干员与页面知识事实表 |
| `scripts/` & `tools/` | PRTS 作业拉取、流程生成、模板校准、Skill 校验与打包工具 |
| `docs/` | 验收清单、集成指南、模拟器配置、架构图 |
| `tests/` | 单元、集成、安全闸门、MCP 端到端与打包测试套件 |

> 运行账本 `data/runs/`、本地状态库 `data/state.db`、`data/ops_index.sqlite`、`data/memory/` 与 `config.local.json` 均不入库。

## 致谢与许可

感谢 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[maa-cli](https://github.com/MaaAssistantArknights/maa-cli)、[PRTS Wiki](https://prts.wiki/) 与 [PRTS 作业站](https://prts.plus/) 及其贡献者。

本项目为独立社区项目，代码采用 [MIT License](./LICENSE)；游戏素材与第三方数据权利归各自权利人。
