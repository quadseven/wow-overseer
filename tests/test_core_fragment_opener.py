"""A Blackrock Depths party with an attunement holder seats a door opener (#4101).

The Core Fragment chest stands behind the Shadowforge gates, which open for a
member carrying the Shadowforge Key or a rogue at Lockpicking 250. Guild run
9401 (Cave, 2026-12-21) was asked for by Clobba, who holds Attunement to the
Core, and went in with Durg, Durga, Totta and Booga: nobody who opens a gate,
and no word of it. Its four yeses were all said in one pass.

The party's names, classes, races and levels are the realm's rows. Who else was
free in that minute was not recorded, so Whakk, Cave's rogue at Lockpicking
250, is put beside them as free here.
"""

import types
import unittest
from unittest import mock

import guildrun
import guildsocial as gs
import standin
from _stub_modules import PYMYSQL, fresh_import
from test_guildsocial import (
    ATTUNEMENT_ROW,
    DOORS,
    HOLY,
    MAGE,
    PRIEST,
    PROTECTION,
    ROGUE,
    WARLOCK,
    WARRIOR,
    ask,
    mate,
    plan,
    yes,
)

HUNTER = 3
BRD = "blackrock-depths"
DOOR = next(d for d in DOORS if d.keyword == BRD)
SHADOWFORGE_KEY = 11000
GATE = "the Shadowforge Gate"


def holder(name, **kw):
    return mate(name, 60, PRIEST, talent_spells=HOLY, **kw)


