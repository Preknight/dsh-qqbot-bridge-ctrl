/**
 * DSH 0.3 Workspace switching contract: real Host API shapes (session.list →
 * {items}, create({cwd}) does not attach by itself, attachSession is the only
 * way into a sidebar workspace). No QQ/network dependency beyond loopback.
 */
import { mkdir, mkdtemp, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { apply } from '../lib/index.js'

const failures = []
function check(condition, label) {
  if (condition) console.log(`ok   ${label}`)
  else {
    failures.push(label)
    console.log(`FAIL ${label}`)
  }
}

const dataDir = await mkdtemp(join(tmpdir(), 'qq-workspace-switch-'))
const pathA = join(dataDir, 'work', 'alpha')
const pathB = join(dataDir, 'work', 'beta')
const defaultCwd = join(dataDir, 'workspace')
await mkdir(pathA, { recursive: true })
await mkdir(pathB, { recursive: true })
await mkdir(defaultCwd, { recursive: true })

const hostRows = [
  { sessionId: 's-old-a', title: '旧会话 A', cwd: pathA, updatedAt: 1000, running: false, blank: false, agentAvailable: false },
  { sessionId: 's-old-b', title: '旧会话 B', cwd: pathB, updatedAt: 2000, running: false, blank: false, agentAvailable: false },
  { sessionId: 's-loose', title: '未分组', cwd: defaultCwd, updatedAt: 3000, running: false, blank: false, agentAvailable: false },
]
const wsA = {
  id: 'ws-alpha', title: '工作区甲', path: pathA, sessionIds: ['s-old-a'],
  async attachSession(id) { if (!this.sessionIds.includes(id)) this.sessionIds.push(id) },
  async detachSession(id) { this.sessionIds = this.sessionIds.filter(item => item !== id) },
}
const wsB = {
  id: 'ws-beta', title: 'Beta', path: pathB, sessionIds: ['s-old-b'],
  async attachSession(id) { if (!this.sessionIds.includes(id)) this.sessionIds.push(id) },
  async detachSession(id) { this.sessionIds = this.sessionIds.filter(item => item !== id) },
}
const created = []
let nextId = 0
const controller = {
  async create(request) {
    const id = `s-new-${++nextId}`
    created.push({ id, cwd: request.cwd })
    hostRows.unshift({ sessionId: id, title: `新会话 ${nextId}`, cwd: request.cwd, updatedAt: Date.now(), running: false, blank: true, agentAvailable: false })
    return { sessionId: id }
  },
  async list() { return { items: hostRows.slice() } },
  async prompt() { return { accepted: true } },
}
const registry = {
  list() { return [wsA, wsB] },
  async create(path, title) { throw new Error(`unexpected auto workspace create: ${path} ${title}`) },
  async resolveByPath(path) { return [wsA, wsB].find(workspace => workspace.path === path) },
}
const listeners = new Map()
const ctx = {
  effect(fn) { return fn() },
  on(event, handler) { listeners.set(event, handler) },
  inject(_services, callback) { callback({ sessionController: controller, effect: ctx.effect }) },
  get(name) {
    if (name === 'workspaceRegistry') return registry
    if (name === 'webServer') return { port: 43210 }
    return undefined
  },
}

process.env.DSH_HOME = dataDir
const port = 39166
const token = 'workspace-token'
apply(ctx, { port, token, cwd: defaultCwd, statePath: join(dataDir, 'state.json'), autoStartBot: false, approvalTimeoutMs: 3000 })
const auth = { 'x-bridge-token': token, 'content-type': 'application/json' }
const url = `http://127.0.0.1:${port}`
const post = async (route, body) => {
  const response = await fetch(url + route, { method: 'POST', headers: auth, body: JSON.stringify(body) })
  return response.json()
}
for (let i = 0; i < 50; i += 1) {
  try { await fetch(url + '/health', { headers: auth }); break } catch { await new Promise(resolve => setTimeout(resolve, 50)) }
}

const conv = 'c2c:WORKSPACE-TEST'
let r = await post('/workspaces', { convKey: conv })
check(r.ok === true && r.workspaces.length === 2, 'lists the two WorkspaceRegistry entries')
check(r.workspaces[0].title === '工作区甲' && r.workspaces[0].sessionCount === 1, 'workspace row carries title/path/sessionCount')
check(r.workspaces[1].title === 'Beta' && r.current === null, 'the chat starts unselected')

r = await post('/workspace-sessions', { convKey: conv })
check(r.ok === false && /先发 \/切换/.test(r.error), 'workspace sessions reject an unselected chat')

r = await post('/switch-workspace', { convKey: conv, target: '99' })
check(r.ok === false && created.length === 0, 'bad workspace index creates nothing')

r = await post('/switch-workspace', { convKey: conv, target: '2' })
check(r.ok === true && r.already === false && r.pending === true && r.sessionId === '' && created.length === 0, 'selecting workspace 2 only records the selection and creates no blank session')
check(r.workspace?.path === pathB && r.previous === '', 'selection response reports target and no previous binding')
r = await post('/session-status', { convKey: conv })
check(r.ok === true && r.selected === false && r.workspaceScope?.path === pathB, '/status is unselected while the chosen workspace waits for its first message')
let saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === undefined && saved.scopes[conv].path === pathB, 'only the workspace scope is persisted before a real message')

