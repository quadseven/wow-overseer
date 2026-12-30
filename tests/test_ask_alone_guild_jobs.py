"""An ask nobody has answered holds nobody from the guild jobs (epic #470).

A study of the seats still below the level cap found hundreds of dungeon group
calls that expired with no answer, ten minutes each, and their askers were
spoken for all that while: the guild jobs pass refused every one of them a step
("already on another guild walk"). Only an ask a yes stands on holds anybody:
its asker and its yeses wait for the group, and an ask that has filled does too.
An ask with no yes leaves its asker to the guild jobs meanwhile - a level walk,
a hunt, an errand that ends again - because a group still forms only when the
asker is free (guildsocial.seat), and the asker that took such a step keeps its
ask until the walk ends or the ask expires (guildsocial._ending): the walk does
not close it, so a first yes that lands mid-walk waits the walk out.
"""

import datetime
import unittest
from unittest import mock

import claims
import guildsocial as gs
from test_guildjobs import member, only_step, plan as jobs_plan
from test_guildsocial import (
    NOW,
    PROTECTION,
    ROGUE,
    WARRIOR,
    ask,
    mate,
    plan as social_plan,
    yes,
)
from test_guildsocial_bridge import bridge


def spoken_row(asker, member_name=None):
    """One row the reads behind bridge._spoken_for return: the ask's kind and
    asker, and the member of a yes on it (None where nobody answered)."""
    return {"kind": "dungeon", "asker": asker, "member": member_name}


class _Owner:
    """A bare bridge: only the run names the hold chain reads off it."""

    def __init__(self, run_names):
        self._guild_run_names = run_names


def jobs_busy(run_names):
    """The busy set the guild jobs pass reads for a bridge holding `run_names`
    as its guild run names (claims.guild_busy over the walk sources)."""
    return claims.Claims().guild_busy(_Owner(run_names))


class TheSpokenFor(unittest.TestCase):
    """bridge._spoken_for over the rows the live-ask read returns."""

    def test_an_ask_with_no_yes_holds_nobody(self):
        self.assertEqual(bridge._spoken_for([spoken_row("Auren")]), set())

    def test_a_yes_holds_the_yes_and_its_asker(self):
        rows = [spoken_row("Auren"), spoken_row("Auren", "Tanky")]
        self.assertEqual(bridge._spoken_for(rows), {"Auren", "Tanky"})

    def test_a_filled_ask_holds_its_asker_and_its_yeses(self):
        """The read admits a filled ask; its yeses are what hold, the asker
        with them, until the group runs."""
        rows = [spoken_row("Auren", "Tanky"), spoken_row("Auren", "Zappy")]
        self.assertEqual(bridge._spoken_for(rows), {"Auren", "Tanky", "Zappy"})

    def test_a_quest_ask_still_holds_only_beside_a_yes(self):
        """The class quest ask's rule (#1001) is the same rule now: an ask
        nobody answered holds nobody."""
        alone = [{"kind": "quest", "asker": "Auren", "member": None}]
        answered = [{"kind": "quest", "asker": "Auren", "member": "Tanky"}]
        self.assertEqual(bridge._spoken_for(alone), set())
        self.assertEqual(bridge._spoken_for(answered), {"Auren", "Tanky"})

    def test_a_dungeon_ask_does_not_hold_a_member_in_a_death_loop(self):
        """As the yes and as the asker; the other member of the ask is held."""
        rows = [spoken_row("Auren", "Tanky")]
        self.assertEqual(bridge._spoken_for(rows, {"Tanky"}), {"Auren"})
        self.assertEqual(bridge._spoken_for(rows, {"Auren"}), {"Tanky"})
        self.assertEqual(bridge._spoken_for(rows, {"Zappy"}), {"Auren", "Tanky"})

    def test_a_quest_ask_holds_a_member_in_a_death_loop(self):
        rows = [{"kind": "quest", "asker": "Auren", "member": "Tanky"}]
        self.assertEqual(bridge._spoken_for(rows, {"Tanky"}), {"Auren", "Tanky"})


