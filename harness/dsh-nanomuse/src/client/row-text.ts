/** The class of a message's heading (ChatHeadings.ts), which stands first in its row. */
export const HEADING = 'nm-chat-heading'

/** What a row holds, without the heading ChatHeadings.ts put into it. */
export function rowText(row: Element): string {
  const heading = row.firstElementChild?.classList.contains(HEADING) ? row.firstElementChild.textContent ?? '' : ''
  return (row.textContent ?? '').slice(heading.length)
}
