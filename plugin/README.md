# dsh-qq-bridge

> 改设置页（`lib/client.js`）前必读 [`docs/settings-ui-rules.md`](docs/settings-ui-rules.md)；
> 违反会被 `node test/settings-ui.test.mjs` 拦下（CI 也会跑）。

## 安装

**规则只有一条：profile 里的 `name` 永远是裸名 `dsh-qq-bridge`，profile 的
node_modules 里必须有同名包可解析。** 名字解析不到时 DSH 不会报错，而是让
`id: qq-bridge` 的配置静默落空（插件用默认配置跑：statePath / cwd / token 全丢）。

npm 上的包名是 scoped 的 `@mcviseron/dsh-qq-bridge`。**发布包里 CI 会自动把条目名与
client 注册 id 改成 scoped 名**，所以 npm 安装无需任何别名手段：

```bash
npm i dsh-qq-bridge@npm:@mcviseron/dsh-qq-bridge@<版本>
```

```yaml
# profile 的 cordis.patch.yml
- insert:
    - id: qq-bridge
      name: 'dsh-qq-bridge'
```

本地开发直接 link：

```bash
npm i dsh-qq-bridge@link:/path/to/plugin
```

DeepSeek Harness Host 插件：把 QQ 会话映射成 DSH Session。

- 每条 QQ 消息 → `ctx.sessionController.prompt()`（每个会话一个 Session，首次自动 `create()`）
- `ctx.on('session/event')` 捕获 `assistant/message`，`turn/end` 时把整轮文字推给机器人
- `ctx.on('approval/request')` 把审批转给主人，返回 `allowed-once` / `rejected` / `cancelled`
- 只监听已绑定的 Session，其它会话（例如 GUI 里自己开的）不会外泄到 QQ；同一绑定 Session 里的 Web / 桌面端回合也不会外泄——插件用自己为 QQ 提示词生成的 `requestId` 匹配 `user/message.source.rpcId` 判定回合来源，流式增量、正文、审批与提问都按该来源门控

设置页右上角显示当前 DSH 进程加载的插件版本（`插件 vX.Y.Z`），刷新页面即可确认是否已加载新版本。

## DSH 宿主兼容性

- **0.3.x**：模型目录优先读取 `modelController.catalog()`，模型切换调用 `sessionController.selectModel()`，返回结构兼容平铺对象与 `{ selected }` 包装；权限优先调用 `permissionPresets.setPreset({ sessionId, preset })`。
- **0.2.2-rc.5 等旧宿主**：没有 `modelController` 时从注入的 `llm`（`listProviders` / `listModels` / `resolveModelInfo`）构造目录，默认项取 `agentDefaultModel.currentSelection()`；权限回退到 `permissionPresets.set(session, preset)`。工作区通过旧的 `WorkspaceRegistry` 枚举、创建后 `attachSession` 挂载。
- **切换工作区不依赖会话搬家**：选中工作区只持久化范围；下一条真实消息才在新工作区创建并挂载会话，旧会话保留供 `/切回`。没有 `dsh-edit-file-workspace`、回环 move 路由或 move 方法不影响这条主路径；只有 `/分组` 的旧会话搬迁才尝试 move，失败时保留原会话与上下文，不重建空会话。

## 工作区与会话切换（DSH 0.3）

回环 HTTP 新增三个需要 `x-bridge-token` 的路由：`POST /workspaces`、`POST /workspace-sessions`、`POST /switch-workspace`，请求体带 `convKey`。它们读取 Host 的 `workspaceRegistry.list()`；不会根据目录名猜分组。`/switch` 的 `{ target }` 可传序号、标题或 session id，响应会带 `workspace` 信息。

`POST /switch-workspace` 只把目标写进每对话的 `scopes`（`id/title/path`），**不在这里创建空会话**：返回 `pending: true` 和空的 `sessionId`；只有下一条真实入站消息才按需 `sessionController.create({ cwd })` 并 `workspace.attachSession(sessionId)`。若当前绑定已经属于目标工作区则复用并返回 `already: true`。`/切回` 在尚未发消息时只撤销待生效的选择，不创建也不丢弃会话。状态文件 `scopes` 缺省时兼容旧状态，`/reset` 会保留已选工作区。