r = await post('/workspaces', { convKey: conv })
check(r.current?.path === pathB && r.workspaces[1].current === true, 'current workspace follows the recorded selection')

r = await post('/workspace-sessions', { convKey: conv })
check(r.ok === true && r.workspace?.path === pathB && r.sessions.length === 1 && r.sessions[0].id === 's-old-b' && r.sessions[0].current === false && r.currentSessionId === '', 'workspace session list stays clean and marks no session current before binding')

r = await post('/inbound', { convKey: conv, text: '第一条真实消息' })
check(r.ok === true && r.sessionId === 's-new-1' && created.length === 1 && created[0]?.cwd === pathB, 'first real message lazily creates and binds a session in the selected workspace')
check(wsB.sessionIds.includes('s-new-1'), 'lazily created session is attached even though cwd alone would not group it')
r = await post('/session-status', { convKey: conv })
check(r.ok === true && r.selected === true && r.sessionId === 's-new-1' && r.title === '新会话 1' && r.workspace?.path === pathB && r.workspace?.title === 'Beta', '/status reports the live binding and its real workspace after the first message')
check(r.live === false && r.running === false && r.model === null && r.reasoningEffort === '' && r.permission === '', '/status degrades optional live fields safely when no Agent is resident')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === 's-new-1' && saved.scopes[conv].path === pathB && saved.returns[conv] === undefined, 'inbound persists binding and scope without inventing a return session')

r = await post('/workspace-sessions', { convKey: conv })
check(r.workspace?.path === pathB && r.sessions.length === 2 && r.currentSessionId === 's-new-1', 'workspace list includes the lazily created session')
check(r.sessions[0].id === 's-new-1' && r.sessions[0].current === true && r.sessions[1].id === 's-old-b' && r.sessions[1].index === 2, 'new session is current and older session keeps a stable index')

r = await post('/switch-workspace', { convKey: conv, target: '工作区甲' })
check(r.ok === true && r.pending === true && r.sessionId === '' && r.previous === 's-new-1' && created.length === 1, 'selecting another workspace suspends the old binding without creating a replacement yet')
r = await post('/session-status', { convKey: conv })
check(r.ok === true && r.selected === false && r.workspaceScope?.path === pathA && r.sessionId === undefined, '/status does not present the old binding as selected after choosing a different workspace')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === 's-new-1' && saved.scopes[conv].path === pathA, 'old binding stays intact while the new scope is pending')

