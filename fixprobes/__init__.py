"""The probes: one per merged fix, each proving its fix on the live realm (#4453).

A probe merges with its fix and ships in the image, so a bridge that runs the
probe runs the fix. fixpass.py reads them; `GET /api/v2/live-proof` lists them.

Each probe is a file of its own, pr<number>.py, found by listing this package, so
two pull requests never touch the same line. No list names the files.

TO ADD ONE, in the pull request that carries the fix, write fixprobes/pr1234.py:

    from fixproof import Probe, at_least
    from fixprobes._sql import rows

    PROBE = Probe(
        pr=1234,                 # this pull request, as in the file's name
        ticket=1200,             # the ticket it is for
        what="seats that sold a grey stack",       # what an effect row is
        covers="the seat sale rung alone; a vendor trip's sales are left out",
        chances=rows("sell", "AND status <> 'pending'"),
        effects=rows("sell", "AND status = 'applied'"),
        expect=at_least(6),      # or at_most(0) for a fault that must stop
        hours=12,                # the window, before and after, and the settle time
        before_chances=40,       # the two counts over the `hours` before the fix
        before=1,
    )

1. Read the outcome where the realm records one, not only the action.
2. Count only what the fix's own path does. A probe wider than its fix reads NO
   EFFECT for a row another path wrote.
3. `chances` and `effects` each SELECT the columns `id`, `member` and `at`, one
   row per thing counted. `effects` is bounded by {since} and {until}, which are
   Unix seconds. A state that keeps no time of its own (a quest held now) can be
   a chance; read its `before_chances` just before the fix ships.
4. `python3 -m fixprobes 1234 "YYYY-MM-DD HH:MM"` prints both counts over the
   window before that time. Run them, and write the numbers down. When `before`
   already meets `expect`, the probe proves nothing and the test suite refuses it.
5. These run on the live realm's database: start each from an indexed column
   (`source`, `target_name`, `created_at`, a guid) inside the window.
6. overseer_death, overseer_raid_seat, characters and overseer_command each keep
   names in their own collation, so a join on a name names one with COLLATE.
   Name the indexed side's: overseer_command's is utf8mb4_0900_ai_ci, and a
   compare in another one leaves its index and times out.
   A plain join on characters.name names none: its utf8mb4_bin wins by itself,
   and tests/test_collation_split.py refuses a COLLATE there.
7. Put the fix's rows, before it and after it, in tests/test_fixprobe_1234.py.
8. SQL that only this probe uses stays in its file; _sql.py holds what several do.
9. Nothing names the new file, so the reviewer flags every new probe file as dead
   code, whatever the pull request's body says (#4465). Answer the thread with
   this: "The bridge runs `fixprobes/pr1234.py`: `fixprobes/__init__.py` collects
   every probe file by listing the package, at the start of the bridge and of the
   site."

fixproof.py holds the verdicts and the rules. Every fix here is one of this
repository's: a fix in the module is not proven by a bridge start.
"""

from __future__ import annotations

import importlib
import pkgutil
import re

from fixproof import Probe

NOT_PROBES = {"_sql", "__main__"}
_NAME = re.compile(r"pr([1-9][0-9]*)")


def collect(package: str, path) -> tuple[Probe, ...]:
    """The probe of every module in the package, by pull request number.

    A module that is not one probe under its own number raises. So does a name
    that is not pr<number>, or a mistyped file would leave its fix unread."""
    probes = []
    for info in pkgutil.iter_modules(path):
        if info.name in NOT_PROBES:
            continue
        name = _NAME.fullmatch(info.name)
        if name is None:
            raise ValueError("%s: a probe's file is pr<number>.py" % info.name)
        module = importlib.import_module("%s.%s" % (package, info.name))
        held = [v for v in vars(module).values() if isinstance(v, Probe)]
        if len(held) != 1:
            raise ValueError("%s holds %d probes, not one" % (info.name, len(held)))
        if held[0].pr != int(name[1]):
            raise ValueError("%s holds the probe of #%d" % (info.name, held[0].pr))
        probes.append(held[0])
    return tuple(sorted(probes, key=lambda probe: probe.pr))


PROBES = collect(__name__, __path__)
