/**
 * /status contract against a DSH 0.3-shaped Host: the answer is read live from
 * the selected Agent, its model/context services and the real workspace owner.
 * Pending workspace/new-session scopes must never be reported as an old binding.
 */
import { mkdir, mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { apply } from '../lib/index.js'

const failures = []
function check(condition, label) {
  console.log((condition ? 'ok   ' : 'FAIL ') + label)
  if (!condition) failures.push(label)
}

const dataDir = await mkdtemp(join(tmpdir(), 'qq-status-'))
const pathA = join(dataDir, 'work', 'alpha')
const pathB = join(dataDir, 'work', 'beta')
const defaultCwd = join(dataDir, 'workspace')
for (const dir of [pathA, pathB, defaultCwd]) await mkdir(dir, { recursive: true })

const rows = [
  { sessionId: 'session-old0001', title: '之前的会话', cwd: pathA, updatedAt: 1000, running: false, blank: false, agentAvailable: true },
]
const states = new Map()
let createdCount = 0
let pressureCalls = 0
let measureCalls = 0
let breakPressure = false
const wsA = {
  id: 'ws-a', title: 'Alpha', path: pathA, sessionIds: ['session-old0001'],
  async attachSession(id) { if (!this.sessionIds.includes(id)) this.sessionIds.push(id) },
  async detachSession(id) { this.sessionIds = this.sessionIds.filter(item => item !== id) },
}
const wsB = {
  id: 'ws-b', title: 'Beta', path: pathB, sessionIds: [],
  async attachSession(id) { if (!this.sessionIds.includes(id)) this.sessionIds.push(id) },
  async detachSession(id) { this.sessionIds = this.sessionIds.filter(item => item !== id) },
}
const registry = { list() { return [wsA, wsB] }, async resolveByPath(path) { return [wsA, wsB].find(ws => ws.path === path) } }
const controller = {
  async create(request) {
    createdCount += 1
    const id = `session-new${String(createdCount).padStart(4, '0')}`
    const state = {
      id, row: { sessionId: id, title: `新会话 ${createdCount}`, cwd: request.cwd, updatedAt: 2000 + createdCount, agentAvailable: true },
      status: 'idle', permission: 'read-only', resident: true,
      current: { provider: '', model: '', reasoningEffort: '' }, session: { id },
    }
    states.set(id, state)
    rows.unshift(state.row)
    return { sessionId: id }
  },
  async list() { return { items: rows.slice() } },
  async prompt() { return { accepted: true } },
  async resolveAgent(id) {
    const state = states.get(id)
    if (state === undefined || !state.resident) return { error: new Error('unknown session ' + id) }
    return { agent: { session: state.session, status: state.status, model: { current: () => ({ ...state.current }) } } }
  },
  async selectModel(request) {
    const state = states.get(request.sessionId)
    const reasoningEffort = request.reasoningEffort ?? 'high'
    state.current = { provider: request.provider, model: request.model, reasoningEffort }
    return { provider: request.provider, model: request.model, reasoningEffort }
  },
}
const permissionPresets = {
  names: ['read-only', 'workspace-write', 'danger-full-access', 'auto'],
  get defaultPreset() { return 'workspace-write' },
  current(session) { return states.get(session.id)?.permission ?? '' },
}
const tokenMeter = {
  measure() { measureCalls += 1; return { totalTokens: 9876543 } },
  contextPressure(session) {
    pressureCalls += 1
    if (breakPressure) throw new Error('pressure unavailable')
    return { pressureTokens: 12500, contextWindow: 128000, session: session.id }
  },
}
const ctx = {
  effect(fn) { return fn() },
  on() {},
  get(name) {
    if (name === 'workspaceRegistry') return registry
    if (name === 'permissionPresets') return permissionPresets
    if (name === 'tokenMeter') return tokenMeter
    if (name === 'sessions') return { get: id => states.get(id)?.session }
    if (name === 'sessionTitle') return { get: session => ({ title: states.get(session.id)?.row.title ?? '' }) }
    return undefined
  },
  inject(_services, callback) { callback({ sessionController: controller, effect: ctx.effect }) },
}

process.env.DSH_HOME = dataDir
const port = 39183
const token = 'status-token'
apply(ctx, {
  port, token, cwd: defaultCwd, statePath: join(dataDir, 'qq-bridge', 'state.json'),
  dataDir: join(dataDir, 'qq-bridge'), autoStartBot: false, approvalTimeoutMs: 3000,
  modelProvider: 'deepseek-account', model: 'deepseek-flash', reasoningEffort: 'high',
})
const url = `http://127.0.0.1:${port}`
const headers = { 'x-bridge-token': token, 'content-type': 'application/json' }
const post = async (route, body) => (await fetch(url + route, { method: 'POST', headers, body: JSON.stringify(body) })).json()
for (let attempt = 0; attempt < 50; attempt += 1) {
  try { await fetch(url + '/health', { headers }); break } catch { await new Promise(resolve => setTimeout(resolve, 50)) }
}
const conv = 'c2c:STATUS-TEST'

let status = await post('/session-status', { convKey: conv })
check(status.ok === true && status.selected === false && status.workspaceScope === null, 'initially unselected with no scope')
status = await post('/session-status', {})
check(status.ok === false && /convKey required/.test(status.error), 'missing convKey is rejected')

let switched = await post('/switch-workspace', { convKey: conv, target: 'Beta' })
check(switched.ok === true && switched.pending === true && createdCount === 0, 'choosing a workspace only records scope')
status = await post('/session-status', { convKey: conv })
check(status.selected === false && status.workspaceScope?.id === 'ws-b' && status.workspaceScope?.title === 'Beta' && status.sessionId === undefined, 'pending workspace is shown as scope, not as a selected session')

let inbound = await post('/inbound', { convKey: conv, text: 'hello from beta' })
check(inbound.ok === true && createdCount === 1 && wsB.sessionIds.includes(inbound.sessionId), 'first message creates and attaches a session in Beta')
const state = states.get(inbound.sessionId)
status = await post('/session-status', { convKey: conv })
check(status.ok === true && status.selected === true && status.sessionId === inbound.sessionId && status.title === '新会话 1', 'selected target carries live binding id and title')
check(status.workspace?.id === 'ws-b' && status.workspace?.path === pathB, 'status reports the actual workspace owner')
check(status.model?.provider === 'deepseek-account' && status.model?.model === 'deepseek-flash' && status.reasoningEffort === 'high', 'status reads the model and effort pinned on this session')
check(status.permission === 'read-only' && status.live === true && status.running === false, 'status reads live permission and idle run state')
check(status.contextTokens === 12500 && status.contextWindow === 128000, 'context use comes from contextPressure.pressureTokens, not cumulative billing measure()')
check(pressureCalls === 1 && measureCalls === 0, 'only the context-pressure API is used for live context usage')

state.status = 'running'
state.permission = 'danger-full-access'
state.current = { provider: 'opencode-go', model: 'deepseek-v4.1-flash', reasoningEffort: 'high' }
status = await post('/session-status', { convKey: conv })
check(status.running === true && status.permission === 'danger-full-access' && status.model?.provider === 'opencode-go' && status.model?.model === 'deepseek-v4.1-flash' && status.reasoningEffort === 'high', 'each request reflects a changed live Agent status, model and permission')

switched = await post('/switch-workspace', { convKey: conv, target: 'Alpha' })
check(switched.ok === true && switched.pending === true, 'switching to another workspace suspends the old binding')
status = await post('/session-status', { convKey: conv })
check(status.ok === true && status.selected === false && status.workspaceScope?.id === 'ws-a' && status.sessionId === undefined, 'suspended old binding is not misreported as the control target')

await post('/reset', { convKey: conv })
status = await post('/session-status', { convKey: conv })
check(status.ok === true && status.selected === false && status.workspaceScope?.id === 'ws-a', 'reset stays pending inside the chosen workspace')
inbound = await post('/inbound', { convKey: conv, text: 'hello from alpha' })
status = await post('/session-status', { convKey: conv })
check(inbound.ok === true && status.selected === true && status.sessionId === inbound.sessionId && status.workspace?.path === pathA && status.title === '新会话 2', 'new session after reset reports the new Alpha target')

const cold = states.get(inbound.sessionId)
cold.resident = false
cold.status = 'running'
breakPressure = true
status = await post('/session-status', { convKey: conv })
check(status.ok === true && status.selected === true && status.live === false && status.running === false && status.model === null && status.contextTokens === undefined, 'cold session still reports identity/workspace and degrades unavailable live fields')
check(status.permission === 'read-only', 'persisted permission is still shown for a cold session when the service exposes it')

if (failures.length) {
  console.error(`${failures.length} failure(s): ${failures.join('; ')}`)
  process.exit(1)
}
console.log('ALL PASS (session-status-live)')
process.exit(0)
