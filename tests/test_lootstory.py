"""The story of a notable item, as the Chronicle tells it (mod-overseer#567).

lootstory joins the module's item_loot, item_given and item_equip rows into
one sentence per item. These tests pin the three things that sentence has to
get right: which rows belong to one item, what each step is called
(including whether a hand-over was one a player could make), and that the
page is handed a finished sentence rather than parts to assemble.
"""

import unittest
from datetime import datetime, timedelta

import lootstory

T0 = datetime(2026, 9, 22, 12, 0, 0)
ZONES = {12: "Elwynn Forest", 1519: "Stormwind City", 618: "Winterspring"}


def row(kind, who, minutes, **extra):
    base = {
        "id": minutes,
        "character_name": who,
        "kind": kind,
        "subject_id": 647,
        "subject_name": "Destiny",
        "subject_quality": 4,
        "map": 0,
        "zone": 12,
        "item_guid": 9001,
        "counterpart": "",
        "via": "",
        "source": "",
        "first_seen": T0 + timedelta(minutes=minutes),
        "last_seen": T0 + timedelta(minutes=minutes),
        "guild": "Cave",
    }
    base.update(extra)
    return base


def destiny():
    return [
        row("item_loot", "Avenah", 0, via="loot", source="Defias Pillager"),
        row("item_given", "Avenah", 5, via="give", counterpart="Grog", zone=1519),
        row("item_equip", "Grog", 6),
    ]


class OneItemOneSentence(unittest.TestCase):
    def test_loot_hand_over_and_equip_are_one_story(self):
        payload = lootstory.build_loot(destiny(), ZONES)
        self.assertEqual(len(payload["stories"]), 1)
        story = payload["stories"][0]
        self.assertEqual(
            story["line"],
            "Avenah looted Destiny from Defias Pillager in Elwynn Forest and gave it "
            "to Grog by overseer command, then Grog equipped it.",
        )
        self.assertEqual(story["item"]["name"], "Destiny")
        self.assertEqual(story["item"]["quality"], 4)
        self.assertEqual(story["guild"], "Cave")
        self.assertEqual(story["at"], (T0 + timedelta(minutes=6)).isoformat())
        self.assertEqual(story["since"], T0.isoformat())
        self.assertEqual(story["id"], 9001)
        self.assertEqual(story["id_kind"], lootstory.ID_KIND_ITEM_GUID)

    def test_story_falls_back_to_anchor_event_id_when_guid_missing(self):
        rows = [
            row("item_loot", "Avenah", 1, id=42, item_guid=0, via="loot"),
            row("item_equip", "Avenah", 2, id=99, item_guid=0),
        ]
        story = lootstory.build_loot(rows, ZONES)["stories"][0]
        self.assertEqual(story["id"], 42)
        self.assertEqual(story["id_kind"], lootstory.ID_KIND_EVENT)

    def test_story_identity_is_none_not_a_hash_when_no_id_recorded(self):
        rows = [row("item_loot", "Avenah", 1, id=0, item_guid=0, via="loot")]
        story = lootstory.build_loot(rows, ZONES)["stories"][0]
        self.assertIsNone(story["id"])
        self.assertIsNone(story["id_kind"])

    def test_build_loot_limit_none_returns_all_stories(self):
        rows = [
            row("item_loot", "Avenah", n, id=n + 1, item_guid=10000 + n, via="loot")
            for n in range(lootstory.STORY_LIMIT + 5)
        ]
        capped = lootstory.build_loot(rows, ZONES)
        uncapped = lootstory.build_loot(rows, ZONES, limit=None)
        self.assertEqual(len(capped["stories"]), lootstory.STORY_LIMIT)
        self.assertEqual(capped["more"], 5)
        self.assertEqual(len(uncapped["stories"]), lootstory.STORY_LIMIT + 5)
        self.assertEqual(uncapped["more"], 0)

    def test_rows_arriving_newest_first_still_tell_it_in_order(self):
        payload = lootstory.build_loot(list(reversed(destiny())), ZONES)
        self.assertTrue(
            payload["stories"][0]["line"].startswith("Avenah looted Destiny")
        )

    def test_two_copies_of_one_item_are_two_stories(self):
        rows = [
            row("item_loot", "Avenah", 0, via="loot"),
            row("item_loot", "Bork", 1, via="loot", item_guid=9002),
        ]
        self.assertEqual(len(lootstory.build_loot(rows, ZONES)["stories"]), 2)

    def test_newest_story_first(self):
        rows = [
            row("item_loot", "Avenah", 0, via="loot"),
            row("item_loot", "Bork", 30, via="loot", item_guid=9002),
        ]
        lines = [s["line"] for s in lootstory.build_loot(rows, ZONES)["stories"]]
        self.assertTrue(lines[0].startswith("Bork"))

    def test_repeated_equips_by_one_character_are_one_step(self):
        rows = [
            *destiny(),
            row("item_equip", "Grog", 70),
            row("item_equip", "Grog", 130),
        ]
        line = lootstory.build_loot(rows, ZONES)["stories"][0]["line"]
        self.assertEqual(line.count("equipped it"), 1)