## 0.10.2 群聊提示词减负

- **只补 DSH 看不到的信息**：群聊输入保留 `[群聊] 发送者` 标签、必要引用、正文，以及此前因 `contextOnly` 留在插件里的未投递归闲聊；已成功送进 DSH 的消息只留在 Session 历史中，不再拼进下一条提示词。静默态后续收到真实提问时，待读上下文只附带一次，发送成功后清空；`/新会话`、切换工作区和切换会话也会丢弃旧待读上下文。
- **去掉非功能性模板**：移除群聊的 `[NO_REPLY]` 插话提示、`机器人主人本人 / 普通群友` 身份说明、口语风格句、Markdown/tool 广告；`chime`、`isOwner` 不再改变群聊包装文本。机器人侧同步移除表情用法提示，自动配表情逻辑不变。
- **保留功能性包装**：群聊发送者标签、引用内容与图片/文件说明、`qq_history` 等工具及分页、权限控制不变；`chat=True` 的判断/静默模式仍由机器人自己加 `【闲聊模式】不要调用工具。`，这是判断调用的功能约束，不属于宿主包装层。

## 0.10.1 单聊原文直达

- **无模板转发**：`composeC2cPrompt` 在无引用时原样返回用户文本，有引用时只补被引用消息的类型、作者与截断原文；不再追加人设、工具说明、回复风格或过程旁白。旧 `persona` 字段即使由老 bot 传来也会被忽略。
- **人设归 DSH**：移除设置页的旧人设开关与两个输入框，也移除宿主 `personaSent` 注入状态；群聊同时去掉发送者后面的「机器人主人本人 / 普通群友」标签。群聊其余提示词保持现状，留待单独设计。
- **自动建议**：`c2cAutoSuggest` 不再往消息里注入提示，改由 `qq_suggest` 的工具说明告诉模型「正文里不要提这些建议，此工具只服务私聊」；开关、事件传递与 SDK `suggest_prompt` 展示逻辑不变。

## 0.10.0 消息桥接增强

- **停止**：`POST /stop`（`{convKey}`）解析该对话当前会话，经 `sessionController.cancel` 中断正在生成的回合，保留队列；`GET /session-status` 只读返回模型、思考强度和权限快照供 `/状态` 展示。
- **原生跟进**：入站消息在会话 Agent 运行中时使用 `sessionController.prompt` 的 `steer` 模式，空闲时使用 `queue`；宿主拒绝 `steer` 时回落到队列并记日志。
- **Markdown 与媒体**：bot 发出的所有文本统一走 QQ Markdown（`msg_type=2`），平台拒绝时保留纯文本降级；语音、视频、文件经 `bot/media_in.py` 安全下载到 `shots/incoming`，将路径与转写注入上下文。
- **分页**：bot 侧工作区、会话、模型、思考档位、权限、消息池和全部会话用量统一每页 10 项，用 `/上一页`、`/下一页`（`/prev`、`/next`）翻页。

## 配置（profile 条目 `qq-bridge` 的 config）

| 键 | 默认 | 说明 |
|---|---|---|
| `enabled` | true | 关掉即整插件不启动 |
| `host` / `port` | 127.0.0.1 / 39061 | 回环监听地址 |
| `token` | '' | `x-bridge-token` 校验；须与 `bot/.env` 的 `BRIDGE_TOKEN` 一致 |
| `cwd` | `$DSH_HOME/qq-bridge/workspace` | 新 Session 的工作目录 |
| `statePath` | `$DSH_HOME/qq-bridge/state.json` | 会话映射持久化 |
| `approvalTimeoutMs` | 180000 | 审批等待上限，超时按 `approvalDefault` |
| `approvalDefault` | reject | 超时结果 |
| `modelProvider` / `model` / `reasoningEffort` | 空 | 未在设置页给某通道指定模型时的兜底（三项都空 = 不钉模型） |
| `autoStartBot` | true | DSH 生命周期：启动接管 bot，关闭时连带停 supervisor/child |
| `botDir` / `pythonPath` | 空 | 一键安装后由 `install.json` 提供；一般不要在 profile 里硬编码 |

