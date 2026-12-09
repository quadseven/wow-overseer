"""The bounded zones native idle movement must avoid after a death loop.

The contract outlives one guild-jobs cycle and a bridge restart (#3664): a
member whose family pass is delayed must keep the avoidance it was last given,
or the module falls back to the old hold and its own picker walks it back into
the loop zone. The death judgement still owns the bound, so `plan` drops the
zones as soon as the member's deaths clear (a level gain or AVOID_SECONDS).
"""

from dataclasses import dataclass


KIND = "death_avoid_zones"
# A guild jobs cycle is 900 s and a pass can be slow, so a 30-minute memo
# lapsed for Krog at 03:24 on 2026-12-09 and only returned at 03:37 after the
# bridge restarted at 03:10. Six hours covers that restart and a slow family
# rotation while staying bounded.
KEEP_SECONDS = 6 * 3600
RENEW_SECONDS = 10 * 60


@dataclass(frozen=True)
class Plan:
    writes: tuple = ()
    drops: tuple = ()


def plan(avoided, names, memos, now):
    """Refresh current zones and remove cleared zones for members in this pass.

    The death judgement owns the 24-hour and level-gain bounds. The memo's
    shorter expiry fails open if that judgement stops running.
    """
    writes, drops = [], []
    for name in sorted(set(names)):
        zones = sorted({int(z) for z in (avoided or {}).get(name, ()) if int(z) > 0})
        old = (memos or {}).get(name)
        if not zones:
            if old is not None:
                drops.append(name)
            continue
        value = {"zones": zones}
        if old is None or old[0] != value or old[1] <= now + RENEW_SECONDS:
            writes.append((name, value, now + KEEP_SECONDS))
    return Plan(tuple(writes), tuple(drops))
