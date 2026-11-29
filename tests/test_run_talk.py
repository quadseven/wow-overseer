"""Party and guild chat about what happened in a run (#2153).

A recorded run, as the realm's rows hold it: the party names the kills and
deaths that happened in it and nothing that did not, a drop is linked the way
the client links it and louder the rarer, the guild celebrates notable events
once each at a human rate, and no line is said twice in a run.
"""

import re
import unittest

import chat
import relay

FAMILY_OF = {
    "Grug": "Grug",
    "Og": "Grug",
    "Ug": "Grug",
    "Mog": "Grug",
    "Zug": "Grug",
    "Ayla": "Ayla",
    "Bren": "Ayla",
}
MARAUDON = 349
RUN = {
    "id": 7,
    "leader_name": "Grug",
    "map_id": MARAUDON,
    "state": "active",
    "outcome": "",
    "members": "Grug,Og,Ug,Mog,Zug",
    "ended_age": None,
    "door": "Maraudon",
}


def boss(row_id, who, name, map_id=MARAUDON, age=20):
    return {
        "id": row_id,
        "character_name": who,
        "kind": "boss_kill",
        "subject_id": 12201,
        "subject_name": name,
        "map": map_id,
        "age": age,
    }


def death(row_id, who, killer="", map_id=MARAUDON, age=20):
    return {
        "id": row_id,
        "character_name": who,
        "killer_name": killer,
        "map": map_id,
        "age": age,
    }


def loot(row_id, who, name, quality, level=46, worn=None, age=20):
    return {
        "id": row_id,
        "character_name": who,
        "kind": "item_loot",
        "subject_id": 17705,
        "subject_name": name,
        "subject_quality": quality,
        "level": level,
        "map": MARAUDON,
        "age": age,
        "worn": worn,
    }


def ding(row_id, who, level, age=60):
    return {
        "id": row_id,
        "character_name": who,
        "kind": "level_up",
        "subject_id": level,
        "level": level,
        "map": 1,
        "age": age,
    }


def party(talk, event_rows, death_rows, runs=(RUN,)):
    events, members = chat.party_events(event_rows, death_rows, list(runs), FAMILY_OF)
    talk.primed = True
    return talk.party(events, members)


class RecordedRunTest(unittest.TestCase):
    def test_party_names_the_kills_and_deaths_that_happened_and_no_others(self):
        talk = chat.RunTalk()
        lines = party(
            talk,
            [
                boss(1, "Grug", "Noxxion"),
                # Another family's kill, and this family's kill on another map.
                boss(2, "Ayla", "Lord Vyletongue"),
                boss(3, "Og", "Hogger", map_id=0),
            ],
            [death(10, "Og", "Razorlash"), death(11, "Bren", "Razorlash")],
        )
        text = " | ".join(line for _, line, _ in lines)
        self.assertIn("Noxxion", text)
        self.assertIn("Og", text)
        self.assertNotIn("Vyletongue", text)
        self.assertNotIn("Hogger", text)
        self.assertNotIn("Bren", text)
        self.assertEqual(len(lines), 2)
        for speaker, _, run in lines:
            self.assertEqual(run, 7)
            self.assertIn(speaker, RUN["members"].split(","))

    def test_nobody_reacts_to_their_own_death(self):
        talk = chat.RunTalk()
        lines = party(talk, [], [death(10, "Og")])
        self.assertEqual(len(lines), 1)
        self.assertNotEqual(lines[0][0], "Og")

    def test_a_row_after_the_run_ended_is_not_the_runs(self):
        ended = {**RUN, "state": "ended", "outcome": "wipe", "ended_age": 100}
        talk = chat.RunTalk()
        lines = party(talk, [boss(1, "Grug", "Noxxion", age=30)], [], runs=[ended])
        text = " | ".join(line for _, line, _ in lines)
        self.assertNotIn("Noxxion", text)
        self.assertEqual(len(lines), 1)  # the wipe itself

    def test_three_deaths_in_a_pass_are_one_line_naming_all(self):
        talk = chat.RunTalk()
        lines = party(
            talk,
            [],
            [death(10, "Og"), death(11, "Ug"), death(12, "Mog"), death(13, "Zug")],
        )
        self.assertEqual(len(lines), 1)
        for name in ("Og", "Ug", "Mog", "Zug"):
            self.assertIn(name, lines[0][1])

    def test_each_event_is_answered_once(self):
        talk = chat.RunTalk()
        rows = [boss(1, "Grug", "Noxxion")]
        self.assertEqual(len(party(talk, rows, [])), 1)
        self.assertEqual(party(talk, rows, []), [])

    def test_a_pass_says_at_most_a_few_lines(self):
        talk = chat.RunTalk()
        rows = [boss(i, "Grug", "Boss %d" % i) for i in range(1, 8)]
        self.assertEqual(len(party(talk, rows, [])), chat.PARTY_LINES_PER_PASS)

    def test_what_happened_before_the_process_listened_is_not_answered(self):
        talk = chat.RunTalk()
        events, members = chat.party_events(
            [boss(1, "Grug", "Noxxion", age=600), boss(2, "Grug", "Razorlash", age=10)],
            [],
            [RUN],
            FAMILY_OF,
        )
        talk.prime(events)
        text = " | ".join(line for _, line, _ in talk.party(events, members))
        self.assertNotIn("Noxxion", text)
        self.assertIn("Razorlash", text)


