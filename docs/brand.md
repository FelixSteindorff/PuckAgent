# Puck's brand

## The mark

A sturdy lavender P on midnight blue. The small amber dot at its top right is a status light: an agent that stays attentive in the background. It does not claim that the app is online. The P carries the recognition, so the mark also works in one colour.

- `assets/brand/puck/`: the drawings, as mark (`Zeichen`) and as word mark (`Logo`), for light (`auf-hell`) and dark (`auf-dunkel`) pages and in one colour (`einfarbig`), and the pictures for Google Play.
- `scripts/puck_icons.py`: draws the icons of the iPhone, web, relay and desktop apps from the same shape. The Android resources come from the design package and are kept as they are.
- Midnight `#12182C`, in dark mode `#090E1B`; lavender `#F1EDFF`; amber `#FFC277`. On a light page `#272052` and `#9C4B13`.
- Alt text: "Puck: lavender P with an amber signal dot on midnight blue". Beside the word Puck the mark is decoration and has an empty alt text.
- The word mark is set in Manrope (SIL Open Font License) and converted to paths.

The mark stands for the app, never for the agent in a chat; the agent has its own face.

The colours of the interface below are still nanoMuse's.

## Colour

| Token | Value | Use |
|---|---|---|
| `brand.stroke.start` | `#015CFB` | left end of the mark's gradient |
| `brand.stroke.end` | `#0186FB` | right end of the mark's gradient |
| `brand.blue` | `#0078FD` | backdrop behind the tile; splash; hero backgrounds |
| `tile` | `#FFFFFF` | icon tile |

### Light theme

| Token | Value | Contrast | Use |
|---|---|---|---|
| `primary` | `#015CFB` | 5.35 on white | links, primary buttons (white text), status line |
| `primary.container` | `#E5F0FF` | — | selected rows, chips |
| `ink` | `#000000` | 21 on white | your message pill (white text), the send button and the scroll-to-latest disc (white arrow), the selected tab's disc |
| `pill` | `#F2F2F7` |  | the agent's message pill |
| `primary.tint` | `#EEF5FF` | — | subtle highlighted surfaces |
| `bg` | `#FFFFFF` |  | the chat, the pill bar, the menus and the drawer |
| `bg.grouped` | `#F2F2F7` | — | the settings pages (unchanged from OpenMinis) |
| `surface` | `#FFFFFF` | — | cards, input |

### Dark theme

| Token | Value | Contrast | Use |
|---|---|---|---|
| `primary` | `#58A6FF` | 8.3 on `#000`, 6.7 on `#1C1C1E` | links, buttons (black text), status line |
| `primary.container` | `#1A2B4A` | — | selected rows, chips |
| `ink` | `#FFFFFF` | 21 on `#000` | your message pill (black text), the send button and the scroll-to-latest disc (black arrow), the selected tab's disc |
| `pill` | `#1C1C1E` |  | the agent's message pill |
| `bg` / `surface` / `surface.2` | `#000000` / `#1C1C1E` / `#2C2C2E` | — | unchanged from OpenMinis |

Rules: one accent hue only. Code blocks, thinking text and links that OpenMinis coloured with
iOS blue, orange and green become `primary` plus neutrals. The conversation itself is
monochrome: your pill, the send button and the selected tab are the ink colour on the
canvas, and the blue is left to links and the status line (`ChatColors.kt`, written by
`scripts/rebrand.py`). The dragon's own colours stay inside the avatar; they are not UI
colours.
