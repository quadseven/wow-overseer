"""A junk sale that is not served does not end the class reagent trip (#2622).

Read on the dev realm, 2026-11-15 to 2026-11-28: 24 class reagent walk rows were
written and 10 arrived at the vendor, yet only one buy row ever followed. The
trip opens with sell rows for junk, as the supply trip does; the guild loot
policy refuses a sell row for a stack it files for another route, and a refused
row is not written, so `_run_step_row` answered False and `_run_job_step` ended
the step before the first buy. The supply trip was spared the same way for
ticket 2621 (tests/test_supply_sale_spares_buys.py); this one was not.
"""

import asyncio
import unittest

import classreagents
import guildjobs
from test_classquest_follow_up import _Loop

ANKH = "entry:17030 count:5 max:1250"
KINGS = "entry:21177 count:4 max:10000"


def row(kind, command):
    return guildjobs.guildcorps.Row(kind, command, "", "guildjobs:classreagents:Coom")


def step_of(action=classreagents.ACTION):
    rows = (
        row("sell", "guid:1"),
        row("sell", "guid:2"),
        row("buy", ANKH),
        row("buy", KINGS),
    )
    return guildjobs.guildcorps.Step("Coom", action, 17030, "Coom buys", rows=rows)


def run(step, refused):
    loop = _Loop()
    ran = []

    async def one(this_step, this_row, cap):
        ran.append(this_row.command)
        return this_row.command not in refused

    loop._run_step_row = one
    asyncio.run(loop._run_job_step(step, 5000.0))
    return ran


class TheReagentTripGoesOn(unittest.TestCase):
    def test_a_refused_sale_leaves_the_reagent_buys_to_run(self):
        ran = run(step_of(), {"guid:1", "guid:2"})
        self.assertEqual(ran, ["guid:1", "guid:2", ANKH, KINGS])

    def test_the_spare_names_the_class_reagent_sell_row(self):
        step = step_of()
        self.assertTrue(guildjobs.sale_spares_step(step, step.rows[0]))
        self.assertFalse(guildjobs.sale_spares_step(step, step.rows[2]))

    def test_a_refused_reagent_buy_still_ends_the_trip(self):
        ran = run(step_of(), {ANKH})
        self.assertEqual(ran, ["guid:1", "guid:2", ANKH])


if __name__ == "__main__":
    unittest.main()