class NoRepeatTest(unittest.TestCase):
    def test_no_line_repeats_verbatim_in_a_run(self):
        talk = chat.RunTalk()
        said = []
        for i in range(40):
            said += [
                line for _, line, _ in party(talk, [boss(i, "Grug", "Noxxion")], [])
            ]
            said += [line for _, line, _ in party(talk, [], [death(100 + i, "Og")])]
        self.assertGreater(len(said), 5)
        self.assertEqual(len(said), len(set(said)))

    def test_a_new_run_may_use_the_words_again(self):
        talk = chat.RunTalk()
        first = party(talk, [boss(1, "Grug", "Noxxion")], [])
        other = {**RUN, "id": 8}
        again = party(talk, [boss(2, "Grug", "Noxxion")], [], runs=[other])
        self.assertTrue(first and again)

    def test_only_the_latest_runs_and_guilds_keep_a_ledger(self):
        talk = chat.RunTalk()
        for run in range(chat.LEDGERS_KEEP + 50):
            talk.party(
                [{"key": "b%d" % run, "kind": "boss_kill", "run": run, "boss": "X"}],
                {run: ["Grug", "Og"]},
            )
            talk._spoke(run, float(run))
        self.assertEqual(len(talk.said), chat.LEDGERS_KEEP)
        self.assertEqual(len(talk.guild_spoke), chat.LEDGERS_KEEP)
        self.assertIn(("run", chat.LEDGERS_KEEP + 49), talk.said)
        self.assertNotIn(("run", 0), talk.said)


class DropTest(unittest.TestCase):
    def test_the_item_is_linked_as_the_client_links_it(self):
        link = chat.item_link(17705, "Thrash Blade", 4, 46)
        self.assertEqual(
            link, "|cffa335ee|Hitem:17705:0:0:0:0:0:0:0:46|h[Thrash Blade]|h|r"
        )

    def test_the_winner_speaks_and_excitement_follows_rarity(self):
        talk = chat.RunTalk()
        lines = party(talk, [loot(1, "Ug", "Thrash Blade", 4)], [])
        self.assertEqual(lines[0][0], "Ug")
        self.assertIn("|Hitem:17705:", lines[0][1])
        epic_words = {w.format(item="X") for w in chat._PARTY_WORDS["loot_4"]}
        rare_words = {w.format(item="X") for w in chat._PARTY_WORDS["loot_3"]}
        self.assertTrue(epic_words.isdisjoint(rare_words))
        self.assertTrue(any("!" in w or w.isupper() for w in epic_words))
        plain = relay.sanitize(lines[0][1]).replace("[Thrash Blade]", "X")
        self.assertIn(plain, epic_words)

    def test_a_drop_below_rare_says_nothing(self):
        talk = chat.RunTalk()
        self.assertEqual(party(talk, [loot(1, "Ug", "Linen Cloth", 1)], []), [])
        self.assertEqual(party(talk, [loot(2, "Ug", "Green Boots", 2)], []), [])

    def test_the_winner_names_the_worn_piece_when_it_is_genuinely_old(self):
        talk = chat.RunTalk()
        old = {"name": "Tunic of Westfall", "level": 20}
        lines = party(talk, [loot(1, "Ug", "Thrash Blade", 3, level=46, worn=old)], [])
        self.assertIn("Tunic of Westfall", lines[0][1])
        self.assertIn("20", lines[0][1])

    def test_a_recent_worn_piece_is_not_named(self):
        talk = chat.RunTalk()
        recent = {"name": "Gloves of Recent", "level": 41}
        lines = party(
            talk, [loot(1, "Ug", "Thrash Blade", 3, level=46, worn=recent)], []
        )
        self.assertNotIn("Gloves of Recent", lines[0][1])


