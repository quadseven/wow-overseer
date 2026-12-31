"""The Molten Core decrees seed outside any instance (issue 3603).

They stood the cast at areatrigger 2886, the trigger deep inside Blackrock
Depths, and arranged no instance, so the seed refused every run. The raid
module's door is on map 0: the way-out landing of areatrigger_teleport 2890,
which is also the captured anchor `moltencore-raid-staging`.
"""

import itertools
import pathlib
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral.compiler import compile_seed
from ephemeral.miniyaml import loads
from test_eph_seed import SCHEMA, FakeResolver

DECREES = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
RAID = (
    "raid-order-seats-arrive-at-door",
    "raid-straggler-summon-at-stone",
    "raid-first-kill-forms-from-eligible-seats",
    "molten-core-order-refuses-unavailable",
)


class World(FakeResolver):
    """The names these decrees cast. Areatrigger 2886 stays where it is, on
    map 230, so a decree that goes back to it fails to seed here too."""

    def __init__(self):
        super().__init__()
        self.chars = {
            name: guid
            for guid, name in enumerate(
                ("Grug", "Ugga", "Zug", "Uzza", "Swoleblood", "Workwork"), 1
            )
        }
        self.fam = {
            "grug": [(1, "Grug", True), (2, "Ugga", False)],
            "zug": [(3, "Zug", True), (4, "Uzza", False)],
        }
        spot = {"guid": 1, "map": 1, "zone": 17, "x": 1.0, "y": 1.0, "z": 1.0, "o": 0.0}
        self.creatures = {"Gazlowe": [spot]}

    def areatrigger(self, trigger_id):
        if trigger_id == 2886:
            return {"map": 230, "x": 1.0, "y": 1.0, "z": 1.0, "o": 0.0}
        return None


class RaidDoorDecreesSeed(unittest.TestCase):
    def test_each_raid_decree_seeds_with_no_instance(self):
        anchors = anchors_mod.Anchors.load()
        for name in RAID:
            with self.subTest(decree=name):
                doc = loads((DECREES / (name + ".yaml")).read_text(encoding="utf-8"))
                compile_seed(doc, World(), SCHEMA, anchors)

    def test_no_raid_decree_judges_the_door_inside_blackrock_depths(self):
        for name in RAID:
            with self.subTest(decree=name):
                text = (DECREES / (name + ".yaml")).read_text(encoding="utf-8")
                self.assertNotIn("2886", text)


