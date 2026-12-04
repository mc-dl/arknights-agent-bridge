# 环境与 adb 通道

## 实测环境（2026-11，可作样例，不要当常量）

| 项 | 值 |
|---|---|
| 模拟器 | BlueStacks 5.22.51 P64，进程 `HD-Player` |
| 安装目录 | `C:\Program Files\BlueStacks_nxt\` |
| adb | `C:\Program Files\BlueStacks_nxt\HD-Adb.exe`（不在 PATH） |
| 连接 | `127.0.0.1:5555`（`emulator-5554` 常同时出现，是同一实例） |
| 客机 | Android 9，`wm size` = 1920x1080，density 320 |
| 游戏包 | `com.hypergryph.arknights`，Activity `com.u8.sdk.U8UnityContext` |
| 窗口 | `HD-Player` 主窗口可远大于 1920x1080（缩放显示），与 adb 坐标无关 |

## 基本命令

```powershell
$adb = "C:\Program Files\BlueStacks_nxt\HD-Adb.exe"
& $adb connect 127.0.0.1:5555
& $adb devices -l
& $adb -s 127.0.0.1:5555 shell wm size
```

**截图（唯一可靠写法）**

```powershell
& $adb -s 127.0.0.1:5555 shell screencap -p /sdcard/_cap.png
& $adb -s 127.0.0.1:5555 pull /sdcard/_cap.png .\s1.png
```

> 不要用 `exec-out screencap -p > file.png`：在 PowerShell 里重定向会得到 6MB+、PNG 头被破坏的文件，`read_image` 直接报 “Unsupported or malformed image data”。

**输入**

```powershell
& $adb -s 127.0.0.1:5555 shell input tap 1440 845
& $adb -s 127.0.0.1:5555 shell input swipe 400 900 400 400 400   # 拖动
& $adb -s 127.0.0.1:5555 shell input swipe 800 500 800 500 1200  # 长按
& $adb -s 127.0.0.1:5555 shell input keyevent 4                 # 返回键
```

## 坐标是否可信

adb 注入的是**客机像素坐标**，与 1920×1080 截图 1:1。首次接管某台机子时做一次标定：

1. 截图，找一个大的、后果可逆的按钮（如主页齿轮/邮箱）。
2. `input tap` 它的中心，再截图看是否命中。
3. 命中 → 后续坐标可直接用；未命中 → 先查 `wm size` 是否被改过，不要按比例瞎缩放。

## 时序

- 普通页面切换 1.5–2.5s；进基建/加载资源 4–6s。
- **每次点击后都截图复验**，不要连点两次同一个位置（第二次可能落到新页面的别处）。
- 单条命令里 `tap + Start-Sleep + shot` 一起跑，比来回开 shell 快得多（脚本里的 `act`）。

## 用子智能体分摊读图

密集逐屏操作时，把“读图 → 报坐标/文案”丢给子智能体，主线程只做决策：

> “读 `<绝对路径>.png`，列出所有可点元素及其 1920x1080 近似中心坐标，格式 `文字 -> (x, y)`，再列关键文案。不要给操作建议。”

子智能体拿不到你的上下文，路径、分辨率、要回答的问题都要写在 prompt 里。

## 常见环境故障

| 现象 | 处理 |
|---|---|
| `adb devices` 空 | `& $adb connect 127.0.0.1:5555`；仍空则确认 `HD-Player` 在跑且蓝叠设置里开了 ADB |
| `adb` 命令打印一大段 help | 参数被当成非法值；注意别把 PowerShell 自动变量 `$Args` 当函数参数名（会静默吃掉参数） |
| 截图全黑/花屏 | 蓝叠用 OpenGL 渲染时偶发；等 1s 重截，或先 `swipe` 一下强制重绘 |
| 点击无反应但截图正常 | 该元素本就不可点（明日方舟很多卡片只是展示）；换真正的按钮，别重复点 |
| MAA 同时在跑 | 先确认 MAA 空闲（标题栏/队列无运行中），否则两路输入会互相打断 |
