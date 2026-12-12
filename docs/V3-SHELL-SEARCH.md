# The v3 shell and search reads, and their budget

`GET /api/v3/shell` and `GET /api/v3/search?q=&limit=` sit beside the
existing APIs. Nothing in production reads them yet.

## What each read is

The shell is one envelope: the realm verdict judged by the same code Now
judges it with, the family and guild lists, the stuck-member and
stalled-family counts from the shared roster build, and the search bounds.
Data age comes from the envelope: `generated_at` plus each source's
`checked_at`, the roster carrying its own clock. A failed source nulls its
section; a measured quiet roster counts zero.

Two navigation facts are deliberately absent. The chronicle new-item count
depends on a device's last visit, and a runs attention count would make
every shell poll pay the runs and boss-kill reads. The realm-status banner
and the operator flag also remain their own reads: one is a cluster read
with its own failure shape, and the other is a write boundary, not shell
decoration. So this read replaces the realm lists and the stuck badge read,
and it only removes the chronicle and loot badge reads if the product drops
that badge. It does not claim the whole current frame is one request.

Search reuses the v2 search source in process. That source is already capped
at six rows per group, binds the query as an escaped LIKE pattern, limits
and time-bounds every statement, and keeps answers for a minute, so there is
no per-keystroke fanout and no index to keep fresh. The v3 layer validates
the query and limit, envelops the answer, and turns a failed source into
null groups rather than no results.

## Cache, ETag and gzip, as implemented

Verified against `map_server.py`, `readcache.py` and the apiv3 modules, and
pinned by `tests/test_apiv3_shell_search.py`. No send-path change was needed.

- Now and shell are shared builds: five seconds fresh, then thirty seconds
  in which the old answer is served at once while one background build
  refreshes it. A build that raises is never kept. A partial 200 is a build
  like any other, so it can be served inside that window, with its source
  clocks saying how old it is. `generated_at` is stamped inside the build,
  so callers in a window read identical bytes.
- The roster under both is the v2 shared build: five seconds, no stale
  window. The eye is read once per v3 build, not once per caller.
- A measured search answer is kept for sixty seconds, keyed by the
  normalised query and limit, at most 256 entries, `generated_at` stamped
  inside it. The v2 source keeps its own minute underneath. A failure is
  never kept, so the next caller retries the source.
- A successful GET goes out `Cache-Control: no-cache` with a strong ETag
  made from the SHA-256 of its bytes. An `If-None-Match` carrying that exact
  tag answers 304 with no body. Errors keep `no-store` and carry no ETag.
  The envelope `version` is a content hash with volatile clocks left out; it
  is not the ETag, which covers the exact bytes including `generated_at`.
- JSON gzips only at or over 4096 bytes, only when the caller accepts gzip
  (a `q=0` refusal is honored), at level 5, kept in a bounded cache of 64.
  The gzipped form carries a `-gz` ETag and `Vary: Accept-Encoding`, so the
  two representations never share a validator. A shell answer is normally
  under the threshold and goes out plain; that is the threshold working,
  not a gap.

## The budget

`tests/test_apiv3_shell_search.py` measures source calls and bytes on
synthetic fixtures: a Now with two large guilds, runs out and back and a
full attention queue; the shell over the same roster; and a search answer
with every group full. Caps are 48000 plain and 12000 gzipped bytes for Now,
3000 and 1200 for the shell, and 8000 and 2000 for search. The fixtures
measured 25214 and 1995, 940 and 451, and 3815 and about 704 when this
was written (a search clock moves its gzip size by a byte or so). These are fixture numbers, not live realm measurements: the live
realm has more families and longer names, which is what the headroom is for.

Request counts are held the same way: two shell callers inside the window
build once, a repeated cached search asks its source once, and bad search
parameters ask nothing at all.
