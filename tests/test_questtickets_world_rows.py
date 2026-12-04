"""World evidence in newly filed broken-quest tickets."""

import pathlib
import sys
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import questcatalogue as qc
    import questtickets as qt
    import questers


def quest_row(quest=116, **values):
    row = {
        "quest": quest,
        "title": "Collect Supplies",
        "level": 10,
        "min_level": 8,
        "sort": 12,
        "races": 0,
        "classes": 0,
        "follows": 0,
    }
    row.update(values)
    return row


class WorldRows(unittest.TestCase):
    def catalogue(self, row, answers):
        qc.forget()
        answers = {
            qc.QUESTS_SQL: [row],
            qc.GIVERS_SQL: [
                {"quest": row["quest"], "role": "start", "map_id": 0},
                {"quest": row["quest"], "role": "end", "map_id": 0},
            ],
            **answers,
        }

        def read(sql):
            for query, rows in answers.items():
                if sql == query or sql.startswith(query.split("{ids}")[0]):
                    return rows
            return []

        return qc.load(read)

    def test_item_quest_lists_reward_vendor_and_absent_dropper_rows(self):
        row = quest_row(item1=1262, item_count1=1, item2=1941, item_count2=1)
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="1262, 1941"): [
                    {"entry": 1262, "name": "Finely Woven Cloak"},
                    {"entry": 1941, "name": "Cleverly Written Letter"},
                ],
                qc.DROP_SQL.format(ids="1262, 1941"): [],
                qc.REWARD_SQL.format(ids="1262, 1941"): [{"quest": 117, "item": 1262}],
                qc.VENDOR_SQL.format(ids="1262, 1941"): [{"item": 1941, "entry": 277}],
            },
        )
        text = qt.body(116, catalogue[0], [], [], "")
        self.assertIn("Required item 1262 x1 (Finely Woven Cloak)", text)
        self.assertIn("rewarded by quests 117", text)
        self.assertIn("Required item 1941 x1 (Cleverly Written Letter)", text)
        self.assertIn("sold by vendor entries 277", text)
        self.assertNotIn("no source in the world rows", text)
        self.assertNotIn("The world rows show no source", text)

    def test_gameobject_loot_and_vendor_sale_are_sources(self):
        row = quest_row(item1=2640, item_count1=4, item2=1941, item_count2=1)
        ids = "1941, 2640"
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids=ids): [
                    {"entry": 2640, "name": "Miners' Gear"},
                    {"entry": 1941, "name": "Cleverly Written Letter"},
                ],
                qc.DROP_SQL.format(ids=ids): [],
                qc.REWARD_SQL.format(ids=ids): [],
                qc.VENDOR_SQL.format(ids=ids): [{"item": 1941, "entry": 277}],
                qc.OBJECT_LOOT_SQL.format(ids=ids): [{"item": 2640, "entry": 2059}],
            },
        )
        text = qt.body(116, catalogue[0], [], [], "")
        self.assertIn("gameobject loot entries 2059", text)
        self.assertIn("sold by vendor entries 277", text)
        self.assertNotIn("no source in the world rows", text)

    def test_required_item_without_any_world_source_says_so(self):
        row = quest_row(item1=1262, item_count1=1, provided_item=1353)
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="1262"): [
                    {"entry": 1262, "name": "Finely Woven Cloak"}
                ],
                qc.DROP_SQL.format(ids="1262"): [],
                qc.REWARD_SQL.format(ids="1262"): [],
                qc.VENDOR_SQL.format(ids="1262"): [],
            },
        )
        self.assertIn(
            "no source in the world rows", qt.body(116, catalogue[0], [], [], "")
        )

    def test_dwarven_digging_explains_why_its_unsourced_item_stalls(self):
        # These quest_template and source rows mirror the ticket: level 8,
        # minimum level 6, and five Broken Tools (4703) with no source rows.
        # The ledger reason is the quester pass's stored unsourced-stall value.
        quest_id, item_id = 746, 4703
        world_row = quest_row(
            quest_id,
            title="Dwarven Digging",
            level=8,
            min_level=6,
            sort=215,
            item1=item_id,
            item_count1=5,
        )
        ids = str(item_id)
        info = self.catalogue(
            world_row,
            {
                qc.ITEM_NAMES_SQL.format(ids=ids): [
                    {"entry": item_id, "name": "Broken Tools"}
                ],
                qc.DROP_SQL.format(ids=ids): [],
                qc.REWARD_SQL.format(ids=ids): [],
                qc.VENDOR_SQL.format(ids=ids): [],
                qc.OBJECT_LOOT_SQL.format(ids=ids): [],
            },
        )[0]
        ledger = [
            {
                "quest": quest_id,
                "guid": 7,
                "character_name": "Test Quester",
                "reason": questers.STALLED_UNSOURCED,
            }
        ]

        text = qt.body(
            quest_id,
            info,
            ledger,
            [{"guid": 7, "itemcount1": 0}],
            "",
        )

        self.assertIn(
            "The world rows show no source for required item Broken Tools (4703).",
            text,
        )
        self.assertIn(
            "Questers cannot buy items from vendors, so the listed rows give them "
            "no supported way to obtain the required copies.",
            text,
        )
        self.assertIn(
            "Required item 4703 x5 (Broken Tools): no source in the world rows", text
        )
        self.assertIn("Reason: " + questers.STALLED_UNSOURCED, text)
        self.assertIn("Last objective counts: all zero", text)

    def test_pyrewood_ambush_ticket_explains_the_event_reason(self):
        # This quest_template row mirrors the ticket's read-only world snapshot.
        # Its ledger reason is written by bridge._record_quest_broken; the
        # producer path is covered in test_guildlevel_event_quests.
        world_row = quest_row(
            452,
            title="Pyrewood Ambush",
            level=15,
            min_level=12,
            sort=130,
        )
        world_row.update(
            {key: 0 for i in range(1, 7) for key in ("item%d" % i, "item_count%d" % i)}
        )
        world_row.update(
            {
                key: 0
                for i in range(1, 5)
                for key in ("objective%d" % i, "objective_count%d" % i)
            }
        )
        info = self.catalogue(world_row, {})[0]
        self.assertEqual(info.min_level, 12)
        self.assertEqual(info.items, ())
        self.assertEqual(info.objectives, ())
        rows = [
            {
                "quest": 452,
                "guid": 7,
                "character_name": "Quester A",
                "state": "broken",
                "reason": questers.SCRIPTED_EVENT,
            },
            {
                "quest": 452,
                "guid": 8,
                "character_name": "Quester B",
                "state": "broken",
                "reason": questers.SCRIPTED_EVENT,
            },
        ]

        text = qt.body(452, info, rows, [], "")

        self.assertIn("- Quest: 452, Pyrewood Ambush", text)
        self.assertIn("- Zone: Silverpine Forest", text)
        self.assertIn("- Level: 15", text)
        self.assertIn("- No required item or creature/object rows.", text)
        self.assertEqual(text.count("Reason: " + questers.SCRIPTED_EVENT), 2)
        self.assertEqual(text.count("Last objective counts: not in the log now"), 2)
        self.assertIn(
            "The world rows list no required item or creature/object objectives, "
            "so the stored reason is the only evidence of how it completes: a scripted event.",
            text,
        )

    def test_investigate_the_camp_ticket_explains_its_stall(self):
        # This quest_template row mirrors the ticket's world rows: quest 201,
        # level 32, MinLevel 28, Stranglethorn Vale, no objective columns. Its
        # ledger reason is written by bridge._record_quest_broken; the bridge
        # handing it a STALLED row is covered in test_questers_bridge's
        # test_a_stalled_quest_is_recorded_broken_with_its_reason_and_dropped.
        world_row = quest_row(
            201, title="Investigate the Camp", level=32, min_level=28, sort=33
        )
        info = self.catalogue(world_row, {})[0]
        self.assertEqual((info.items, info.objectives), ((), ()))
        rows = [
            {
                "quest": 201,
                "guid": guid,
                "character_name": "Quester %d" % guid,
                "state": "broken",
                "reason": questers.STALLED,
            }
            for guid in (7, 8)
        ]

        text = qt.body(201, info, rows, [], "")

        self.assertIn("- Quest: 201, Investigate the Camp", text)
        self.assertIn("- Zone: Stranglethorn Vale", text)
        self.assertIn("- QuestLevel: 32; MinLevel: 28", text)
        self.assertIn("- No required item or creature/object rows.", text)
        self.assertEqual(text.count("Reason: " + questers.STALLED), 2)
        self.assertIn(qt.NO_OBJECTIVES_NOTE, text)
        self.assertIn(questers.NO_OBJECTIVES, qt.NO_OBJECTIVES_NOTE)
        self.assertNotIn(qt.SCRIPTED_EVENT_NOTE, text)

    def test_a_stall_with_objective_rows_gets_no_missing_objectives_note(self):
        row = quest_row(item1=1262, item_count1=1)
        info = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="1262"): [
                    {"entry": 1262, "name": "Finely Woven Cloak"}
                ],
                qc.DROP_SQL.format(ids="1262"): [{"item": 1262, "entry": 40}],
            },
        )[0]
        stall = {"quest": 116, "guid": 7, "reason": questers.STALLED}
        self.assertNotIn(qt.NO_OBJECTIVES_NOTE, qt.body(116, info, [stall], [], ""))

    def test_the_stored_reasons_match_the_quester_pass(self):
        self.assertEqual(qt.STALLED_REASON, questers.STALLED)
        self.assertEqual(qt.NO_OBJECTIVES_REASON, questers.NO_OBJECTIVES)
        self.assertEqual(qt.SCRIPTED_EVENT_REASON, questers.SCRIPTED_EVENT)

    def test_quest_start_item_is_a_source_for_its_required_item(self):
        row = quest_row(item1=1353, item_count1=1, provided_item=1353)
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="1353"): [
                    {"entry": 1353, "name": "Shaw's Report"}
                ],
                qc.DROP_SQL.format(ids="1353"): [],
                qc.REWARD_SQL.format(ids="1353"): [],
                qc.VENDOR_SQL.format(ids="1353"): [],
            },
        )
        text = qt.body(116, catalogue[0], [], [], "")
        self.assertIn("provided when this quest is accepted", text)
        self.assertNotIn("no source in the world rows", text)

    def test_kill_objective_counts_spawns_on_the_quest_map_not_by_zone_id(self):
        # creature.zoneId is unset on almost every dev row (zone 0), so a
        # zone filter reads 0 for creatures that stand on the right map.
        row = quest_row(objective1=124, objective_count1=8)
        catalogue = self.catalogue(
            row,
            {
                qc.CREATURE_NAMES_SQL.format(ids="124"): [
                    {"entry": 124, "name": "Young Thistle Boar"}
                ],
                qc.SPAWN_COUNTS_SQL.format(ids="124"): [
                    {"entry": 124, "map": 0, "n": 3},
                    {"entry": 124, "map": 1, "n": 2},
                ],
            },
        )
        text = qt.body(116, catalogue[0], [], [], "")
        self.assertIn("Required creature/object 124 x8 (Young Thistle Boar)", text)
        self.assertIn("3 spawn(s) on the quest's map, 5 total", text)
        self.assertNotIn("in zone", text)

    def test_spawn_sql_groups_by_map_and_never_reads_zone_id(self):
        for sql in (qc.SPAWN_COUNTS_SQL, qc.OBJECT_COUNTS_SQL):
            self.assertNotIn("zoneId", sql)
            self.assertIn("map", sql)

    def test_down_the_coast_stall_ticket_explains_the_stored_reason(self):
        # The quest row and spawn totals mirror questcatalogue.QUESTS_SQL and
        # SPAWN_COUNTS_SQL; catalogue() supplies its GIVERS_SQL fixture rows.
        row = quest_row(
            536,
            title="Down the Coast",
            level=30,
            min_level=25,
            sort=267,
            objective1=2377,
            objective_count1=10,
            objective2=2376,
            objective_count2=10,
        )
        info = self.catalogue(
            row,
            {
                qc.CREATURE_NAMES_SQL.format(ids="2376, 2377"): [
                    {"entry": 2376, "name": "Torn Fin Oracle"},
                    {"entry": 2377, "name": "Torn Fin Tidehunter"},
                ],
                qc.SPAWN_COUNTS_SQL.format(ids="2376, 2377"): [
                    {"entry": 2376, "map": 0, "n": 20},
                    {"entry": 2377, "map": 0, "n": 20},
                ],
            },
        )[0]
        ticket = qt.body(
            536,
            info,
            iter(
                [
                    {
                        "quest": 536,
                        "guid": 7,
                        "character_name": "Quester A",
                        "state": "broken",
                        "reason": questers.STALLED,
                    }
                ]
            ),
            [],
            "",
        )

        self.assertEqual(
            qt.title(536, info, [dict(reason=questers.STALLED)]),
            "Quest 536 stalled: Down the Coast",
        )
        self.assertEqual(
            qt.title(
                536,
                info,
                [dict(reason=questers.STALLED + "; objective route is blocked: wall")],
            ),
            "Quest 536 stalled: Down the Coast",
        )
        self.assertEqual(
            qt.title(536, info, [dict(reason=questers.STALLED_UNSOURCED)]),
            "Quest 536 is broken: Down the Coast",
        )
        self.assertEqual(
            qt.title(
                536,
                info,
                [
                    dict(reason=questers.STALLED),
                    dict(reason=questers.SOURCE_MISSING),
                ],
            ),
            "Quest 536 is broken: Down the Coast",
        )
        self.assertIn(
            "One quester's objectives did not move for 2 hours of play. That "
            "stall does not establish that the quest cannot be finished.",
            ticket,
        )
        self.assertIn("Required creature/object 2377 x10", ticket)
        self.assertIn("20 spawn(s) on the quest's map, 20 total", ticket)
        self.assertIn(
            "The stored stall reason records one quester's attempt; it does not "
            "show that the quest cannot be finished.",
            ticket,
        )

    def test_previous_quest_and_levels_are_in_world_rows(self):
        info = types.SimpleNamespace(
            title="Quest title",
            zone_name="Zone",
            level=10,
            min_level=8,
            follows=117,
            items=(),
            objectives=(),
        )
        text = qt.body(116, info, [], [], "")
        self.assertIn("QuestLevel: 10; MinLevel: 8", text)
        self.assertIn("Previous quest: 117", text)

    def test_rat_catching_rows_explain_the_take_refusal_without_guessing_why(self):
        row = quest_row(
            quest=416,
            title="Rat Catching",
            level=11,
            min_level=10,
            sort=38,
            item1=3110,
            item_count1=12,
        )
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="3110"): [
                    {"entry": 3110, "name": "Tunnel Rat Ear"}
                ],
                qc.DROP_SQL.format(ids="3110"): [
                    {"item": 3110, "entry": entry}
                    for entry in (1172, 1173, 1174, 1175, 1176, 1177, 1202)
                ],
                qc.REWARD_SQL.format(ids="3110"): [],
                qc.VENDOR_SQL.format(ids="3110"): [],
            },
        )
        reason = qt.NO_GIVER_IN_REACH
        ticket = qt.body(
            416,
            catalogue[0],
            [{"quest": 416, "guid": 7, "character_name": "Tharn", "reason": reason}],
            [],
            "",
        )

        self.assertIn("Required item 3110 x12 (Tunnel Rat Ear)", ticket)
        self.assertIn(
            "dropped by creature entries 1172, 1173, 1174, 1175, 1176, 1177, 1202",
            ticket,
        )
        self.assertIn(
            "At that take, the quest command found no live creature giver within "
            "its 20-yard arrival radius.",
            ticket,
        )
        self.assertIn(
            "The creature entries listed above are required-item drop sources, "
            "not evidence of which creature starts the quest.",
            ticket,
        )

    def test_relics_of_wakening_rows_explain_the_take_refusal(self):
        row = quest_row(
            quest=483,
            title="The Relics of Wakening",
            level=9,
            min_level=4,
            sort=141,
            follows=476,
            item1=3405,
            item_count1=1,
            item2=3406,
            item_count2=1,
            item3=3407,
            item_count3=1,
            item4=3408,
            item_count4=1,
        )
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="3405, 3406, 3407, 3408"): [
                    {"entry": 3405, "name": "Raven Claw Talisman"},
                    {"entry": 3406, "name": "Black Feather Quill"},
                    {"entry": 3407, "name": "Sapphire of Sky"},
                    {"entry": 3408, "name": "Rune of Nesting"},
                ],
                qc.DROP_SQL.format(ids="3405, 3406, 3407, 3408"): [],
                qc.REWARD_SQL.format(ids="3405, 3406, 3407, 3408"): [],
                qc.VENDOR_SQL.format(ids="3405, 3406, 3407, 3408"): [],
                qc.OBJECT_LOOT_SQL.format(ids="3405, 3406, 3407, 3408"): [
                    {"item": 3405, "entry": 2740},
                    {"item": 3406, "entry": 2739},
                    {"item": 3407, "entry": 2741},
                    {"item": 3408, "entry": 2742},
                ],
            },
        )
        reason = qt.NO_GIVER_IN_REACH
        ticket = qt.body(
            483,
            catalogue[0],
            [{"quest": 483, "guid": 7, "character_name": "Sylvi", "reason": reason}],
            [],
            "",
        )

        self.assertIn("QuestLevel: 9; MinLevel: 4", ticket)
        self.assertIn("Previous quest: 476", ticket)
        self.assertIn("Required item 3405 x1 (Raven Claw Talisman)", ticket)
        self.assertIn("gameobject loot entries 2740", ticket)
        self.assertIn("Required item 3406 x1 (Black Feather Quill)", ticket)
        self.assertIn("gameobject loot entries 2739", ticket)
        self.assertIn("Required item 3407 x1 (Sapphire of Sky)", ticket)
        self.assertIn("gameobject loot entries 2741", ticket)
        self.assertIn("Required item 3408 x1 (Rune of Nesting)", ticket)
        self.assertIn("gameobject loot entries 2742", ticket)
        self.assertIn("Zone: Teldrassil", ticket)
        self.assertIn(
            "At that take, the quest command found no live creature giver within "
            "its 20-yard arrival radius.",
            ticket,
        )
        self.assertNotIn(
            "The creature entries listed above are required-item drop sources, "
            "not evidence of which creature starts the quest.",
            ticket,
        )

    def test_dead_fields_rows_explain_the_take_refusal_without_guessing_live_state(
        self,
    ):
        # Values come from the ticket's supplied world rows, shaped by
        # questcatalogue.QUESTS_SQL, ITEM_NAMES_SQL, and DROP_SQL. The ledger
        # refusal is written by bridge._record_quest_broken and read through
        # questtickets.BROKEN_SQL; counts use OBJECTIVES_SQL's row shape. The
        # mod-overseer/src/mod_overseer.cpp::QuestCreatureInReach checks for a
        # living creature within its 20-yard arrival radius. This fixture does
        # not invent that creature's live location.
        row = quest_row(
            quest=437,
            title="The Dead Fields",
            level=14,
            min_level=10,
            sort=130,
            item1=3622,
            item_count1=1,
        )
        catalogue = self.catalogue(
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids="3622"): [
                    {"entry": 3622, "name": "Essence of Nightlash"}
                ],
                qc.DROP_SQL.format(ids="3622"): [{"item": 3622, "entry": 1983}],
                qc.REWARD_SQL.format(ids="3622"): [],
                qc.VENDOR_SQL.format(ids="3622"): [],
            },
        )
        reason = qt.NO_GIVER_IN_REACH
        ticket = qt.body(
            437,
            catalogue[0],
            [
                {
                    "quest": 437,
                    "guid": 7,
                    "character_name": "Quester A",
                    "state": "broken",
                    "reason": reason,
                    "ticket": None,
                }
            ],
            [
                {
                    "guid": 7,
                    **{"mobcount%d" % i: 0 for i in range(1, 5)},
                    **{"itemcount%d" % i: 0 for i in range(1, 7)},
                }
            ],
            "",
        )

        self.assertIn("Zone: Silverpine Forest", ticket)
        self.assertIn("QuestLevel: 14; MinLevel: 10", ticket)
        self.assertIn("Required item 3622 x1 (Essence of Nightlash)", ticket)
        self.assertIn("dropped by creature entries 1983", ticket)
        self.assertIn("Reason: " + reason, ticket)
        self.assertIn("Last objective counts: all zero", ticket)
        self.assertIn(
            "At that take, the quest command found no live creature giver within "
            "its 20-yard arrival radius. The stored rows explain the refusal but "
            "do not identify why the lookup found no giver.",
            ticket,
        )
        self.assertIn(
            "The creature entries listed above are required-item drop sources, "
            "not evidence of which creature starts the quest.",
            ticket,
        )
        self.assertNotIn("stored rows confirm the creature relation", ticket)


