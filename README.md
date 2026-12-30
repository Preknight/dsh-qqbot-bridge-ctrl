# dsh-qqbot-bridge

把 **DeepSeek Harness（DSH）** 接到 QQ 官方机器人：私聊里远程办公，群聊里 @ 它参与讨论。QQ 侧只负责消息收发，真正的推理、工具调用、文件读写、会话历史和权限审批都由 DSH 里的 Agent 完成。

本项目是 [MCviseron/dsh-qqbot-bridge](https://github.com/MCviseron/dsh-qqbot-bridge) 的增强 fork，当前版本 **0.11.1**。功能以本仓库默认分支和 [CHANGELOG.md](CHANGELOG.md) 为准；当前兼容测试覆盖 DSH `0.2.2-rc.5` 与 `0.3.x`（重点为模型、思考档位、权限、工作区和会话接口）。

## 主要特性

- **私聊原文直达，回复分段落 QQ**
  - 用户消息不再套旧人设、固定口吻或重复的工具说明；没有引用时，发给模型的正文就是原文。
  - 人设、回复风格和工具使用由 DSH 自己的系统提示词、Agent 预设和工具目录负责。
  - DSH 的过程正文、最终答复和工具活动可以按段转发到 QQ；默认 `stream_enabled=false`，用普通消息逐段发送，私聊也可开启平台流式。
- **群聊有自己的上下文规则**
  - `@机器人` 进入工作模式；不把“机器人主人”之类的框架硬塞进群友消息。
  - 以 `@` 为锚点，只带它之前最近两条闲聊，并在短时间内收集之后最多两条；按时间顺序编号，整体最多四张图。
  - 普通群聊由机器人决定是否插话；可输出静默标记保持沉默。插话判断只在配置的触发条件下进行。
- **真正的 DSH 工作区与会话切换**
  - `/切换` 读取 DSH `WorkspaceRegistry` 的真实工作区，选中后**延迟到下一真实消息才创建会话并挂载**，不造空会话。
  - 会话列表、跨工作区切换、回到上一个会话都由插件管理；不依赖 `dsh-edit-file-workspace` 或会话搬家接口。
  - 旧会话保留供 `/切回`；切换工作区或会话不自动搬运上下文。
- **模型、思考与权限在 QQ 里调**
  - 主人可用 `/模型`、`/思考`、`/权限` 查看当前会话的实时选项并切换。
  - 手动选择按 Session 保存，优先于通道自动路由；修改通道路由会清掉手动覆盖。
  - 同时兼容 DSH 0.3 的 `modelController` / `setPreset` 和 0.2.2 的 `llm` 目录 / `set(session, preset)`。
- **回合来源隔离**
  - 插件用自己为 QQ 提示词生成的 `requestId` 匹配回合来源；同一绑定会话里从 Web / 桌面端发起的回合不会转发到 QQ。
  - 流式增量、正文、审批和提问都按来源门控。
- **消息、媒体与 Markdown**
  - 回复统一按 QQ Markdown 发送；标记在代码块等非协议位置出现时按正文处理，平台不支持时降级纯文本。
  - 入站图片最多四张作为视觉输入；语音、视频、文件下载到本地 `shots/incoming`，把路径及平台转写注入上下文，单附件默认上限 50 MB。
  - 发本地文件用 `qq_send_file` 工具；旧版 `send_file` 协议行仍兼容。表情可自动匹配，也可在独立行指定。
- **远程操作与状态**
  - 工具审批只发给主人单聊，按钮和文字回复都支持；超时按拒绝。
  - `/停止` 中断当前回合但保留后续排队消息；所有列表每页 10 项并支持翻页。
  - `/状态` 显示当前工作区、会话、模型、权限、运行状态与上下文窗口占用；`/上次回复` 可从 DSH 持久日志重看完整答复。

## 架构

```text
QQ 群聊 / 单聊
    │  QQ 开放平台官方 Bot API v2（WebSocket 事件 + 媒体上传）
    ▼
bot/   Python 机器人进程
    │  ── POST /inbound、/switch-workspace 等 ──▶
    │  ◀── GET /pull（长轮询回复、审批、提问）──
    ▼
plugin/   DSH Host 插件 dsh-qq-bridge（本地 HTTP 127.0.0.1:39061）
    │  ctx.sessionController.create / prompt / selectModel
    │  ctx.workspaceRegistry、ctx.sessionQuery、审批与事件
    ▼
DSH Session / Workspace / Agent（同样显示在 DSH GUI）
```

- 一个 QQ 群或私聊绑定一个 DSH Session；同一时刻由插件管理其当前控制目标、工作区作用域和可切回的旧会话。
- 本地桥只监听回环地址并校验 `x-bridge-token`；机器人通过长轮询接收事件。
- 审批、提问和文件发送都走这条桥，不修改 QQ SDK；`viseron-qqbotpy` 只作为依赖使用。

## 环境要求

- **DSH**：`0.2.2-rc.5` 或 `0.3.x`（兼容范围见上文；具体新版本行为以 DSH 发布说明为准）。
- **Python**：推荐 3.12（一键安装脚本要求 3.10+），依赖见 [bot/requirements.txt](bot/requirements.txt)。
- **系统**：Windows 10/11 是主要支持环境；其他系统可不用 `.bat` 脚本，手动启动 Python 进程。
- **QQ 开放平台机器人**：已创建机器人并取得 `AppID` / `AppSecret`；需要的消息事件按 [docs/INSTALL.md](docs/INSTALL.md) 配置。

## 快速开始

完整配置（profile、`cordis.patch.yml`、权限、首次验收与故障排查）见 **[docs/INSTALL.md](docs/INSTALL.md)**；环境变量和运行时开关见 **[docs/CONFIG.md](docs/CONFIG.md)**。

### 1. 装 DSH 插件

`plugin/` 是纯 ESM 的 DSH Host 插件，无第三方运行时依赖。将仓库放到本机后，把 `plugin/` 以本地 link 或 npm 包安装进 DSH profile，并加入 bundle；然后按 [docs/INSTALL.md](docs/INSTALL.md) 写好桥接端口、token 与状态文件路径，重启 DSH。

也可以在 DSH 的设置页安装/启用插件后，使用内置的「QQ 机器人」设置页完成机器人环境准备。

### 2. 装并启动机器人

```bat
cd 项目目录
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r bot\requirements.txt
copy bot\.env.example bot\.env
```

编辑 `bot/.env`，至少填好：

```ini
APPID=你的机器人 AppID
APPSECRET=你的机器人 AppSecret
BRIDGE_TOKEN=与 DSH profile 的 qq-bridge.config.token 完全一致
```

启动：

```bat
.venv\Scripts\python.exe -u bot\main.py --supervise
```

机器人运行后打开 `http://127.0.0.1:39062/` 可查看设置与运行状态。`bot\run-bot.bat` 作为后台启动入口，会优先探测同级 `venv`、conda 环境或 PATH 中的 Python；使用上面的 `.venv` 时请直接用 `.venv\Scripts\python.exe` 或 `.venv\Scripts\pythonw.exe` 启动。若要长期挂起，请参考 [docs/CONFIG.md](docs/CONFIG.md) 的启动方式说明；停止用 `--stop` 或 `bot\stop-bot.bat`。

> DSH 插件启用后也可以由它接管机器人进程生命周期；安装前请确认没有另一个同 AppID 的 supervisor 在运行。

### 3. 第一次验证

1. 在 QQ 私聊机器人一句，第一条消息会认领主人并创建/绑定会话。
2. 私聊发 `/状态`，应返回当前会话、工作区、模型和权限信息。
3. 执行一个需要越权的操作，主人单聊应收到审批卡片；允许后才继续。
4. 发 `/工作区` 查看 DSH 已登记的工作区，再用 `/切换 <序号|标题|路径>` 选择；下一条真实消息会在目标工作区创建并挂载新会话。
5. 群聊中 @ 机器人 `/帮助` 可查看当前可用命令。

## QQ 命令

以下命令不区分私聊/群聊的均以私聊和群聊中 @ 机器人为准；只列常用入口，`/帮助` 会显示实际启用项。

| 命令 | 说明 |
|---|---|
| 直接发消息 / `@机器人` | 把消息送入当前绑定的 DSH Session，回复回到原会话 |
| `/切换`、`/工作区`、`/ws` | 列出 DSH 已登记工作区；带参数时只选定工作区，下一条真实消息才在该工作区新开会话 |
| `/会话`、`/sessions` | 列出当前工作区中的会话；`/会话 <序号\|标题>` 切到已有会话 |
| `/切会话 <序号\|标题\|session id>`、`/switch` | 直接切到指定会话；工作区跟随目标会话 |
| `/切回`、`/返回`、`/back` | 回到上一个会话及其工作区；工作区尚未发消息时只撤销待生效选择 |
| `/新会话`、`/reset` | 清空绑定，在当前作用域内新开 Session；没有选择工作区时沿用默认 `cwd` |
| `/模型`、`/model` | 列出模型、当前会话模型与通道路由；`/模型 <序号\|名称\|provider/id>` 切换，支持“自动”“默认” |
| `/思考`、`/thinking`、`/reasoning` | 列出当前模型真实支持的思考档位并切换；“默认”回模型默认档位 |
| `/权限`、`/permission`、`/perm`、`/pr` | 列出 DSH 权限预设并切换当前会话；仍按 DSH 的审批规则执行 |
| `/状态`、`/status`、`状态` | 当前会话、工作区、模型/思考档位、权限、运行状态与上下文窗口用量 |
| `/停止`、`/stop` | 仅主人：中断当前回合，不清空已排队的下一条消息 |
| `/上次回复`、`上次回复` | 仅主人（群聊限原主人）：从 DSH 持久会话日志读取最近一条可见的完整助手答复 |
| `/上一页`、`/prev`、`/下一页`、`/next` | 翻动最近一份列表；工作区、会话、模型、思考、权限、消息池、会话用量均每页 10 项 |
| `/窗口`、`/截图 [标题\|前台]` | `capture_enabled` 打开时：列出可见窗口或截取指定/前台窗口并发回 QQ |
| `/绑定` | 群内把自己绑定为本群主人 |
| 按钮「允许 / 拒绝」或文字「允许 / 拒绝」 | 主人单聊中的审批交互 |
| `/帮助` | 查看命令与当前配置摘要 |

模型、思考与权限切换仅主人可用；群友无权读取其他会话历史或修改这些设置。

## 控制标记与入站转义

- 控制标记只在协议位置生效：静默标记 `NO_REPLY` 只认“整段仅有该标记”，`join:N` 只认段首，`send_file` / `sticker` 只认独立成行的协议指令；行内代码、代码块和普通句子里提到它们会按原文保留。完整规则在 [plugin/README.md](plugin/README.md) 与对应测试中。
- 模型发文件优先用 `qq_send_file` 工具（可拿到成功/失败回执）；旧 `send_file` 协议行仍可用。
- 若入站消息正文确实以半角 `/` 开头（例如正文就是 `/状态`），在整条消息最前面写 `\/`：只有这个开头组合会还原成字面 `/` 并旁路指令识别。`//` 不是转义，普通 `/状态` 仍照常执行命令。

## 安全边界

- `.env`、真实凭据、运行状态、日志、截图和插件 `plugin/state/` **不入库也不打包**；仓库只有 `.env.example`。提交前请运行脚本或人工确认没有真实 AppID、AppSecret、openid 或 token。
- 桥接端口只接受回环连接，并校验 `x-bridge-token`；不要把 `39061` 直接暴露到公网。需要跨机时请自建 TLS 反向代理并额外隔离权限。
- 审批和提问只发主人单聊；群友点击按钮会被拒绝。DSH 的权限预设仍生效，`/权限` 不是跳过审批。
- 发送本地文件受 `SEND_FILE_ROOTS` 约束；机器人只接收配置允许的通道/群。
- 同一个 `AppID` 只能运行一个网关进程，避免与同一机器人的其他客户端争抢连接。

## 已知限制

- 一个会话一次只处理一个回合；运行中收到的同一会话消息会排入队列，受 `stale_prompt_s` 限制，过旧会丢弃。
- QQ 被动回复窗口约 5 分钟、同一消息最多回复 5 次；更晚或更多的回复会尝试主动消息，可能受平台额度限制。
- 群全量消息（看非 @ 消息）依赖 QQ 开放平台的 `GROUP_MESSAGE_CREATE` 权限与审核；未开通时只有 @ 和命令可用。
- 按钮渲染依赖 QQ 客户端版本，文字「允许 / 拒绝」始终是兜底。
- 图片入站最多 4 张；普通图片走视觉输入，不重复作为文件附件注入。附件下载失败或超过大小限制时会在上下文中说明。
- 同一绑定 Session 中从 DSH Web/桌面端发起的回合不转发到 QQ；未绑定的其他会话默认不向 QQ 外泄，开启 `takeoverAllSessions` 时的非 QQ 会话归主人私聊。
- 工作区切换和会话切换不自动继承上下文；要延续同一对话，请用 `/会话`/`/切会话` 选回旧 Session，或用 `/切回` 撤销切换。

## 目录结构

```text
.
├─ bot/                 Python QQ 机器人：事件、媒体、命令、队列、设置页后端
├─ plugin/              DSH Host 插件：桥接、会话/工作区/模型权限、设置页前端
│  ├─ lib/index.js       插件入口与事件/接口实现
│  ├─ lib/server.js      回环 HTTP + 长轮询事件队列
│  ├─ lib/store.js       会话、作用域、手动选择等持久化
│  ├─ test/*.test.mjs    Node 离线回归（含旧宿主兼容夹具）
│  └─ README.md          插件配置与实现细节
├─ docs/                安装、配置、设计与工作流
├─ assets/              表情包等资源
├─ CHANGELOG.md         版本记录
└─ LICENSE              Apache-2.0
```

运行生成的 `shots/`、`logs/`、`bot/logs/`、`bot/state.json`、`plugin/state/` 与 `.venv` 均属于本地状态，不会进入源码压缩包。

## 兼容性说明

- **DSH 0.3.x**：模型目录优先用 `modelController.catalog()`，权限优先用 `permissionPresets.setPreset({ sessionId, preset })`；工作区通过 `workspaceRegistry` 与 `sessionController.create({ cwd })` 挂载。
- **DSH 0.2.2-rc.5**：没有 `modelController` 时从注入的 `llm.listProviders()` / `listModels()` / `resolveModelInfo()` 建目录，默认项取 `agentDefaultModel.currentSelection()`；`selectModel` 同时兼容 `{ selected }` 与平铺返回；权限回退 `permissionPresets.set(session, preset)`；旧 `WorkspaceRegistry` 的 `list` / `resolveByPath` / `create` / `attachSession` 同样可用。
- 旧版本兼容通过从 npm 获取的 0.2.2-rc.5 类型与接口行为夹具验证；若你的 DSH 是其他大版本或插件接口有变更，请先以 `CHANGELOG.md` 对应版本说明为准。
- 切换工作区/会话不依赖私有搬家接口；`/分组` 旧会话搬迁失败时会保留原会话与上下文，不重建空会话。

## 开发与测试

- Node 测试：使用 DSH 自带 Node 或 Node 22.19+/24+ 运行 `plugin/test/*.test.mjs`（项目用原生 `node --test`）。
- Python 测试：在 `bot/` 虚拟环境中逐个运行 `bot/test_*.py`；当前回归覆盖 Node 23 组、Python 37 组。测试会创建临时目录，建议在干净工作树运行并清理测试产物。
- 设置页前端修改前先看 [plugin/docs/settings-ui-rules.md](plugin/docs/settings-ui-rules.md) 和 `plugin/test/settings-ui.test.mjs`。
- 版本发布由 `plugin/package.json` 决定，变更请同步更新 [CHANGELOG.md](CHANGELOG.md)；详细开发约定见 [docs/WORKFLOW.md](docs/WORKFLOW.md) 与 [AGENT.md](AGENT.md)。

## 许可

Apache-2.0，详见 [LICENSE](LICENSE)。
