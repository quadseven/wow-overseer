"""Party and guild chat tied to what really happened in a run (#2153).

The family streams showed five people spending hours in a dungeon in near
silence. These fixtures replay one recorded Maraudon run from the rows the
realm would hold for it (boss credits, deaths, a looted epic, a wipe, a
failed walk) and check that party chat speaks to each of those rows and to
nothing else, that guild chat reacts once to the guild's notable moments,
that no line repeats inside a run, and that the Discord relay still strips
the game's link markup from what it forwards.
"""

import pathlib
import re
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import relay  # noqa: E402
import runstory  # noqa: E402
from runstory import Happening, TalkMember  # noqa: E402

BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

MARAUDON = 349
RUN = 77

FAMILY = [
    TalkMember("Grug", "Grug", "Stone Clan", 46),
    TalkMember("Ugga", "Grug", "Stone Clan", 46),
    TalkMember("Grog", "Grug", "Stone Clan", 45),
    TalkMember("Bork", "Grug", "Stone Clan", 45),
    TalkMember("Og", "Grug", "Stone Clan", 46),
]
OTHERS = [
    TalkMember("Zug", "Zug", "Stone Clan", 30),
    TalkMember("Oz", "Zug", "Stone Clan", 29),
]
MEMBERS = FAMILY + OTHERS

RUNS = {
    RUN: {
        "id": RUN,
        "leader": "Grug",
        "map": MARAUDON,
        "place": "Maraudon",
        "open": True,
    },
}


def boss(row_id, credited):
    return {
        "id": row_id,
        "run_id": RUN,
        "leader_name": "Grug",
        "kind": "boss",
        "detail": "1 encounter credited, %d in all (mask 1 -> 3)" % credited,
    }


def death(row_id, name, killer="Noxxion", map_id=MARAUDON):
    return {"id": row_id, "character_name": name, "killer_name": killer, "map": map_id}


def loot(row_id, name, entry, item, quality, worn="", map_id=MARAUDON):
    return {
        "id": row_id,
        "kind": "item_loot",
        "character_name": name,
        "subject_id": entry,
        "subject_name": item,
        "subject_quality": quality,
        "map": map_id,
        "worn": worn,
    }


def happenings(run_events=(), deaths=(), events=()):
    return runstory.run_happenings(
        list(run_events), list(deaths), list(events), RUNS, MEMBERS
    )


