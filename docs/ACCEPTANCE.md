# 验收清单（Acceptance）

> 2026-11-29 实测。**历史基线说明**：第 2 节测试数为当时快照；第 6 节实机验收对应提交 `b8fc493`，
> 之后代码已变化（审查修复），历史结果只证明当时行为，不代表当前版本。

## 1. 环境

- Windows 10/11 x64
- Python 3.12（`.venv312`）
- 雷电 9 / 蓝叠 5 + MAA（MaaCore）
- 测试基线：`pytest tests` → **198 passed**

## 2. 命令验收

| # | 命令 | 期望 | 实测 |
|---|---|---|---|
| 1 | `python -m arkbridge doctor` | 输出环境 JSON | ✅ exit 0 |
| 2 | `python ark.py tasks list` | 任务清单 | ✅ exit 0 |
| 3 | `python ark.py tasks describe copilot-run` | 参数契约 | ✅ exit 0 |
| 4 | `python ark.py tasks plan doctor --preflight` | 计划 + `impact` + `preflight` | ✅ exit 0 |
| 5 | `python ark.py tasks run doctor` | dry-run 创建 run 目录 | ✅ exit 0 |
| 6 | `python ark.py tasks show --run <dir>` | meta/plan/summary/evidence | ✅ 返回完整详情 |
| 7 | `python ark.py tasks runs --task doctor` | 过滤后的运行列表 | ✅ 返回 |
| 8 | `python tools/mcp_demo.py` | `MCP DEMO OK` | ✅ 12 工具 |
| 9 | `python tools/validate_skill.py` | `SKILL PACKAGE OK` | ✅ |
| 10 | `python tools/package_skill.py` | 生成 skill ZIP | ✅ `dist/...0.1.0.zip` |
| 11 | `pytest tests` | 全绿 | ✅ **198 passed** |

## 3. 干净 clone 验收

```powershell
git clone <repo> C:\Temp\ark-accept
cd C:\Temp\ark-accept
python -m pytest tests -q          # 198 passed
python -m arkbridge tasks list     # 任务清单正常
```

结果：✅ 通过（2026-11-29）。

## 4. 安全闸门验收

| 场景 | 期望 | 实测 |
|---|---|---|
| `tasks run maa-fight --execute` 无 `--confirm-sanity` | 拒绝执行 | ✅ `ValueError` |
| `tasks plan maa-fight --preflight` 且 MAA GUI 在跑 | `preflight.ok=false` + warning | ✅ |
| `tasks run ... --preflight` 未通过 | `state=aborted`，不执行 | ✅ |
| MCP `ark_copilot_run` 无 `confirm` | 403 | ✅ |
| MCP `ark_run_task`（耗理智任务）无 `confirm_sanity` | 403 | ✅ |

## 5. 交付物

- `skill/` + `dist/arknights-agent-bridge-skill-0.1.0.zip`
- `arkbridge/tasks.py`、`arkbridge/ledger.py`、`arkbridge/evidence.py`、`arkbridge/preflight.py`、`arkbridge/mcp_server.py`
- `docs/agent-integration.md`、`docs/en/QUICKSTART.md`、`docs/ldplayer-setup.md`
- `docs/assets/diagrams/{architecture,sequence,poster}.png`

## 6. 实机验收（2026-11-29 09:36–10:00）

| 任务 | run_id | state | chain_completed | 实测 |
|---|---|---|---|---|
| `maa-inventory` | `20261129-093702-maa-inventory-322c` | succeeded | true | 45 callbacks |
| `maa-awards` | `20261129-093732-maa-awards-7448` | succeeded | true | 领取任务 |
| `maa-fight`（1-7） | `20261129-094701-maa-fight-7d5b` | succeeded | true | 119.67s / 103 callbacks |
| `copilot-run`（EX-1） | `20261129-095143-copilot-run-e8dd` | succeeded | true | 44.98s / 132 callbacks |
| `maa-startup` | `20261129-095326-maa-startup-e9ac` | succeeded | true | 7.83s |
| `maa-close` | `20261129-095347-maa-close-d7f9` | succeeded | true | 5.59s |
| `maa-inventory`（证据复核） | `20261129-095720-maa-inventory-b691` | succeeded | true | evidence: verified, 45 callbacks, 13.97s |

- 消耗：1-7（6 理智）+ EX-1（10 理智），理智 210 → 200；**未使用源石**
- 未执行：`maa-recruit`（会消耗招聘许可）、`maa-mall`（会消耗信用）——仅预览，避免动非授权资源

### 实机验收发现的问题（已修）
1. **Fight 默认超时太短**：120s 在 1-7 上会超时（导航+战斗+结算 ~120s）→ task 现在显式传 `--timeout`，默认 600
2. **StartUp/CloseDown 需要参数**：空 `{}` 报 `invalid params: {}` → 改为 `{client_type: Official}`；StartUp 另加 `start_game_enabled: false`
3. **证据解析 bug**：`evidence_for_output` 只按行解析，而 maa-run 输出是缩进 JSON → 修复后 `artifacts/evidence.json` 正常生成（verified=true）
4. **copilot-run 前置条件**：必须停在关卡详情页；从主界面直接跑会在 `BattleStartPre` 失败（已在文档说明）

## 7. 未覆盖 / 需人工确认

- 实机 `maa-fight` / `maa-recruit` / `maa-mall` 的**真执行**验收（当前仅有预览与 fail-closed 测试）
- 雷电 14 上的 LD 截图增强兼容性（MAA 官方仅声明雷电 9）
- 多开并发（需要复制多份 MAA 配置）