class RelayStripsMarkupTest(unittest.TestCase):
    def test_the_relay_forwards_the_link_as_its_shown_name(self):
        talk = chat.RunTalk()
        line = party(talk, [loot(1, "Ug", "Thrash Blade", 4)], [])[0][1]
        forwarded = relay.format_line(
            {"sender_name": "Ug", "channel": "party", "text": line}
        )
        self.assertIn("[Thrash Blade]", forwarded)
        self.assertNotRegex(forwarded, re.compile(r"\|[cHhr]"))


GUILD_OF = {name: 1 for name in FAMILY_OF}
SPEAKERS = {1: dict(FAMILY_OF)}


class GuildTest(unittest.TestCase):
    def guild(self, talk, rows, now, first_kills=()):
        return talk.guild(
            chat.guild_events(rows, GUILD_OF, set(first_kills)), SPEAKERS, now
        )

    def test_an_epic_drop_is_echoed_by_another_family(self):
        talk = chat.RunTalk()
        lines = self.guild(talk, [loot(1, "Ug", "Thrash Blade", 4, age=60)], now=1000.0)
        self.assertEqual(len(lines), 1)
        speaker, line, guild = lines[0]
        self.assertEqual(guild, 1)
        self.assertIn(speaker, ("Ayla", "Bren"))
        self.assertIn("Ug", line)
        self.assertIn("|Hitem:17705:", line)

    def test_a_guild_first_kill_is_echoed_and_a_repeat_kill_is_not(self):
        talk = chat.RunTalk()
        rows = [
            boss(1, "Grug", "Noxxion", age=60),
            boss(2, "Grug", "Razorlash", age=60),
        ]
        lines = self.guild(talk, rows, now=1000.0, first_kills={1})
        self.assertEqual(len(lines), 1)
        self.assertIn("Noxxion", lines[0][1])

    def test_dings_at_round_numbers_only(self):
        talk = chat.RunTalk()
        self.assertEqual(self.guild(talk, [ding(1, "Og", 47)], now=1000.0), [])
        lines = self.guild(talk, [ding(2, "Og", 50)], now=1000.0)
        self.assertEqual(len(lines), 1)
        self.assertIn("50", lines[0][1])

    def test_the_guild_waits_a_moment_and_lets_old_news_lapse(self):
        talk = chat.RunTalk()
        self.assertEqual(self.guild(talk, [ding(1, "Og", 50, age=5)], now=1000.0), [])
        self.assertEqual(
            self.guild(talk, [ding(2, "Ug", 50, age=5000)], now=1000.0), []
        )
        self.assertEqual(
            len(self.guild(talk, [ding(1, "Og", 50, age=60)], now=1010.0)), 1
        )

    def test_one_line_at_a_time_not_one_per_event_per_member(self):
        talk = chat.RunTalk()
        rows = [
            ding(i, name, 40)
            for i, name in enumerate(["Grug", "Og", "Ug", "Mog", "Zug"])
        ]
        self.assertEqual(len(self.guild(talk, rows, now=1000.0)), 1)
        self.assertEqual(self.guild(talk, rows, now=1000.0 + 10), [])
        later = self.guild(talk, rows, now=1000.0 + chat.GUILD_GAP_SECONDS)
        self.assertEqual(len(later), 1)
        self.assertEqual(
            self.guild(talk, rows, now=1000.0 + chat.GUILD_GAP_SECONDS), []
        )

    def test_a_member_outside_the_families_guilds_is_not_celebrated(self):
        talk = chat.RunTalk()
        rows = [ding(1, "Stranger", 60)]
        self.assertEqual(self.guild(talk, rows, now=1000.0), [])


if __name__ == "__main__":
    unittest.main()
