# 有限 MaaCore 适配

`MaaRunner(config).run(module, execute=False, timeout=120)` 默认只返回具体计划，不启动程序、不加载 DLL、不创建输出目录。仅 `execute=True` 可执行；不接受任意任务名或参数透传。

| module | 官方任务 | 参数与范围 |
|---|---|---|
| inventory | Depot | `{"enable":true}`，导航并识别仓库；不合成材料 |
| awards | Award | `enable/award=true`，仅每日/每周任务奖励；`mail/recruit/orundum/mining/specialaccess/signinevent=false` |

Award 会领取账号奖励并改变界面、物品数量。Depot 也会导航游戏，不能视为无界面副作用的纯文件读取。当前不开放抽卡、刷图、购买、招募、基建或其他资源消耗任务，不调用旧 `run_daily`。

## 本机依据

安装目录：`C:/path/to/MAA-win-x64`。本次只读检查中 `MAA.exe` 文件版本是 6.21.4；目录名不是实际版本。实际执行时版本由 `asst.get_version()` 返回。

本机官方绑定 `Python/asst/asst.py` 提供 `Asst.load(path,user_dir)`、`connect(adb,address,config)`、`append_task/start/stop/running`，`Python/asst/utils.py` 定义回调消息。

Depot/Award 参数依据 [MAA 官方集成协议](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/docs/zh-cn/protocol/integration.md)；本机 `resource/tasks/tasks.json` 包含 Award/Depot 导航任务。协议 dev-v2 是动态版本，不能仅靠文档声称本机任务运行已验证。

使用蓝叠明确连接参数：`HD-Adb.exe`、`127.0.0.1:5555`、`config="BlueStacks"`、`touch_type="minitouch"`。从本机 MAA 连接配置中只选择读取了这些非敏感字段。适配器不读取账号凭据、不改 `gui.new.json`、不更新 MAA、不调用安装包中的 `sample.py`（其示例含自动更新及其他任务）。

## 控制权与隔离

执行前使用 Windows `tasklist` 查找 MAA.exe。只要 GUI 进程存在就返回 `blocked_gui_running`，不会尝试判断其空闲或杀进程。检查失败同样阻断。通过后获取与 Bridge 相同的 `ControllerLease(output_dir)`：它同时持有主机共享锁（系统临时目录下 `arknights-agent-bridge/controller.lock`）和 `output_dir/controller.lock` 局部锁；不同输出目录也不能同时取得游戏控制权。预览的 `host_controller_lock` 与 `controller_lock` 列出实际路径，不创建文件。取得租约后再次检查 GUI。

DLL 只在独立 Python 子进程中导入。`Asst.load(...,user_dir=本次运行目录/user)` 将日志/调试输出隔离到新项目。不会覆盖 MAA GUI 用户配置。原绑定的 native DLL 与资源从已配置本机目录加载。

子进程环境仅继承精确白名单的 Windows 系统运行字段，如 PATH、SystemRoot、TEMP、USERPROFILE 等，并设置本项目 PYTHONPATH 与不写字节码选项；不会继承模型 API key、token、password 等环境变量。结果不回传或保存原始 stderr 和异常原文，只给错误分类、`stderr_present` 与 `stderr_sha256`，用于比对故障。原生 MAA 用户目录日志可能含更详细的本地诊断，适配器不将其回传模型。

每次运行保存 `plan.json`、`callbacks.jsonl`、`result.json`。回调最多 2000 行，每行 details 摘录最多 4096 字符，并标记截断/丢弃数量；不会无限积累回调日志。MaaCore 自身的调试日志由其实现管理，不受 JSONL 行数上限约束。

通过前置阻断并取得控制权后，执行路径会通过 Device.capture 保存前后截图及其时间、尺寸和 SHA-256。结果的 `observations.before/after` 提供审查证据；截图失败单独记录为 `observation_errors`，不会覆盖任务自身错误或把业务标记为已验证。预览、GUI/控制器阻断路径不截图。子进程无法启动时也会保存可取得的前后截图，并返回 `worker_launch_failed`。

父进程墙钟超时写入 `stop.request`，子进程轮询并调用 `asst.stop()`。若阻塞在原生连接或无法响应，父进程等待 5 秒后终止子进程，必要时再强制结束。正常退出亦调用 stop 并销毁实例。只有本适配器子进程会被终止，不杀 MAA GUI 或模拟器。

若 terminate/kill 报错，或最终等待仍无法确认子进程退出，返回 `blocked_worker_exit_unknown`，`executed=true`、`business_verified=false`、`chain_completed=false`，并提供 `worker_pid`。此时主机及局部控制锁会持久保留，防止另一控制器接管可能仍在执行的游戏。不会自动删除这些锁；应人工确认该 worker PID 已退出、游戏控制已停止，再根据结果中两条锁路径人工恢复。不要仅依据主进程退出或锁内主进程 PID 不存在判定可以删除。

旧 `run_daily` 有 MuMu CLI 实例绑定及覆盖 MAA 连接配置的行为，不能直接通过设置蓝叠地址消除。本适配器完全不导入该控制层。

## 结果含义与验证边界

消息编号以本机官方 `utils.py` 为据：`AllTasksCompleted=3`、`TaskChainError=10000`、`TaskChainCompleted=10002`、`TaskChainStopped=10004`。仅有 AllTasksCompleted 不能证明指定链完成；必须有相同 taskchain 的 TaskChainCompleted，且没有对应链错误/停止或全局初始化/内部错误。

`chain_completed` 仅表示 MaaCore 回调确认该链正常结束。`business_verified` 永远为 false：适配器没有验证库存 OCR 全部正确，也没有逐项确认账号所有可领取奖励均已领取。输出不自动写入账号任务完成状态。

**真实 DLL 执行未测试。** 本次未加载真实 DLL、未点击游戏、未领取奖励。离线测试使用伪 worker 子进程，覆盖 preview、白名单、GUI 阻断、共享锁、超时停止请求、协议错误及回调判定。首次真实执行仍应观察实际回调与游戏前后截图，并人工确认对应业务结果。

示例（只预览）：

```python
from arkbridge.config import Config
from arkbridge.maa_runner import MaaRunner
plan = MaaRunner(Config()).run('inventory')
```

需要实际运行时，调用者须明确选择 `execute=True`；退出正在运行的 MAA GUI 后方可取得控制权。此模块当前为独立 API，没有加入默认模型只读工具列表。
