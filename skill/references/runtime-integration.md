# 接收方 Agent 接入说明

## 1. 环境

- Windows 10/11 64 位
- Python 3.12（本机 `.venv312`）
- Android 模拟器：雷电 9（推荐，支持 LD 截图增强）或蓝叠 5
- MAA（MaaCore）：`maa_install_dir` 指向 MAA 根目录

```powershell
python -m venv .venv312
.\.venv312\Scripts\pip install -r requirements-windows.lock.txt
```

## 2. 配置（`config.local.json`）

```json
{
  "adb_path": "C:/path/to/LDPlayer/adb.exe",
  "serial": "emulator-5554",
  "maa_install_dir": "C:/Users/<you>/Downloads/MAA-v6.4.0-win-x64",
  "ldplayer_path": "C:/path/to/LDPlayer/",
  "ldplayer_index": 1000,
  "output_dir": "data/runs"
}
```

字段与更多说明见 `config.example.json`、`docs/ldplayer-setup.md`。
`ldplayer_path` / `ldplayer_index` 用于 MaaCore 的 LD 截图增强（extras）；留空则只用 ADB 截图。

## 3. 连接与自检

```powershell
& "C:/path/to/LDPlayer\adb.exe" devices      # 期望 emulator-5554  device
python ark.py doctor             # 看 adb / game / maa / templates
```

`doctor` 输出里的 `blockers` 不为空时，先解决再执行任务。

## 4. 调用约定（给 Agent）

- **只读优先**：`observe` / `identify-screen` / `daily-preview` / `tasks plan` 都不操作游戏
- **执行需授权**：`tasks run --execute`、`maa-run --execute`、`tap-verified --execute`
- **JSON 输出**：所有命令输出 JSON，失败时 `{"error": "...", "detail": "..."}` 且退出码非 0
- **证据**：执行后读 `data/runs/<run_id>/`；没有 `summary.json` 的运行视为未完成
- **续跑**：`tasks resume --run <dir> --check-only`，返回 `continue_remaining=true` 才继续

## 5. 页面准备清单（执行前）

- 游戏已登录、已进入目标页面（关卡详情 / 仓库 / 基建）
- 没有弹窗遮挡（活动公告、更新提示、数据同步）
- 模拟器分辨率 1920×1080、帧率 60
- MAA GUI 未占用 ADB（否则 MaaCore 会 fail-closed）

## 6. 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功（dry-run 或执行成功） |
| 2 | 参数/配置/环境错误（未执行） |
| 3 | 执行失败或被拒绝（检查 stdout.log） |

## 7. 已知限制

- Copilot 作业必须与当前关卡匹配；干员缺失会失败
- 事件地图节点点击热区可能偏移（见 `docs/rsi/next-session-runbook.md`）
- LD 截图增强需要雷电 9 ≥ 9.1.32；雷电 14 未获官方支持声明
