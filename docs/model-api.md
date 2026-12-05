# 模型接口与只读 Agent

`arkbridge.model.ModelClient` 使用 Python 标准库 `urllib` 调用 OpenAI 兼容的 `/chat/completions`。它同时支持文本模型与本地/远程视觉模型；能力取决于实际 endpoint 是否支持图像和工具调用。默认模型标识为 `deepseek-flash`，这只是配置默认值，不保证服务端提供该名称或支持图片。

配置字段：`ModelConfig(base_url, model_id, api_key_env, timeout=60, max_tokens=2048, temperature=0.2)`。未显式传入时，`base_url` 读取 `ARK_MODEL_BASE_URL`（默认 `https://api.deepseek.com`），`model_id` 读取 `ARK_MODEL_ID`；`api_key_env` 由 CLI `--api-key-env` 指定（默认 env `ARK_MODEL_API_KEY_ENV`，否则 `DEEPSEEK_API_KEY`）。密钥只在请求时读取环境变量；配置对象与响应错误不包含密钥，HTTP错误不返回服务端原文。

已实测可用端点（密钥自备、凭密钥环境变量名传入）：DeepSeek 官方 `https://api.deepseek.com`（模型 `deepseek-flash` / `deepseek-v4-pro` / `deepseek-chat`；不支持 `deepseek-v4.1-flash` 名称）；OpenCode Go 套餐 `https://opencode.ai/inference/go/openai/v1`（模型 `deepseek-v4.1-flash` / `glm-5.3-flash`，按月度额度计费）。注意 `https://opencode.ai/zen/v1` 是另一个按量计费池，Go 套餐额度不覆盖，返回 402。每个请求固定发送自报 `User-Agent: arkbridge/…` 与进程内稳定的 `x-opencode-session` 会话头——这是 Go 网关的合法客户端识别要求（见 https://opencode.ai/v2/docs/console/go/ ）。

客户端必须显式设置 `allow_api=True` 才能发送请求；CLI 对应 `--allow-api`。导入模块、创建客户端和离线测试均不触发请求。云端远程地址使用 HTTPS；本地模式的连接与认证规则见下文。请求失败不自动重试，避免意外增加付费调用。每轮默认最多2048输出token，但费用仍由服务端计费规则决定。

客户端禁止所有HTTP重定向，包括同站跳转，避免将Authorization或画面转发给其他地址；请直接配置最终模型URL。服务端 `finish_reason` 保存在客户端 `last_response_metadata` 中，不注入 assistant 协议消息。Agent 将 `length` 标记为 `incomplete`、`content_filter` 标记为 `content_filtered`，未知或与工具调用不一致的结束原因标记为 `provider_error`，这些响应中的工具一律不分发。缺少该元数据的离线回放客户端保留原有行为；真实服务端缺少结束原因则按异常处理。

`Agent(client, bridge, max_rounds=6, max_tool_calls=24).run(task, attach_observation=False)` 按显式白名单分发只读工具。新增的任务入口使用 `plan_craft` 和 `plan_maa` 预览，使用 `get_run_report` 回查执行证据。Bridge 需提供 `.schemas()`、`.call(name,args)`、`.image_path(observation_id)`。每轮保留 assistant 的完整 `tool_calls` 和服务端返回的 `reasoning_content`，按工具调用 ID 追加 tool 消息。该字段用于维持服务端对话协议，应保留在协议层。

`attach_observation=True` 会先调用 `observe_game`，并将对应本地图片编码为 base64 data URL 放入用户消息，因此开启后画面会被发送到你配置的模型 endpoint。图片上限20MiB，支持 PNG/JPEG/WebP/GIF。不支持图片的文本 endpoint 应保持该选项关闭，并通过独立视觉 endpoint 运行 `propose_ui`。

模型在工具循环中调用 `observe_game` 时，Agent 同样会读取对应观测图片，在本轮全部 tool 响应结束后追加携带 `observation_id` 和 base64 图片的 user 消息，供下一轮模型查看。读图失败仅返回稳定的 `observation_image_unavailable` 分类，不返回本地读取异常或伪称模型已看到图像。工具调用超过上限时保留对应 tool 错误响应，但不执行超出的工具。

`propose_ui(client,image_path,target)` 请求视觉模型返回0–1000坐标的点/框，检查JSON与边界后返回 `proposal_only=true,executed=false`。定位是候选，不能当成已执行动作或已验证成功。此模块没有点击、拖动、滚动、任意shell或MAA启动工具。

视觉请求同样检查结束原因：真实客户端只有 `finish_reason=stop` 才能接受候选，即使截断响应恰好包含完整 JSON 也拒绝；缺少元数据的离线回放客户端仍可测试。

