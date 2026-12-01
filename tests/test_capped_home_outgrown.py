"""A member at the level cap leaves a levelling hub it has outgrown (#3501).

WHY THIS EXISTS. Read on the dev realm over 14 days to 2026-12-01: 29 level 60
members died 320 times in The Hinterlands, nearly all to level 60 to 62 elites.
Some of them hearthed there from a guild job, bound at Revantusk Village, a
levelling hub they outgrew. inn_step never rebound a member at the cap unless
its home was in a death loop's zone, so a capped member bound at a levelling
hub kept hearthing back to it.

The rule: a capped member whose home is in a hub zone of its side whose quests
top out below its level (a levelling hub it has outgrown) rebinds at the inn of
a zone that fits it, once it stands in one. A home in a capital or a starting
land (no quest band) stays, and so does a home in a zone that still fits.
"""

import unittest

import guildjobs
import guildlevel
import guildroute
from test_guildlevel_bind import hub, inn_of, inn_rows
from test_guildlevel_open_quests import (
    HINTERLANDS,
    KALIMDOR,
    QUESTS,
    SILITHUS,
    WINTERSPRING,
    fact_rows,
    master_rows,
    member,
)

NAME = "Capper"
CAP = guildlevel.LEVEL_CAP
ORGRIMMAR_ZONE = 1637


def world():
    return guildlevel.world(
        QUESTS, master_rows(), fact_rows=fact_rows(), inn_rows=inn_rows()
    )


def at(key, home_key=None, home_zone=HINTERLANDS, level=CAP, **over):
    """A member standing 5 yards off a hub's flight point, bound 40 yards off
    another hub's (the Hinterlands one unless told)."""
    h = hub(key)
    home = hub(home_key or "hinterlands")
    base = dict(
        level=level,
        map_id=h.point[0],
        x=h.point[1] + 5.0,
        y=h.point[2],
        zone_id=h.zone_id,
        rewarded=frozenset(),
        home_map=home.point[0],
        home_x=home.point[1] + 40.0,
        home_y=home.point[2],
        home_zone=home_zone,
    )
    base.update(over)
    return member(NAME, **base)


def inn(m, recent=()):
    return guildjobs.inn_step(m, world(), tuple(recent), guildroute.FAR_WALK_YARDS)


class ACappedMemberBoundAtAHubItHasOutgrown(unittest.TestCase):
    def test_it_binds_at_the_inn_of_the_zone_that_fits_it(self):
        step = inn(at("winterspring"))
        self.assertIsNotNone(step)
        self.assertEqual(step.key, inn_of("winterspring-a"))
        self.assertEqual(step.rows[0].kind, "bind")

    def test_it_is_not_rebound_once_bound_where_it_fits(self):
        m = at(
            "winterspring",
            home_key="winterspring",
            home_zone=WINTERSPRING,
        )
        self.assertIsNone(inn(m))

    def test_a_rebind_in_flight_is_not_asked_again(self):
        first = inn(at("winterspring"))
        self.assertIsNotNone(first)
        row = type(
            "Row",
            (),
            dict(
                name=NAME,
                action=guildlevel.INN_ACTION,
                status="applied",
                age_minutes=10,
            ),
        )()
        self.assertIsNone(inn(at("winterspring"), recent=(row,)))

    def test_standing_in_a_zone_that_does_not_fit_it_binds_nothing(self):
        # Still in the hub it has outgrown: no inn of a zone that fits it.
        self.assertIsNone(inn(at("hinterlands")))


class ACappedMemberBoundSomewhereSensible(unittest.TestCase):
    def test_a_home_in_a_capital_stays(self):
        m = at("winterspring", home_zone=ORGRIMMAR_ZONE, home_x=None, home_y=None)
        self.assertIsNone(inn(m))

    def test_a_home_in_a_zone_that_still_fits_stays(self):
        m = at("winterspring", home_key="silithus", home_zone=SILITHUS)
        self.assertIsNone(inn(m))

    def test_a_home_that_cannot_be_read_stays(self):
        m = at("winterspring", home_zone=None, home_map=None)
        self.assertIsNone(inn(m))


class AMemberBelowTheCap(unittest.TestCase):
    def test_it_still_rebinds_by_the_old_rule(self):
        # Level 55 fits Winterspring's band, outgrown Hinterlands (ceiling 50).
        self.assertIsNotNone(inn(at("winterspring", level=55)))

    def test_it_does_not_rebind_in_the_zone_it_levels_in(self):
        m = at("hinterlands", level=45)
        self.assertIsNone(inn(m))


if __name__ == "__main__":
    unittest.main()
