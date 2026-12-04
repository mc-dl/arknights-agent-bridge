# Windows 四项目统一入口

总入口：`<PROJECTS_DIR>\arknights.ps1`。主项目中也可用 `Start-Arknights.ps1`，两者均转交 `arknights-agent-bridge\ark.ps1`。不用切换工作目录。

## 2026-11-19：有界串联工作流

```powershell
# 默认只预演，不截图、不连接DLL、不操作游戏
& <PROJECTS_DIR>\arknights.ps1 workflow
# 单独选择任务，仍然默认预演
& <PROJECTS_DIR>\arknights.ps1 workflow --modules inventory
# 操作者已交出控制、退出MAA GUI后，显式执行：
& <PROJECTS_DIR>\arknights.ps1 workflow --execute --modules inventory awards --timeout 180
```

执行顺序：检查MAA GUI是否存在 → 运行四项目smoke（蓝叠诊断、数据检索、精确材料规划、截图与固定OCR）→ 原MaaRunner执行所选任务 → 对每个任务已有的前后截图做OCR → 汇总报告。每次MaaRunner任务保持其原有控制租约和GUI重检；任务之间不持有租约，也不自动抢占其他控制者。任务失败、缺截图或OCR出错都会停止，不重放已执行动作。全链完成状态是 `chains_completed_needs_review`，`business_verified` 仍为false，需查看截图/回调确认业务结果。

执行报告逐步保存到 `data/runs/workflow_<id>/report.json`，包含任务参数、原worker回调/截图路径、OCR候选、失败点与资源边界。未显式执行时不生成游戏运行记录；可用全局 `--output` 保存预演计划。配置文件缺失或格式错误立即返回错误，不再静默使用默认设备。

11月19日已重新验证只读链，见 `docs/integration-2026-11-19.json`；当日预演见 `docs/workflow-plan-2026-11-19.json`。当前MAA GUI存在，未关闭或抢占；仓库/领奖的新增串联执行尚待用户明确交出控制后实测。离线子进程测试验证了首任务失败即停止、两个任务完成后的证据汇总及不误报业务成功。这些测试不等于真实游戏验收。

当日bridge共110项测试通过，`pip check`通过，源码编译检查通过。现有Pillow像素接口有弃用提示，不影响此次测试结果。

### 11月19日后续：已获接管授权并完成实机联调

用户确认MAA空闲并授权仓库/领奖后，正常关闭空闲GUI，执行了 `workflow --execute --modules inventory awards --timeout 180`。本次MaaCore为v6.22.1-beta.1，Depot和Award均收到目标TaskChainCompleted、没有链错误/停止，worker退出码0。四项目预检通过，两个任务前后截图/OCR均已保存，控制锁已释放。蓝叠保留在周常任务页，MAA GUI保持关闭。

证据：`docs/workflow-live-2026-11-19.json` 和 `data/runs/workflow_d431c576518c42368bbdd150840e3446/report.json`。仓库worker：`data/runs/maa_8e41d21a7c284c7da9ecf7a90832c223`；领奖worker：`data/runs/maa_2562386174da47a5a5eefede642c0f55`。领奖末帧显示周常“报酬已领取”；MAA经过日常/周常任务检查，不能据此量化本次新增奖励。工作流仍保留 `business_verified=false`，复核说明见 `docs/live-review-2026-11-19.md`。

Depot回调包含done=true的90类识别物品，可通过以下命令从已有日志导出，无需再次操作游戏：

```powershell
& <PROJECTS_DIR>\arknights.ps1 inventory-export --run-dir <REPO_ROOT>\data\runs\maa_8e41d21a7c284c7da9ecf7a90832c223
```

输出 `inventory.counts.json` 可作为原 `bridge plan-mastery --inventory @路径` 的输入；旁边 `inventory.snapshot.json` 记录时间、来源SHA与未核准状态。未来workflow的inventory成功后自动导出。只接受成功退出、日志未丢失且含完整无截断done=true回调的记录；拒绝部分识别、负数/布尔值与冲突快照。未出现的物品表示未知，不能当成零。

**本次发现识别误差**：仓库截图龙门币为“137.7万”，回调4001=377000，与画面不一致。原值保留，不静默纠正；不得将导出库存当成已核准数量或直接用于材料消耗。日后规划输出仍需核验关键材料和设施条件。本次没有合成、专精、抽卡、理智消耗或战斗。

