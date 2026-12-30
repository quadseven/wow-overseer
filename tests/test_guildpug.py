"""Pick-up groups (#591): a guild group short a real tank or healer calls in
LookingForGroup, a random bot of the same side that plays the seat answers,
and the run forms with the guildmates and the pug, the tank leading.

These pin the pure decisions in guildpug.py and the social layer's seating of
a pug, and drive the bridge's half with its reads stubbed.
"""

import asyncio
import datetime
import os
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import guildpug as gp
    import guildrun
    import guildsocial as gs
    from test_guildsocial import (
        DEADMINES,
        DOORS,
        ENTRANCES,
        HOLY,
        MAGE,
        NOW,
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
    from test_guildsocial_bridge import _Conn, _Self, bridge, facts, row

ORC = 2
SHADOW = "15392"  # Shadow Weaving: a priest who plays damage
DEATH_KNIGHT = 6
BLOOD = "48979"  # Blood: the death knight's tank tree
DK_REASON = "the finder locks a death knight out until its starting quests are done"
DOORS_BY_KEY = {d.keyword: d for d in DOORS}
BRD = DOORS_BY_KEY["blackrock-depths"]


def pug(name, level=20, class_id=PRIEST, **kw):
    """A random bot outside the guild: by default a Holy priest by the door."""
    kw.setdefault("talent_spells", HOLY)
    kw.setdefault("guild", "")
    return mate(name, level, class_id, **kw)


def old_ask(minutes=6, **kw):
    return ask(
        7,
        "Auren",
        created_at=NOW - datetime.timedelta(minutes=minutes),
        expires_at=NOW + datetime.timedelta(minutes=10 - minutes),
        **kw,
    )


def guild_four():
    """The asker and three guildmates who said yes: a tank and two damage
    dealers. Nobody in the guild plays a healer at this band."""
    return [
        mate("Auren", 20, ROGUE),
        mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        mate("Zappy", 19, MAGE),
        mate("Locky", 20, WARLOCK),
    ]


def four_yeses():
    return [
        yes(1, 7, "Tanky", "tank"),
        yes(3, 7, "Zappy", "dps"),
        yes(4, 7, "Locky", "dps"),
    ]


def call(minutes_ago=2, seats=("healer",)):
    return gp.Call(
        7,
        "Auren",
        tuple(seats),
        "LF healer",
        NOW - datetime.timedelta(minutes=minutes_ago),
    )


def pug_plan(mates, asks, answers, calls=None, pugs=(), social=None, **kw):
    social = social or gs.Pass()
    free = {m.name: m.member for m in mates}
    return gp.plan(
        social,
        list(asks),
        list(answers),
        dict(calls or {}),
        free,
        list(pugs),
        DOORS_BY_KEY,
        {"Cave": "Alliance"},
        ENTRANCES,
        NOW,
        **kw,
    )


class TheSwitch(unittest.TestCase):
    def test_on_unless_turned_off(self):
        self.assertTrue(gp.enabled({}))
        self.assertTrue(gp.enabled({"GUILD_PUGS": "on"}))
        for off in ("off", "0", "false", "no", "OFF"):
            self.assertFalse(gp.enabled({"GUILD_PUGS": off}))


class WhenToLook(unittest.TestCase):
    def test_short_only_a_healer_after_five_minutes_the_asker_calls(self):
        out = pug_plan(guild_four(), [old_ask()], four_yeses())
        self.assertEqual(len(out.calls), 1)
        c = out.calls[0]
        self.assertEqual((c.ask_id, c.asker, c.seats), (7, "Auren", ("healer",)))
        self.assertIn("healer", c.said)
        self.assertIn("Deadmines", c.said)
        self.assertIn("4/5", c.said)
        self.assertEqual(out.joins, ())

    def test_not_before_five_minutes(self):
        out = pug_plan(guild_four(), [old_ask(minutes=3)], four_yeses())
        self.assertEqual(out.calls, ())

    def test_a_damage_seat_still_open_is_called_for_too(self):
        # Levelling first: a band with few guildmates fills a damage seat from
        # the server as it fills a tank or healer seat (two pugs at most).
        out = pug_plan(guild_four(), [old_ask()], four_yeses()[:2])
        self.assertEqual(out.calls[0].seats, ("healer", "dps"))
        self.assertIn("3/5", out.calls[0].said)
        self.assertIn("healer and dps", out.calls[0].said)

    def test_short_both_the_call_asks_for_both_tank_first(self):
        # The asker and two damage yeses fill the damage seats; no tank said yes.
        out = pug_plan(guild_four(), [old_ask()], four_yeses()[1:])
        self.assertEqual(out.calls[0].seats, ("tank", "healer"))
        self.assertIn("3/5", out.calls[0].said)
        self.assertIn("tank and healer", out.calls[0].said)

    def test_a_full_group_calls_for_nobody(self):
        crowd = guild_four() + [mate("Healy", 20, PRIEST, talent_spells=HOLY)]
        answers = four_yeses() + [yes(2, 7, "Healy", "healer")]
        out = pug_plan(crowd, [old_ask()], answers)
        self.assertEqual(out.calls, ())

    def test_a_healer_who_answered_this_pass_cancels_the_call(self):
        crowd = guild_four() + [mate("Healy", 20, PRIEST, talent_spells=HOLY)]
        social = gs.Pass(replies=(gs.Reply(7, "Healy", "healer", "need", "I'll heal"),))
        out = pug_plan(crowd, [old_ask()], four_yeses(), social=social)
        self.assertEqual(out.calls, ())

    def test_an_ask_the_social_pass_closes_is_left_alone(self):
        social = gs.Pass(expire=((7, "Auren", "Never mind"),))
        out = pug_plan(guild_four(), [old_ask()], four_yeses(), social=social)
        self.assertEqual(out.calls, ())

    def test_one_call_per_ask(self):
        out = pug_plan(
            guild_four(),
            [old_ask()],
            four_yeses(),
            calls={7: call(minutes_ago=0.5)},
            pugs=[pug("Mercy")],
        )
        self.assertEqual(out.calls, ())
        self.assertEqual(out.joins, ())  # a beat before anyone answers

    def test_watching_reads_pugs_only_for_asks_that_may_want_one(self):
        young = ask(8, "Bree", created_at=NOW - datetime.timedelta(minutes=1))
        held = ask(9, "Cole", state="filled", created_at=NOW)
        answers = [yes(20, 9, "Mercy", "healer", stance="pug")]
        watched = gp.watching([old_ask(), young, held], {}, answers, NOW)
        self.assertEqual([a.id for a in watched], [7, 9])
        self.assertEqual(gp.levels_to_read([young], DOORS_BY_KEY)[1], DEADMINES.ceiling)
        self.assertIsNone(gp.levels_to_read([], DOORS_BY_KEY))


class TheCallRow(unittest.TestCase):
    def test_a_call_read_back_names_its_asker_and_seats(self):
        c = gp.call_from_row(
            {"ask_id": 7, "asker": "Auren", "seats": "tank,healer", "said": "LF"}
        )
        self.assertEqual((c.ask_id, c.asker, c.seats), (7, "Auren", ("tank", "healer")))
        self.assertIn("c.asker", gp.CALLS_SQL)


class WhoAnswers(unittest.TestCase):
    def joins(self, pugs, **kw):
        return pug_plan(
            guild_four(),
            [old_ask()],
            four_yeses(),
            calls={7: call()},
            pugs=pugs,
            **kw,
        ).joins

    def test_a_free_holy_priest_of_the_side_answers_for_the_seat(self):
        joins = self.joins([pug("Mercy")])
        self.assertEqual(len(joins), 1)
        j = joins[0]
        self.assertEqual(
            (j.ask_id, j.member, j.role, j.asker), (7, "Mercy", "healer", "Auren")
        )
        self.assertIn("Deadmines", j.said)
        # #1636: no guild narration for a join - the record is the answer
        # row, and the formed group gets the social layer's heading-in line.
        self.assertEqual(j.told_guild, "")

    def test_who_does_not_qualify(self):
        cases = {
            "the other side": pug("Grom", race=ORC),
            "plays damage": pug("Dark", talent_spells=SHADOW),
            "no talents spent": pug("Fresh", talent_spells=None),
            "grouped": pug("Party", group_leader=1),
            "in combat": pug("Busy", in_combat=1),
            "dead": pug("Ghost", health=1, has_corpse=1),
            "outside the band": pug("Old", level=DEADMINES.ceiling + 1),
            "far from the asker's level": pug("High", level=DEADMINES.ceiling),
            "a guildmate": pug("Mate", guild="Cave"),
            "unarmored": pug("Bare", worn_slots=1),
        }
        for why, who in cases.items():
            with self.subTest(why):
                self.assertEqual(self.joins([who]), ())

    def test_a_family_member_or_a_member_in_a_run_does_not(self):
        self.assertEqual(self.joins([pug("Mercy")], family={"Mercy"}), ())
        self.assertEqual(self.joins([pug("Mercy")], busy={"Mercy"}), ())

    def test_the_nearest_level_wins_among_equals(self):
        joins = self.joins([pug("Aaa", level=23), pug("Zed", level=20)])
        self.assertEqual(joins[0].member, "Zed")

    def test_the_closer_one_wins(self):
        joins = self.joins([pug("Aaa", at=(-10200.0, 1200.0)), pug("Zed")])
        self.assertEqual(joins[0].member, "Zed")

    def test_the_finder_carries_a_pug_from_another_continent(self):
        # #784: a Horde healer in the Barrens answers for the Deadmines; the
        # finder row takes it to the door with the guild.
        joins = self.joins([pug("Away", map_id=1, at=(-450.0, -2650.0))])
        self.assertEqual([j.member for j in joins], ["Away"])

    def test_the_finder_carries_a_pug_from_far_across_the_continent(self):
        joins = self.joins([pug("Far", at=(-9000.0, 300.0))])
        self.assertEqual([j.member for j in joins], ["Far"])

    def test_a_pug_by_the_door_still_comes_before_one_far_away(self):
        joins = self.joins([pug("Aaa", map_id=1), pug("Zed", at=(-9000.0, 300.0))])
        self.assertEqual(joins[0].member, "Zed")

    def test_a_pug_who_already_said_yes_is_not_asked_again(self):
        mates = guild_four() + [pug("Mercy")]
        answers = four_yeses() + [yes(9, 7, "Mercy", "healer", stance="pug")]
        out = pug_plan(
            mates, [old_ask()], answers, calls={7: call()}, pugs=[pug("Mercy")]
        )
        self.assertEqual(out.joins, ())


class TheRunFormsWithThePug(unittest.TestCase):
    def test_the_pug_is_seated_named_and_counted(self):
        mates = guild_four() + [pug("Mercy")]
        answers = four_yeses() + [yes(9, 7, "Mercy", "healer", stance="pug")]
        out = plan(mates, asks=[old_ask()], answers=answers)
        form = out.form
        self.assertIsNotNone(form)
        self.assertEqual(form.composition.healer.name, "Mercy")
        self.assertEqual(form.composition.tank.name, "Tanky")
        self.assertEqual(form.pugs, ("Mercy",))
        self.assertTrue(form.key.endswith("+1pug"))
        self.assertEqual(form.speaker, "Tanky")
        self.assertEqual(
            form.composition.command("deadmines") + gp.pug_tail(form.pugs),
            "finder-run deadmines Mercy Auren Zappy Locky pug Mercy",
        )

    def test_a_pug_tank_leads_and_the_asker_says_so_in_guild_chat(self):
        mates = [
            mate("Auren", 20, ROGUE),
            mate("Healy", 20, PRIEST, talent_spells=HOLY),
            mate("Zappy", 19, MAGE),
            mate("Locky", 20, WARLOCK),
            pug("Bulwark", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        ]
        answers = [
            yes(2, 7, "Healy", "healer"),
            yes(3, 7, "Zappy", "dps"),
            yes(4, 7, "Locky", "dps"),
            yes(9, 7, "Bulwark", "tank", stance="pug"),
        ]
        form = plan(mates, asks=[old_ask()], answers=answers).form
        self.assertEqual(form.composition.tank.name, "Bulwark")
        self.assertEqual(form.speaker, "Auren")
        self.assertNotIn("I'll lead", form.said)

    def test_a_pug_no_longer_free_is_withdrawn(self):
        answers = four_yeses() + [yes(9, 7, "Mercy", "healer", stance="pug")]
        out = plan(guild_four(), asks=[old_ask()], answers=answers)
        self.assertIsNone(out.form)
        self.assertEqual(out.withdraw, (9,))

    def test_without_a_pug_nothing_changes(self):
        out = plan(guild_four(), asks=[old_ask()], answers=four_yeses())
        self.assertIsNone(out.form)

    def test_pug_mates_holds_an_answered_pug_who_is_busy(self):
        rows = [
            row("Mercy", 20, PRIEST, guild_name="", talent_spells=HOLY, in_combat=1),
            row("Other", 20, PRIEST, guild_name="", talent_spells=HOLY),
        ]
        answers = [yes(9, 7, "Mercy", "healer", stance="pug")]
        everyone, answered, held = gp.pug_mates(rows, answers, set(), set())
        self.assertEqual([m.name for m in everyone], ["Mercy", "Other"])
        self.assertEqual([m.name for m in answered], ["Mercy"])
        self.assertEqual(held, {"Mercy": "in combat"})


def pug_facts(call_minutes=2):
    out = facts()
    out["rows"] = [r for r in out["rows"] if r["name"] != "Healy"]
    out["asks"] = [old_ask()]
    out["answers"] = four_yeses()
    out["pug_calls"] = {7: call(minutes_ago=call_minutes)}
    return out


class TheBridgePass(unittest.TestCase):
    def run_once(self, environ, the_facts, pug_rows):
        written, pugs, read = [], [], []

        def fetch(span, bounds):
            read.append(span)
            return pug_rows

        with (
            mock.patch.dict(os.environ, environ),
            mock.patch.multiple(
                bridge,
                _guild_run_gate=lambda: {"uptime": 99999, "latest": []},
                _guild_runs_in_flight=lambda: 0,
                _fetch_guild_social_facts=lambda bounds: the_facts,
                _fetch_guild_pugs=fetch,
                _write_guild_social=lambda social: written.append(social) or 0,
                _write_guild_pugs=pugs.append,
                _guild_social_names=lambda: set(),
            ),
        ):
            asyncio.run(bridge.Bridge._guild_social_once(_Self()))
        return written, pugs, read

    def test_a_called_ask_draws_a_pug(self):
        rows = [row("Mercy", 20, PRIEST, guild_name="", talent_spells=HOLY)]
        _w, pugs, read = self.run_once({}, pug_facts(), rows)
        self.assertEqual(len(read), 1)
        self.assertEqual([j.member for j in pugs[0].joins], ["Mercy"])

    def test_a_pug_who_said_yes_is_seated_through_the_finder_row(self):
        the_facts = pug_facts()
        the_facts["answers"] = four_yeses() + [
            yes(9, 7, "Mercy", "healer", stance="pug")
        ]
        rows = [row("Mercy", 20, PRIEST, guild_name="", talent_spells=HOLY)]
        written, _p, _r = self.run_once({}, the_facts, rows)
        self.assertEqual(written[0].form.pugs, ("Mercy",))

    def test_off_reads_and_writes_nothing_of_pugs(self):
        rows = [row("Mercy", 20, PRIEST, guild_name="", talent_spells=HOLY)]
        written, pugs, read = self.run_once({"GUILD_PUGS": "off"}, pug_facts(), rows)
        self.assertEqual((pugs, read), ([], []))
        self.assertIsNone(written[0].form)


class TheBridgeWrites(unittest.TestCase):
    def test_the_call_the_answer_and_the_lines_from_their_speakers(self):
        sql, said = [], []
        pp = gp.PugPass(
            calls=(gp.Call(7, "Auren", ("healer",), "LF healer for Deadmines, 4/5"),),
            joins=(
                gp.Join(
                    8, "Mercy", "healer", "I can heal, inv", "Bree", "Got a healer"
                ),
            ),
        )
        with mock.patch.multiple(
            bridge,
            _connect=lambda: _Conn(sql),
            _insert_speak=lambda cmd: said.append(
                (cmd.target_name, cmd.channel, cmd.text, cmd.whisper_to)
            ),
        ):
            bridge._write_guild_pugs(pp)
        self.assertEqual(
            sql[0],
            (
                gp.INSERT_CALL_SQL,
                (7, "Auren", "healer", "lfg", "LF healer for Deadmines, 4/5"),
            ),
        )
        self.assertEqual(
            sql[1],
            (gs.INSERT_ANSWER_SQL, (8, "Mercy", "healer", "pug", "I can heal, inv")),
        )
        self.assertEqual(
            said,
            [
                ("Auren", "lfg", "LF healer for Deadmines, 4/5", ""),
                ("Mercy", "whisper", "I can heal, inv", "Bree"),
                ("Bree", "guild", "Got a healer", ""),
            ],
        )

    def test_the_run_row_records_the_pug_and_the_finder_row_names_it(self):
        mates = guild_four() + [pug("Mercy")]
        answers = four_yeses() + [yes(9, 7, "Mercy", "healer", stance="pug")]
        form = plan(mates, asks=[old_ask()], answers=answers).form
        sql = []
        with mock.patch.object(bridge, "_connect", lambda: _Conn(sql)):
            run_id = bridge._start_social_run(form)
        self.assertIn((gp.RUN_PUGS_SQL, ("Mercy", run_id)), sql)
        finder = next(a for s, a in sql if "INSERT INTO overseer_command" in s)
        self.assertEqual(finder[0], "Tanky")
        self.assertTrue(finder[1].endswith(" pug Mercy"))

    def test_a_run_without_a_pug_is_written_as_before(self):
        form = plan(
            guild_four() + [mate("Healy", 20, PRIEST, talent_spells=HOLY)],
            asks=[old_ask()],
            answers=four_yeses() + [yes(2, 7, "Healy", "healer")],
        ).form
        sql = []
        with mock.patch.object(bridge, "_connect", lambda: _Conn(sql)):
            bridge._start_social_run(form)
        self.assertNotIn(gp.RUN_PUGS_SQL, [s for s, _a in sql])
        finder = next(a for s, a in sql if "INSERT INTO overseer_command" in s)
        self.assertNotIn(" pug ", finder[1])

    def test_the_pug_read_takes_random_bots_outside_the_guilds(self):
        sql = bridge._GUILD_PUGS_SQL
        self.assertIn("LEFT JOIN guild g", sql)
        self.assertIn("g.name IS NULL OR g.name NOT IN ({holes})", sql)
        self.assertIn("s.is_bot = 1", sql)
        self.assertIn("AS talent_spells", sql)
        self.assertIn("AS has_shield", sql)


class WhyNobodyAnswers(unittest.TestCase):
    """wow-dev, 2026-10-05: ten calls between 06:14 and 08:04 UTC, no pug,
    and nothing said why. No random bot stood between level 8 and 49."""

    def silences(self, pugs):
        return pug_plan(
            guild_four(), [old_ask()], four_yeses(), calls={7: call()}, pugs=pugs
        ).silences

    def test_an_empty_read_says_no_random_bot_is_in_range(self):
        (s,) = self.silences([])
        self.assertEqual((7, "Auren", "healer", 0), (s.ask_id, s.asker, s.seat, s.read))
        self.assertIn("no random bot is online in its level range", s.line)
        self.assertIn("Deadmines", s.line)

    def test_the_commonest_reasons_first(self):
        pugs = [
            pug("Grom", race=ORC),
            pug("Thok", race=ORC),
            pug("Dark", talent_spells=SHADOW),
        ]
        (s,) = self.silences(pugs)
        self.assertEqual(3, s.read)
        self.assertEqual(("the other side", 2), s.reasons[0])
        self.assertIn("3 random bot(s) read, 2 the other side, 1 does not play", s.line)
        self.assertTrue(s.line.isascii())

    def test_every_reason_is_counted_not_just_the_top_three(self):
        whys = ["a"] * 5 + ["b"] * 4 + ["c"] * 3 + ["d"] * 2 + ["e"] + [""]
        pugs = [pug("Bot%d" % i) for i in range(len(whys))]
        ask = mock.Mock(id=7, asker="Auren", guild="G")
        door = mock.Mock(place="Deadmines")
        with mock.patch.object(gp, "why_not_pug", side_effect=whys):
            s = gp.silence(ask, "healer", door, pugs, 20, "A", {})
        self.assertEqual((("a", 5), ("b", 4), ("c", 3), ("d", 2), ("e", 1)), s.reasons)
        self.assertIn("5 a, 4 b, 3 c, 2 d, 1 e", s.line)

    def test_an_answered_seat_is_not_silent(self):
        self.assertEqual((), self.silences([pug("Mercy")]))

    def test_an_ask_not_yet_called_is_not_silent(self):
        out = pug_plan(guild_four(), [old_ask()], four_yeses(), pugs=[])
        self.assertEqual((), out.silences)
        self.assertEqual(1, len(out.calls))

    def test_the_bridge_says_it_once_per_reason(self):
        bridge._PUG_SILENCES.clear()
        (s,) = self.silences([])
        with self.assertLogs("wow-overseer", level="INFO") as said:
            bridge._log_pug_silences([s])
            bridge._log_pug_silences([s])
        self.assertEqual(1, len(said.output))
        self.assertIn("guild pugs: nobody answers Auren's call", said.output[0])
        (other,) = self.silences([pug("Grom", race=ORC)])
        with self.assertLogs("wow-overseer", level="INFO") as said:
            bridge._log_pug_silences([other])
        self.assertIn("1 the other side", said.output[0])
        bridge._log_pug_silences([])
        self.assertEqual({}, bridge._PUG_SILENCES)

    def test_the_pass_hands_its_silences_to_the_log(self):
        self.assertIn("_log_pug_silences(pug_pass.silences)", bridge_source())


def bridge_source():
    import pathlib

    return (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
        encoding="utf-8"
    )


# THE SEATS THAT CARRY A GROUP STAND AT ITS BOSSES' LEVEL (guildrun.carries):
# a pug too, and a guild healer under it leaves the seat to the call.
CARRY_DOORS_BY_KEY = {d.keyword: d for d in guildrun.doors({}, {36: 20})}


def carry_pug_plan(mates, asks, answers, calls=None, pugs=()):
    return gp.plan(
        gs.Pass(),
        list(asks),
        list(answers),
        dict(calls or {}),
        {m.name: m.member for m in mates},
        list(pugs),
        CARRY_DOORS_BY_KEY,
        {"Cave": "Alliance"},
        ENTRANCES,
        NOW,
    )


class TheSeatsThatCarryStandAtTheBossesLevel(unittest.TestCase):
    def test_a_pug_under_the_bosses_level_does_not_answer(self):
        deadmines = CARRY_DOORS_BY_KEY["deadmines"]
        low = pug("Lowly", level=19)
        why = gp.why_not_pug(
            low, "healer", deadmines, 20, "Alliance", "Cave", ENTRANCES
        )
        self.assertIn("level", why)
        out = carry_pug_plan(
            guild_four(), [old_ask()], four_yeses(), calls={7: call()}, pugs=[low]
        )
        self.assertEqual(out.joins, ())

    def test_a_pug_at_it_answers(self):
        out = carry_pug_plan(
            guild_four(),
            [old_ask()],
            four_yeses(),
            calls={7: call()},
            pugs=[pug("Mercy", level=20)],
        )
        self.assertEqual([j.member for j in out.joins], ["Mercy"])

    def test_a_guild_healer_under_it_still_leaves_the_call_to_go_out(self):
        crowd = guild_four() + [mate("Healy", 19, PRIEST, talent_spells=HOLY)]
        answers = four_yeses() + [yes(2, 7, "Healy", "healer")]
        out = carry_pug_plan(crowd, [old_ask()], answers)
        self.assertEqual([c.seats for c in out.calls], [("healer",)])


class TheDeathKnightLock(unittest.TestCase):
    """A random death knight without its starting quests (13188, 13189) is no
    answer to a guild run: the finder locks it out at the door."""

    def why(self, who):
        return gp.why_not_pug(who, "tank", BRD, 58, "Alliance", "Cave", ENTRANCES)

    def knight(self, name="Knight", **kw):
        kw.setdefault("talent_spells", BLOOD)
        return pug(name, 58, DEATH_KNIGHT, **kw)

    def warrior(self, name="Bulwark", **kw):
        kw.setdefault("talent_spells", PROTECTION)
        kw.setdefault("has_shield", 1)
        return pug(name, 58, WARRIOR, **kw)

    def brd_group(self):
        return [
            mate("Auren", 58, ROGUE),
            mate("Healy", 58, PRIEST, talent_spells=HOLY),
            mate("Zappy", 58, MAGE),
            mate("Locky", 58, WARLOCK),
        ]

    def brd_answers(self):
        return [
            yes(2, 7, "Healy", "healer"),
            yes(3, 7, "Zappy", "dps"),
            yes(4, 7, "Locky", "dps"),
        ]

    def test_a_death_knight_tank_is_not_taken_for_blackrock_depths(self):
        self.assertEqual(self.why(self.knight()), DK_REASON)

    def test_a_warrior_tank_is_taken_for_blackrock_depths(self):
        self.assertEqual(self.why(self.warrior()), "")

    def test_the_warrior_is_taken_whichever_is_nearer_or_better(self):
        entrances = {"230": {"map": 0, "x": 0.0, "y": 0.0}}
        nearer = self.knight(at=(0.0, 0.0))
        farther = self.warrior(at=(9000.0, 0.0))
        self.assertEqual(
            gp.best_pug(
                [nearer, farther], "tank", BRD, 58, "Alliance", "Cave", entrances
            ).name,
            "Bulwark",
        )
        better = self.knight(zone_id=1519)
        questing = self.warrior(zone_id=40)
        self.assertEqual(
            gp.best_pug(
                [better, questing], "tank", BRD, 58, "Alliance", "Cave", entrances
            ).name,
            "Bulwark",
        )

    def test_only_death_knights_free_leaves_the_seat_open_and_counts_the_reason(self):
        out = pug_plan(
            self.brd_group(),
            [old_ask(target="blackrock-depths", target_label="Blackrock Depths")],
            self.brd_answers(),
            calls={7: call(seats=("tank",))},
            pugs=[self.knight("Knight"), self.knight("Other")],
        )
        self.assertEqual(out.joins, ())
        (s,) = out.silences
        self.assertEqual(("tank", ((DK_REASON, 2),)), (s.seat, s.reasons))
        self.assertIn("2 %s" % DK_REASON, s.line)

    def test_a_death_knight_with_13189_rewarded_is_taken(self):
        self.assertEqual(self.why(self.knight(first_quests_done=1)), "")

    def test_the_pug_read_adds_the_first_quests_column(self):
        sql = bridge._GUILD_PUGS_SQL
        self.assertIn("character_queststatus_rewarded", sql)
        self.assertIn("r.quest IN (13188, 13189)", sql)
        self.assertIn("AS first_quests_done", sql)

    def test_a_missing_column_locks_a_death_knight_without_error(self):
        raw = row("Knight", 58, DEATH_KNIGHT, guild_name="", talent_spells=BLOOD)
        self.assertNotIn("first_quests_done", raw)
        self.assertEqual(self.why(gs.mate_from_row(raw)), DK_REASON)

    def test_a_warrior_with_the_column_null_is_taken(self):
        raw = row(
            "Bulwark",
            58,
            WARRIOR,
            guild_name="",
            talent_spells=PROTECTION,
            has_shield=1,
            first_quests_done=None,
        )
        self.assertEqual(self.why(gs.mate_from_row(raw)), "")


if __name__ == "__main__":
    unittest.main()


class LevellingGroupsFillFromTheServer(unittest.TestCase):
    """A raid seat below 60 levels in a full, level-matched five. A pug is a
    random bot of the side; the finder row takes two of them at most
    (mod-overseer GUILD_FINDER_MAX_PUGS), so a call asks for two seats at most,
    tank first, then healer, then damage."""

    def test_two_pugs_at_most_are_called_for(self):
        # The asker alone: a tank, a healer and two damage seats are open.
        out = pug_plan(guild_four()[:1], [old_ask()], [])
        self.assertEqual(out.calls[0].seats, ("tank", "healer"))
        self.assertIn("1/5", out.calls[0].said)

    def test_a_pug_already_seated_uses_up_one_of_the_two(self):
        answers = four_yeses()[:1] + [yes(9, 7, "Mercy", "healer", stance="pug")]
        crowd = guild_four()[:2] + [pug("Mercy")]
        out = pug_plan(crowd, [old_ask()], answers)
        # Tank and healer seated, one pug used: one more pug may fill a damage seat.
        self.assertEqual(out.calls[0].seats, ("dps",))

    def test_a_damage_pug_answers_a_damage_seat(self):
        bots = [pug("Mercy"), pug("Zapper", class_id=MAGE, talent_spells=None)]
        out = pug_plan(
            guild_four(),
            [old_ask()],
            four_yeses()[:2],
            calls={7: call(seats=("healer", "dps"))},
            pugs=bots,
        )
        self.assertEqual(
            sorted((j.member, j.role) for j in out.joins),
            [("Mercy", "healer"), ("Zapper", "dps")],
        )

    def test_a_pug_that_would_make_the_mobs_gray_does_not_answer(self):
        # Deadmines mobs are level 17 to 26; a level 24 member's gray cutoff is
        # 17, so it would halve every member's experience.
        asker24 = [mate("Auren", 24, ROGUE)] + guild_four()[1:]
        out = pug_plan(
            asker24,
            [old_ask()],
            four_yeses(),
            calls={7: call()},
            pugs=[pug("Mercy", level=24)],
        )
        self.assertEqual(out.joins, ())
        out = pug_plan(
            asker24,
            [old_ask()],
            four_yeses(),
            calls={7: call()},
            pugs=[pug("Mercy", level=22)],
        )
        self.assertEqual([j.member for j in out.joins], ["Mercy"])