class HowItMovedIsNamed(unittest.TestCase):
    def one(self, **given):
        rows = [
            row("item_loot", "Avenah", 0, via="loot", source="Defias Pillager"),
            row("item_given", "Avenah", 5, counterpart="Grog", **given),
        ]
        return lootstory.build_loot(rows, ZONES)["stories"][0]["line"]

    def test_a_trade_says_where(self):
        self.assertIn(
            "and traded it to Grog in Winterspring", self.one(via="trade", zone=618)
        )

    def test_a_letter_says_where_it_was_posted_from(self):
        self.assertIn(
            "and mailed it to Grog from Stormwind City",
            self.one(via="mail", zone=1519),
        )

    def test_a_module_give_is_not_dressed_as_a_trade(self):
        line = self.one(via="give")
        self.assertIn("gave it to Grog by overseer command", line)
        self.assertNotIn("traded", line)

    def test_a_roll_is_named_as_a_roll(self):
        rows = [
            row("item_loot", "Avenah", 0, via="need", source="Edwin VanCleef", map=36)
        ]
        line = lootstory.build_loot(rows, ZONES)["stories"][0]["line"]
        self.assertEqual(
            line,
            "Avenah won Destiny on a need roll from Edwin VanCleef in The Deadmines.",
        )

    def test_no_place_says_nothing_rather_than_map_zero(self):
        rows = [row("item_loot", "Avenah", 0, via="loot", zone=0, map=0)]
        line = lootstory.build_loot(rows, ZONES)["stories"][0]["line"]
        self.assertEqual(line, "Avenah looted Destiny.")


class TheStoryIsToldInTheOrderItHappened(unittest.TestCase):
    """The module writes one flush of events as one INSERT, so rows of a flush
    share a first_seen, and its queue is keyed by character then kind, so
    item_equip takes the lower id. Live, on 2026-11-01, this read "Sogg equipped
    it, then won it on a need roll".
    """

    def one_flush(self, *rows):
        return [
            dict(r, id=i, first_seen=T0, last_seen=T0) for i, r in enumerate(rows, 1)
        ]

    def line(self, rows):
        return lootstory.build_loot(rows, ZONES)["stories"][0]["line"]

    def test_a_roll_won_and_worn_in_one_flush_is_won_first(self):
        rows = self.one_flush(
            row("item_equip", "Hugga", 0, subject_name="Ghamoo-ra's Bind"),
            row(
                "item_loot",
                "Hugga",
                0,
                subject_name="Ghamoo-ra's Bind",
                via="need",
                source="Ghamoo-ra",
                map=48,
                zone=0,
            ),
        )
        self.assertEqual(
            self.line(rows),
            "Hugga won Ghamoo-ra's Bind on a need roll from Ghamoo-ra in "
            "Blackfathom Deeps and equipped it.",
        )

    def test_wearing_it_again_days_later_does_not_say_equipped_twice(self):
        rows = self.one_flush(
            row("item_equip", "Sogg", 0, subject_name="Buzzer Blade"),
            row(
                "item_loot",
                "Sogg",
                0,
                subject_name="Buzzer Blade",
                via="need",
                source="Sneed's Shredder",
                map=36,
                zone=0,
            ),
        ) + [row("item_equip", "Sogg", 12960, subject_name="Buzzer Blade")]
        self.assertEqual(
            self.line(rows),
            "Sogg won Buzzer Blade on a need roll from Sneed's Shredder in "
            "The Deadmines and equipped it.",
        )

    def test_a_hand_over_in_one_flush_comes_between_loot_and_equip(self):
        rows = self.one_flush(
            row("item_equip", "Grog", 0),
            row("item_given", "Avenah", 0, via="trade", counterpart="Grog", zone=0),
            row("item_loot", "Avenah", 0, via="loot", zone=0),
        )
        self.assertEqual(
            self.line(rows),
            "Avenah looted Destiny and traded it to Grog, then Grog equipped it.",
        )