class RecordedRunTest(unittest.TestCase):
    """A run's party chat names its own kills and deaths and nothing else."""

    def batches(self):
        return [
            happenings(run_events=[boss(1, 1)]),
            happenings(deaths=[death(10, "Og")]),
            happenings(run_events=[boss(2, 2)]),
            happenings(run_events=[boss(3, 3)], deaths=[death(11, "Bork", "Celebras")]),
        ]

    def test_every_boss_kill_and_death_gets_a_line_and_nothing_else(self):
        heard = {}
        lines = []
        for batch in self.batches():
            lines += runstory.party_lines(batch, MEMBERS, heard)
        keys = [line.key for line in lines]
        self.assertEqual(
            keys, ["run_event:1", "death:10", "run_event:2", "run_event:3", "death:11"]
        )
        self.assertTrue(all(line.channel == runstory.PARTY for line in lines))
        family = {m.name for m in FAMILY}
        self.assertTrue(all(line.speaker in family for line in lines))
        said = " ".join(line.text for line in lines)
        self.assertNotIn("wipe", said)
        self.assertNotIn("Maraudon done", said)

    def test_a_death_is_voiced_by_someone_else_and_names_the_dead(self):
        lines = runstory.party_lines(happenings(deaths=[death(10, "Og")]), MEMBERS, {})
        self.assertEqual(len(lines), 1)
        self.assertNotEqual(lines[0].speaker, "Og")
        self.assertTrue("Og" in lines[0].text or "my bad" in lines[0].text)

    def test_a_death_off_the_run_map_is_not_the_run_s(self):
        batch = happenings(deaths=[death(12, "Og", map_id=1)])
        self.assertEqual(runstory.party_lines(batch, MEMBERS, {}), [])

    def test_no_line_without_a_row(self):
        self.assertEqual(runstory.party_lines(happenings(), MEMBERS, {}), [])

    def test_a_wipe_swallows_its_deaths(self):
        ended = {
            "id": 20,
            "run_id": RUN,
            "leader_name": "Grug",
            "kind": "ended",
            "detail": "wipe: everybody inside is dead",
        }
        batch = happenings(
            run_events=[ended], deaths=[death(30, "Og"), death(31, "Grug")]
        )
        lines = runstory.party_lines(batch, MEMBERS, {})
        self.assertEqual([line.key for line in lines], ["run_event:20"])

    def test_a_failed_walk_is_grumbled_about(self):
        stalled = {
            "id": 40,
            "run_id": 0,
            "leader_name": "Grug",
            "kind": "stalled",
            "detail": "no progress in 20 minutes",
        }
        lines = runstory.party_lines(happenings(run_events=[stalled]), MEMBERS, {})
        self.assertEqual([line.key for line in lines], ["run_event:40"])

    def test_another_family_s_run_is_not_this_party_s(self):
        row = {
            "id": 50,
            "run_id": 0,
            "leader_name": "Somebody",
            "kind": "boss",
            "detail": "1 encounter credited, 1 in all",
        }
        self.assertEqual(happenings(run_events=[row]), [])

    def test_no_line_repeats_verbatim_in_one_run(self):
        heard = {}
        texts = []
        for n in range(40):
            batch = happenings(run_events=[boss(100 + n, 1)])
            texts += [line.text for line in runstory.party_lines(batch, MEMBERS, heard)]
        self.assertTrue(texts)
        self.assertEqual(len(texts), len(set(texts)))

    def test_a_pass_says_at_most_two_party_lines(self):
        batch = happenings(
            run_events=[boss(1, 1), boss(2, 2), boss(3, 3)], deaths=[death(9, "Og")]
        )
        lines = runstory.party_lines(batch, MEMBERS, {})
        self.assertEqual(len(lines), runstory.PARTY_LINES_PER_PASS)

    def test_an_offline_family_says_nothing(self):
        offline = [
            TalkMember(m.name, m.family, m.guild, m.level, online=False) for m in FAMILY
        ]
        batch = runstory.run_happenings([boss(1, 1)], [], [], RUNS, offline)
        self.assertEqual(runstory.party_lines(batch, offline, {}), [])