r = await post('/switch', { convKey: conv, sessionId: '' })
check(r.ok === true && r.reverted === true && r.sessionId === 's-new-1' && r.workspace?.path === pathB && created.length === 1, 'going back before sending only reverts the pending workspace selection')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === 's-new-1' && saved.scopes[conv].path === pathB && saved.returns[conv] === undefined, 'reverted selection leaves binding, returns and session count unchanged')

r = await post('/switch-workspace', { convKey: conv, target: '1' })
check(r.ok === true && r.pending === true && r.previous === 's-new-1', 'workspace 1 can be selected by index while a session is suspended')
r = await post('/inbound', { convKey: conv, text: '换到甲后发消息' })
check(r.ok === true && r.sessionId === 's-new-2' && created.length === 2 && created[1]?.cwd === pathA && wsA.sessionIds.includes('s-new-2'), 'next real message creates and attaches the replacement only in the new workspace')
saved = JSON.parse(await readFile(dataDir + '/state.json', 'utf8'))
check(saved.conversations[conv] === 's-new-2' && saved.returns[conv] === 's-new-1' && saved.scopes[conv].path === pathA, 'replacement keeps the old session as the explicit return target')

r = await post('/switch', { convKey: conv, target: '2' })
check(r.ok === true && r.sessionId === 's-old-a' && r.workspace?.path === pathA, 'session index resolves inside the current workspace')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === 's-old-a' && saved.returns[conv] === 's-new-2', 'choosing an existing session updates binding without creating another session')

r = await post('/switch', { convKey: conv, target: 'Windows 不存在' })
check(r.ok === false && created.length === 2, 'unknown session target is rejected without creating a session')

r = await post('/switch', { convKey: conv, target: 's-old-b' })
check(r.ok === true && r.sessionId === 's-old-b' && r.workspace?.path === pathB, 'full session id can jump across workspaces')
r = await post('/session-status', { convKey: conv })
check(r.ok === true && r.selected === true && r.sessionId === 's-old-b' && r.workspace?.path === pathB, '/status follows a direct cross-workspace session switch')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.scopes[conv].path === pathB, 'direct cross-workspace session switch follows the session owner')

r = await post('/switch', { convKey: conv, sessionId: '' })
check(r.ok === true && r.sessionId === 's-old-a' && r.workspace?.path === pathA, 'switch back restores previous session and workspace')

r = await post('/switch-workspace', { convKey: conv, target: 'Beta' })
check(r.ok === true && r.already === false && r.pending === true && r.sessionId === '' && created.length === 2, 'workspace can be chosen by unique title without creating a session')

r = await post('/switch-workspace', { convKey: conv, target: '2' })
check(r.ok === true && r.already === true && r.pending === true && r.sessionId === '' && created.length === 2, 're-selecting the pending workspace creates no duplicates')

r = await post('/reset', { convKey: conv })
check(r.ok === true, 'reset unbinds the conversation')
r = await post('/session-status', { convKey: conv })
check(r.ok === true && r.selected === false && r.workspaceScope?.path === pathB, '/status stays unselected after /新会话 until the next message creates a session')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.scopes[conv].path === pathB && saved.returns[conv] === undefined, 'reset keeps the chosen workspace scope and clears returns')

r = await post('/inbound', { convKey: conv, text: '重置后新会话' })
check(r.ok === true && r.sessionId === 's-new-3', 'first message after reset creates a new session')
check(created[2]?.cwd === pathB, 'new session after reset lands in the chosen workspace, not the default')
check(wsB.sessionIds.includes('s-new-3'), 'new session after reset is attached to the chosen workspace')
saved = JSON.parse(await readFile(join(dataDir, 'state.json'), 'utf8'))
check(saved.conversations[conv] === 's-new-3' && saved.scopes[conv].path === pathB, 'new binding and scope persist after reset + message')

if (failures.length) {
  console.error(`${failures.length} failure(s)`)
  process.exit(1)
}
console.log('ALL PASS (workspace-switch)')
process.exit(0)