class TheSentenceReadsPlainly(unittest.TestCase):
    def test_the_item_is_named_once_and_only_where_it_is_first_met(self):
        line = lootstory.build_loot(destiny(), ZONES)["stories"][0]["line"]
        self.assertEqual(line.count("Destiny"), 1)
        self.assertLess(line.index("Destiny"), line.index("it to Grog"))

    def test_an_equip_alone_names_the_item(self):
        rows = [row("item_equip", "Grog", 0)]
        self.assertEqual(
            lootstory.build_loot(rows, ZONES)["stories"][0]["line"],
            "Grog equipped Destiny.",
        )

    def test_three_steps_by_one_character_read_as_a_list(self):
        rows = [
            row("item_loot", "Avenah", 0, via="loot", zone=0),
            row("item_equip", "Avenah", 1),
            row("item_given", "Avenah", 2, via="trade", counterpart="Grog", zone=0),
        ]
        self.assertEqual(
            lootstory.build_loot(rows, ZONES)["stories"][0]["line"],
            "Avenah looted Destiny, equipped it and traded it to Grog.",
        )

    def test_a_council_award_says_who_decided_after_where_it_came_from(self):
        rows = [
            row(
                "item_loot",
                "Avenah",
                0,
                via="council",
                source="Lucifron",
                map=409,
                zone=0,
            )
        ]
        line = lootstory.build_loot(rows, ZONES)["stories"][0]["line"]
        self.assertTrue(line.startswith("Avenah was awarded Destiny from Lucifron in "))
        self.assertTrue(line.endswith(" by the loot council."))


class WithoutAGuid(unittest.TestCase):
    """Rows written before the module recorded guids, or from a database that
    has not applied the migration, join by entry and the current holder."""

    def test_an_equip_without_a_guid_joins_the_holders_story(self):
        rows = [*destiny()[:2], row("item_equip", "Grog", 6, item_guid=0)]
        payload = lootstory.build_loot(rows, ZONES)
        self.assertEqual(len(payload["stories"]), 1)
        self.assertTrue(
            payload["stories"][0]["line"].endswith("then Grog equipped it.")
        )

    def test_it_never_joins_somebody_elses_copy(self):
        rows = [*destiny()[:2], row("item_equip", "Bork", 6, item_guid=0)]
        self.assertEqual(len(lootstory.build_loot(rows, ZONES)["stories"]), 2)

    def test_the_fallback_read_without_story_columns_still_renders(self):
        bare = [
            {
                k: v
                for k, v in r.items()
                if k not in ("item_guid", "counterpart", "via", "source")
            }
            for r in destiny()
        ]
        payload = lootstory.build_loot(bare, ZONES)
        self.assertTrue(payload["stories"])


class WhatIsLeftOut(unittest.TestCase):
    def test_below_rare_is_not_a_story(self):
        rows = [row("item_equip", "Grog", 0, subject_quality=2)]
        self.assertEqual(lootstory.build_loot(rows, ZONES)["stories"], [])

    def test_other_kinds_are_ignored(self):
        rows = [row("quest_reward", "Grog", 0)]
        self.assertEqual(lootstory.build_loot(rows, ZONES)["stories"], [])

    def test_the_list_is_bounded_and_says_how_many_more(self):
        rows = [
            row("item_loot", "Avenah", i, via="loot", item_guid=100 + i)
            for i in range(5)
        ]
        payload = lootstory.build_loot(rows, ZONES, limit=3)
        self.assertEqual(len(payload["stories"]), 3)
        self.assertEqual(payload["more"], 2)

    def test_the_empty_and_basis_sentences_are_the_modules(self):
        payload = lootstory.build_loot([], ZONES)
        self.assertEqual(payload["empty"], lootstory.EMPTY)
        self.assertEqual(payload["basis"], lootstory.BASIS)

    def test_the_world_databases_name_wins_when_it_answers(self):
        items = {647: {"entry": 647, "name": "Destiny", "quality": 4, "item_level": 57}}
        payload = lootstory.build_loot(destiny(), ZONES, items=items)
        self.assertEqual(payload["stories"][0]["item"]["quality_name"], "epic")

    def test_the_wanted_entries_are_the_story_items(self):
        self.assertEqual(lootstory.wanted_entries(destiny()), [647])


if __name__ == "__main__":
    unittest.main()
