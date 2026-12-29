/**
 * QQ-native model / reasoning-effort / permission commands against a live DSH
 * 0.3-shaped host. All answers must come from host catalogs; manual model
 * choices stay on one Session and are cleared when channel routing changes.
 */
import { mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { apply } from '../lib/index.js'

const failures = []
function check(condition, label) {
  if (condition) console.log('ok   ' + label)
  else { failures.push(label); console.log('FAIL ' + label) }
}

const catalog = {
  default: { provider: 'deepseek-account', model: 'deepseek-flash', reasoningEffort: 'low' },
  routableProviders: ['deepseek-account', 'other'],
  groups: [
    { id: 'deepseek-account', name: 'DeepSeek', models: [
      { id: 'deepseek-flash', name: 'DeepSeek Flash', reasoning: {
        defaultEffort: 'low',
        efforts: [{ id: 'low', name: '低' }, { id: 'medium', name: '中' }, { id: 'high', name: '高' }],
      } },
      { id: 'deepseek-pro', name: 'DeepSeek Pro', reasoning: {
        defaultEffort: 'high',
        efforts: [{ id: 'medium', name: '中' }, { id: 'high', name: '高' }],
      } },
    ] },
    { id: 'other', name: 'Other Provider', models: [{ id: 'plain', name: 'Plain Model' }] },
  ],
  failures: [],
}
function findModel(provider, model) {
  return catalog.groups.find(group => group.id === provider)?.models.find(row => row.id === model)
}

const dataDir = await mkdtemp(join(tmpdir(), 'qq-bridge-commands-'))
const port = 39119
const token = 'commands-token'
const listeners = new Map()
const disposers = []
const selectCalls = []
const selectCallsBefore = () => selectCalls.length
const sessions = new Map()
let createdCount = 0

const controller = {
  async create() {
    createdCount += 1
    const id = 'session-' + createdCount
    sessions.set(id, { current: { provider: '', model: '', reasoningEffort: '' } })
    return { sessionId: id }
  },
  async prompt() { return { accepted: true } },
  async resolveAgent(sessionId) {
    const state = sessions.get(sessionId)
    if (state === undefined) return { error: new Error('unknown session ' + sessionId) }
    return { agent: { session: { id: sessionId }, model: { current: () => ({ ...state.current }) } } }
  },
  async selectModel(request) {
    const state = sessions.get(request.sessionId)
    if (state === undefined) throw new Error('unknown session ' + request.sessionId)
    const row = findModel(request.provider, request.model)
    if (row === undefined) throw new Error('unknown model')
    selectCalls.push({ ...request })
    const fallback = row.reasoning?.defaultEffort
    const current = { provider: request.provider, model: request.model }
    if (request.reasoningEffort !== undefined) current.reasoningEffort = request.reasoningEffort
    else if (fallback !== undefined) current.reasoningEffort = fallback
    state.current = current
    return { ok: true }
  },
}
const modelController = { async catalog() { return structuredClone(catalog) } }
const permissionCalls = []
let livePermission = 'workspace-write'
const permissionPresets = {
  names: ['read-only', 'workspace-write', 'danger-full-access', 'auto'],
  get defaultPreset() { return 'workspace-write' },
  current(session) { return sessions.has(session.id) ? livePermission : 'custom' },
  async setPreset(request) {
    permissionCalls.push({ ...request })
    if (!this.names.includes(request.preset)) throw new Error('unknown preset ' + request.preset)
    if (!sessions.has(request.sessionId)) throw new Error('no live session')
    livePermission = request.preset
    return { currentValue: livePermission }
  },
}
const ctx = {
  effect(fn) { const dispose = fn(); disposers.push(dispose); return dispose },
  on(event, handler) { listeners.set(event, handler) },
  get(name) {
    if (name === 'permissionPresets') return permissionPresets
    if (name === 'sessions') return { get: id => (sessions.has(id) ? { id } : undefined) }
    if (name === 'agents') return undefined
    if (name === 'modelController') return modelController
    return undefined
  },
  inject(services, callback) {
    const scope = { controller, sessionController: controller, effect: ctx.effect }
    if (services.includes('modelController')) scope.modelController = modelController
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
  modelProvider: 'deepseek-account',
  model: 'deepseek-pro',
  reasoningEffort: 'high',
})

const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
const url = 'http://127.0.0.1:' + port
const headers = { 'x-bridge-token': token, 'content-type': 'application/json' }
for (let attempt = 0; attempt < 40; attempt += 1) {
  try { await fetch(url + '/health', { headers }); break } catch { await delay(50) }
}
const post = (path, body, extra) => fetch(url + path, {
  method: 'POST',
  headers: extra ? Object.assign({}, extra, { 'content-type': 'application/json' }) : headers,
  body: JSON.stringify(body),
}).then(async response => ({ status: response.status, body: await response.json() }))
const send = (convKey, text) => post('/inbound', { convKey, text }).then(result => result.body)
const model = (convKey, query = '') => post('/model', { convKey, query }).then(result => result.body)
const reasoning = (convKey, query = '') => post('/reasoning', { convKey, query }).then(result => result.body)
const permission = (convKey, preset) => post('/permission', { convKey, preset }).then(result => result.body)
const settingsWrite = patch => post('/settings', { action: 'write', patch }, { 'x-qqbridge-settings': '1' }).then(result => result.body)

const convKey = 'c2c:u1'
await send(convKey, 'hello')
check(selectCalls.length === 1 && selectCalls[0].provider === 'deepseek-account' && selectCalls[0].model === 'deepseek-pro' && selectCalls[0].reasoningEffort === 'high', 'first message pins configured profile selection')

const listed = await model(convKey)
check(listed.ok === true && listed.kind === 'list' && listed.groups.length === 2 && listed.groups[0].models.length === 2 && listed.groups[0].models[0].index === 1 && listed.groups[1].models[0].index === 3, 'model list enumerates the live catalog with continuous indices')
check(listed.current?.provider === 'deepseek-account' && listed.current?.model === 'deepseek-pro' && listed.current?.reasoningEffort === 'high' && listed.override === false, 'model list reports the actual current Session selection')
check(listed.auto?.provider === 'deepseek-account' && listed.auto?.model === 'deepseek-pro' && listed.auto?.reasoningEffort === 'high' && listed.default?.model === 'deepseek-flash', 'list keeps channel route and catalog default distinct')

const switched = await model(convKey, 'deepseek-flash')
check(switched.ok === true && switched.kind === 'switched' && switched.current?.model === 'deepseek-flash' && switched.current?.reasoningEffort === 'low', 'model id switches to that model and its advertised default effort')
check(selectCalls.length === 2 && selectCalls[1].model === 'deepseek-flash' && selectCalls[1].reasoningEffort === 'low', 'selection is written through sessionController.selectModel')
const afterSwitch = await model(convKey)
check(afterSwitch.override === true && afterSwitch.current?.model === 'deepseek-flash' && afterSwitch.auto?.model === 'deepseek-pro', 'manual Session selection overrides the channel route')
await send(convKey, 'second message')
check(selectCalls.length === 2 && sessions.get('session-1').current.model === 'deepseek-flash', 'next message keeps the manual model instead of re-pinning the profile')

const ambiguous = await model(convKey, 'DeepSeek')
check(ambiguous.ok === false && /多个|匹配/.test(ambiguous.error || '') && ambiguous.candidates?.length === 2 && selectCalls.length === 2, 'ambiguous model text is rejected with candidates and changes nothing')
const noReason = await model(convKey, '3')
check(noReason.ok === true && noReason.current?.provider === 'other' && noReason.current?.model === 'plain' && !('reasoningEffort' in selectCalls[2]), 'model without reasoning metadata is selectable without inventing an effort')
const noEffortList = await reasoning(convKey)
check(noEffortList.ok === false && /不支持|没有/.test(noEffortList.error || '') && selectCalls.length === 3, 'reasoning list refuses a model that advertises no effort options')

const reset = await model(convKey, '自动')
check(reset.ok === true && reset.kind === 'reset' && reset.override === false && reset.current?.model === 'deepseek-pro' && reset.current?.reasoningEffort === 'high', 'auto reset drops the override and restores the configured route')
check(selectCalls.length === 4 && selectCalls[3].model === 'deepseek-pro' && selectCalls[3].reasoningEffort === 'high', 'auto reset applies the route through the host API')
await send(convKey, 'after reset')
check(selectCalls.length === 5 && selectCalls[4].model === 'deepseek-pro' && selectCalls[4].reasoningEffort === 'high', 'message after auto reset re-pins the configured route')

const catalogDefault = await model(convKey, '默认')
check(catalogDefault.ok === true && catalogDefault.current?.model === 'deepseek-flash' && catalogDefault.current?.reasoningEffort === 'low', 'default keyword selects the live catalog default')
const effortList = await reasoning(convKey)
check(effortList.ok === true && effortList.kind === 'list' && effortList.efforts?.length === 3 && effortList.current?.reasoningEffort === 'low' && effortList.defaultEffort === 'low', 'reasoning list exposes only options advertised by the active model')
const high = await reasoning(convKey, '高')
check(high.ok === true && high.kind === 'switched' && high.current?.reasoningEffort === 'high' && high.effortName === '高', 'Chinese effort alias switches the current model effort')
check(selectCalls.at(-1).model === 'deepseek-flash' && selectCalls.at(-1).reasoningEffort === 'high', 'effort switch calls selectModel on the same model')
await send(convKey, 'with high effort')
check(selectCalls.length === 7 && sessions.get('session-1').current.reasoningEffort === 'high', 'manual effort survives the next inbound message')
const unknownEffort = await reasoning(convKey, '超高')
check(unknownEffort.ok === false && selectCalls.length === 7, 'unadvertised effort alias is rejected without calling selectModel')
const defaultEffort = await reasoning(convKey, '默认')
check(defaultEffort.ok === true && defaultEffort.current?.reasoningEffort === 'low' && selectCalls.at(-1).reasoningEffort === 'low' && sessions.get('session-1').current.reasoningEffort === 'low', 'default effort selects the option advertised as default by the model')

await settingsWrite({ modelC2c: { provider: 'other', model: 'plain', reasoningEffort: '' } })
const afterRouteChange = await model(convKey)
check(afterRouteChange.override === false && afterRouteChange.auto?.provider === 'other' && afterRouteChange.auto?.model === 'plain', 'changing channel routing clears manual model/effort overrides')
const beforePin = selectCalls.length
await send(convKey, 'after routing change')
check(selectCalls.length === beforePin + 1 && selectCalls.at(-1).provider === 'other' && selectCalls.at(-1).model === 'plain' && !('reasoningEffort' in selectCalls.at(-1)), 'the next message applies the new channel route')

const permList = await permission(convKey)
check(permList.ok === true && permList.current === 'workspace-write' && permList.defaultPreset === 'workspace-write' && permList.names.length === 4, 'permission list reports live current/default presets')
const permReadOnly = await permission(convKey, '只读')
check(permReadOnly.ok === true && permReadOnly.current === 'read-only' && permReadOnly.switched === 'read-only', 'Chinese permission alias maps to the live read-only preset')
check(permissionCalls.length === 1 && permissionCalls[0].sessionId === 'session-1' && permissionCalls[0].preset === 'read-only', '0.3 permission switch uses the public setPreset({ sessionId, preset }) API')
const permHighest = await permission(convKey, '最高')
check(permHighest.ok === true && permHighest.current === 'danger-full-access', 'higher preset must be selected explicitly by its live name')
const permUnknown = await permission(convKey, '不是档位')
check(permUnknown.ok === false && permUnknown.names?.length === 4 && permissionCalls.length === 2, 'unknown permission is rejected and changes nothing')

for (const dispose of disposers.reverse()) if (typeof dispose === 'function') await dispose()
await delay(100)
console.log(failures.length === 0 ? '\nALL PASS' : `\n${failures.length} FAILED`)
process.exit(failures.length === 0 ? 0 : 1)
