# 对比：Arknights Agent Bridge vs Maa-Agent

参考对象：<https://github.com/TURLEing/Maa-Agent>（2026-11-30 读取其 README）。
两者都面向"让 Agent 操作明日方舟"，但定位与安全模型不同。

## 一句话

- **Maa-Agent**：基于 maa-cli / MaaFramework 的 **Agent 工具箱**，强在干员档案、在线抄作业、
  战斗退出/续接与战果核验，跨 Windows/macOS。
- **Arknights Agent Bridge**：基于 MaaCore + ADB 的 **任务桥 + 账本**，强在
  "预览-授权-执行-证据-复核"的闭环，以及 MCP/Skill 接入和可审计性。

## 逐项对比

| 维度 | Maa-Agent | Arknights Agent Bridge |
|---|---|---|
| 执行后端 | maa-cli + MaaFramework | MaaCore 直接调用 + ADB + 可选 Copilot |
| 接入方式 | CLI + `AGENTS.md` 说明 | CLI + **MCP stdio** + Skill 包（SKILL.md/任务契约） |
| 任务抽象 | 子命令（doctor/observe/run-copilot/…） | Task 注册表：参数、影响面、preflight、证据、授权 |
| 运行记录 | `.runtime/` 运行记录 | `data/runs/<id>/`：meta/plan/events/summary/artifacts + target 指纹 |
| 证据判定 | 结算星数、剿灭击杀数（业务核验较强） | `chain_verified`（MaaCore 链）与 `business_verified` 分离，未知→`needs_review` |
| 安全授权 | 文档约定"不要用源石" | 硬门：`--confirm-sanity`、MCP `read_only/preview/execute`、preflight fail-closed |
| 中断恢复 | `resume --parent`、`exit-battle` | `tasks resume`（终态不重放）、`tasks recover`（只读复核）、锁保留策略 |
| 配置绑定 | maa-cli profile | `target.json` 指纹（adb/serial/雷电实例/MAA/输出目录） |
| 干员档案 | ✅ 扫描 + PRTS 元数据 + 精二列表 | ❌ 未实现（可按需接入） |
| 在线作业 | ✅ 搜索 + 按档案调整 | ⚠️ 下载/执行已有作业，未做在线搜索 |
| 战斗退出/续接 | ✅ `exit-battle` / `resume` | ❌ 未实现 |
| 战果核验 | ✅ 星数/击杀数 | ⚠️ 链级证据完整，业务核验未实现 |
| 平台 | Windows + macOS | Windows（雷电/BlueStacks 验证） |
| 许可 | AGPL-3.0 | MIT |

## 我们的优势

1. **Agent 原生协议**：MCP 工具 + Skill 包，任何宿主可接；不是只给人类读的 CLI 文档。
2. **可审计账本**：每次执行都有不可变 run 目录，状态机明确区分"没执行/执行了但未知/失败/成功"。
3. **授权与能力边界**：理智确认、只读模式、preflight fail-closed、指纹绑定，适合无人值守。
4. **证据分层**：不把"MaaCore 链完成"冒充"奖励已领/三星通关"，未知时要求人工复核。
5. **可恢复**：`recover` 只读给出事实/推断/未知与建议动作，不自动重放副作用。
6. **评审过程**：Codex/Antigravity 逐轮审查并留档，改动有据可查。

## 他们的优势（值得借鉴）

1. **干员档案 + PRTS 元数据**：能按"我有什么干员"调整作业，这是实用刚需。
2. **在线抄作业**：搜索作业站并按练度替换干员。
3. **战斗退出/续接**：`exit-battle` 与 `resume --parent` 覆盖了"打不过/要中断"的真实场景。
4. **战果核验**：结算星数、剿灭击杀数，业务层判定比我们完整。
5. **README/AGENTS.md 的可读性**：徽章、中心标题、亮点、命令表、进展清单，值得学习（已采用其版式重写本仓库 README）。

## 结论

两者互补大于竞争：
短期可借鉴其"干员档案 + 战果核验 + 战斗退出"能力；
长期保持我们的"MCP + 账本 + 授权"差异，并考虑把作业搜索/干员替换做成独立 Task，
接入其 PRTS 数据源（注意 AGPL 项目的代码隔离）。
