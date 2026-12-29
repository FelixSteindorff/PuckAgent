/**
 * The Feed on every device of the account, over the relay's `/v1/sync/feed` and the Hub's
 * `{"type": "feed"}` frame. This device mirrors the posts written here; what the other
 * devices wrote or found shows in the Feed room with the name of the device. Nothing
 * becomes a chat message. Prepared cards and goal follow-ups stay here: they are checked
 * against chats and files the other devices do not have.
 *
 * Off until the person turns it on in Data controls. Python: `nanomuse/sync/feed.py`;
 * iPhone: `NanoMuseFeedSync.swift`.
 */
import { createHash } from 'node:crypto'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname } from 'node:path'
import { RelayError, type Relay, type RelayFeedEntry, type RelayFeedPush } from './relay.ts'

const KEEP = 500
const BATCH = 100
const BACKFILL_MS = 30 * 86_400_000
const MAX_ROUNDS = 20
const DEBOUNCE_MS = 1500

/** One of this device's posts, as the relay gets it. */
export interface LocalPost {
  id: string
  at: number
  title: string
  body: string
  area: string
}

export interface LocalFeedAdapter {
  sharedPosts(): LocalPost[]
  /** Another device removed one of this device's posts. */
  removeShared(id: string): Promise<void>
  /** The person liked one of this device's posts, or took it back, on another device. */
  likeShared(id: string, on: boolean): Promise<void>
  remoteFeedChanged(): void
}

/** What another device put in its Feed, as the room shows it. */
export interface RemotePost {
  id: string
  at: number
  title: string
  body: string
  area: string
  quiet: boolean
  liked: boolean
  device: string
}

interface State {
  enabled: boolean
  account: string
  cursor: number
  /** Own entry id → the digest last sent; '' when another device deleted it. */
  sent: Record<string, string>
  deletions: string[]
  /** Likes set here that the relay does not have yet, by entry id. */
  likes: Record<string, boolean>
  remote: RemotePost[]
}

const empty = (enabled = false, account = ''): State => ({ enabled, account, cursor: 0, sent: {}, deletions: [], likes: {}, remote: [] })

function digest(post: LocalPost): string {
  return createHash('sha256').update([post.title, post.body, post.area].join('\u001f'), 'utf8').digest('hex')
}

export class FeedSync {
  private state = empty()
  private unsupported = false
  private epoch = 0
  private loaded: Promise<void> | undefined
  private chain: Promise<void> = Promise.resolve()
  private timer: ReturnType<typeof setTimeout> | undefined

  constructor(
    private readonly relay: Pick<Relay, 'syncFeed' | 'pushSyncFeed'>,
    private readonly local: () => LocalFeedAdapter | undefined,
    private readonly deviceId: () => string,
    private readonly token: () => Promise<string | undefined>,
    /** The signed-in account's id; undefined while signed out or changing. */
    private readonly account: () => string | undefined,
    private readonly path: () => string,
    private readonly log: (level: 'debug' | 'info' | 'warn', text: string) => void = () => undefined,
  ) {}

  get enabled(): boolean {
    return this.state.enabled
  }

  /** The other devices' entries, newest first; nothing while off or for another account. */
  posts(): RemotePost[] {
    return this.state.enabled && this.state.account !== '' && this.state.account === this.account() ? this.state.remote : []
  }

  load(): Promise<void> {
    this.loaded ??= (async () => {
      try {
        const saved = JSON.parse(await readFile(this.path(), 'utf8')) as Partial<State>
        this.state = { ...empty(), ...saved }
      } catch {
        // the first run, or a file nobody can read: start over from the relay
      }
      this.local()?.remoteFeedChanged()
    })()
    return this.loaded
  }

  async setEnabled(on: boolean): Promise<void> {
    await this.load()
    if (on === this.state.enabled) return
    this.state.enabled = on
    await this.save()
    this.local()?.remoteFeedChanged()
    if (on) this.syncSoon()
  }

  /** Stop work under way before the credentials change. */
  invalidate(): void {
    this.epoch += 1
    if (this.timer) clearTimeout(this.timer)
    this.timer = undefined
  }

  /** Another account: its entries are not this one's to show, and ours not its to get. */
  async reset(): Promise<void> {
    this.invalidate()
    await this.load()
    this.unsupported = false
    this.state = empty(this.state.enabled)
    await this.save()
  }

  reconnected(): void {
    this.unsupported = false
    this.syncSoon()
  }

  onHubFrame(cursor: number, from: string): void {
    if (from && from === this.deviceId()) return
    if (cursor > this.state.cursor) this.syncSoon()
  }

  syncSoon(): void {
    void this.sync().catch((error: unknown) => this.log('warn', `feed sync failed: ${error instanceof Error ? error.message : String(error)}`))
  }

  /** The room changed; send what is new once it settles. */
  schedulePush(): void {
    if (!this.state.enabled || this.unsupported || this.timer) return
    this.timer = setTimeout(() => {
      this.timer = undefined
      if (this.pending().length) this.syncSoon()
    }, DEBOUNCE_MS)
    this.timer.unref?.()
  }

  /** The person removed one of this device's posts. */
  async deletedLocal(postId: string): Promise<void> {
    const id = this.entryId(postId)
    if (!this.state.sent[id]) return
    this.state.deletions.push(id)
    await this.save()
    this.syncSoon()
  }

  /** The person removed another device's entry: it goes on every device. */
  async delete(id: string): Promise<void> {
    if (!this.posts().some((post) => post.id === id)) throw new RelayError(404, 'not_found', 'No such post')
    this.state.remote = this.state.remote.filter((post) => post.id !== id)
    this.state.deletions.push(id)
    await this.save()
    this.local()?.remoteFeedChanged()
    this.syncSoon()
  }

