/**
 * The app's own mark (docs/brand.md): the P with its signal dot on the midnight tile, the same
 * shape as scripts/puck_icons.py, drawn inline so the bundle fetches nothing. It stands for the
 * app where the app speaks for itself — the sign-in pages, the permissions page — never for the
 * agent: the face is the agent, the mark is the app, and the mark never goes in the chat.
 */
import { createElement as h, type ReactNode } from 'react'

const LETTER = 'M26 78 L26 39 C26 27 34 21 45 21 L54 21 C68 21 76 29 76 41 C76 53 67 61 54 61 L38 61 L38 78 C38 81.31 35.31 84 32 84 C28.69 84 26 81.31 26 78 Z M38 39 L38 49 L54 49 C60.2 49 64 46.3 64 41 C64 36 60.2 33 54 33 L45 33 C40.5 33 38 35 38 39 Z'
const DOT = 'M83 11 C87.42 11 91 14.58 91 19 C91 23.42 87.42 27 83 27 C78.58 27 75 23.42 75 19 C75 14.58 78.58 11 83 11 Z'

export function BrandMark({ size = 72, className }: { size?: number; className?: string }): ReactNode {
  return h('svg', {
    width: size,
    height: size,
    viewBox: '0 0 100 100',
    className: `nm-brand-mark${className ? ` ${className}` : ''}`,
    role: 'img',
    'aria-label': 'Puck',
    focusable: false,
  },
    // the hairline edge keeps the tile's shape on a dark page
    h('rect', { x: 0.3, y: 0.3, width: 99.4, height: 99.4, rx: 27, ry: 27, fill: '#12182C', stroke: '#3B4468', strokeWidth: 0.6 }),
    h('g', { transform: 'translate(5 5) scale(.89)' },
      h('path', { d: LETTER, fill: '#F1EDFF' }),
      h('path', { d: DOT, fill: '#FFC277' })))
}