class DropReactionTest(unittest.TestCase):
    """Loot lines link the item as the game does and scale with its rarity."""

    def test_the_item_is_linked_the_way_the_client_links_it(self):
        self.assertEqual(
            runstory.item_link(17766, "Princess Theradras' Scepter", 4),
            "|cffa335ee|Hitem:17766:0:0:0:0:0:0:0:0|h[Princess Theradras' Scepter]|h|r",
        )
        self.assertTrue(
            runstory.item_link(1, "Rock", 3).startswith("|cff0070dd|Hitem:1:")
        )

    def test_a_drop_line_carries_the_link(self):
        batch = happenings(
            events=[loot(60, "Ugga", 17766, "Princess Theradras' Scepter", 4)]
        )
        lines = runstory.party_lines(batch, MEMBERS, {})
        self.assertEqual(len(lines), 1)
        self.assertIn("|Hitem:17766:", lines[0].text)

    def test_excitement_scales_with_rarity(self):
        rare = runstory.party_lines(
            happenings(events=[loot(61, "Ugga", 1, "Rock", 3)]), MEMBERS, {}
        )
        epic = runstory.party_lines(
            happenings(events=[loot(62, "Ugga", 2, "Gem", 4)]), MEMBERS, {}
        )
        self.assertNotIn("!", rare[0].text)
        self.assertIn("!", epic[0].text)
        for key, options in runstory.TALK.items():
            if key[0] == runstory.LOOT and key[1] == runstory.RARE:
                self.assertTrue(all("!!" not in o and "EPIC" not in o for o in options))
            if key[0] == runstory.LOOT and key[1] in (
                runstory.EPIC,
                runstory.LEGENDARY,
            ):
                self.assertTrue(all("!" in o for o in options), key)

    def test_a_common_drop_is_not_talked_about(self):
        batch = happenings(events=[loot(63, "Ugga", 3, "Linen Cloth", 1)])
        self.assertEqual(batch, [])

    def test_the_winner_names_the_old_piece_it_replaces(self):
        batch = happenings(events=[loot(64, "Grog", 5, "Belt", 3, worn="Frayed Belt")])
        lines = runstory.party_lines(batch, MEMBERS, {})
        self.assertEqual(lines[0].speaker, "Grog")
        self.assertIn("Frayed Belt", lines[0].text)

    def test_old_worn_names_only_a_genuinely_old_piece(self):
        worn = [
            {"entry": 9, "name": "Frayed Belt", "inv": 6, "ilvl": 12},
            {"entry": 8, "name": "Good Helm", "inv": 1, "ilvl": 44},
        ]
        self.assertEqual(
            runstory.old_worn(45, {"entry": 5, "inv": 6, "ilvl": 47}, worn),
            "Frayed Belt",
        )
        self.assertEqual(
            runstory.old_worn(45, {"entry": 6, "inv": 1, "ilvl": 50}, worn), ""
        )
        recent = [{"entry": 9, "name": "Fine Belt", "inv": 6, "ilvl": 40}]
        self.assertEqual(
            runstory.old_worn(45, {"entry": 5, "inv": 6, "ilvl": 47}, recent), ""
        )

    def test_a_robe_replaces_a_chest_piece_and_the_new_piece_is_not_its_own_old(self):
        worn = [
            {"entry": 7, "name": "Rag Vest", "inv": 5, "ilvl": 10},
            {"entry": 5, "name": "Robe", "inv": 20, "ilvl": 47},
        ]
        self.assertEqual(
            runstory.old_worn(45, {"entry": 5, "inv": 20, "ilvl": 47}, worn), "Rag Vest"
        )

    def test_a_template_never_names_a_fact_the_row_lacks(self):
        batch = happenings(deaths=[death(70, "Og", killer="")])
        for _ in range(3):
            lines = runstory.party_lines(batch, MEMBERS, {})
            self.assertNotIn(" got Og", lines[0].text)