class MoltenCoreTimelineDecree(unittest.TestCase):
    """The whole lineup starts inside the raid, in one copy (#4163)."""

    def setUp(self):
        name = "molten-core-timeline-names-credited-boss.yaml"
        self.doc = loads((DECREES / name).read_text(encoding="utf-8"))
        self.cast = [entry["who"] for entry in self.doc["cast"]]
        self.arrange = {k: v for step in self.doc["arrange"] for k, v in step.items()}

    def seed(self):
        world = World()
        world.chars = {name: guid for guid, name in enumerate(self.cast, 1)}
        world.fam = {"zug": [(world.chars["Zug"], "Zug", True)]}
        plan = compile_seed(self.doc, world, SCHEMA, anchors_mod.Anchors.load())
        return [statement.sql for statement in plan.statements]

    def test_every_member_of_the_cast_has_one_seat_and_a_place_in_the_group(self):
        seats = self.arrange["raid_seats"]["seats"]
        self.assertEqual(len(set(self.cast)), 40)
        self.assertEqual(sorted(seat["who"] for seat in seats), sorted(self.cast))
        self.assertEqual(sorted(self.arrange["group"]["members"]), sorted(self.cast))
        roles = [seat["role"] for seat in seats]
        self.assertEqual(
            {role: roles.count(role) for role in set(roles)},
            {"tank": 8, "healer": 11, "dps": 21},
        )

    def test_the_leader_heads_the_order_and_holds_the_copy(self):
        # A seat with no copy of its own joins its group leader's.
        self.assertEqual(self.arrange["group"]["leader"], "Zug")
        self.assertEqual(self.arrange["instance"]["bind"], "Zug")
        self.assertEqual(self.arrange["raid_seats"]["family"], "Zug")
        self.assertEqual(
            self.doc["act"],
            [{"at": "0s", "roster": {"who": "Zug", "job": "raid:moltencore"}}],
        )

    def test_the_seed_puts_all_of_them_inside_as_one_raid_group(self):
        sql = self.seed()
        moved = [
            s for s in sql if s.startswith("UPDATE `acore_characters`.`characters`")
        ]
        self.assertEqual(len(moved), 40)
        self.assertTrue(all("`map` = 409" in s for s in moved))
        groups = [s for s in sql if "INSERT INTO `acore_characters`.`groups`" in s]
        self.assertEqual(len(groups), 1)
        columns, values = groups[0].split(" VALUES ")
        names = [c.strip(" `") for c in columns[columns.index("(") + 1 :].split(",")]
        kind = values.strip("(); ").split(",")[names.index("groupType")]
        self.assertEqual(
            kind.strip(), "2", "a party of five is refused at a raid's door"
        )
        for table, count in (("group_member", 40), ("character_instance", 1)):
            rows = [s for s in sql if f"INTO `acore_characters`.`{table}`" in s]
            self.assertEqual(len(rows), count, table)

    def test_timeline_fixture_seeds_the_ordered_cast_seats(self):
        seats = [s for s in self.seed() if "`overseer_raid_seat`" in s]
        # The snapshot's own lineup goes first, then one row for each seat.
        self.assertTrue(seats[0].startswith("DELETE"))
        inserts = [s for s in seats if s.startswith("INSERT")]
        self.assertEqual(len(inserts), 40)
        self.assertTrue(all("'Zug', 'moltencore'" in s for s in inserts))

    def test_nothing_but_the_place_is_given(self):
        for entry in self.doc["cast"]:
            self.assertEqual(
                entry["set"],
                {
                    "alive": True,
                    "health_pct": 100,
                    "at": {"captured": "moltencore-raid-landing"},
                },
            )

    def test_the_group_outlives_the_login(self):
        # Nobody has a master here, and a bot leaves such a group at its login unless this is on.
        self.assertEqual(self.doc["world"]["config"], {"Playerbots.KeepAltsInGroup": 1})

    def test_the_seats_carry_the_duty_of_the_raid_plan(self):
        duties = [seat["duty"] for seat in self.arrange["raid_seats"]["seats"]]
        self.assertEqual(
            {duty: duties.count(duty) for duty in set(duties)},
            {
                "main tank": 1,
                "off tank": 7,
                "healer": 11,
                "melee": 9,
                "ranged": 3,
                "caster": 9,
            },
        )

    def test_timeline_fixture_requires_real_entry_and_preserves_boss_proof(self):
        observations = {o["name"]: o for o in self.doc["observe"]}

        self.assertEqual(observations["cast-is-online"]["online"], "cast")
        inside = observations["the-whole-cast-stands-inside-molten-core"]
        self.assertEqual(
            (inside["role"], inside["when"], inside["expect"]),
            ("precondition", "start", {"scalar": "= 40"}),
        )
        seats = observations["seats-were-written-for-the-ordered-family-and-cast"]
        self.assertIn("family = 'Zug'", seats["sql"])
        self.assertIn("keyword = 'moltencore'", seats["sql"])
        self.assertIn("guid IN (@cast)", seats["sql"])
        self.assertEqual(seats["expect"], {"scalar": "= 40"})
        job = observations["the-raid-job-reached-the-head"]
        self.assertEqual((job["role"], job["when"]), ("precondition", "end"))
        self.assertIn("target_name = 'Zug'", job["sql"])
        self.assertIn("source = 'eph-judge'", job["sql"])
        self.assertIn("status IN ('applied', 'unchanged')", job["sql"])
        # The raid starts inside, so it never passes ENTER: its own HOLD, CLEAR
        # or RECOVER is what shows that the raid run took hold of it there.
        phases = observations["the-raid-ran-its-own-phases-inside"]
        self.assertEqual((phases["role"], phases["when"]), ("precondition", "end"))
        self.assertIn("phase IN ('HOLD', 'CLEAR', 'RECOVER')", phases["sql"])
        self.assertIn("created_at >= @t0", phases["sql"])
        self.assertIn(
            "started_at >= @t0", observations["raid-entered-molten-core"]["sql"]
        )
        self.assertEqual(
            observations["encounter-credited"]["encounter"],
            {"instance": "mc", "boss": "Any Molten Core boss"},
        )
        self.assertEqual(
            {name for name, o in observations.items() if o["role"] == "check"},
            {"the-count-row-is-kept", "a-boss-row-names-the-boss"},
        )
        for observation in self.doc["observe"]:
            self.assertNotIn("'Grug'", observation.get("sql", ""))

    def test_the_result_keeps_who_died_first(self):
        deaths = next(
            o["sql"]
            for o in self.doc["observe"]
            if o["name"] == "the-deaths-stay-those-of-a-raid-and-not-of-a-loop"
        )
        for word in ("character_name", "killer_name", "created_at", "ORDER BY id"):
            self.assertIn(word, deaths)


class TheRankUpDecreeNamesATrainer(unittest.TestCase):
    def test_no_placeholder_creature(self):
        doc = loads((DECREES / "profession-rank-up-at-75.yaml").read_text("utf-8"))
        name = doc["cast"][0]["set"]["at"]["creature"]
        self.assertEqual(name, "Therum Deepforge")


