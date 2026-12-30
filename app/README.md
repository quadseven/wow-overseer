# The Overseer app

A read-only operations app for the realm: plain HTML, CSS and ES modules served by `map_server.py`. No framework and no build step. `index.html` loads `app/main.js`, and everything else is imported from there.

The family board's Travel danger section reads `/api/v2/zone-danger`: the
worldserver's current routing result, including counted deaths and party-level
context. It reports missing or stale snapshots as not measured; a measured
empty list means no zone met the routing threshold on the sampled member's map.

## Files

| File | What it holds |
|---|---|
| `tokens.css` | Design tokens: colours (dark and light), type scale, status, quality and class colours, radii, shadows. |
| `app.css` | Base styles, components (buttons, cards, tags, tables), the shell, and the shared primitives. |
| `main.js` | Boot: theme, shell, router, polling, search, tooltip, gestures, nav badges. |
| `startup.js` | First-route realm readiness and work started after the first draw. |
| `router.js` | Hash routes, legacy redirects, and route-to-view resolution. Pure functions, tested under node. |
| `api.js` | Reads (`load`, `peek`, `watch`), the mount helper `u()`, the data age (`health`), and `post()`, the operator view's one write. |
| `ui.js` | The `html` builder (escapes every value) and the primitives: `status`, `member`, `item`, `state`, `pendingRead`, `pageHead`, `sectionHead`, `tabs`, `kpi`, `sparkline`, `histogram`, `notMeasured`, `value`, `ago`, `gold`, and `readState` (a read is loading, failed, refused or ready). |
| `models/time.js` | The one clock: every time the server sends, read as unix seconds (`toSeconds`, `since`, `clock`), and the browser's milliseconds turned into seconds (`fromClock`). |
| `models/<payload>.js` | One read model per payload the views share: `roster.js` (/api/v2/roster), `guildruns.js` (/api/guildruns), `wall.js` (/api/wall), `guild.js` (/api/v2/guild). Each turns a read into named accessors, and answers null (not measured) until the read is ready. Tested under node in `tests/test_app_models.py`. |
| `models/gaming.js` | The Gaming aggregate: family state, guild readiness, Major Moments, the latest recap and the section's refresh state. |
| `tooltip.js` | The one item tooltip, for any element with `data-item="<entry>"`. It reads `/api/item`. |
| `modal.js` | Shared modal controller: stacked `inert` containment, `Tab`/`Shift+Tab` focus trap, `Escape` dismissal, and `hashchange` cleanup. |
| `search.js` | The search dialog and `addProvider(fn)`. |
| `tabstrip.js` | A view's tab strip on a phone: a new page scrolls its lit tab into view, and a redraw keeps where the reader scrolled the strip. |
| `scrollanchor.js` | Keeping the reader's place across a redraw by content, not pixels: the element at the reader's line, named as a child-index path plus offset before the swap and found again after it. Pure functions, tested under node. |
| `redraw.js` | A redraw that does not fight the reader: `makeHold` waits while a touch is down or the page just scrolled (a fake clock tests it), and `makeGate` skips a body identical to the one on screen. A view may export `stamp(ctx)` for what its `after` draws from outside its markup. A `overseer:redraw` event on `window` redraws at once. |
| `views/now/stage.js` | Now's stage on a phone: `#stage`, drawn once by the shell outside `<main>`, holds the staged family's picture and a switcher. `stagechoice.js` picks the staged family (saved in `store.js`) and plans which streams connect: the staged one only on a phone. |
| `views/now/keepslots.js` | Now's wall across a redraw: the body swap leaves each stream slot the new body still has where it is, with the elements that hold it, and replaces the rest, so a playing `<video>` is not taken out of the document. `streams.js` lets go of a picture whose head left the wall. Tested under node with a small fake DOM. |
| `shell.js` | The top bar, phone header and tab bar, data age, `setBadge`, and `setThumb` (the guild switch on phone). |
| `families.js` | The realm's families and family guilds from `/api/realm`: the routes, the nav and the views draw these, never names written into the app. |
| `badges.js` | Nav badge providers. |
| `views/_questpage.js` | The Quests page: the member profile's quests tab at full width, the log by what can be done with it, then the class quest chains. Now's panel keeps the two columns. |
| `views/_inventory.js` | The Bags and Bank pages: the member profile's inventory tab at full width, each bag a card and the items by the server's kinds. Now's panels keep the plain grids. |
| `views/_character.js` | The Character page: the member profile's gear tab at full width, drawn from the armory read, the live runs and the roster. Now's panel keeps the compact `paperdoll` card. |
| `views/<name>.js` | One view per route kind. |
| `views/<name>.css` | That view's own styles, listed in its `css`. |

## How the files are delivered

The page names its styles and its entry script as `/app/<build>/<file>`, where
the build is the app fingerprint (`appbuild.py`, also in the page's
`overseer-build` tag). Relative imports and `import()` stay inside one build,
so nothing in a module builds a URL by hand; a view stylesheet goes through
`api.appUrl(path)`. A file under the current build is served `immutable` for a
year; a file under any other build is the current bytes with `no-store` and no
ETag, so a tab from before a deploy never fills a cache with the wrong build. The path with no
build segment still works and is revalidated. Scripts and styles are gzipped
for clients that accept it. The page itself is never kept.

