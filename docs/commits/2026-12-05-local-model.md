# 2026-12-05 本地模型接入提交补记

原提交已进入公开仓库的 `main`。本页补录两笔提交缺失的中文正文，方便逐项审阅。

## 726bccc · 实现与测试

### 背景

原有 `ark.py ask` 默认使用云端环境变量，非回环 HTTP 被传输层拒绝。用户需要通过免密钥的 OpenAI 兼容服务调用 `arknights-vl`，支持文本和图片输入，并能用 `doctor` 查看服务公布的模型 ID。

### 改动

- `arkbridge/model.py`：`ModelConfig.from_provider()` 解析 cloud/local 配置及 CLI 覆盖项。空 `api_key_env` 省略 Authorization；`_request_headers()` 校验 URL 和认证条件；`_opener()` 为本地模式禁用环境代理，保留重定向拦截。`ModelClient.complete()` 继续走 chat completions，按 `send_tools` 决定是否发送函数定义。`probe_local_models()` 以 2 秒网络 I/O 超时请求模型列表，返回模型 ID、可达性及必要的提示。
- `arkbridge/config.py`：增加 `local_base_url`、`local_model`、`local_api_key_env`，默认空字符串，校验类型并去除首尾空白。允许示例里的 `_comment_local_model` 字符串。
- `config.example.json`：新增三个可选空字段和回环隧道示例说明。
- `arkbridge/__main__.py`：`ask` 支持 `--provider cloud|local`、`ARK_MODEL_PROVIDER`、`--model-tools` 及原有模型参数覆盖。本地默认回环地址和 `arknights-vl`，本地客户端也供视觉定位使用。
- `arkbridge/doctor.py`：选中 local 或配置本地 URL 时，额外输出 `model.local`。请求模型目录，无 chat 推理或设备输入；探测问题作为提示返回。
- `tests/test_local_model.py`：新增 9 个参数化展开后的用例，覆盖免认证图片请求、CLI 与环境变量选路、云端回归、本地显式启用工具、doctor 成功/失败、非回环 HTTP 认证拒绝及示例配置读取。

### 关键决策

- 本地配置使用独立环境变量和默认值，以免切换端点时复用云端密钥。云端非回环连接沿用 HTTPS 约束；显式 local 可使用免认证的非回环 HTTP，以覆盖用户的局域网场景。此处允许的行为以实际实现为准。
- local 默认只发文本与图像 chat，因为服务已明确提供这两种能力。函数工具由 `--model-tools` 显式打开。
- `doctor` 读取目录，探测失败继续输出其他诊断结果。这样能验证地址和模型名，无需执行生成或处理截图。

### 验证

- `.venv312/Scripts/python.exe -m pytest -q --basetemp $testTemp` → 332 passed、44 warnings、38 subtests passed，29.03s，返回码 0。`$testTemp` 为此次指定的唯一测试临时目录。警告来自既有 Pillow 弃用 API。
- `git diff --cached --check` → 无输出，返回码 0。

### 影响与风险

- 未选择 local 时，云端沿用 `ARK_MODEL_BASE_URL`、`ARK_MODEL_ID` 和既有密钥变量。发送模型请求仍需 `--allow-api`。
- 局域网 HTTP 请求是明文。跨主机发送截图时可用 SSH 隧道或 HTTPS。目录可达只证明该服务能返回目录，图片和工具调用能力取决于服务配置。

### 后续

- 本次历史实现验证用的是测试替身或临时 HTTP 服务。真实模型的文本、截图请求及端到端延迟等待联调记录。

## c96d2c2 · 使用文档

### 背景

本地模式发布后，Windows 用户需要可复制的 SSH 转发命令，并需要知道所选端点、免认证条件和 `doctor` 警告如何解释。

### 改动

- `README.md`：新增「本地模型服务」快速入口，包含隧道、`--provider local`、`--screenshot` 和模型目录检查。
- `docs/model-api.md`：新增同名章节，说明 `18100:127.0.0.1:8100` 端口转发、回环 `/v1` 地址、参数优先级、空密钥、局域网 HTTP、2 秒目录探测及函数工具开关。

### 关键决策

- README 放最短运行路径，完整配置优先级放接口文档，方便快速使用和后续维护。示例使用 `<server>` 与 `127.0.0.1`，使公开文本可直接共享。

### 验证

- `git diff --check` → 无输出，返回码 0。
- `git push origin main` → 公开仓库从 `7998167` 更新到 `c96d2c2`，返回码 0。随后 `git status --short --branch` 输出 `## main...origin/main`。
- 真实 SSH 和图片推理命令作为使用示例记录，原提交时未在实际服务上执行。

### 影响与风险

- 文档所示命令需要本地环境、可用的 SSH 主机或别名及已启动的兼容服务。启用截图选项会将当前画面发送到选定端点。

### 后续

- 待实机联调后补充实测结果和故障排查证据。
