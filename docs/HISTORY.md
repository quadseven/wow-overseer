# Where wow-overseer came from

This service was extracted on 2026-09-18 from the operator's private
deployment repository, with its full commit history preserved through
`git filter-repo`. That repository built and deployed the bridge in-tree for
its whole life before then. [mod-overseer](https://github.com/quadseven/mod-overseer)
went through the same extraction on 2026-08-27.

Before the split, the image was built inside the operator's own cluster by a
build Job whose context arrived in pieces, and the unit tests ran on a private
self-hosted runner pool. Here the image is a plain `docker build .` on a
GitHub-hosted runner (`build.yml`), and the tests run with the same command on
`ubuntu-latest` (`check.yml`).

## What did not come with the move

A handful of tests that lived beside this code were not moved, because they do
not test this service: they checked text in the deploy repository's own image
build workflow and build benchmark, and they stayed there.

One pin-agreement test was retired outright. It asserted that the deploy
repository compiled the same module commit it cloned; that premise does not
apply to a service that now ships as a prebuilt, digest-pinned image.

## Vendored copies

`patches/mod-playerbots/` holds two kinds of mod-playerbots patch, and no
build here reads any of them (`.dockerignore` drops the directory):

- `0004`, `0005`, `0016`: copies of patches from the infrastructure repo's
  realm patch tree, kept because a few tests assert content against them.
- `0017` to `0021`: the Majordomo series (#1650, #1651, #1652, #1659). They
  were written here, and the tests apply them to the pinned fork in order.
- `0022`: Sulfuron priests first, two assigned Dark Mending interrupters and
  one healer on the Living Bomb carrier (#2108). Not yet in the realm tree.
- `0023`: Prune four known guild advertisements from `ai_playerbot_texts`
  by matching the full `suggest_something` utterances (#1640). The realm
  port is pending.
- `0024`: retired (#4210). It was a second Shazzrah threat retake (#2107).
  The realm tree already carries the Shazzrah Gate retake as its patch
  `0055`, and the two conflict.
- `0027` to `0030`: guild chat (#1642). A reputation suggestion names a
  visible faction the speaker is below exalted with, and the next standing;
  a guilded bot stays quiet on four English guild-seeking rows; the spec
  role reads as plain words; and each bot lands at most one guild broadcast
  per `Playerbots.BroadcastGuildCooldownSeconds` (default 300, 0 disables).
  Written here and not yet in the realm tree.
  `tests/test_broadcast_realism_patch.py` compiles the changed functions
  from the pinned source and runs them against stand-ins.

Match the Molten Core copies for #2107 by full filename. Two realm patches
share the `0064` prefix.

| Test copy | Realm filename |
| --- | --- |
| `0025` | `0062-lucifron-impending-doom-dispels-first.patch` |
| `0026` | `0064-a-mind-controlled-teammate-is-never-an-attack-target.patch` |
| `0054` | `0054-gehennas-curse-takes-priority.patch` |
| `0055` | `0055-shazzrah-gate-taunt.patch` |

To compare the copies, run `cmp` on each file in `patches/mod-playerbots/`
and its counterpart in `$PLAYERBOTS_SERIES_DIR`, using the realm names above.
The patch tests check source text and application. `tests/test_mc_strategy_triggers.py`
compiles the fork's trigger, value and strategy code with `0026`, `0054` and
`0055` applied (pinned source in `tests/fixtures/playerbots-pin/`) and runs
each scenario on the pin alone too. The death count still needs a live check.

Realm patches are applied only from the infrastructure repo's tree,
`production/docker/azerothcore-playerbots/patches/`. The Majordomo series
ships from there as `0037` to `0041` (#1741). A patch merged here does not
reach the realm until it is ported into that tree.

The infrastructure repo's patch check runs its module patch coverage tool
over this repo's main with `--module-name wow-overseer`. A patch here with no
counterpart in that tree is an error. A same-named patch whose changed lines
differ is a drift warning. So when a copy here and the applied one disagree,
the applied one wins: make this copy match it. `0004` drifted on one comment
line and was brought back in line with the applied copy (#1781).

`UPSTREAM-PINS.env` is a vendored test fixture, not a build input. Read its
header comment before changing it.
