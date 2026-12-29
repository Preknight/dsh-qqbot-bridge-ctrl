/**
 * DSH 0.2.2 compatibility: no modelController and no setPreset. The model
 * directory comes from ctx.llm, defaults from agentDefaultModel, selection is
 * acknowledged as { selected }, and permissions are written with set(session, name).
 */
import { mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { apply, legacyModelCatalog, normalizeModelSelection } from '../lib/index.js'

const failures = []
function check(condition, label) {
  if (condition) console.log('ok   ' + label)
  else { failures.push(label); console.log('FAIL ' + label) }
}

const providerRows = [
  { id: 'deepseek-account', displayName: 'DeepSeek' },
  { id: 'other', displayName: 'Other Provider' },
]
const modelRows = {
  'deepseek-account': [
    { provider: 'deepseek-account', id: 'deepseek-flash', name: 'DeepSeek Flash' },
    { provider: 'deepseek-account', id: 'deepseek-pro', name: 'DeepSeek Pro' },
  ],
  other: [{ provider: 'other', id: 'plain', name: 'Plain Model' }],
}
const reasoningRows = {
  'deepseek-flash': {
    reasoning: { defaultEffort: 'low', efforts: [{ id: 'low', name: '低' }, { id: 'high', name: '高' }] },
  },
  'deepseek-pro': {
    reasoning: { defaultEffort: 'high', efforts: [{ id: 'medium', name: '中' }, { id: 'high', name: '高' }] },
  },
}
const directoryCalls = []
const legacyLlm = {
  listProviders() { directoryCalls.push('providers'); return structuredClone(providerRows) },
  listModels(provider) { directoryCalls.push('models:' + provider); return structuredClone(modelRows[provider] ?? []) },
  async resolveModelInfo(provider, model) {
    directoryCalls.push('resolve:' + provider + '/' + model)
    if (model === 'plain') throw new Error('capability lookup temporarily unavailable')
    const item = modelRows[provider].find(row => row.id === model)
    return { ...item, ...structuredClone(reasoningRows[model] ?? {}) }
  },
}
const defaultSelection = { provider: 'deepseek-account', model: 'deepseek-flash', reasoningEffort: 'low' }
const defaults = { currentSelection() { return { ...defaultSelection } } }

const dataDir = await mkdtemp(join(tmpdir(), 'qq-bridge-legacy-'))
const port = 39189
const token = 'legacy-token'
const legacyWorkspaces = []
for (const [id, title, folder] of [['ws-alpha', '项目甲', 'workspaceA'], ['ws-beta', '项目乙', 'workspaceB']]) {
  const row = { id, title, path: join(dataDir, folder), sessionIds: [] }
  row.attachSession = async sessionId => {
    if (!row.sessionIds.includes(String(sessionId))) row.sessionIds.push(String(sessionId))
  }
  row.detachSession = async sessionId => {
    row.sessionIds = row.sessionIds.filter(value => value !== String(sessionId))
  }
  legacyWorkspaces.push(row)
}
const legacyWorkspaceRegistry = {
  list() { return legacyWorkspaces },
  async resolveByPath(path) { return legacyWorkspaces.find(row => row.path === path) },
  async create(path) {
    const row = { id: 'ws-' + path, title: path, path, sessionIds: [] }
    row.attachSession = async sessionId => { if (!row.sessionIds.includes(String(sessionId))) row.sessionIds.push(String(sessionId)) }
    row.detachSession = async sessionId => { row.sessionIds = row.sessionIds.filter(value => value !== String(sessionId)) }
    legacyWorkspaces.push(row)
    return row
  },
}
const listeners = new Map()
const disposers = []
const selectCalls = []
const permissionCalls = []
const sessions = new Map()
let createdCount = 0
let livePermission = 'workspace-write'

function selectionOf(request) {
  const row = (modelRows[request.provider] ?? []).find(item => item.id === request.model)
  if (row === undefined) throw new Error('unknown model')
  const current = { provider: request.provider, model: request.model }
  const efforts = reasoningRows[request.model]?.reasoning
  if (request.reasoningEffort !== undefined) current.reasoningEffort = request.reasoningEffort
  else if (efforts?.defaultEffort !== undefined) current.reasoningEffort = efforts.defaultEffort
  return current
}

// Old SessionController: selectModel returns { selected }, not the flat 0.3 shape.
const controller = {
  async create(request = {}) {
    createdCount += 1
    const id = 'session-' + createdCount
    sessions.set(id, { current: { ...defaultSelection }, cwd: request.cwd ?? '' })
    return { sessionId: id }
  },
  async prompt(request) {
    const state = sessions.get(request.sessionId)
    if (state !== undefined) state.lastText = request.content?.[0]?.text ?? ''
    return { accepted: true }
  },
  async list() {
    return { items: [...sessions].map(([sessionId, state]) => ({ sessionId, cwd: state.cwd, agentAvailable: true })) }
  },
  async resolveAgent(sessionId) {
    const state = sessions.get(sessionId)
    if (state === undefined) return { error: new Error('unknown session ' + sessionId) }
    return { agent: { session: { id: sessionId }, model: { current: () => ({ ...state.current }) } } }
  },
  async selectModel(request) {
    const state = sessions.get(request.sessionId)
    if (state === undefined) throw new Error('unknown session ' + request.sessionId)
    const selected = selectionOf(request)
    selectCalls.push({ ...request })
    state.current = selected
    return { selected: { ...selected } }
  },
  cancel() { return { ok: true } },
}
const permissionPresets = {
  names: ['read-only', 'workspace-write', 'danger-full-access', 'auto'],
  get defaultPreset() { return 'workspace-write' },
  current(session) { return sessions.has(session.id) ? livePermission : 'custom' },
  async set(session, preset) {
    permissionCalls.push({ session: session.id, preset })
    if (!this.names.includes(preset)) throw new Error('unknown preset')
    livePermission = preset
  },
}
const ctx = {
  effect(fn) { const dispose = fn(); disposers.push(dispose); return dispose },
  on(event, handler) { listeners.set(event, handler) },
  get(name) {
    if (name === 'permissionPresets') return permissionPresets
    if (name === 'sessions') return { get: id => (sessions.has(id) ? { id } : undefined) }
    if (name === 'llm') return legacyLlm
    if (name === 'agentDefaultModel') return defaults
    if (name === 'workspaceRegistry') return legacyWorkspaceRegistry
    return undefined
  },
  inject(services, callback) {
    // Deliberately no modelController: this is the DSH 0.2.2-shaped scope.
    const scope = { controller, sessionController: controller, effect: ctx.effect }
    if (services.includes('llm')) scope.llm = legacyLlm
    if (services.includes('agentDefaultModel')) scope.agentDefaultModel = defaults
    callback(scope)
  },
}

process.env.DSH_HOME = dataDir
apply(ctx, {
  port, token,
  cwd: join(dataDir, 'workspace'),
  statePath: join(dataDir, 'qq-bridge', 'state.json'),
  approvalTimeoutMs: 4000,
  autoGroup: false,
})

const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
const url = 'http://127.0.0.1:' + port
const headers = { 'x-bridge-token': token, 'content-type': 'application/json' }
for (let attempt = 0; attempt < 40; attempt += 1) {
  try { await fetch(url + '/health', { headers }); break } catch { await delay(50) }
}
const post = (path, body) => fetch(url + path, { method: 'POST', headers, body: JSON.stringify(body) }).then(async response => response.json())
const convKey = 'c2c:legacy-owner'
await post('/inbound', { convKey, text: 'hello from old host' })
const model = query => post('/model', { convKey, query })
const reasoning = query => post('/reasoning', { convKey, query })

check(legacyLlm !== undefined && ctx.get('modelController') === undefined, 'fixture exposes llm but no modelController')
check(normalizeModelSelection({ selected: { provider: 'p', model: 'm', reasoningEffort: 'high' } })?.reasoningEffort === 'high', 'wrapped 0.2.2 selectModel acknowledgement is normalized')
check(normalizeModelSelection({ provider: 'p', model: 'm' })?.model === 'm', 'flat 0.3 acknowledgement remains supported')

const catalogResponse = await post('/settings', { action: 'catalog' })
check(catalogResponse.ok === true && catalogResponse.catalog.groups.length === 2 && catalogResponse.catalog.groups[0].name === 'DeepSeek', 'settings catalog is built from the legacy llm directory')
check(catalogResponse.catalog.groups[0].models[0].reasoning?.efforts.length === 2 && catalogResponse.catalog.groups[1].models[0].name === 'Plain Model', 'legacy model metadata keeps reasoning efforts and tolerates one failed capability lookup')
check(catalogResponse.catalog.default?.provider === 'deepseek-account' && catalogResponse.catalog.default?.model === 'deepseek-flash', 'legacy default selection comes from agentDefaultModel')
check(directoryCalls.includes('models:deepseek-account') && directoryCalls.includes('resolve:deepseek-account/deepseek-pro'), 'legacy directory read uses listProviders/listModels/resolveModelInfo')

const listed = await model('')
check(listed.ok === true && listed.kind === 'list' && listed.groups.length === 2 && listed.groups[0].models.length === 2, 'QQ /模型 lists models on a host without modelController')
check(listed.default?.provider === 'deepseek-account' && listed.default?.model === 'deepseek-flash' && listed.current?.model === 'deepseek-flash', 'QQ /模型 reports both current and default selections')

const switched = await model('deepseek-pro')
check(switched.ok === true && switched.kind === 'switched' && switched.current?.model === 'deepseek-pro' && switched.current?.reasoningEffort === 'high', 'manual model switch works and adopts the model default effort')
check(selectCalls.length === 1 && selectCalls[0].provider === 'deepseek-account' && selectCalls[0].model === 'deepseek-pro', 'manual model writes through legacy sessionController.selectModel')

const effort = await reasoning('中')
check(effort.ok === true && effort.current?.model === 'deepseek-pro' && effort.current?.reasoningEffort === 'medium' && selectCalls.at(-1)?.reasoningEffort === 'medium', 'QQ /思考 lists and changes legacy model efforts')
const effortDefault = await reasoning('默认')
check(effortDefault.ok === true && effortDefault.current?.reasoningEffort === 'high' && selectCalls.at(-1)?.reasoningEffort === 'high', 'default effort resolves from the legacy model metadata')
const auto = await model('默认')
check(auto.ok === true && auto.current?.model === 'deepseek-flash' && auto.current?.reasoningEffort === 'low', 'model reset returns to the legacy agentDefaultModel selection')

const perm = await post('/permission', { convKey, preset: 'danger-full-access' })
check(perm.ok === true && perm.current === 'danger-full-access' && permissionCalls.length === 1 && permissionCalls[0].preset === 'danger-full-access', 'legacy permissionPresets.set(session, preset) remains supported')

const beforeSwitch = createdCount
const switchedWorkspace = await post('/switch-workspace', { convKey, target: '2' })
check(switchedWorkspace.ok === true && switchedWorkspace.pending === true && switchedWorkspace.sessionId === '' && createdCount === beforeSwitch, 'workspace switch on old host defers session creation')
const workspacesReply = await post('/workspaces', { convKey })
check(workspacesReply.ok === true && workspacesReply.current?.title === '项目乙' && workspacesReply.workspaces.length === 2, 'old WorkspaceRegistry.list powers /工作区 without new APIs')
const afterSwitch = await post('/inbound', { convKey, text: 'work in the selected workspace' })
const second = sessions.get(afterSwitch.sessionId)
check(afterSwitch.ok === true && createdCount === beforeSwitch + 1 && second?.cwd === legacyWorkspaces[1].path && legacyWorkspaces[1].sessionIds.includes(afterSwitch.sessionId), 'next message creates in the chosen old-style Workspace and attaches it')
check(second?.lastText?.includes('work in the selected workspace') === true, 'switched session receives the following message without moving an existing session')
const switchAgain = await post('/switch-workspace', { convKey, target: '项目甲' })
check(switchAgain.ok === true && switchAgain.pending === true && createdCount === beforeSwitch + 1, 'switching to another workspace stays lazy and needs no move API')

for (const dispose of disposers.reverse()) { try { if (typeof dispose === 'function') await dispose() } catch (error) { /* best effort */ } }
if (failures.length > 0) {
  console.error(`\n${failures.length} FAILED`)
  process.exitCode = 1
} else {
  console.log('\nALL PASS')
}
