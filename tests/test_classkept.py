"""The class quest hunts and refusal runs a restart must not start over."""

import json
import pathlib
import types
import unittest

import classkept
import classquest
import classuse
import guildjobs

SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text()
HOUR = 3600.0
QUEST = 1712
PACKS = [
    types.SimpleNamespace(map_id=1, x=10.0 * n, y=5.0, z=0.0, entry=n)
    for n in range(1, 6)
]


class Memo:
    """The bridge's memo table: values go through JSON, and rows expire."""

    def __init__(self):
        self.rows, self.now, self.writes = {}, 1000.0, 0

    def read(self, kind):
        return {
            subject: (json.loads(value), since)
            for (k, subject), (value, since, expires) in self.rows.items()
            if k == kind and expires > self.now
        }

    def write(self, kind, subject, value, since, expires):
        self.writes += 1
        self.rows[kind, subject] = (json.dumps(value), since, expires)

    def delete(self, kind, subject):
        self.rows.pop((kind, subject), None)

    def store(self, kind):
        return classkept.Store(
            kind, self.read, self.write, self.delete, lambda: self.now
        )

    def hunts(self):
        """The hunts as a bridge that just started has them."""
        book = classkept.Hunts(self.store(classkept.HUNT_KIND))
        book.restore()
        return book

    def streaks(self):
        book = classkept.RefusalStreaks(self.store(classkept.STREAK_KIND))
        book.restore()
        return book


class AHuntComesToItsEnd(unittest.TestCase):
    def setUp(self):
        self.memo = Memo()

    def hunt(self, minutes, restart_every):
        """One member hunting without progress, a pass each 10 minutes; the
        bridge starts anew each `restart_every`. Returns the verdicts."""
        book, said = self.memo.hunts(), []
        for minute in range(0, minutes + 1, 10):
            if minute and minute % restart_every == 0:
                book = self.memo.hunts()
            self.memo.now = 1000.0 + minute * 60
            tried = book.state("Member", self.memo.now)[0].get(QUEST, ())
            verdict = book.observe("Member", QUEST, 0, PACKS[len(tried)], self.memo.now)
            if verdict:
                said.append((minute, verdict))
        return said

    def test_restarts_change_nothing_about_when_it_ends(self):
        whole = self.hunt(100, restart_every=1000)
        self.assertEqual(whole[-1], (90, classquest.GIVE_UP))
        self.memo = Memo()
        self.assertEqual(self.hunt(100, restart_every=20), whole)

    def test_a_quest_given_up_stays_given_up_for_its_time_and_no_longer(self):
        self.memo.hunts().give_up("Member", QUEST, self.memo.now)
        ends = self.memo.now + classquest.GIVE_UP_MINUTES * 60
        again = self.memo.hunts()
        self.assertEqual(again.state("Member", ends - 1)[1], frozenset({QUEST}))
        self.assertEqual(again.state("Member", ends)[1], frozenset())

    def test_progress_counts_after_a_restart_too(self):
        self.memo.hunts().observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        self.memo.now += HOUR
        verdict = self.memo.hunts().observe("Member", QUEST, 1, PACKS[0], self.memo.now)
        self.assertEqual(verdict, "")

    def test_a_wait_for_a_slot_is_kept(self):
        self.memo.hunts().observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        self.memo.now += HOUR
        self.memo.hunts().pause("Member", QUEST, self.memo.now)
        self.assertEqual(self.memo.hunts().get("Member").since, self.memo.now)

    def test_a_forgotten_hunt_does_not_come_back(self):
        self.memo.hunts().observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        self.memo.hunts().forget("Member")
        self.assertIsNone(self.memo.hunts().get("Member"))

    def test_a_pass_that_changes_nothing_writes_nothing(self):
        book = self.memo.hunts()
        for _ in range(5):
            book.observe("Member", QUEST, 0, PACKS[0], self.memo.now)
            self.memo.now += 60
        self.assertEqual(self.memo.writes, 1)

    def test_an_old_hunt_is_not_read(self):
        self.memo.hunts().observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        self.memo.now += classkept.KEEP_SECONDS
        self.assertIsNone(self.memo.hunts().get("Member"))

    def test_a_reconnect_keeps_what_memory_holds(self):
        book = self.memo.hunts()
        book.observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        row = self.memo.rows[classkept.HUNT_KIND, "Member"]
        book.observe("Member", QUEST, 2, PACKS[0], self.memo.now)
        self.memo.rows[classkept.HUNT_KIND, "Member"] = row
        book.restore()
        self.assertEqual(book.get("Member").progress, 2)

    def test_an_unreadable_row_costs_only_itself(self):
        self.memo.hunts().observe("Member", QUEST, 0, PACKS[0], self.memo.now)
        self.memo.write(classkept.HUNT_KIND, "Broken", [1], 0.0, 9e9)
        with self.assertLogs("wow-overseer", "ERROR"):
            book = self.memo.hunts()
        self.assertIsNone(book.get("Broken"))
        self.assertIsNotNone(book.get("Member"))


class APutBackHuntIsWrittenAgain(unittest.TestCase):
    def test_the_store_follows_memory_after_a_members_planning_raised(self):
        """guildjobs._own_error_only puts the book back to before the member."""
        memo = Memo()
        book = memo.hunts()
        book.observe("Member", QUEST, 0, PACKS[0], memo.now)
        before = guildjobs._copied(book)
        book.give_up("Member", QUEST, memo.now)
        vars(book).update(vars(before))
        self.assertIsNone(book.get("Member").until)
        book.observe("Member", QUEST, 0, PACKS[0], memo.now)
        self.assertIsNone(memo.hunts().get("Member").until)


class ARefusalRunIsCountedOn(unittest.TestCase):
    def test_the_run_reaches_its_limit_over_restarts(self):
        memo = Memo()
        stops = [
            memo.streaks().refused("Member", QUEST, "no such spell")
            for _ in range(classuse.STREAK_LIMIT)
        ]
        self.assertEqual(stops, [False] * (classuse.STREAK_LIMIT - 1) + [True])

    def test_a_run_that_gave_the_quest_up_is_over(self):
        """Kept at its limit, one passing refusal after the hold-off would give
        the quest up again, and so on for as long as nothing succeeds."""
        memo = Memo()
        for _ in range(classuse.STREAK_LIMIT):
            stop = memo.streaks().refused("Member", QUEST, "no such spell")
        self.assertTrue(stop)
        again = [
            memo.streaks().refused("Member", QUEST, "no such spell")
            for _ in range(classuse.STREAK_LIMIT)
        ]
        self.assertEqual(again, [False] * (classuse.STREAK_LIMIT - 1) + [True])

    def test_another_reason_and_a_done_use_start_it_over(self):
        memo = Memo()
        memo.streaks().refused("Member", QUEST, "one", 2)
        self.assertFalse(memo.streaks().refused("Member", QUEST, "two", 2))
        memo.streaks().done("Member", QUEST)
        self.assertFalse(memo.streaks().refused("Member", QUEST, "two", 2))


class TheBridgeKeepsThem(unittest.TestCase):
    def test_the_bridge_makes_the_kept_books_and_loads_them_at_start(self):
        for made in (
            "self._class_hunts = classkept.Hunts(",
            "self._class_use_streaks = classkept.RefusalStreaks(",
        ):
            self.assertTrue(made in SOURCE, made)
        start = SOURCE.split("async def _ensure_stores(self)", 1)[1]
        start = start.split("\n    async def ", 1)[0]
        for name in ('"_class_hunts"', '"_class_use_streaks"'):
            self.assertTrue(name in start, name)


if __name__ == "__main__":
    unittest.main()
