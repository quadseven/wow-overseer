# Route cutover plan

This is the plan for moving the current site onto screen-shaped reads. It performs no cutover, no redirect change, and no deploy. Every hash below stays mounted on its current view until that route's own ticket records the gates in this file. A route with no screen-shaped read on this line stays for that reason. Where a read already exists, the hash still stays: the page is already that route.

The reads that exist on this line under the composed page contract are `/api/v3/now`, `/api/v3/attention`, `/api/v3/chat`, `/api/v3/clips`, `/api/v3/economy`, `/api/v3/feed`, `/api/v3/guildbank`, `/api/v3/loot`, and `/api/v3/map`. Separate non-cutover previews (`#/next/economy`, `#/next/economy/<guild>`, `#/next/map`, and any future `#/next/*` preview) sit beside production without replacing any hash below.

## Gates

Each route gate requires visual proof on a phone sized viewport and a desktop viewport, taken from the real preview, plus data honesty checks for stale, partial, down and unverified states. A null stays not measured. It is never drawn as zero, healthy, or cleared.

Each route gate requires measured requests, payload and first paint against the current route, and a verdict comparison that names every disagreement.

No route cuts over without its gates recorded on its own ticket. Operator writes keep their existing reviewed path until separately audited.

A preview cuts over only when it is drawn in the approved redesign, not as plain rows.

## Order

1. Now, the family page, and attention. Their primary reads are already `/api/v3/now` and `/api/v3/attention`. A later ticket may fold the leftover wall and map reads into that one answer. It does not move the hash.
2. The guild list, a guild's progress tab, the runs list, one run, the members list, and one member. Each needs one screen-shaped read that is not on this line yet. The hash stays until that preview's gates are on its own ticket.
3. After those core gates are recorded: the map (`#/next/map` preview exists over `/api/v3/map`), the server page, quests, gear and its tabs, gear changes, the raid page, economy and its tabs (`#/next/economy` preview exists over `/api/v3/economy` and `/api/v3/guildbank`), gaming, and a guild's chronicle tab (which may adopt `/api/v3/feed`, `/api/v3/loot`, and `/api/v3/chat`). Each adoption is still its own ticket.
4. The operator page is not in this order. No cutover of that route is in this plan.

## Bookmarks

Old hashes already redirect, and those redirects stay. Rolling a redirect back would break a bookmark, so none of these rows change `legacy` in the router.

| Old hash | Lands on |
| --- | --- |
| `#watch` | `#/now` |
| `#family/<family>` | `#/now/family/<family>` when the name is a family, otherwise Now |
| `#map`, `#map/kal`, `#map/1` | `#/now/map` with `?c=kal` |
| `#map/ek`, `#map/eastern`, `#map/0` | `#/now/map` with `?c=ek` |
| `#eye` | `#/now/server` |
| `#decree` | `#/operator` |
| `#armory` | `#/members/gear` |
| `#bags` | `#/economy` |
| `#upgrades` | `#/members/gear/upgrades` |
| `#lineup` | `#/members/gear/table` |
| `#trades` | `#/economy/trades` |
| `#dungeons` and the old `#guild` hash | the first guild's runs tab |
| `#guildchat`, `#chronicle`, `#achievements`, `#council` | the first guild's chronicle tab |
| `#raid` | `#/raid/mc`, which then needs a guild name |
| `#aprof-<name>` | `#/m/<name>/gear` |
| empty hash | `#/now` |
| any other old hash with no slash | `#/now` |

A new hash the router does not know stays on the not-found view. That view is not a cutover.

## Routes

Rollback for every row except the operator page is the same: revert the preview ticket that would have changed the reads, and leave the current view file mounted at the same hash. Until that ticket exists there is nothing to roll back. The operator row has no rollback in this plan because it has no cutover.