设置页「模型路由」可按群聊 / 私聊分别指定模型（`settings.json` 的 `modelGroup` / `modelC2c`，下拉来自宿主 `modelController.catalog()`，目录不可用退回手填）。改完对应通道的会话在下一条消息重新 `selectModel`。

设置页「私聊」分区的 **私聊自动建议** 开关持久化为 `settings.json` 的 `c2cAutoSuggest`（默认 `false`）：打开后私聊用户消息保持原文，不附加提示词；Agent 从 `qq_suggest` 的工具说明得知可提供 1~3 条、每条 ≤20 字的建议。插件把 `suggest` 随 `stream` / `reply` 事件交给 bot，bot 用 SDK 的 `suggest_prompt` 显示在回复下方：有建议的流式回合全程 `input_mode=append`（逐帧递增 `msg_seq`，末帧正文后等 0.5 秒再发空正文 `state=20 append` + `suggest_prompt`）；无建议回合保持原版 `replace` / `state=10`。关闭时工具拒绝写入、事件不带 `suggest`。

## 一键装机器人环境

设置页「机器人环境」里的 **下载 / 配置机器人** 会在 `<DSH_HOME>/qq-bridge/` 下把机器人装好：
找系统 Python（3.10+）→ 建 `venv` → pip 装 aiohttp / Pillow / viseron-qqbotpy（直连失败自动换清华镜像）
→ 复制随包的 `bot/` 源码（跳过 state/logs/`.env`/config.json）→ 写 `bot/config.json` 的
AppID / AppSecret / 分组根目录 → 用 venv 解释器拉起 `main.py --start`（强制 `desired_running=true`）。
装完落 `install.json`，之后自动启动优先用里面的 venv 解释器；重复点会复用已有 venv。

DSH 生命周期由插件接管：DSH 启动时自动拉起 supervisor，DSH 关闭/卸载插件时写 `state/stop.flag` 并结束 supervisor 与 child。

DSH 启动时插件还会自动检查一键安装副本：版本低于当前插件，或同版本但代码与随包源码不一致时，自动跑完整一键安装流程（含按 requirements 升级 venv SDK）并重启守护进程；最新版跳过，副本版本更高时不回退。失败只记日志，仍可用「下载 / 配置机器人」或 `/install` 手动兜底。

## HTTP 路由（全部要求 `x-bridge-token`，且只接受回环来源）

| 方法与路径 | 请求 | 响应 |
|---|---|---|
| `GET /health` | — | `{ok, service: ready/waiting, conversations, pendingApprovals}` |
| `GET /status` | — | `{cwd, statePath, conversations, pendingApprovals, cursor}` |
| `POST /inbound` | `{convKey, text, senderName?, isOwner?, approvalTarget?}` | `{ok, sessionId, accepted}` |
| `GET /pull?since=<seq>&wait=<ms>` | — | `{ok, cursor, events: [{type: reply\|approval\|notice, ...}]}` |
| `POST /approval` | `{approvalId, decision: allow\|reject\|cancel}` | `{ok, approvalId, decision}` |
| `POST /reset` | `{convKey}` | `{ok, convKey}`（下次消息开新 Session） |
| `POST /last-reply` | `{convKey}` | `{ok, sessionId, texts, eventCount}`；从 DSH `sessionQuery.readSession()` 读取当前绑定会话最近最多 8 条助手正文候选，供机器人 `/上次回复` 过滤展示 |
| `POST /stop` | `{convKey}` | `{ok, sessionId, stopped, wasRunning, keptQueued}`（仅主人由 bot 侧校验；会话未加载或宿主不支持 `cancel` 时返回 `ok:false`） |
| `GET /session-status?convKey=...` | — | `{ok, sessionId, title, cwd, model, reasoningEffort, permission, running}` 只读快照 |

`convKey` 约定：`group:<group_openid>` / `c2c:<user_openid>`。

## 离线自测

```bash
node test/smoke.mjs        # HTTP 载波 + 映射存储
node test/plugin.test.mjs  # 假 Context：会话创建/提示/回合捕获/审批回传
```