class GuildTalkTest(unittest.TestCase):
    """Guild chat reacts once to notable moments, at a human rate."""

    def test_a_family_epic_is_echoed_by_another_family(self):
        batch = happenings(events=[loot(80, "Ugga", 17766, "Scepter", 4)])
        pending = runstory.guild_notable(batch, MEMBERS, now=1000.0)
        lines, kept = runstory.guild_lines(pending, MEMBERS, {}, {}, 1010.0)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].channel, runstory.GUILD)
        self.assertIn(lines[0].speaker, {"Zug", "Oz"})
        self.assertIn("|Hitem:17766:", lines[0].text)
        self.assertIn("Ugga", lines[0].text)
        self.assertEqual(kept, [])

    def test_a_rare_drop_is_not_guild_news(self):
        batch = happenings(events=[loot(81, "Ugga", 1, "Rock", 3)])
        self.assertEqual(runstory.guild_notable(batch, MEMBERS, 0.0), [])

    def test_dings_only_at_round_levels(self):
        rows = [
            {"id": 90, "kind": "level_up", "character_name": "Oz", "level": 30},
            {"id": 91, "kind": "level_up", "character_name": "Zug", "level": 31},
        ]
        pending = runstory.guild_notable(happenings(events=rows), MEMBERS, 0.0)
        self.assertEqual([(p.who, p.level) for p in pending], [("Oz", 30)])
        lines, _ = runstory.guild_lines(pending, MEMBERS, {}, {}, 5.0)
        self.assertIn("30", lines[0].text)
        self.assertNotEqual(lines[0].speaker, "Oz")

    def test_a_guild_first_kill_is_first_once(self):
        killed = {("Stone Clan", 36)}
        bosses = [
            {
                "key": "run_event:1",
                "family": "Grug",
                "who": "Grug",
                "map": MARAUDON,
                "place": "Maraudon",
            },
            {
                "key": "run_event:2",
                "family": "Grug",
                "who": "Grug",
                "map": MARAUDON,
                "place": "Maraudon",
            },
            {
                "key": "run_event:3",
                "family": "Grug",
                "who": "Grug",
                "map": 36,
                "place": "The Deadmines",
            },
        ]
        guild_of = {m.name: m.guild for m in MEMBERS}
        firsts = runstory.guild_firsts(bosses, killed, guild_of)
        self.assertEqual([f.key for f in firsts], ["first:run_event:1"])
        pending = runstory.guild_notable(firsts, MEMBERS, 0.0)
        lines, _ = runstory.guild_lines(pending, MEMBERS, {}, {}, 1.0)
        self.assertIn("Maraudon", lines[0].text)
        self.assertIn(lines[0].speaker, {"Zug", "Oz"})

    def test_one_line_per_event_not_one_per_member_and_a_gap_between(self):
        rows = [loot(100 + n, "Ugga", 200 + n, "Epic %d" % n, 4) for n in range(3)]
        pending = runstory.guild_notable(happenings(events=rows), MEMBERS, 0.0)
        heard, last = {}, {}
        lines, pending = runstory.guild_lines(pending, MEMBERS, heard, last, 10.0)
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(pending), 2)
        lines, pending = runstory.guild_lines(pending, MEMBERS, heard, last, 60.0)
        self.assertEqual(lines, [])
        later = 10.0 + runstory.GUILD_GAP_SECONDS
        lines, pending = runstory.guild_lines(pending, MEMBERS, heard, last, later)
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(pending), 1)

    def test_a_stale_reaction_is_dropped(self):
        pending = runstory.guild_notable(
            happenings(events=[loot(110, "Ugga", 9, "Gem", 4)]), MEMBERS, 0.0
        )
        lines, kept = runstory.guild_lines(
            pending, MEMBERS, {}, {}, runstory.GUILD_STALE_SECONDS + 1
        )
        self.assertEqual((lines, kept), ([], []))

    def test_a_guild_line_is_not_repeated_lately(self):
        h = Happening(
            key="level:1",
            kind=runstory.DING,
            family="Zug",
            who="Oz",
            level=30,
            guild="Stone Clan",
            since=0.0,
        )
        heard, texts = {}, []
        for n in range(6):
            now = n * (runstory.GUILD_GAP_SECONDS + 1)
            lines, _ = runstory.guild_lines(
                [Happening(**{**h.__dict__, "since": now})], MEMBERS, heard, {}, now
            )
            texts += [line.text for line in lines]
        self.assertEqual(len(texts), len(set(texts)))


class RelayStripsMarkupTest(unittest.TestCase):
    def test_a_forwarded_drop_line_reads_as_plain_words(self):
        text = "grats Ugga on %s!" % runstory.item_link(17766, "Scepter", 4)
        self.assertEqual(relay.sanitize(text), "grats Ugga on [Scepter]!")
        self.assertIsNone(re.search(r"\|[cHhr]", relay.sanitize(text)))


class BridgeWiringTest(unittest.TestCase):
    def test_the_run_talk_pass_is_declared_and_speaks_through_the_seam(self):
        self.assertIn('_Pass("_run_talk_loop")', BRIDGE)
        loop = BRIDGE[BRIDGE.index("async def _run_talk_loop") :]
        loop = loop[: loop.index("\n    async def ", 10)]
        self.assertIn("_run_talk_pass", loop)
        body = BRIDGE[BRIDGE.index("def _run_talk_pass") :]
        body = body[: body.index("\n\n\n")]
        self.assertIn("runstory.party_lines", body)
        self.assertIn("runstory.guild_lines", body)
        self.assertIn("_speak_run_talk", body)
        speak = BRIDGE[BRIDGE.index("def _speak_run_talk") :]
        speak = speak[: speak.index("\ndef ", 5)]
        self.assertIn("_insert_speak", speak)
        self.assertIn("RUN_TALK_SOURCE", speak)


if __name__ == "__main__":
    unittest.main()
