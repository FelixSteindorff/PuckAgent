/**
 * Pictures from other sites in the harness's chat. A picture loads as soon as somebody looks
 * at it, and its address goes out with the request, so a page the agent read could have it
 * write one that carries private things. `harness/desktop/scripts/chat-pictures.mjs` has the
 * harness hand every picture from another site to the component registered here: it is shown
 * when its address stands in the person's own words or in what a web search or a web page
 * said in this chat; otherwise its description is, with a button that loads it. The web app
 * does the same (`web/src/components/Picture.tsx`).
 */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { Translate } from './api.ts'
import { onChatNodes, readerOf } from './ChatHeadings.ts'

interface Block { type?: string; text?: string }
interface Call { kind?: string; isError?: boolean; call?: { name: string; argsRaw: string } | null; content?: readonly Block[]; subCalls?: readonly Call[] }

const PUBLIC_TOOLS = ['web_search', 'web_fetch']
const ENDS = /^(?:$|[\s<>"`)\]]|[.,;:!?'*_|]+(?:\s|$))/

/** Whether `url` stands in `text` as a whole, not as the start of a longer one. */
export function names(text: string, url: string): boolean {
  for (let at = text.indexOf(url); at >= 0; at = text.indexOf(url, at + 1)) {
    if (ENDS.test(text.slice(at + url.length, at + url.length + 12))) return true
  }
  return false
}

const words = (content: readonly Block[] | undefined): string => (content ?? []).map((b) => (b.type === 'text' ? b.text ?? '' : '')).join('\n')

function plain(text: string): string {
  try { return decodeURIComponent(text) } catch { return text }
}

function taught(call: Call, url: string): boolean {
  if (call.subCalls?.some((c) => taught(c, url))) return true
  if (call.kind !== 'tool-result' || call.isError || !call.call || !PUBLIC_TOOLS.includes(call.call.name)) return false
  // an address the model wrote itself and got back is still its own
  if (plain(call.call.argsRaw).includes(plain(url))) return false
  return names(words(call.content), url)
}

/** Whether the chat got this address from the person or from a public page. */
export function knownPicture(nodes: Iterable<{ kind?: string; data?: unknown }>, url: string): boolean {
  for (const node of nodes) {
    if (node.kind === 'user' || node.kind === 'steering') {
      if (names(words((node.data as { content?: readonly Block[] } | undefined)?.content), url)) return true
    } else if (node.kind === 'tool-call') {
      const root = (node.data as { root?: Call } | undefined)?.root
      if (root && taught(root, url)) return true
    }
  }
  return false
}

/** What the person had loaded in this window; the address went out already. */
const asked = new Set<string>()

export interface ChatPictureProps {
  /** the address the picture is requested from */
  src: string
  /** as it is written in the text */
  destination: string
  alt?: string
  inLink?: boolean
  streaming?: boolean
  /** the harness's own picture; it requests nothing before it is drawn */
  children?: ReactNode
}

export function makeChatPicture(t: Translate) {
  return function ChatPicture({ src, destination, alt, inLink, streaming, children }: ChatPictureProps) {
    const place = useRef<HTMLSpanElement>(null)
    const pressed = useRef(false)
    const [free, setFree] = useState(() => asked.has(src))
    useLayoutEffect(() => {
      if (free || streaming) return undefined
      const look = () => {
        const chat = place.current?.closest('[data-conversation-session]')?.getAttribute('data-conversation-session')
        const nodes = chat ? readerOf(chat)?.values?.() : undefined
        if (nodes && (knownPicture(nodes, destination) || knownPicture(nodes, src))) setFree(true)
      }
      look()
      return onChatNodes(look)
    }, [free, streaming, src, destination])
    // the button is gone once pressed: the focus goes on to the picture
    useEffect(() => {
      if (free && pressed.current) place.current?.focus()
    }, [free])
    const name = alt || t('chPicture')
    if (free) return <span ref={place} tabIndex={pressed.current ? -1 : undefined}>{children}</span>
    // no button inside a link; the link itself leads on
    if (inLink || streaming) return <span ref={place}>{name}</span>
    const host = new URL(src).host
    return (
      <span ref={place} className="nm-picture-wait">
        <span>{name}</span>{' '}
        <button
          type="button"
          className="nm-picture-load"
          title={src}
          aria-label={t('chPictureLoadNamed', { name, host })}
          onClick={() => { asked.add(src); pressed.current = true; setFree(true) }}
        >
          {t('chPictureLoad', { host })}
        </button>
      </span>
    )
  }
}

/** Hand the component to the harness's chat; returns the way back. Without it no picture from another site is drawn. */
export function lendChatPicture(t: Translate): () => void {
  const seat = globalThis as { nanomuseChatPicture?: unknown }
  const mine = makeChatPicture(t)
  seat.nanomuseChatPicture = mine
  return () => { if (seat.nanomuseChatPicture === mine) delete seat.nanomuseChatPicture }
}
