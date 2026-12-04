# 雷电模拟器 + MAA 配置指南（Windows，供第二台电脑复现）

> 本文件由第一台电脑（`C:/path/to/LDPlayer` 安装雷电 9）实测整理，用于在另一台 Windows 电脑上：
> 1. 安装并配置雷电模拟器 9；
> 2. 把 MAA 的连接从 BlueStacks（蓝叠）切换到雷电；
> 3. 打开「LD 截图增强模式」（LDExtras），把截图耗时从几百毫秒降到个位数毫秒。

## 0. 本机实测环境（基准）
| 项 | 值 |
|---|---|
| 模拟器 | 雷电模拟器 9.2.2.0（64 位） |
| 安装路径 | `C:/path/to/LDPlayer` |
| 实例编号 | `1000`（自定义实例；默认实例为 0） |
| ADB 序列号 | `emulator-5554`（端口 = 5555 + 实例编号×2 − 1） |
| 分辨率 / DPI | 1920×1080 / 280 |
| CPU / 内存 | 8 核 / 8192 MB |
| 帧率 | 60 FPS（**不要开高帧率/插帧**，MAA 识别需要 60） |
| ASTC | 开启 |
| 垂直同步 | 关闭 |
| Root | 开启 |
| ADB 调试 | 开启（`adbDebug: 1`） |
| MAA | v6.23.2（GUI），MaaCore 同版本 |

实测：走 LDExtras 时 `screencap` 约 **7 ms**；走普通 adb 截图约 1.5 s。

## 1. 安装雷电模拟器 9
1. 从雷电官网下载 **LDPlayer 9** 安装包（64 位）。
2. 安装时选择自定义路径（例如 `C:/path/to/LDPlayer`），**不要**装到中文/带空格路径。
3. 安装程序可能会提示关闭 Hyper-V/内核隔离；按提示处理并重启（见第 5 节）。
4. 启动雷电，进入「设置」：
   - **性能**：CPU 8 核、内存 8192 MB、帧率 60
   - **显示**：分辨率 1920×1080、DPI 280
   - **其他**：开启 Root、开启 ADB 调试、ASTC 开启、垂直同步关闭
5. 记下实例编号：默认实例是 `0`；如果你像本机一样用了自定义实例，编号在
   `安装目录\vms\config\leidian<编号>.config` 里（本机是 `leidian1000.config`）。
6. 确认 ADB：
   ```powershell
   & "C:/path/to/LDPlayer\adb.exe" devices
   # 期望输出：emulator-5554    device   （实例 1000）
   # 默认实例 0 则是：emulator-5554  device
   ```
   没有设备时：雷电设置里重新勾选 ADB 调试，或重启雷电。

## 2. MAA 从蓝叠（BlueStacks）切换到雷电
1. 关闭 MAA 和蓝叠模拟器。
2. 打开 MAA → **设置 → 连接设置**：
   - 「连接配置」从 `BlueStacks` 改为 **`LDPlayer`（雷电模拟器）**
   - **模拟器路径**：`C:/path/to/LDPlayer\`（填安装目录，不是 exe）
   - **实例编号**：`1000`（默认实例填 `0`）
   - **ADB 路径**：`C:/path/to/LDPlayer\adb.exe`（MAA 一般能自动检测到）
   - **连接地址**：`emulator-5554`（实例 0 则为 `emulator-5554`）
   - 触控模式：`MiniTouch`
3. 若之前配置过蓝叠的 extras，确认 `BlueStacks` 的 `IsEnabled` 为 `false`，只保留
   `LDPlayer` 的 `IsEnabled: true`。
4. 重启 MAA，点「连接测试 / 截图测试」确认能连上。

对应 MAA 配置片段（`config/gui.new.json` → `ConnectSettings`）：
```json
{
  "Config": "LDPlayer",
  "AdbPath": "C:/path/to/LDPlayer/.\\adb.exe",
  "Address": "emulator-5554",
  "TouchMode": "MiniTouch",
  "Extras": {
    "LDPlayer": {
      "IsEnabled": true,
      "EmulatorPath": "C:/path/to/LDPlayer/",
      "ManualSetIndex": false,
      "InstanceIndex": 1000
    },
    "BluestacksExtra": { "ConfigKeyword": "", "ConfigPath": "" }
  }
}
```

## 3. 打开「LD 截图增强模式」（快速截图增强）
1. MAA → **设置 → 连接设置**，勾选 **「启用 LD 截图增强模式」**（部分版本叫
   「LDExtras / LD 截图增强」）。
2. 前提（缺一不可）：
   - MAA 6.x（本机 v6.23.2 实测可用）
   - 雷电 9，且上面的**路径 + 实例编号**填写正确
   - 模拟器帧率 **60 FPS**（不要开高帧率/插帧）
   - 分辨率不要过高（本机 1920×1080 可用；2560×1440 部分雷电版本会失效）
3. 点「截图测试」：
   - 成功：耗时通常 **几毫秒到几十毫秒**
   - 失败：红字「LD截图增强未生效，请检查相关设置」→ 检查第 2 步路径/编号，
     关闭高帧率，必要时以管理员身份运行 MAA/雷电
4. 本项目的 `arkbridge/maa_runner.py` 走的是 MaaCore 等价接口：
   ```python
   Asst.set_connection_extras("LDPlayer", {
       "path": r"C:/path/to/LDPlayer/",
       "index": 1000,
       "pid": <dnplayer.exe 的 PID>,
   })
   ```
   实测截图 ~7 ms。

## 4. 常见问题
| 现象 | 处理 |
|---|---|
| `adb devices` 没有设备 | 雷电设置重开 ADB；或 `adb kill-server && adb start-server` |
| MAA 连上但截图 300–600ms | 未启用 LD 截图增强，或路径/实例号错误 |
| 提示「LD截图增强未生效」 | 核对路径、实例编号、60FPS；管理员运行；换 1920×1080 |
| 游戏画面卡顿/识别不稳 | 关掉雷电「高帧率/插帧」，帧率固定 60 |
| Hyper-V 导致 VT 不可用 | 见第 5 节 |

## 5. Hyper-V / 虚拟化说明
- 雷电 9 安装/运行时如果检测到 Hyper-V，可能走 NEM 兼容模式，性能下降。
- 本机实测：`VBox.log` 出现 `HM: HMR3Init: Attempting fall back to NEM`，但模拟器可正常跑，
  MAA 也能用；若要最佳性能，可在需要时关闭 Hyper-V（`bcdedit /set hypervisorlaunchtype off`
  后重启），用 WSL2/Docker 时再改回 `auto`。
- 相关脚本见本机 `<LOCAL_TOOLS_DIR>/ldplayer-vt-toggle`（未上传到本仓库，可按需复制）。

## 6. 验收清单
- [ ] `adb devices` 能看到 `emulator-5554`（或你的实例端口）
- [ ] MAA 连接设置 = LDPlayer，路径/实例号正确
- [ ] 勾选「启用 LD 截图增强模式」后截图测试为毫秒级
- [ ] MAA 能正常跑「开始唤醒 → 理智作战 → 基建换班」
- [ ] `arkbridge` 的 `config.local.json` 里 `ldplayer_path` / `ldplayer_index` 与本机一致

## 7. 本项目相关文件
- `config.example.json` / `config.local.json`：`ldplayer_path`、`ldplayer_index`、`serial`
- `arkbridge/maa_runner.py`：LDPlayer extras + `deployment_with_pause=0`
- `docs/ldplayer/leidian1000.config.sample`：本机雷电实例配置（已去掉设备标识，仅保留可复用项）