class StoneSummonDecree(unittest.TestCase):
    """The Blackrock Mountain stone is asked for the summon itself (#1570)."""

    ID = "raid-straggler-summon-at-spawned-brm-stone"

    def setUp(self):
        self.doc = loads((DECREES / (self.ID + ".yaml")).read_text(encoding="utf-8"))

    def test_the_rows_are_judged_by_who_clicks_the_stone(self):
        # The summon row's target_name is the clicker; its command names the
        # raider that is brought over.
        order = self.doc["act"][0]["command"]
        judged = [
            o["sql"]
            for o in self.doc["observe"]
            if "kind = 'summon'" in o.get("sql", "")
        ]
        self.assertEqual(len(judged), 2)
        for sql in judged:
            self.assertIn(f"target_name = '{order['who']}'", sql)
            self.assertIn(f"command = '{order['text']}'", sql)

    def test_two_stand_at_the_stone_and_a_third_is_overseas(self):
        world = World()
        world.chars.update({"Grumpzug": 11, "Frostymon": 12, "Fleshless": 13})
        plan = compile_seed(self.doc, world, SCHEMA, anchors_mod.Anchors.load())
        moved = [
            s.sql
            for s in plan.statements
            if s.sql.startswith("UPDATE `acore_characters`.`characters`")
        ]
        self.assertEqual(len(moved), 3)
        self.assertEqual(sum("`map` = 0" in sql for sql in moved), 2)
        self.assertEqual(sum("`map` = 1" in sql for sql in moved), 1)


class LineupByOneStoneDecree(unittest.TestCase):
    """Two seats at the stone bring a whole lineup, the head first (issue 3734)."""

    def setUp(self):
        name = "raid-lineup-summoned-leader-asked-again.yaml"
        self.doc = loads((DECREES / name).read_text(encoding="utf-8"))
        self.at_stone = {
            entry["who"]
            for entry in self.doc["cast"]
            if entry["set"]["at"] == {"captured": "brm-meeting-stone"}
        }
        orders = [step for step in self.doc["act"] if "command" in step]
        self.summons = [s for s in orders if s["command"]["kind"] == "summon"]
        self.stays = [s["command"] for s in orders if s["command"]["kind"] == "job"]

    def test_every_member_of_the_cast_has_one_seat(self):
        cast = [entry["who"] for entry in self.doc["cast"]]
        seats = self.doc["arrange"][0]["raid_seats"]["seats"]
        self.assertEqual(sorted(seat["who"] for seat in seats), sorted(cast))
        self.assertEqual(len(set(cast)), 36)
        roles = [seat["role"] for seat in seats]
        quorum = self.doc["world"]["config"]
        self.assertGreaterEqual(len(seats), quorum["Overseer.Raid.QuorumSeats"])
        self.assertGreaterEqual(
            roles.count("tank"), quorum["Overseer.Raid.QuorumTanks"]
        )
        self.assertGreaterEqual(
            roles.count("healer"), quorum["Overseer.Raid.QuorumHealers"]
        )

    def test_the_head_is_asked_for_first_and_five_times(self):
        texts = [step["command"]["text"] for step in self.summons]
        self.assertEqual(texts[:5], ["use Zug"] * 5)
        self.assertNotIn("use Zug", texts[5:])

    def test_each_far_seat_is_summoned_once_and_the_head_first(self):
        self.assertEqual(len(self.at_stone), 2)
        texts = [step["command"]["text"] for step in self.summons]
        far = {entry["who"] for entry in self.doc["cast"]} - self.at_stone
        self.assertEqual(texts[0], "use Zug")
        others = [text for text in texts if text != "use Zug"]
        self.assertEqual(
            sorted(others), sorted("use %s" % name for name in far - {"Zug"})
        )
        self.assertEqual(len(set(texts)) + len(self.stays), 36)
        self.assertEqual(len({step["command"]["who"] for step in self.summons}), 1)
        self.assertIn(self.summons[0]["command"]["who"], self.at_stone)

    def test_both_clickers_are_told_to_stay_at_the_stone(self):
        self.assertEqual({order["who"] for order in self.stays}, self.at_stone)
        for order in self.stays:
            self.assertIn("gameobject:427", order["text"])
            self.assertIn("stay:2400", order["text"])

    def test_no_summon_before_the_bag_wait_is_over(self):
        # The order waits 300 seconds for seats with full bags, then forms.
        self.assertGreater(int(self.summons[0]["at"].rstrip("s")), 300)

    def test_a_summon_ends_before_the_next_one(self):
        times = [int(step["at"].rstrip("s")) for step in self.summons]
        gaps = {later - sooner for sooner, later in itertools.pairwise(times)}
        self.assertEqual(gaps, {20})


if __name__ == "__main__":
    unittest.main()