## A view

```js
import { html, pageHead, pendingRead } from "../ui.js";

export default {
  css: ["views/now.css"],                       // optional
  reads: (ctx) => ["/api/realm", "/api/agenda"], // polled while on screen
  every: 15000,                                  // poll interval, ms
  quick: { reads: ["/api/realm"], every: 5000 }, // optional: cheap reads polled faster
  title: (ctx) => "Now",
  render(ctx) {                                  // markup from the cache only
    const realm = ctx.get("/api/realm");         // {data, at, error, failures, loading}
    const wait = pendingRead(realm, 3);           // skeleton, or error with Retry
    if (wait) return html`${pageHead("Now")}${wait}`;
    return html`${pageHead("Now")}<p>${realm.data.realm}</p>`;
  },
  after(main, ctx) {},                           // optional: bind events after a draw
  thumb(ctx) { return null; },                   // optional: phone guild switch
};
```

The `ctx` passed to every method is `{view, section, params, query, hash, get, isPhone, previousVisit}`.

- `render` is called again whenever one of its reads answers with new data. The scroll position and the focused input are kept across the redraw.
- Every view opens with `pageHead` from `ui.js`, which renders one `<header class="page-head">` with an `<h1>` title and a one-line plain-language status summary (`<p class="summary">`) above tabs, charts, and detail tables. Pass positional `pageHead(title, summary, extra, cls)` or a structured options object:
  - `title`: page heading rendered in `<h1>`.
  - `summary`: plain-language status sentence derived from server reads, or `notMeasured()` when the server cannot report status yet.
  - `tone`: optional subtle status accent on `<p class="summary">` (`"ok"`, `"warn"`, or `"bad"`; omitted or unrecognized values stay neutral).
  - `back`: optional back link above the title row, either `{href, label}` (rendered with a left arrow) or pre-built `html` markup.
  - `aside`: optional inline facts or counts beside `<h1>` (for example `"40 seats"`).
  - `actions`: optional right-aligned controls or segmented switcher (`.seg`) on the title row; wraps cleanly on phone viewports with 44px minimum tap height.
  - `extra`: optional markup rendered below `<p class="summary">`.
  - `cls`: optional extra class name on `<header class="page-head">`.
- Keep filter and sort state in the URL query (`#/members?stuck=1&sort=level&dir=asc`), so every view state can be linked. A sortable table header is `sortHead` from `views/_members.js`: clicking the column already sorted reverses it (`flipSort`).
- Polling stops while the page is hidden, and every read is asked again at once when the page comes back on screen or the network comes back.

## Gaming

`#/gaming` reads `/api/realm`, one `/api/family` per discovered family, `/api/v2/roster`, `/api/v2/chronicle`, `/api/loot` and `/api/recap`. Family levels come from the family read, with the roster supplying a missing offline level; activity comes from the family state and the roster's current doing line. Guild size and level-60 readiness count only roster rows assigned to that guild, against a 40-member raid.

Major Moments keeps epic and legendary loot stories exactly as `/api/loot` writes them, including the winner, source and equip outcome, and merges first kills, dungeon clears and level 55, 58 and 60 milestones from `/api/v2/chronicle`. Each entry links to the guild's Chronicle. The latest run card links to its run page when `/api/recap` supplies one.

The view refreshes daily while visible and refreshes at once when the page returns. Its last-sync time is the oldest successful read in the section. A failed refresh keeps the cached data and labels it stale; data saved on the device is labeled until the world confirms it, and a sync older than one day is overdue.

## Rules

- **Read-only.** No view sends a POST except `#/operator`, which draws no form unless `/api/v2/operator` reports the operator setting on. Its forms send through `post()` in `api.js`, only after a confirmation step, to the existing POST routes.
- **Every number comes from the server.** When the server does not report a value, show `notMeasured()` ("not measured"), never 0, a dash or a guess.
- **Every URL goes through the mount.** Build reads with paths like `/api/...`, and `api.js` prefixes the mount. Never write an origin-relative URL into markup.
- **Copy:** ASCII only, no em dashes, sentence case.
- **Accessibility:** taps are at least 44px, focus is the 2px accent outline, body text contrast is at least 4.5:1, and nothing scrolls sideways at 375px.
- **Items:** draw an item with `item({entry, name, quality, icon, mark})`. The tooltip comes for free on hover, focus and tap.
- **New data** goes under `/api/v2/` as a module in `apiv2/` with a `ROUTES` table and unit tests. The one exception is a composed page read under `/api/v3/` (a module in `apiv3/`, same `ROUTES` table and tests): one envelope per page, the shell's facts inside it, every verdict decided by the server, and null for anything not measured. A v3 read composes the v2 and v1 reads that exist; it is never where a new fact is first read from the realm.