if __name__ == "__main__":
    unittest.main()

    def test_bartolos_yeti_fur_cloak_explains_unsourced_hillmans_cloak(self):
        # These quest_template and source rows mirror the ticket's world rows.
        quest_id = 565
        world_row = quest_row(
            quest_id,
            title="Bartolo's Yeti Fur Cloak",
            level=34,
            min_level=29,
            sort=267,
            item1=2997,
            item_count1=1,
            item2=2321,
            item_count2=1,
            item3=3719,
            item_count3=1,
            item4=3720,
            item_count4=10,
        )
        ids = "2321, 2997, 3719, 3720"
        info = self.catalogue(
            world_row,
            {
                qc.ITEM_NAMES_SQL.format(ids=ids): [
                    {"entry": 2321, "name": "Fine Thread"},
                    {"entry": 2997, "name": "Bolt of Woolen Cloth"},
                    {"entry": 3719, "name": "Hillman's Cloak"},
                    {"entry": 3720, "name": "Yeti Fur"},
                ],
                qc.DROP_SQL.format(ids=ids): [
                    {"item": 3720, "entry": 2248},
                    {"item": 3720, "entry": 2249},
                    {"item": 3720, "entry": 2250},
                    {"item": 3720, "entry": 2251},
                    {"item": 3720, "entry": 2452},
                    {"item": 3720, "entry": 4504},
                ],
                qc.REWARD_SQL.format(ids=ids): [],
                qc.VENDOR_SQL.format(ids=ids): [
                    {"item": 2997, "entry": 16631},
                    {"item": 2321, "entry": 777},
                ],
                qc.OBJECT_LOOT_SQL.format(ids=ids): [
                    {"item": 2997, "entry": 2847},
                ],
            },
        )[0]
        ledger = [
            {
                "quest": quest_id,
                "guid": 7,
                "character_name": "Mirra",
                "reason": questers.STALLED_UNSOURCED,
            },
            {
                "quest": quest_id,
                "guid": 8,
                "character_name": "Kellan",
                "reason": questers.STALLED_UNSOURCED,
            },
        ]

        text = qt.body(quest_id, info, ledger, [], "")

        self.assertIn("Quest 565, Bartolo's Yeti Fur Cloak", text)
        self.assertIn("Zone: Hillsbrad Foothills", text)
        self.assertIn("QuestLevel: 34; MinLevel: 29", text)
        self.assertIn(
            "Required item 3719 x1 (Hillman's Cloak): no source in the world rows",
            text,
        )
        self.assertIn(
            "The world rows show no source for required item Hillman's Cloak (3719).",
            text,
        )
        self.assertIn("sold by vendor entries 16631", text)
        self.assertIn("gameobject loot entries 2847", text)
        self.assertIn("dropped by creature entries 2248", text)
        self.assertIn("Reason: " + questers.STALLED_UNSOURCED, text)
        self.assertIn(qt.STALL_SUMMARY, text)
