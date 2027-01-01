"""The record a rehearsal raid leaves for the site (#5041)."""

import datetime
import unittest
from unittest import mock

import test_eph_judge
from ephemeral import judge, raidrecord
from test_eph_judge import SCHEMA, Clock, FakeWorld

T0 = "2026-01-01 00:00:00"


def at(minute, second=0):
    return datetime.datetime(2026, 1, 1, 0, minute, second)


def raid_world(run=True, clear=True):
    w = FakeWorld(Clock())
    if run:
        w.answer(
            "FROM overseer_dungeon_run ",
            [("Borka", "Borka", "moltencore", 409, at(1), None)],
        )
    events = [(at(1), "phase", "HOLD", "IDLE -> HOLD: the head is inside")]
    if clear:
        events += [
            (at(3), "phase", "CLEAR", "HOLD -> CLEAR: rested"),
            (at(10), "boss", "CLEAR", "1 encounter done, 1 of 10 in all"),
            (at(10), "boss", "CLEAR", "Lucifron done"),
            (at(20), "boss", "CLEAR", "1 encounter done, 2 of 10 in all"),
            (at(20), "boss", "CLEAR", "Magmadar done"),
            (at(30, 9), "wipe", "RECOVER", "the raid wiped (wipe 1)"),
        ]
    w.answer("FROM overseer_dungeon_run_event", events)
    w.answer(
        "FROM overseer_death",
        [
            (at(9), "Aldo", "Core Hound"),
            (at(29, 50), "Borka", "Flamewaker"),
            (at(30), "Cilla", "Gehennas"),
            (at(30, 2), "Aldo", "Flamewaker"),
        ],
    )
    w.answer(
        "FROM overseer_raid_seat",
        [("Aldo", 1, "tank", "main tank"), ("Borka", 7, "healer", "")],
    )
    w.answer("FROM guild ", [("The Testers",)])
    return w


class ReadTest(unittest.TestCase):
    def record(self, world=None, **kw):
        return raidrecord.read(world or raid_world(), "abc123-t1", T0, "x", **kw)

    def test_the_guild_and_who_was_in_it(self):
        rec = self.record()
        self.assertEqual("The Testers", rec["guild"])
        self.assertEqual("Molten Core", rec["place"])
        self.assertEqual(
            [
                {"name": "Aldo", "class": "Warrior", "duty": "main tank"},
                {"name": "Borka", "class": "Shaman", "duty": "healer"},
            ],
            rec["members"],
        )

    def test_nobody_is_named_twice_and_more_than_forty_is_no_reading(self):
        w = raid_world()
        seat = ("Aldo", 1, "tank", "")
        w.answers.insert(0, ("FROM overseer_raid_seat", lambda _n: [seat, seat]))
        self.assertEqual(1, len(self.record(w)["members"]))
        many = [("Raider%d" % n, 1, "dps", "") for n in range(41)]
        w.answers.insert(0, ("FROM overseer_raid_seat", lambda _n: many))
        self.assertIsNone(self.record(w)["members"])

    def test_each_boss_has_its_time_and_the_deaths_since_the_one_before(self):
        self.assertEqual(
            [
                {"name": "Lucifron", "at": "2026-01-01T00:10:00Z", "deaths": 1},
                {"name": "Magmadar", "at": "2026-01-01T00:20:00Z", "deaths": 0},
            ],
            self.record()["bosses"],
        )

    def test_a_count_row_without_a_name_is_a_boss_without_a_name(self):
        w = raid_world()
        w.answers.insert(
            0,
            (
                "FROM overseer_dungeon_run_event",
                lambda _n: [
                    (at(3), "phase", "CLEAR", "HOLD -> CLEAR: rested"),
                    (at(10), "boss", "CLEAR", "2 encounters done, 2 of 10 in all"),
                ],
            ),
        )
        bosses = self.record(w)["bosses"]
        self.assertEqual([None, None], [b["name"] for b in bosses])

    def test_the_end_says_where_and_why_in_one_sentence(self):
        end = self.record()["end"]
        self.assertEqual("wiped", end["kind"])
        self.assertEqual("2026-01-01T00:30:09Z", end["at"])
        self.assertEqual("Gehennas", end["boss"])
        self.assertEqual(3, end["deaths"])
        self.assertEqual(
            "The raid wiped at Gehennas: 3 died within 12 seconds, "
            "most of them to Flamewaker (2).",
            end["why"],
        )

    def test_the_last_to_fall_after_the_wipe_was_called_count(self):
        w = raid_world()
        w.answers.insert(
            0,
            (
                "FROM overseer_death",
                lambda _n: [
                    (at(30), "Cilla", "Gehennas"),
                    (at(30, 15), "Aldo", "Gehennas"),
                    (at(40), "Borka", "Core Hound"),
                ],
            ),
        )
        self.assertEqual(2, self.record(w)["end"]["deaths"])

    def test_a_raid_nobody_wiped_ends_with_the_test_time(self):
        w = raid_world()
        w.answers.insert(
            0,
            (
                "FROM overseer_dungeon_run_event",
                lambda _n: [(at(3), "phase", "CLEAR", "HOLD -> CLEAR: rested")],
            ),
        )
        end = self.record(w)["end"]
        self.assertEqual("time", end["kind"])
        self.assertIn("test's time ran out", end["why"])

    def test_no_raid_and_no_pull_leave_no_record(self):
        self.assertIsNone(self.record(raid_world(run=False)))
        self.assertIsNone(self.record(raid_world(clear=False)))

    def test_what_cannot_be_read_is_null_and_never_empty(self):
        w = raid_world()
        for table in ("FROM overseer_raid_seat", "FROM guild ", "FROM overseer_death"):
            w.answers.insert(0, (table, lambda _n: RuntimeError("gone")))
        rec = self.record(w)
        self.assertIsNone(rec["members"])
        self.assertIsNone(rec["guild"])
        self.assertIsNone(rec["deaths"])
        self.assertEqual([None, None], [b["deaths"] for b in rec["bosses"]])
        self.assertIsNone(rec["end"]["deaths"])
        self.assertIsNone(rec["end"]["why"])

    def test_every_read_passes_the_judges_own_gate(self):
        w = raid_world()
        self.record(w)
        for _now, sql in w.selects:
            self.assertEqual([], judge.dbschema.check_select(sql, SCHEMA), sql)


