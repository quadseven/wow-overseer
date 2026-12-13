# Live interface screenshots

Rendered from the running site by a daily job: the first screen of each main page as a visitor sees it on load, at a desktop and a phone viewport (the phone at twice the pixel density). The site is a development realm whose characters are bots. A refresh is proposed as a pull request only when a page changed visually, so the capture time below is when the pictures were last different, not when the job last ran. Text that looks like an address, a hostname, a token or an email is masked before capture. Every CSS image (background and mask images, gradients, CSS icons), all CSS-generated text and list markers are removed, and canvases, video, frames and any image that is not a public game icon are blanked: they show as empty page background, which is the capture and not a bug in the site. Each image's text was then read back off the final picture and checked again.

Captured 2026-12-13 00:30 UTC from app build `6b699eea25d1`.

| Page | Route | Viewport | Size (CSS px) | Blanked regions | File | Captured (UTC) |
|---|---|---|---|---|---|---|
| Now | `#/now` | desktop | 1440x900 | 2 | [now-desktop.png](now-desktop.png) | 2026-12-13 00:30 |
| World map | `#/now/map` | desktop | 1440x900 | 0 | [map-desktop.png](map-desktop.png) | 2026-12-13 00:30 |
| Members | `#/members` | desktop | 1440x900 | 0 | [members-desktop.png](members-desktop.png) | 2026-12-13 00:30 |
| Guild | `#/guilds` | desktop | 1440x900 | 0 | [guild-desktop.png](guild-desktop.png) | 2026-12-13 00:30 |
| Now | `#/now` | phone | 390x844 | 1 | [now-phone.png](now-phone.png) | 2026-12-13 00:30 |
| World map | `#/now/map` | phone | 390x844 | 0 | [map-phone.png](map-phone.png) | 2026-12-13 00:30 |
| Members | `#/members` | phone | 390x844 | 0 | [members-phone.png](members-phone.png) | 2026-12-13 00:30 |
| Guild | `#/guilds` | phone | 390x844 | 0 | [guild-phone.png](guild-phone.png) | 2026-12-13 00:30 |

## Left out

Nothing: every page passed the scrub.
