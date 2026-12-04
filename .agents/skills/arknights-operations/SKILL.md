---
name: arknights-operations
description: Plan and verify Arknights tasks in the local ArkBridge repository. Use for workshop crafting, mastery planning, emulator observations, and MAA inventory or Copilot requests.
---

# 明日方舟操作

> 任务层入口：`python ark.py tasks list|describe|plan|run|resume|finish`；
> skill 包见仓库 `skill/SKILL.md`，工具层见 `python -m arkbridge ...`。

从仓库根目录运行命令。Windows 上优先使用仓库已配置的 Python 环境。用 `python -m arkbridge tools` 查看只读工具及参数，用 `python -m arkbridge tool-call <name> --args @request.json` 调用，结果为 JSON。

| 任务 | 入口 |
|---|---|
| 确认设备和当前页面 | `python -m arkbridge doctor` 和 `python -m arkbridge identify-screen`。用 `observe` 获取原图。 |
| 加工站合成 | 先用 `plan_craft` 或 `craft-item` 生成预览，再按下文执行。 |
| 干员专精 | 明确技能序号和目标专精等级。用户只说「专三」时补问技能。用 `plan-mastery` 计算成本，区分实际库存和假设库存。操作前读 [术语和前置条件](../../../playbooks/references/terminology.md)。 |
| 仓库盘点或领取任务奖励 | 用 `plan_maa` 或 `python -m arkbridge maa-run inventory` / `maa-run awards` 预览。用户要求执行时加 `--execute`。按 `run_id` 回查本次报告，用截图或库存证据核对结果。 |
| MAA 抄作业 | 用 `python ark.py copilot list <关卡内部 ID>` 查作业。用 `maa-run copilot --file <作业 JSON>` 预览，核对关卡、阵容、助战和 `use_sanity_potion`。用户未授权使用药剂时加 `--no-sanity-potion`。 |
| 固定流程 | `python -m arkbridge run-flow <流程 JSON>` 在当前画面预览。需要实机执行时加 `--execute`。用报告的 `active_step` 或 `next_step` 定位复核点。再次调用会从第一步创建新运行。 |
| 旧活动脚本 | `tools/os_tap.py`、`tools/os_farm.py` 和 `tools/ex_batch.py` 默认预览。确认对应活动页面和关卡后，再按用户要求用 `--execute` 执行，用 `get_run_report` 核对记录。 |

用 `get_run_report` 和 `run_id` 回查加工、固定流程和 MaaCore 的报告。MAA 的 `chain_completed` 表示任务链结束，结合本次画面或业务数据核对用户要求的结果。

## 加工站

1. 确认配方和份数。技巧概要·卷 3 对应 `card_vol3`、`skill`、`all`。其它配方先用 `list-templates` 核对卡片模板。
2. 用 `python -m arkbridge craft-item --card card_vol3 --category skill --quality all --batches 24` 预览。用实机证据核对库存、消耗及获得量。
3. 用户已要求实际合成时，在 1920×1080 的空加工面板上运行同一命令并加 `--execute`。返回阻塞或需要复核时，读本次报告及截图再决定下一步。可能已经提交的任务先对账，避免再次扣料。
4. 用 `craft_status` 和 `run_id` 回查。观察到获得物资弹窗后，核对品名和数量再汇报实际获得量。

界面识别遇到问题时读 [加工站参考](../../../playbooks/references/workshop-flow.md) 或 [基建地图](../../../playbooks/references/base-map.md)。将已复核的问题固化为回归测试或带证据的参考条目，记录前置状态、命中的模板和实际结果。
