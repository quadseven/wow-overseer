"""The class quest books a bridge restart does not empty.

A class quest hunt needs an hour and a half to try its packs, and a quest given
up rests two hours (classquest.Hunts); a use the module refuses is given up after
a run of refusals (classuse.RefusalStreaks). The bridge starts anew more often
than that, so books held in memory alone never came to an end: every start sent
the member to the first pack again and tried a use that can never work again.

Each book here is the plain one, and its every change is also written to the
bridge's memo store. An entry that did not change is not written again. The times
are wall clock seconds (time.time()), so they stand as they are after a restart.

The planner copies a book before it plans a member and puts it back when that
raises (guildjobs._own_error_only). What the store holds is therefore kept beside
the entries, in an object the copy shares.
"""

import logging

import classquest
import classuse

log = logging.getLogger("wow-overseer")

HUNT_KIND = "class_hunt"
STREAK_KIND = "class_use_streak"
# Longer than the hunt's hold-off and than the time a member spends in a run or
# a raid between two passes that plan its class quest.
KEEP_SECONDS = 24 * 3600


class Store:
    """The memo store as a book uses it, and what it holds of one kind.

    `read(kind)` gives subject -> (value, since); `write(kind, subject, value,
    since, expires)` and `delete(kind, subject)` may return before they are done,
    and keep their order."""

    def __init__(self, kind, read, write, delete, clock):
        self.kind, self.clock = kind, clock
        self._read, self._write, self._delete = read, write, delete
        self.held: dict = {}

    def load(self) -> dict:
        self.held = {s: value for s, (value, _since) in self._read(self.kind).items()}
        return dict(self.held)

    def keep(self, subject, value) -> None:
        """Make the store hold `value` for `subject`, or nothing for None."""
        if self.held.get(subject) == value:
            return
        if value is None:
            del self.held[subject]
            self._delete(self.kind, subject)
            return
        now = self.clock()
        self.held[subject] = value
        self._write(self.kind, subject, value, now, now + KEEP_SECONDS)


def _hunt_value(hunt):
    if hunt is None:
        return None
    return [
        hunt.quest,
        hunt.progress,
        hunt.since,
        [list(spot) for spot in hunt.tried],
        hunt.until,
        hunt.loot_row,
    ]


def _hunt(value) -> classquest.Hunt:
    quest, progress, since, tried, until, loot_row = value
    return classquest.Hunt(
        int(quest),
        int(progress),
        float(since),
        tuple((int(m), float(x), float(y)) for m, x, y in tried),
        None if until is None else float(until),
        int(loot_row),
    )


def _load(store, entries, decode) -> None:
    """Add what the store holds to `entries`. An entry this process already has
    is left alone: a reconnect loads again, and memory is at least as fresh."""
    for subject, value in store.load().items():
        try:
            key, entry = decode(subject, value)
        except (TypeError, ValueError):
            log.exception("class books: invalid %s memo for %s", store.kind, subject)
            continue
        entries.setdefault(key, entry)


class Hunts(classquest.Hunts):
    """classquest.Hunts, kept across a restart."""

    def __init__(self, store):
        super().__init__()
        self._store = store

    def restore(self) -> None:
        _load(self._store, self._by, lambda name, value: (name, _hunt(value)))

    def _keep(self, name) -> None:
        self._store.keep(name, _hunt_value(self._by.get(name)))

    def observe(self, name, *args, **kwargs) -> str:
        verdict = super().observe(name, *args, **kwargs)
        self._keep(name)
        return verdict

    def give_up(self, name, quest, now) -> None:
        super().give_up(name, quest, now)
        self._keep(name)

    def pause(self, name, quest, now) -> None:
        super().pause(name, quest, now)
        self._keep(name)

    def forget(self, name) -> None:
        super().forget(name)
        self._keep(name)


def _streak(subject, value) -> tuple:
    name, quest = subject.rsplit(":", 1)
    reason, count = value
    return (name, int(quest)), (str(reason), int(count))


class RefusalStreaks(classuse.RefusalStreaks):
    """classuse.RefusalStreaks, kept across a restart."""

    def __init__(self, store):
        super().__init__()
        self._store = store

    def restore(self) -> None:
        _load(self._store, self._by, _streak)

    def _keep(self, name, quest) -> None:
        run = self._by.get((name, int(quest)))
        self._store.keep(
            "%s:%d" % (name, int(quest)), None if run is None else list(run)
        )

    def refused(self, name, quest, reason, limit=classuse.STREAK_LIMIT) -> bool:
        stop = super().refused(name, quest, reason, limit)
        self._keep(name, quest)
        return stop

    def done(self, name, quest) -> None:
        super().done(name, quest)
        self._keep(name, quest)
