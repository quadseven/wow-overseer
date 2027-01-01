"""An operator hold can keep a family from a new town errand (#2466, #2482).

A family under an operator's farm order was sent to its mailbox by the town
errand, on another continent, and the farm walk waited until every member held
the same order again. The hold stood, and no scope word named the errand. Invented family
and names only (Oak, Ash, Elm).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import operatorhold
    import townerrand
    from test_guildsocial_bridge import bridge

NAMES = ("Ash", "Elm", "Oak")
RUNNING = townerrand.State(
    phase=townerrand.GO,
    hub={"name": "Orgrimmar", "map_id": 1, "x": 1600.0, "y": -4400.0},
    started=100.0,
    why=townerrand.BAG_PRESSURE_WHY,
)


class _Went(Exception):
    """The pass went on to what a test watches for."""


def held_by(scope, family="Oaks"):
    return [dict(family=family, reason="driving by hand", scope=scope, live=1)]


class TheErrandScope(unittest.TestCase):
    def errand(self, holds, state=None, cohort=None, family="Oaks"):
        """ "started", "stepped" or "stood down": what one pass did."""
        owner = types.SimpleNamespace(
            _claims=None,
            _mid_run=mock.AsyncMock(return_value=False),
            _cohort_town_slot=lambda _key: types.SimpleNamespace(
                reserve=mock.Mock(side_effect=_Went("stepped"))
            ),
            _town_errand_start=mock.AsyncMock(side_effect=_Went("started")),
            _town_errand_release_trainer=mock.AsyncMock(side_effect=_Went("stepped")),
            _settled_positions=mock.AsyncMock(side_effect=_Went("stepped")),
            _operator_hold_notice=operatorhold.Notice(),
        )
        for name in ("_operator_held", "_errand_held"):
            real = getattr(bridge.Bridge, name, None)
            if real is not None:
                setattr(owner, name, types.MethodType(real, owner))
        fetch = mock.Mock(side_effect=holds) if callable(holds) else None
        fetch = fetch or mock.Mock(return_value=holds)
        reads = {
            "_pass_completed": True,
            "_family_of": (NAMES, "Oak"),
            "_active_raid_phase": "",
            "_staging_phase": "",
            "_errand_waits_for_walk": False,
            "_craft_window_open_for": False,
            "_class_trip_names": set(),
            "_head_trips": (),
            "_trip_operator_holds": {},
            "_cohort_of": family,
            "_memo_read": {},
        }
        with (
            answered(reads),
            mock.patch.object(bridge, "_fetch_operator_holds", fetch),
            mock.patch.dict(
                bridge._TOWN_ERRANDS, {NAMES: state or townerrand.State()}, clear=True
            ),
        ):
            try:
                asyncio.run(
                    bridge.Bridge._town_errand_once(owner, cohort, _locked=True)
                )
            except _Went as went:
                return str(went)
        return "stood down"

    def test_a_hold_that_names_the_errand_starts_none(self):
        self.assertEqual(self.errand(held_by("errand")), "stood down")
        self.assertEqual(self.errand(held_by("queue, Errand")), "stood down")
        self.assertEqual(self.errand(held_by("all")), "stood down")
        self.assertEqual(self.errand(held_by("errand", family="*")), "stood down")

    def test_without_the_word_the_errand_starts_as_before(self):
        self.assertEqual(self.errand([]), "started")
        self.assertEqual(self.errand(held_by("")), "started")
        self.assertEqual(self.errand(held_by("farm")), "started")
        self.assertEqual(self.errand(held_by("errand", family="Pines")), "started")

    def test_another_roster_family_is_asked_under_its_own_key(self):
        pines = types.SimpleNamespace(key="Pines", names=NAMES, leader="Oak")
        hold = held_by("errand", family="Pines")
        run = {"cohort": pines, "family": "Pines"}
        self.assertEqual(self.errand(hold, **run), "stood down")
        self.assertEqual(self.errand(held_by("errand"), **run), "started")

    def test_an_errand_under_way_is_not_cut_short(self):
        self.assertEqual(self.errand(held_by("errand"), state=RUNNING), "stepped")

    def test_a_family_with_no_roster_row_is_held_by_a_hold_of_all_alone(self):
        self.assertEqual(self.errand(held_by("errand"), family=None), "started")
        every = held_by("errand", family="*")
        self.assertEqual(self.errand(every, family=None), "stood down")

    def test_the_default_hold_does_not_name_it(self):
        self.assertNotIn(operatorhold.ERRAND, operatorhold.DEFAULT_SCOPE)


def answered(reads):
    """Every bridge read a pass makes before it starts an errand, answered."""
    return mock.patch.multiple(
        bridge, **{k: mock.Mock(return_value=v) for k, v in reads.items()}
    )


if __name__ == "__main__":
    unittest.main()