def cave(*more):
    """Run 9401's five, its healer a priest here, and whoever else is free."""
    return [
        holder("Clobba"),
        mate("Durg", 60, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        mate("Durga", 60, HUNTER),
        mate("Totta", 60, MAGE),
        mate("Booga", 60, WARLOCK),
        *more,
    ]


def whakk(**kw):
    return mate("Whakk", 60, ROGUE, **{"lockpicking": 250, **kw})


def attuned(*names):
    """The Core Fragment need of each name, from its quest log row."""
    row = dict(ATTUNEMENT_ROW)
    out = {}
    for name in names:
        quests = gs.quests_by_name([dict(row, name=name)])[name]
        need = gs.attunement_need(holder(name).member, DOORS, "Alliance", quests)
        out[name] = [need]
    return out


def clobbas_ask(roles="tank,dps,dps,dps", asker="Clobba"):
    return ask(7, asker, roles=roles, target=BRD)


def recorded_yeses(*more):
    return [
        yes(1, 7, "Durg", "tank"),
        yes(2, 7, "Durga", "dps"),
        yes(3, 7, "Totta", "dps"),
        yes(4, 7, "Booga", "dps"),
        *more,
    ]


def names_in(out):
    return [r.member for r in out.replies]


class TheYesesOfOnePass(unittest.TestCase):
    def replies(self, mates, needs=None, answers=(), the_ask=None):
        return plan(
            mates,
            asks=[the_ask or clobbas_ask()],
            answers=answers,
            needs=attuned("Clobba") if needs is None else needs,
        )

    def test_a_free_opener_is_among_the_four(self):
        out = self.replies(cave(whakk()))
        self.assertIn("Whakk", names_in(out))
        self.assertEqual(len(out.replies), 4)
        self.assertEqual(
            sorted(r.role for r in out.replies), ["dps", "dps", "dps", "tank"]
        )

    def test_one_opener_is_enough(self):
        # Zwhakk ranks last by name, so only the gate would bring it.
        out = self.replies(cave(whakk(), mate("Zwhakk", 60, ROGUE, lockpicking=300)))
        self.assertIn("Whakk", names_in(out))
        self.assertNotIn("Zwhakk", names_in(out))

    def test_a_key_carrier_of_any_class_opens(self):
        keyed = mate("Zozo", 60, MAGE, door_keys=str(SHADOWFORGE_KEY))
        self.assertIn("Zozo", names_in(self.replies(cave(keyed))))

    def test_a_rogue_under_the_locks_skill_is_no_opener(self):
        out = self.replies(cave(whakk(lockpicking=249)))
        self.assertNotIn("Whakk", names_in(out))
        self.assertEqual(len(out.replies), 4)

    def test_a_party_with_no_holder_is_drawn_as_before(self):
        self.assertNotIn("Whakk", names_in(self.replies(cave(whakk()), needs={})))

    def test_another_dungeon_is_drawn_as_before(self):
        out = self.replies(
            cave(whakk()),
            the_ask=ask(7, "Clobba", "tank,dps,dps,dps", target="scholomance"),
        )
        self.assertNotIn("Whakk", names_in(out))

    def test_a_holder_who_answers_brings_the_opener_too(self):
        # The asker holds nothing: the holder is one of the yeses of this pass.
        out = self.replies(
            cave(whakk()),
            needs=attuned("Booga"),
            the_ask=clobbas_ask(roles="tank,dps,dps,dps"),
        )
        self.assertIn("Booga", names_in(out))
        self.assertIn("Whakk", names_in(out))
        self.assertEqual(len(out.replies), 4)

    def test_an_opener_free_later_says_yes_past_full_damage_seats(self):
        # The ask is short of its tank only; the opener was busy until now.
        mates = [m for m in cave(whakk()) if m.name != "Durg"]
        out = self.replies(mates, answers=recorded_yeses()[1:])
        self.assertEqual([(r.member, r.role) for r in out.replies], [("Whakk", "dps")])

    def test_a_full_ask_waiting_for_its_start_still_takes_an_opener(self):
        # Run 9401's ask was full for three minutes before the realm let it go.
        full = ask(7, "Clobba", "tank,dps,dps,dps", target=BRD, state="filled")
        out = plan(
            cave(whakk(), mate("Spare", 60, MAGE)),
            asks=[full],
            answers=recorded_yeses(),
            needs=attuned("Clobba"),
            can_form=False,
        )
        self.assertEqual([(r.member, r.role) for r in out.replies], [("Whakk", "dps")])

    def test_a_full_ask_with_no_holder_takes_nobody_more(self):
        out = plan(
            cave(whakk()),
            asks=[ask(7, "Clobba", "tank,dps,dps,dps", target=BRD, state="filled")],
            answers=recorded_yeses(),
            can_form=False,
        )
        self.assertEqual(out.replies, ())

    def test_it_is_not_asked_twice(self):
        mates = [m for m in cave(whakk()) if m.name != "Durg"]
        out = self.replies(
            mates, answers=[*recorded_yeses()[1:], yes(5, 7, "Whakk", "dps")]
        )
        self.assertEqual(out.replies, ())

    def test_a_lent_family_member_takes_no_damage_seat_for_it(self):
        out = plan(
            cave(whakk()), asks=[clobbas_ask()], needs=attuned("Clobba"), lent={"Whakk"}
        )
        self.assertNotIn("Whakk", names_in(out))


class ThePartyThatForms(unittest.TestCase):
    def form(self, mates, answers, needs=None, **kw):
        out = plan(
            mates,
            asks=[clobbas_ask()],
            answers=answers,
            needs=attuned("Clobba") if needs is None else needs,
            **kw,
        )
        self.assertIsNotNone(out.form)
        return out.form

    def test_a_surplus_opener_takes_the_last_damage_seat(self):
        form = self.form(cave(whakk()), recorded_yeses(yes(5, 7, "Whakk", "dps")))
        self.assertEqual(
            form.composition.names, ("Durg", "Clobba", "Durga", "Totta", "Whakk")
        )
        self.assertEqual(form.declined, (4,))
        self.assertEqual(form.opener, "Whakk picks %s (Lockpicking 250)" % GATE)

    def test_a_holder_does_not_give_its_seat_to_the_opener(self):
        form = self.form(
            cave(whakk()),
            recorded_yeses(yes(5, 7, "Whakk", "dps")),
            needs=attuned("Clobba", "Booga"),
        )
        self.assertEqual(
            form.composition.names, ("Durg", "Clobba", "Durga", "Whakk", "Booga")
        )

    def test_with_nobody_to_open_the_run_goes_and_says_so(self):
        form = self.form(cave(), recorded_yeses())
        self.assertEqual(
            form.composition.names, ("Durg", "Clobba", "Durga", "Totta", "Booga")
        )
        self.assertIn("nobody free in Cave", form.opener)
        self.assertIn("Clobba", form.opener)
        self.assertNotIn("\n", form.opener)

    def test_a_held_opener_is_not_free(self):
        form = self.form(
            cave(whakk()), recorded_yeses(), held={"Whakk": "a family member"}
        )
        self.assertNotIn("Whakk", form.composition.names)
        self.assertIn("nobody free in Cave", form.opener)

    def test_a_free_opener_who_said_no_yes_is_named_and_not_seated(self):
        form = self.form(cave(whakk()), recorded_yeses())
        self.assertNotIn("Whakk", form.composition.names)
        self.assertIn("Whakk", form.opener)
        self.assertNotIn("nobody free", form.opener)

    def test_a_party_with_no_holder_says_nothing(self):
        form = self.form(cave(whakk()), recorded_yeses(), needs={})
        self.assertEqual(form.opener, "")

    def test_an_opener_who_would_break_the_level_rule_does_not_stop_the_run(self):
        with mock.patch.object(
            guildrun,
            "fitting_doors",
            lambda levels, doors, *_a, **_k: [] if 59 in levels else list(doors),
        ):
            out = gs.seat(
                clobbas_ask(),
                recorded_yeses(yes(5, 7, "Whakk", "dps")),
                {
                    m.name: m.member
                    for m in cave(mate("Whakk", 59, ROGUE, lockpicking=250))
                },
                DOOR,
                "Alliance",
                holders=frozenset({"Clobba"}),
            )
        self.assertIsNotNone(out)
        self.assertNotIn("Whakk", out[0].names)


class FromTheAskToTheParty(unittest.TestCase):
    def test_the_recorded_ask_forms_with_the_opener(self):
        mates, needs = cave(whakk()), attuned("Clobba")
        first = plan(mates, asks=[clobbas_ask()], needs=needs)
        answers = [
            yes(i, r.ask_id, r.member, r.role, r.stance)
            for i, r in enumerate(first.replies, 1)
        ]
        form = plan(mates, asks=[clobbas_ask()], answers=answers, needs=needs).form
        self.assertEqual(form.composition.tank.name, "Durg")
        self.assertEqual(form.composition.healer.name, "Clobba")
        self.assertIn("Whakk", form.composition.names)


class OneRuleForTheGate(unittest.TestCase):
    def test_the_stand_in_reads_the_same_lock(self):
        self.assertIs(standin.LOCKS, guildrun.LOCKS)
        self.assertEqual(guildrun.lock_of(DOOR).item, SHADOWFORGE_KEY)

    def test_the_door_itself_stays_open_to_a_keyless_party(self):
        # The key is earned inside (#1964): a lock on the door would bar it.
        self.assertTrue(guildrun.opens_for([m.member for m in cave()], DOOR))


class TheBridgeSaysIt(unittest.TestCase):
    def test_the_member_read_feeds_the_opener(self):
        discord = types.ModuleType("discord")
        discord.Client = object
        bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)
        for column in ("AS lockpicking", "AS door_keys"):
            self.assertIn(column, bridge._GUILD_RUN_MEMBERS_SQL)
        with self.assertLogs(level="INFO") as said:
            bridge._say_opener(types.SimpleNamespace(guild="Cave"), "one line")
            bridge._say_opener(types.SimpleNamespace(guild="Cave"), "")
        self.assertEqual(len(said.records), 1)
        self.assertIn("Cave", said.output[0])


if __name__ == "__main__":
    unittest.main()