  /** A like on another device's entry shows on every device and reaches the one that wrote it. */
  async like(id: string, on: boolean): Promise<void> {
    const post = this.posts().find((p) => p.id === id)
    if (!post) throw new RelayError(404, 'not_found', 'No such post')
    post.liked = on
    this.local()?.remoteFeedChanged()
    await this.queueLike(id, on)
  }

  /** The person liked one of this device's own posts. */
  async likedLocal(postId: string, on: boolean): Promise<void> {
    if (this.state.enabled) await this.queueLike(this.entryId(postId), on)
  }

  private async queueLike(id: string, on: boolean): Promise<void> {
    this.state.likes[id] = on
    await this.save()
    this.syncSoon()
  }

  sync(): Promise<void> {
    const mine = this.epoch
    const next = this.chain.then(() => this.round(mine))
    this.chain = next.catch(() => undefined)
    return next
  }

  private async round(mine: number): Promise<void> {
    await this.load()
    const account = this.account()
    if (mine !== this.epoch || !this.state.enabled || this.unsupported || !account || !this.deviceId() || !this.local()) return
    const token = await this.token()
    if (mine !== this.epoch || !token) return
    if (this.state.account !== account) this.state = empty(true, account)
    try {
      await this.pull(token, mine)
      if (mine === this.epoch) await this.push(token, mine)
    } catch (error: unknown) {
      if (!(error instanceof RelayError)) throw error
      if (error.status === 404 || error.status === 405) this.unsupported = true // an older relay: the Feed stays local
      else if (error.code !== 'sync_off') throw error
    }
  }

  private async pull(token: string, mine: number): Promise<void> {
    let changed = false
    for (let i = 0; i < MAX_ROUNDS; i++) {
      const page = await this.relay.syncFeed(token, this.state.cursor)
      if (mine !== this.epoch) return
      for (const entry of page.entries) changed = (await this.apply(entry)) || changed
      this.state.cursor = Math.max(this.state.cursor, page.cursor)
      if (!page.more) break
    }
    if (changed) this.state.remote = this.state.remote.sort((a, b) => b.at - a.at).slice(0, KEEP)
    await this.save()
    if (changed) this.local()?.remoteFeedChanged()
  }

  private async apply(entry: RelayFeedEntry): Promise<boolean> {
    if (entry.id.startsWith(this.prefix)) {
      const post = this.local()?.sharedPosts().find((p) => this.entryId(p.id) === entry.id)
      if (!entry.deleted) {
        if (post && !(entry.id in this.state.likes)) await this.local()?.likeShared(post.id, entry.liked)
        return false
      }
      this.state.sent[entry.id] = ''
      if (post) await this.local()?.removeShared(post.id)
      return false
    }
    const before = this.state.remote.length
    this.state.remote = this.state.remote.filter((post) => post.id !== entry.id)
    if (entry.deleted) return this.state.remote.length !== before
    if (this.state.deletions.includes(entry.id) || (entry.kind !== 'run' && entry.kind !== 'post')) return false
    this.state.remote.push({ id: entry.id, at: entry.createdAt * 1000, title: entry.title, body: entry.text, area: entry.area, quiet: entry.quiet, liked: this.state.likes[entry.id] ?? entry.liked, device: entry.deviceName || entry.device })
    return true
  }

  private pending(): { row: RelayFeedPush; digest?: string }[] {
    const rows: { row: RelayFeedPush; digest?: string }[] = this.state.deletions.map((id) => ({ row: { id, deleted: true } }))
    for (const post of [...(this.local()?.sharedPosts() ?? [])].reverse()) {
      const id = this.entryId(post.id)
      const now = digest(post)
      if (post.at < Date.now() - BACKFILL_MS || this.state.sent[id] === '' || this.state.sent[id] === now || this.state.deletions.includes(id)) continue
      rows.push({ row: { id, kind: 'post', title: post.title, text: post.body, area: post.area, created_at: Math.floor(post.at / 1000) }, digest: now })
    }
    for (const [id, liked] of Object.entries(this.state.likes)) rows.push({ row: { id, liked } })
    return rows
  }

  private async push(token: string, mine: number): Promise<void> {
    const rows = this.pending()
    for (let start = 0; start < rows.length; start += BATCH) {
      const part = rows.slice(start, start + BATCH)
      await this.relay.pushSyncFeed(token, this.deviceId(), part.map((item) => item.row))
      if (mine !== this.epoch) return
      for (const { row, digest: sent } of part) {
        if (sent) this.state.sent[row.id] = sent
        else if (row.liked !== undefined) {
          if (this.state.likes[row.id] === row.liked) delete this.state.likes[row.id]
        }
        else {
          this.state.deletions = this.state.deletions.filter((id) => id !== row.id)
          delete this.state.sent[row.id]
        }
      }
      await this.save()
    }
  }

  private get prefix(): string {
    return `${this.deviceId().toLowerCase()}:`
  }

  private entryId(postId: string): string {
    return this.prefix + postId.toLowerCase()
  }

  private saving: Promise<void> = Promise.resolve()

  private save(): Promise<void> {
    const text = JSON.stringify(this.state)
    const path = this.path()
    this.saving = this.saving.catch(() => undefined).then(async () => {
      await mkdir(dirname(path), { recursive: true })
      await writeFile(`${path}.tmp`, text, { mode: 0o600 })
      await rename(`${path}.tmp`, path)
    })
    return this.saving
  }
}