class ConfigMapTest(unittest.TestCase):
    def test_the_record_is_kept_apart_from_the_result(self):
        cm = raidrecord.configmap({"run": "abc123-t1", "guild": "The Testers"}, "ns")
        self.assertEqual("eph-raid-abc123-t1", cm["metadata"]["name"])
        self.assertEqual({"eph/raid": "true"}, cm["metadata"]["labels"])
        # `eph collect` clears what carries a verdict; this must outlive it.
        self.assertNotIn("eph/verdict", cm["metadata"]["labels"])

    def test_the_judge_may_write_it(self):
        sent = []
        store = judge.ConfigMapStore(
            "https://x", "t", "ns", lambda *a: sent.append(a) or (201, b"")
        )
        store.write(raidrecord.configmap({"run": "abc123-t1"}, "ns"))
        self.assertEqual(1, len(sent))

    def judged(self):
        """The judge's own entry, with a run that ended and a scripted database."""
        entry = test_eph_judge.RunEntryTest()
        done = judge._invalid("a-decree", entry.ENV, "", "x")
        done.update(verdict="PASS", reasons=[], t0=T0)
        with (
            mock.patch.object(judge.guard, "open_guarded"),
            mock.patch.object(judge, "GuardedWorldDb"),
            mock.patch.object(judge.dbschema.Schema, "from_rows"),
            mock.patch.object(judge.Judge, "run", return_value=done),
        ):
            rc, _, stored, _ = entry.run_entry(entry.ENV)
        return rc, stored

    def test_a_judged_raid_writes_its_record_beside_the_result(self):
        record = {"run": "run-9", "guild": "The Testers"}
        with mock.patch.object(raidrecord, "read", return_value=record) as read:
            rc, stored = self.judged()
        self.assertEqual(0, rc)
        self.assertEqual("run-9", read.call_args[0][1])
        names = [cm["metadata"]["name"] for cm in stored]
        self.assertEqual(["eph-result-run-9", "eph-raid-run-9"], names[:2])

    def test_a_record_that_breaks_leaves_the_result_alone(self):
        with mock.patch.object(raidrecord, "read", side_effect=ValueError("odd")):
            rc, stored = self.judged()
        self.assertEqual(0, rc)
        self.assertNotIn("odd", stored[0]["data"]["result.json"])
        self.assertFalse([c for c in stored if "eph-raid" in c["metadata"]["name"]])


if __name__ == "__main__":
    unittest.main()
