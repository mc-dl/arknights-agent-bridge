# scripts

**最新更正**：[五项问题复核](../references/diagnosis-2026-11-03.md)。旧 `scan_operators.ps1` 已停用；用 `scan_roster_v2.py`（`--replay` 离线回放，默认分页采姓名，`--details` 采详情）。新工具全量实跑待验证。`ak.ps1` 现在在 MAA运行或游戏不在前台时拒绝输入，截图会验证分辨率。

| 文件 | 用途 |
|---|---|
| `ak.ps1` | adb 操作入口：shot / tap / act / swipe / hold / back / key / text / info / start |
| `crop.ps1` | 截取并放大某块区域，读小字、定位图标 |
| `ensure_game.ps1` | 确保游戏在前台：不在就启动、过标题页、点「开始唤醒」到主页；超时返回 failed |
| `scan_roster_v2.py` | OCR姓名去重、水平分页、可选详情截图；全量实跑待验证 |
| `scan_operators.ps1` | 已停用：原字节数识别与固定网格不可靠 |
| `start_mastery.ps1` | 半自动专精流程：进训练室→点空位→点第 N 个技能的 `⌃⌃`→协助者确认→**停在最终确认页**（不可逆操作不代点） |
| `wheel.ps1` | 给蓝叠窗口发 Windows 鼠标滚轮（`mouse_event`）。实测对本游戏列表无效，保留备用 |

## 用法

```powershell
cd external/arknights-bluestacks-mastery\scripts
.\ak.ps1 start                     # 打印 adb 路径、设备、截图目录
.\ak.ps1 shot s1                   # 截图 → shots\s1.png
.\ak.ps1 tap 1440 845              # 点击
.\ak.ps1 act 1440 845 s2 2500      # 点击 + 等 2500ms + 截图（推荐）
.\ak.ps1 swipe 1200 800 400 800 500
.\ak.ps1 back
.\ak.ps1 info                      # 分辨率/密度/当前焦点窗口
```

```powershell
# 游戏掉线/崩溃后一键恢复到主页
.\ensure_game.ps1                  # 返回 home / failed

# 半自动专精（停在最终确认页，需人工核对后再点 ✓）
.\start_mastery.ps1 -Skill 3       # 1/2/3 = 技能一/二/三
.\start_mastery.ps1 -DryRun        # 只截图不操作，先看状态

# 分页工具参数（实际运行前退出MAA并进入干员列表）
& 'external/maa-arknights-ai-automation\.venv\Scripts\python.exe' .\scan_roster_v2.py --help
```

```powershell
# 裁剪放大（必须绝对路径）
.\crop.ps1 -In "$PWD\..\shots\s2.png" -Out "$PWD\..\shots\s2_top.png" -X 800 -Y 10 -W 1120 -H 90 -Zoom 2.0
```

## 可配置项（环境变量）

| 变量 | 默认 |
|---|---|
| `AK_DEVICE` | `127.0.0.1:5555` |
| `AK_SHOTS` | `<skill根目录>\shots` |
| adb 路径 | 依次探测 `C:\Program Files\BlueStacks_nxt\HD-Adb.exe`、`adb.exe`、PATH |

## 依赖

- Windows PowerShell 5.1+ / PowerShell 7
- BlueStacks 开启 ADB 调试，端口 5555
- `crop.ps1` 需要 .NET `System.Drawing`（Windows 自带）
