# 能力地图（能力 → 命令）

| 需求 | 任务/命令 |
|---|---|
| 检查本机环境 | `tasks run doctor` |
| 执行前预检 | `tasks plan <task> --preflight` |
| 截一张图并记录 observation | `tasks run observe` |
| 识别当前页面 | `tasks run identify-screen` |
| 识别仓库 | `tasks run maa-inventory --execute` |
| 领取任务奖励 | `tasks run maa-awards --execute` |
| 跑 Copilot 作业 | `tasks run copilot-run --params '{"file":"..."}' --execute` |
| 合成技巧概要·卷3 | `tasks run craft-vol3 --params '{"count":24}'` |
| 启动/关闭游戏 | `tasks run maa-startup` / `tasks run maa-close` |
| 理智作战 | `tasks run maa-fight --params '{"stage":"OS-7"}'` |
| 公开招募 | `tasks run maa-recruit --execute` |
| 信用商店 | `tasks run maa-mall --execute` |
| 查看 MAA 运行证据 | `tasks run maa-evidence --params '{"run_dir":"..."}'` |
| 日常预览（只读） | `tasks run daily-preview --params '{"module":"free-pull"}'` |
| 查作业列表 | `python ark.py copilot list act55side_s02` |
| 下载作业 | `python ark.py copilot get 110691` |
| 操作 SOP | `python ark.py playbook show base-map.md` |
| 数据集 | `python ark.py dataset list` |

## 底层工具（需要自定义步骤时）

```powershell
python -m arkbridge tools                 # 列出只读工具 schema
python -m arkbridge tool-call observe_game
python -m arkbridge tool-call search_knowledge --args '{"query":"专精三"}'
python -m arkbridge tap-verified --observation-id <id> --x 960 --y 540 --reason "确认开始行动" --execute
python -m arkbridge maa-run copilot --file C:\abs\job.json --execute --timeout 300
```

## 不覆盖的能力

- 充值、黄票/源石消费、抽卡
- 任意关卡的手动操作（本工具做的是点击/识别/作业，不是“会打”）
- 跨账号、多开并发（需要复制多份 MAA 配置）