```powershell
# 查看所有命令
& <PROJECTS_DIR>\arknights.ps1 --help
# 四项目只读串联：环境、蓝叠诊断、知识检索、精确表/专精规划、截图、OCR、MAA任务预览
& <PROJECTS_DIR>\arknights.ps1 smoke
# 再验证 MaaCore DLL、BlueStacks连接和截图；不启动业务任务
& <PROJECTS_DIR>\arknights.ps1 smoke --native
# 其他控制者占用时，用已有真实截图回放OCR和知识串联
& <PROJECTS_DIR>\arknights.ps1 smoke --image '完整截图路径.png'
# 单独OCR、数据集校验
& <PROJECTS_DIR>\arknights.ps1 ocr --image '完整截图路径.png'
& <PROJECTS_DIR>\arknights.ps1 dataset-validate
& <PROJECTS_DIR>\arknights.ps1 mastery-info
# 复用原bridge全部子命令
& <PROJECTS_DIR>\arknights.ps1 bridge search '技能专精 训练室' --limit 3
& <PROJECTS_DIR>\arknights.ps1 bridge plan-mastery char_136_hsguma --skill-index 3 --current 0 --target 3
& <PROJECTS_DIR>\arknights.ps1 bridge daily activity-checkin
# 下列默认只预演；专精示例和空库存不是实际账号状态
& <PROJECTS_DIR>\arknights.ps1 maa inventory
& <PROJECTS_DIR>\arknights.ps1 maa awards
```

要保存命令完整结果，将全局参数放在子命令之前：

```powershell
& <PROJECTS_DIR>\arknights.ps1 --output <REPO_ROOT>\docs\my-check.json smoke --native
```

`smoke` 控制台只显示各步骤结果，完整结果默认保存 `data/runs/integration-latest.json`。某步骤失败时其余独立步骤继续记录，最终返回非零退出码。占用锁不自动删除；同一模拟器只允许一个控制者。即使只读截图也沿用原bridge租约。不要在另一个MAA/bridge控制者工作时强制探测DLL。

## 接线

| 项目 | 实际调用 |
|---|---|
| maa-arknights-ai-automation | `skill/runtime/local_ocr_v6_small_v1.py` → 原隔离worker → PP-OCRv6-small；现有主引擎在新环境可导入，OCR/UIA依赖检查通过 |
| arknights-agent-bridge | Config / Bridge / Knowledge / ControllerLease / MaaRunner；统一CLI在 `arkbridge/unified.py` |
| arknights-bluestacks-mastery | 原 `scripts/ak.ps1 info`，明确传入AK_ADB / AK_DEVICE；具体专精和工坊流程保留原文档与验证入口 |
| arknights-dataset | 原 `scripts/search_rag.py` 查询实现、只读SQLite及原始游戏表；原 `scripts/validate.py` |
| 已安装MAA | 独立子进程加载原 `Python/asst` 与 MaaCore.dll，`BlueStacks` 连接；不改GUI连接配置 |

配置：bridge根目录 `config.local.json`，路径来自本机检测。Python：bridge的 `.venv/Scripts/python.exe`，不是PATH里其他项目的环境。依赖快照：`requirements-windows.lock.txt`。独立OCR仍使用主项目原有固定 `rapidocr==3.10.0`、`onnxruntime==1.31.0` 与三个SHA校验模型，未用新环境的legacy OCR替换它。模型已有且校验通过，未重复下载。

重建bridge环境（原主项目OCR隔离环境需按其 `local-ocr-setup.md` 单独准备）：

```powershell
python -m venv <REPO_ROOT>\.venv
& <REPO_ROOT>\.venv\Scripts\python.exe -m pip install -r <REPO_ROOT>\requirements-windows.lock.txt -e <REPO_ROOT>
```

## 实测范围与限制（2026-11-14）

已验证：ADB游戏进程、1920×1080真实截图、主项目固定OCR指纹/版本/worker、真实截图中文和数字识别、RAG、精确材料规划、mastery脚本诊断、新环境主引擎导入和OCR/UIA依赖预检、bridge 103项测试、dataset 9项测试和结构校验、主项目蓝叠诊断3项测试。MaaCore实际版本为v6.22.0。旧Python绑定没有暴露截图请求API，使用DLL导出的C API兼容调用补齐；控制锁释放后完整只读链成功：DLL加载、BlueStacks连接、截图请求及图像返回。没有启动任何业务任务。

证据：`docs/integration-native-2026-11-14.json` 是完整实机只读串联；`docs/integration-replay-2026-11-14.json` 是历史截图回放；`docs/ocr-static-2026-11-14.json` 保存静态截图识别结果。曾被活跃控制锁阻断的尝试单独保留在 `docs/integration-2026-11-14.json`，没有删除锁或终止其他控制者。`smoke --native` 会通过主项目原截图解码器将MaaCore图像保存为PNG，并分别记录原始尺寸和保存尺寸。

用户正在手动操作，明确要求暂时只读。因此这次没有执行MAA仓库识别、领奖、专精、合成或战斗；`maa inventory --execute` 与 `maa awards --execute` 是已有有界适配器的显式执行入口，执行前须停止手动操作并确认没有其他控制者。任务链完成仍不自动等同业务结果已核验。

完整 `run_daily_v146.full()` 还依赖MuMu实例生命周期、作者未发布的合同/组件登记及接收方视觉资源；这里没有伪造这些文件或绕过原保护。不能宣称已完成全自动日常/主线/肉鸽。此次交付的是已经运行的统一集成入口与已验证能力，完整每日蓝叠移植属于后续独立范围。

DeepSeek/远程视觉不是本地OCR或上述链路的必要条件。本次不调用计费API、不上传截图；如需模型编排，原bridge的 `ask --allow-api` 和环境变量配置仍可用。
