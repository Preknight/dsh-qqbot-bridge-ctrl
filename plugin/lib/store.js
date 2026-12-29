/**
 * Conversation ↔ Session mapping, persisted as JSON so a Host restart keeps
 * every QQ conversation attached to the Session that already holds its history.
 */
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname } from 'node:path'

/** Empty mapping document. */
function emptyState() {
  return { version: 1, conversations: {}, sessions: {}, approvalTargets: {}, returns: {}, scopes: {}, modelOverrides: {} }
}

export class ConversationStore {
  #path
  #data = emptyState()
  #writing = Promise.resolve()

  /** @param {string} path absolute state file path. */
  constructor(path) {
    this.#path = path
  }

  /** Read the persisted document; a missing file starts an empty mapping. */
  async load() {
    try {
      const parsed = JSON.parse(await readFile(this.#path, 'utf8'))
      if (parsed !== null && typeof parsed === 'object') {
        this.#data = {
          version: 1,
          conversations: { ...(parsed.conversations ?? {}) },
          sessions: { ...(parsed.sessions ?? {}) },
          approvalTargets: { ...(parsed.approvalTargets ?? {}) },
          returns: { ...(parsed.returns ?? {}) },
          scopes: { ...(parsed.scopes ?? {}) },
          modelOverrides: { ...(parsed.modelOverrides ?? {}) },
        }
      }
    } catch (error) {
      if (error?.code !== 'ENOENT') throw error
    }
    return this
  }

  /** Session bound to one QQ conversation, if any. */
  sessionOf(convKey) {
  return this.#data.conversations[convKey]
  }

  /** Explicit DSH workspace chosen for a conversation (survives /新会话). */
  scopeOf(convKey) {
    const value = this.#data.scopes[convKey]
    if (value === null || typeof value !== 'object' || typeof value.path !== 'string' || value.path === '') return undefined
    return { id: String(value.id ?? ''), title: String(value.title ?? ''), path: value.path }
  }

  /** Remember the workspace new sessions of this conversation should join. */
  async setScope(convKey, scope) {
    if (scope === null || typeof scope !== 'object' || typeof scope.path !== 'string' || scope.path === '') {
      delete this.#data.scopes[convKey]
    } else {
      this.#data.scopes[convKey] = { id: String(scope.id ?? ''), title: String(scope.title ?? ''), path: scope.path }
    }
    await this.#flush()
  }

  /** Forget an explicit workspace choice (auto-group or an ungrouped session takes over). */
  async clearScope(convKey) {
    delete this.#data.scopes[convKey]
    await this.#flush()
  }

  /** A QQ command's explicit per-Session model choice; it outranks channel routing. */
  modelOverrideOf(sessionId) {
    const value = this.#data.modelOverrides[sessionId]
    if (value === null || typeof value !== 'object') return undefined
    if (typeof value.provider !== 'string' || value.provider === '' || typeof value.model !== 'string' || value.model === '') return undefined
    return {
      provider: value.provider,
      model: value.model,
      reasoningEffort: typeof value.reasoningEffort === 'string' ? value.reasoningEffort : '',
    }
  }

  /** Remember the model picked inside this DSH Session (never a channel-wide route). */
  async setModelOverride(sessionId, selection) {
    this.#data.modelOverrides[sessionId] = {
      provider: selection.provider,
      model: selection.model,
      reasoningEffort: selection.reasoningEffort ?? '',
    }
    await this.#flush()
  }

  /** Return one Session to the channel/profile model route. */
  async clearModelOverride(sessionId) {
    if (this.#data.modelOverrides[sessionId] === undefined) return
    delete this.#data.modelOverrides[sessionId]
    await this.#flush()
  }

  /** A model-routing settings change returns affected Sessions to automatic routing. */
  async clearModelOverrides() {
    if (Object.keys(this.#data.modelOverrides).length === 0) return
    this.#data.modelOverrides = {}
    await this.#flush()
  }

  /** QQ conversation owning one Session, if any. */
  convOf(sessionId) {
    return this.#data.sessions[sessionId]
  }

  /** Conversation that receives this conversation's approval questions. */
  approvalTargetOf(convKey) {
    return this.#data.approvalTargets[convKey]
  }

  /** 主人私聊：优先 approvalTargets 里登记的 c2c，其次任何已绑定的 c2c 会话。 */
  ownerC2c() {
    for (const value of Object.values(this.#data.approvalTargets)) {
      if (typeof value === 'string' && value.startsWith('c2c:')) return value
    }
    for (const key of Object.keys(this.#data.conversations)) {
      if (key.startsWith('c2c:')) return key
    }
    return undefined
  }

  /** Number of bound conversations, for /status. */
  size() {
    return Object.keys(this.#data.conversations).length
  }

  /** Bind (or rebind) one conversation to a Session. */
  async bind(convKey, sessionId, approvalTarget) {
    this.#data.conversations[convKey] = sessionId
    this.#data.sessions[sessionId] = convKey
    if (typeof approvalTarget === 'string' && approvalTarget !== '') {
      this.#data.approvalTargets[convKey] = approvalTarget
    }
    await this.#flush()
  }

  /** Drop one conversation binding (the Session itself is left untouched). */
  async unbind(convKey) {
    const sessionId = this.#data.conversations[convKey]
    delete this.#data.conversations[convKey]
    delete this.#data.approvalTargets[convKey]
    delete this.#data.returns[convKey]
    if (sessionId !== undefined) delete this.#data.sessions[sessionId]
    await this.#flush()
  }

  /** Session remembered by switchTo so the conversation can go back. */
  returnOf(convKey) {
    return this.#data.returns[convKey]
  }

  /** Every conversation that has a remembered return target. */
  returnEntries() {
    return Object.entries(this.#data.returns)
  }

  /** Rebind a conversation onto another existing Session, remembering the old one. */
  async switchTo(convKey, sessionId) {
    const current = this.#data.conversations[convKey]
    if (current !== undefined && current !== sessionId) {
      this.#data.returns[convKey] = current
      if (this.#data.sessions[current] === convKey) delete this.#data.sessions[current]
    }
    const previousOwner = this.#data.sessions[sessionId]
    if (previousOwner !== undefined && previousOwner !== convKey) {
      delete this.#data.conversations[previousOwner]
    }
    this.#data.conversations[convKey] = sessionId
    this.#data.sessions[sessionId] = convKey
    await this.#flush()
  }

  /** Undo one switchTo; resolves with the restored Session id, or undefined. */
  async switchBack(convKey) {
    const previous = this.#data.returns[convKey]
    if (previous === undefined) return undefined
    delete this.#data.returns[convKey]
    const temporary = this.#data.conversations[convKey]
    if (temporary !== undefined && this.#data.sessions[temporary] === convKey) delete this.#data.sessions[temporary]
    this.#data.conversations[convKey] = previous
    this.#data.sessions[previous] = convKey
    await this.#flush()
    return previous
  }

  /** Every bound conversation, newest state first seen order. */
  entries() {
    return Object.entries(this.#data.conversations)
  }

  /** Serialized atomic write so concurrent binds cannot interleave. */
  #flush() {
    this.#writing = this.#writing.then(async () => {
      await mkdir(dirname(this.#path), { recursive: true })
      const temporary = `${this.#path}.tmp`
      await writeFile(temporary, JSON.stringify(this.#data, null, 2), 'utf8')
      await rename(temporary, this.#path)
    })
    return this.#writing
  }
}