`run` 返回 `status,answer,messages,rounds,tool_calls,executed`。`messages` 包含图像与服务端协议字段，调用方不应默认写入公开日志；CLI应只显示 `answer` 和必要状态。达到轮数或工具数上限时停止，返回明确状态，不声称完成任务。

离线测试：`python -m unittest discover -s tests -p test_agent.py -v`，使用文本回放和临时 localhost HTTP 服务，无需账号、API key或付费模型调用。

## 本地模型服务

Windows 上先打开一个 PowerShell 窗口，建立 SSH 隧道并保持窗口运行。将 `<server>` 替换为你的 SSH 主机名或 SSH 别名。

```powershell
ssh -N -L 18100:127.0.0.1:8100 "<server>"
```

在另一个 PowerShell 窗口运行以下命令。选择 `local` 后默认连接 `http://127.0.0.1:18100/v1`，模型 ID 为 `arknights-vl`，请求省略 `Authorization`。

```powershell
$env:ARK_MODEL_PROVIDER = "local"
python ark.py doctor
python ark.py ask "报告当前界面" --allow-api --screenshot
```

也可单次运行 `python ark.py ask "你好" --provider local --allow-api`。本地地址和模型可通过 `--base-url` / `--model`、环境变量 `ARK_LOCAL_MODEL_BASE_URL` / `ARK_LOCAL_MODEL_ID`、或 `config.local.json` 中的 `local_base_url` / `local_model` 配置，优先级依次递减。私有局域网也可使用明确配置的免认证 HTTP 端点。需要密钥时使用 HTTPS 或本机隧道，并用 `--api-key-env`、`ARK_LOCAL_MODEL_API_KEY_ENV` 或 `local_api_key_env` 指定密钥的环境变量名；空字符串省略认证头。

`doctor` 在选择本地模型或配置本地地址时，对其执行一次 `GET /v1/models`，网络 I/O 超时为 2 秒。输出的 `model.local` 包含配置的模型 ID、服务公布的 ID 和可达性，连接失败或模型缺失时给出提示。探测仅请求模型列表。

本地模式默认使用普通文本和图片 chat。服务启用了 OpenAI 兼容的函数调用时，可加 `--model-tools`。截图发送仍需 `--allow-api`。默认的 `cloud` 模式继续读取 `ARK_MODEL_BASE_URL`、`ARK_MODEL_ID` 和 `DEEPSEEK_API_KEY`。

### 按需启动

服务通常关闭。一次冷启动约 77 秒，实际耗时取决于共享 GPU 状态。使用结束后停服释放显存。

1. 在一个 PowerShell 窗口建立隧道，保持窗口开启。将 `<server>` 替换为你在 SSH 配置中的主机别名。

   ```powershell
   ssh -N -o ExitOnForwardFailure=yes -L 18100:127.0.0.1:8100 "<server>"
   ```

2. 在另一个窗口，从 bridge 仓库运行启动检查，再调用模型。下面的远端相对路径从 SSH 登录目录解析，按实际部署调整。

   ```powershell
   $env:ARK_LOCAL_LLM_SSH_HOST = "<server>"
   $env:ARK_LOCAL_LLM_START_SCRIPT = "server/start_local_llm.sh"
   python tools/ensure_local_llm.py
   if ($LASTEXITCODE -eq 0) {
       python ark.py ask "你好" --provider local --allow-api
   }
   ```

   工具以 2 秒网络 I/O 超时探测 `http://127.0.0.1:18100/v1/models`。已公布 `arknights-vl` 时直接返回。否则以现有 SSH 配置和密钥或 agent 调用远端脚本，再等待隧道端的模型目录就绪。默认启动预算为 240 秒。可用 `--ssh-host`、`--ssh-port` 或环境变量 `ARK_LOCAL_LLM_SSH_HOST`、`ARK_LOCAL_LLM_SSH_PORT` 指定连接。修改 `--local-port` 或 `--service-port` 时同步调整端口转发和 `ask` 的本地地址。

3. 确认共享服务的本轮请求已结束后停服，再用 Ctrl+C 关闭隧道。若指定了非默认 SSH 端口或服务器脚本路径，停服时使用相同部署配置。

   ```powershell
   ssh "<server>" "bash server/stop_local_llm.sh"
   ```

返回码 `2` 表示 SSH 配置或连接问题，`3` 表示远端启动失败或超时，`4` 表示远端启动日志报告显存不足，`5` 表示远端报告已就绪但本地目录未就绪，此时检查隧道、端口和模型 ID。
