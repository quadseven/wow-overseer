"""The bounded zones native idle movement must avoid after a death loop."""

from dataclasses import dataclass


KIND = "death_avoid_zones"
KEEP_SECONDS = 30 * 60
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