| Route | View | Current reads | Why it stays | Order | Bookmark and redirect |
| --- | --- | --- | --- | --- | --- |
| `#/now` | now | `/api/v3/now`, `/api/wall`, `/api/map` | The hash is the page. The primary read is already the composed Now answer. The wall and the map stay beside it until a preview ticket folds them in. | 1 | `#watch` and an unknown old hash redirect here. |
| `#/now/family/<family>` | family | same reads as Now | Same page, one family selected. There is no second route for it. | 1 | `#family/<family>` redirects here. |
| `#/attention` | attention | `/api/v3/attention` | The hash is the page. The read is already the composed attention answer. | 1 | No old hash. |
| `#/guilds` | guilds | `/api/v2/ragnaros` for each guild | No composed guild-list read is on this line. | 2 | No old hash. A missing guild name on a deeper guild hash redirects toward the guild home. |
| `#/guilds/<guild>` | guild | `/api/v2/guild`, `/api/v2/roster`, `/api/v2/stuck`, `/api/v2/raidteams`, `/api/v2/series`, `/api/v2/dungeonups` | Progress tab. No composed guild read is on this line. An unknown tab redirects back to this hash. | 2 | No old hash lands on progress. |
| `#/guilds/<guild>/runs` | guild | the guild run reads in the guild view | The runs tab stays on the guild view. The runs list has its own hash. | 2 | `#dungeons` and the old `#guild` hash redirect to the first guild's runs tab. |
| `#/guilds/<guild>/chronicle` | guild | `/api/v2/chronicle`, `/api/loot`, `/api/recap`, `/api/council`, `/api/guildchat`, `/api/v2/achievements`, `/api/v2/journeys` | `/api/v3/feed`, `/api/v3/loot`, and `/api/v3/chat` exist and are not what this tab reads. The tab stays until its own ticket adopts them and records the gates. | 3 | `#guildchat`, `#chronicle`, `#achievements` and `#council` redirect to the first guild's chronicle tab. |
| `#/runs` | runs | `/api/v3/now`, `/api/v2/run` | Families come from the Now read. There is no composed runs-list read. | 2 | No old hash. |
| `#/runs/<id>` | run | `/api/v2/run` | No composed run-detail read is on this line. | 2 | No old hash. |
| `#/members` | members | `/api/v2/roster`, `/api/guildgear`, `/api/v2/series` | No composed members read is on this line. | 2 | No old hash. `#/m` with no name redirects here. |
| `#/members/gear` | gear | `/api/armory`, `/api/guildgear`, `/api/v2/roster` | Armory tab. No composed gear read. | 3 | `#armory` redirects here. |
| `#/members/gear/upgrades` | gear | `/api/v2/upgrades`, `/api/v2/roster`, `/api/guildgear` | Upgrades tab. Gear follows the core. | 3 | `#upgrades` redirects here. |
| `#/members/gear/table` | gear | `/api/guildgear`, `/api/v2/roster` | Lineup table. Gear follows the core. | 3 | `#lineup` redirects here. |
| `#/m/<name>` | member | `/api/v2/roster`, and `/api/v3/now` for the live run, plus the overview reads in the member view | Overview. No single composed member read. The hash stays. | 2 | A missing name redirects to `#/members`. |
| `#/m/<name>/overview` | member | same as `#/m/<name>` | Explicit overview tab. Same page as the name with no tab. | 2 | No old hash. |
| `#/m/<name>/gear` | member | the member armory reads | Gear tab of the member page. | 2 | `#aprof-<name>` redirects here. |
| `#/m/<name>/upgrades` | member | `/api/v2/upgrades` | Upgrades tab. | 2 | No old hash. |
| `#/m/<name>/quests` | member | `/api/v2/classchain` and the member quest log | Quests follow the core. | 3 | No old hash. |
| `#/m/<name>/bags` | member | the member bag reads | Bags follow the core. | 3 | No old hash. The old `#bags` hash is the economy page, not this tab. |
| `#/m/<name>/bank` | member | the member bank reads | The bank tab follows the core. | 3 | No old hash. |
| `#/m/<name>/activity` | member | `/api/v2/activity` | Activity follows the core. | 3 | No old hash. |
| `#/now/map` | map | `/api/map`, `/api/wall`, `/api/v2/roster` | Preview `#/next/map` exists over `/api/v3/map`, and `#/now/map` stays until its cutover ticket records the gates. The query `?c=kal` selects one continent and `?c=ek` the other. | 3 | `#map` redirects here. |
| `#/now/server` | server | `/api/eye`, `/api/v2/upstream`, `/api/v2/whats-live` | No composed server read. Server depth follows the core. | 3 | `#eye` redirects here. |
| `#/quests` | quests | `/api/v2/questers`, `/api/v2/quests` | Quests follow the core. | 3 | A longer quest hash redirects to `#/quests/<id>`. |
| `#/quests/<id>` | quests | `/api/v2/quests/<id>` | Same catalogue, one quest. | 3 | No old hash. |
| `#/gear-changes` | gearchanges | `/api/v2/gear/changes` | No composed gear-changes read. | 3 | No old hash. |
| `#/raid/mc/<guild>` | raid | `/api/v2/raidteams`, `/api/v2/ragnaros` | No composed raid read. A name that is not a guild redirects toward the raid home. | 3 | `#raid` redirects to `#/raid/mc`. |
| `#/test-raids` | testraids | `/api/v3/test-raids` | The hash is the page. The read is already the composed answer. It shows the rehearsal server alone, never the realm. | 3 | No old hash. |
| `#/economy` | economy | `/api/wealth` | Bags and gold, the default tab. Preview `#/next/economy` exists over `/api/v3/economy`; `#/economy` stays until its cutover ticket records the gates. | 3 | `#bags` redirects here. |
| `#/economy/auction` | economy | `/api/wealth` | Auction tab. | 3 | No old hash. |
| `#/economy/trades` | economy | `/api/trades` | Trades tab. | 3 | `#trades` redirects here. |
| `#/economy/professions` | economy | `/api/trades` | Skill tab. | 3 | No old hash. |
| `#/economy/bank` | economy | `/api/client/guildbank` | Guild bank tab. Preview `#/next/economy/<guild>` exists over `/api/v3/guildbank`; `#/economy/bank` stays until its cutover ticket records the gates. | 3 | No old hash. |
| `#/gaming` | gaming | `/api/realm`, `/api/v2/roster`, `/api/loot`, `/api/v2/chronicle`, `/api/recap` | No composed gaming read. It follows the core. | 3 | No old hash. |
| `#/operator` | operator | `/api/v2/operator`, then the reviewed write path | Operator writes keep their existing reviewed path until separately audited. No cutover. | none | `#decree` redirects here. |
