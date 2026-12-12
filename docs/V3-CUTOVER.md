# The v3 cutover plan and its proof gates

This is a plan. Nothing in it cuts a route over, adds a redirect, removes a
view or deploys anything. The v3 reads and previews land beside the current
app, and each route below moves only on its own ticket, in its own pull
request, after its gates are recorded on that ticket.

## The gates, the same for every route

1. **Verdicts and budgets.** A capture taken beside the real preview runs
   through `tools/v3_proof.py`: the current screen's requests and named
   verdicts against the v3 envelope, from which the tool extracts the new
   verdicts itself. Every disagreement is named (differs, missing on one
   side, or not measured), a partial envelope never passes, and the new
   screen holds one primary read inside its JSON and gzip ceiling. Live
   captures are not committed; the report numbers go on the ticket.
2. **First paint.** Measured for the current route and the preview on the
   same device and network, cold and warm. The harness reports a missing
   paint as not measured and refuses `gate_ready` without both, so a
   fixture pass can never be read as a performance pass.
3. **Visual proof.** Screenshots of the real preview at a phone sized
   viewport (390 by 844) and a desktop viewport, checked for sideways
   scrolling, clipped controls and touch targets under 44 pixels. As of
   this plan no local browser was available to the lane that wrote it, so
   visual proof for every route is **unverified**, not passed.
4. **Data honesty.** Stale, partial, down, empty, contradictory and
   unverified states each shown once, with null drawn as not measured and
   never as zero, healthy or cleared.
5. **Bookmarks.** The hash a person already has keeps working, query state
   included, or redirects once to the same subject. Legacy hashes keep
   their existing redirects. No route is removed in the pull request that
   cuts it over.

Rollback is the same shape everywhere because every v3 read is read-only
and no data moves: revert the one pull request that switched the route.
The old view stays in the tree for at least one release after its route
moves, and deleting it is a later ticket with its own proof that nothing
links to it.

## Route by route

Order is contained first and the front page late: a wrong run verdict is
found on the runs route before it can be the first thing the site says.

| Order | Current route | Replacement or why it stays | Bookmark handling |
|---|---|---|---|
| 1 | `#/runs/:id`, guild runs tab | v3 runs list and detail preview, one read each | Same hashes; the guild tab keeps its guild |
| 2 | `#/guilds/:guild` progress, `#/raid/mc/:guild` | v3 guilds, overview and raid reads | Same hashes and guild names |
| 3 | `#/members` | v3 roster read; gear problems become roster views | Same hash; filter, sort and search query keys preserved |
| 4 | `#/m/:name` and its tabs | v3 member overview, lazy tab reads when opened | Same hash per tab; an unopened tab reads nothing |
| 5 | `#/now` | v3 Now preview, one read, live view kept lazy | Same hash; it is the default route, so it moves only after 1 to 4 agree |
| 6 | Shell, navigation counts, global search | v3 shell and search reads | No hash of its own; search text and result links unchanged |
| 7 | Guild chronicle tab | One bounded, filtered v3 feed page | Same hash; filter state in the query |
| 8 | `#/now/server` | v3 server verdict, abnormal tiers first | Same hash |
| 9 | `#/quests`, `#/quests/:id` | Broken-first v3 triage and detail | Same hashes; quest ids unchanged |
| 10 | `#/economy` and its tabs | v3 economy and searchable guild bank reads | Same hash per tab |
| 11 | `#/now/map`, clips, chat, council | Scoped v3 reads; the map keeps its SVG and server fractions | Same hash; continent query preserved |
| stays | `#/now/family/:family` | No v3 family read yet; reachable from Now and guilds, not primary navigation | Unchanged |
| stays | `#/members/gear` tabs, `#/gear-changes` | Folded into roster problem views and member detail only after order 3 and 4 prove them | Redirect to the matching roster view or member, never to a bare list |
| stays | `#/gaming` | Not a primary operations destination; no v3 read planned here | Unchanged |
| stays | `#/operator` | Writes keep their existing reviewed path until separately audited. No v3 write, no invented form | Unchanged |
| stays | Not found, legacy hashes | The router's existing legacy redirects and not-found view | Every legacy hash keeps landing where it lands today |

A screen with no v3 read yet (family, gaming, operator) is listed as
staying, not silently dropped. Filing its read is a new ticket under the
epic, and it joins this table before any route moves.

## What is proven today, and what is not

Proven by tests in this tree: the comparison harness names differing,
missing and unmeasured facts, refuses a partial envelope and a bad
capture, holds one primary read per screen, and measures compact JSON and
level 5 gzip bytes against a ceiling for now, shell, guilds, raid, runs,
members and feed. The fixtures are synthetic. A 172 member synthetic
roster measured 28193 JSON bytes and 773 gzip bytes, and a 50 item feed
page 3137 and 425; real rows carry more fields and longer names, which is
what the ceiling headroom is for, and neither number is a live measurement.

Not proven: any live verdict agreement, any live payload, any first paint,
and any visual check at either viewport. The v3 screens sit on parallel
unmerged branches, so no single tree can render them all yet, and the
harness is deliberately capture based so it runs unchanged once they land.
No route is gate ready today.
