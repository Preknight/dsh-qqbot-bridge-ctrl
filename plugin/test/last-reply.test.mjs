/**
 * /last-reply route contract: read the bound Session from DSH SessionQuery,
 * newest first, and let the bot decide which durable assistant message is visible.
 */
import { mkdtemp } from 'node:fs/promises'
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

const dataDir = await mkdtemp(join(tmpdir(), 'qq-last-reply-'))
const reads = []
const events = [
  { type: 'user/message', seq: 1, data: { source: { kind: 'user' } } },
  { type: 'assistant/message', seq: 2, data: { message: { role: 'assistant', content: [{ type: 'text', text: '  旧的回复  ' }] } } },
  { type: 'tool/call', seq: 3, data: { name: 'bash' } },
  { type: 'assistant/message', seq: 4, data: { message: { role: 'assistant', content: [{ type: 'reasoning', text: '只思考不出正文' }] } } },
  { type: 'assistant/message', seq: 5, data: { message: { role: 'assistant', content: [{ type: 'text', text: '[NO_REPLY]' }] } } },
  { type: 'assistant/message', seq: 6, data: { message: { role: 'assistant', content: [{ type: 'text', text: '最新一条完整回复\n\n- 第二行' }] } } },
  { type: 'turn/end', seq: 7, data: {} },
]
const sessionQuery = {
  async readSession(id) {
    reads.push(id)
    if (id === 'session-gone') throw new Error('session log unavailable')
    return { events }
  },
}
const controller = {
  async create() { return { sessionId: 'session-last' } },
  async prompt() { return { accepted: true } },
}
const listeners = new Map()
const ctx = {
  effect(fn) { return fn() },
  on(event, handler) { listeners.set(event, handler) },
  inject(_services, callback) { callback({ sessionController: controller, effect: ctx.effect }) },
  get(name) { return name === 'sessionQuery' ? sessionQuery : undefined },
}

process.env.DSH_HOME = dataDir
const port = 39177
const token = 'last-reply-token'
apply(ctx, {
  port, token, cwd: join(dataDir, 'workspace'), statePath: join(dataDir, 'state.json'),
  autoStartBot: false, approvalTimeoutMs: 3000,
})
const auth = { 'x-bridge-token': token, 'content-type': 'application/json' }
const url = `http://127.0.0.1:${port}`
const post = async (route, body) => {
  const response = await fetch(url + route, { method: 'POST', headers: auth, body: JSON.stringify(body) })
  return response.json()
}
for (let attempt = 0; attempt < 50; attempt += 1) {
  try { await fetch(url + '/health', { headers: auth }); break } catch { await new Promise(resolve => setTimeout(resolve, 50)) }
}

const conv = 'c2c:LAST-REPLY-TEST'
let result = await post('/last-reply', { convKey: conv })
check(result.ok === false && /还没有绑定/.test(result.error), 'unbound chat reports no current Session')

const inbound = await post('/inbound', { convKey: conv, text: '你好' })
check(inbound.ok === true && inbound.sessionId === 'session-last', 'inbound binds the fake Session')
result = await post('/last-reply', { convKey: conv })
check(result.ok === true && result.sessionId === 'session-last', 'returns the current bound Session id')
check(result.texts?.length === 3, 'returns recent assistant texts, skipping reasoning-only messages')
check(result.texts?.[0] === '最新一条完整回复\n\n- 第二行', 'newest durable assistant text is first and stays complete')
check(result.texts?.[1] === '[NO_REPLY]' && result.texts?.[2] === '旧的回复', 'older texts remain available for protocol-marker filtering')
check(reads.length === 1 && reads[0] === 'session-last', 'reads through DSH SessionQuery, not the in-memory QQ outbox')
check(result.eventCount === events.length, 'reports raw event count without exposing unrelated fields')

check((await post('/last-reply', {})).ok === false, 'missing convKey is rejected')

process.exit(failures.length > 0 ? 1 : 0)