class TheRead(unittest.TestCase):
    """bridge._guild_social_names over a stub of the realm read."""

    def test_an_open_ask_with_no_yes_reads_as_nobody(self):
        seen = {}

        class Cursor:
            def execute(self, sql, args=()):
                seen["sql"] = sql

            def fetchall(self):
                return [spoken_row("Auren")]

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        class Connection:
            def cursor(self):
                return Cursor()

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        with mock.patch.object(bridge, "_connect", Connection):
            self.assertEqual(bridge._guild_social_names(), set())

    def test_only_live_asks_are_read(self):
        """An expired ask is not read at all, so its asker is free: the read
        carries only the live states, the ask table's own (guildsocial)."""
        live = "a.state IN (%s)" % ", ".join("'%s'" % s for s in gs.LIVE_ASKS)
        self.assertIn(live, bridge._GUILD_SOCIAL_NAMES_SQL)


class TheAskersWork(unittest.TestCase):
    """The chain from the ask read to the guild jobs pass."""

    def jobs_plan_for(self, rows, names):
        busy = jobs_busy(bridge._spoken_for(rows))
        crew = [member(name) for name in names]
        return jobs_plan(crew, busy=busy, now=100.0)

    def test_the_asker_of_an_unanswered_ask_takes_a_guild_job(self):
        result = self.jobs_plan_for([spoken_row("Auren")], ["Auren"])
        self.assertIsNotNone(only_step(result, "Auren"), result.notes)

    def test_a_member_in_a_death_loop_takes_a_job_despite_its_yes(self):
        busy = jobs_busy(bridge._spoken_for([spoken_row("Auren", "Tanky")], {"Tanky"}))
        crew = [member("Auren"), member("Tanky")]
        result = jobs_plan(crew, busy=busy, now=100.0)
        self.assertEqual([s.holder for s in result.steps], ["Tanky"], result.notes)

    def test_an_asker_with_a_yes_and_the_yes_take_no_job(self):
        rows = [spoken_row("Auren"), spoken_row("Auren", "Tanky")]
        result = self.jobs_plan_for(rows, ["Auren", "Tanky"])
        self.assertEqual(result.steps, ())
        self.assertIn("already on another guild walk", " ".join(result.notes))

    def test_a_filled_ask_holds_the_asker_and_its_yeses_from_jobs(self):
        rows = [spoken_row("Auren", "Tanky"), spoken_row("Auren", "Zappy")]
        result = self.jobs_plan_for(rows, ["Auren", "Tanky", "Zappy"])
        self.assertEqual(result.steps, ())

    def test_an_expired_asks_asker_takes_a_guild_job(self):
        """Once the ask expires the read returns no rows for it, so the asker
        is planned like any free member."""
        result = self.jobs_plan_for([], ["Auren"])
        self.assertIsNotNone(only_step(result, "Auren"))


class TheWorkingAskerKeepsItsAsk(unittest.TestCase):
    """A held asker's ask in the social pass (guildsocial.plan_pass)."""

    def pass_for(self, held_why, asks=None, answers=(), mates=None):
        crew = mates if mates is not None else [mate("Auren", 20, ROGUE)]
        return social_plan(
            crew,
            asks=asks if asks is not None else [ask(7, "Auren")],
            answers=answers,
            held={"Auren": held_why},
            needs={},
        )

    def test_an_asker_on_a_guild_job_keeps_its_ask(self):
        out = self.pass_for(gs.ON_A_GUILD_JOB)
        self.assertIsNone(out.form)
        self.assertEqual(out.cancel, ())
        self.assertEqual(out.expire, ())

    def test_an_asker_on_a_guild_job_with_a_yes_keeps_the_ask(self):
        """The yes waits the asker's walk out; the walk ends again, and the
        group forms once the asker is free - or the ask expires."""
        crew = [
            mate("Auren", 20, ROGUE),
            mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        ]
        out = self.pass_for(
            gs.ON_A_GUILD_JOB,
            answers=[yes(1, 7, "Tanky", "tank")],
            mates=crew,
        )
        self.assertIsNone(out.form)
        self.assertEqual(out.cancel, ())
        self.assertEqual(out.withdraw, ())

    def test_the_ask_still_expires_while_its_asker_works(self):
        late = ask(7, "Auren", expires_at=NOW - datetime.timedelta(minutes=1))
        out = self.pass_for(gs.ON_A_GUILD_JOB, asks=[late])
        self.assertEqual([e[0] for e in out.expire], [7])
        self.assertEqual(out.cancel, ())

    def test_an_asker_that_is_gone_loses_its_ask(self):
        out = self.pass_for("offline")
        self.assertEqual(out.cancel, (7,))

    def test_the_job_hold_is_the_bridges(self):
        self.assertEqual(bridge._ON_A_GUILD_JOB, gs.ON_A_GUILD_JOB)


if __name__ == "__main__":
    unittest.main()
