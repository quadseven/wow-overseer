"""Bank, mail and learn trips act per member in individual mode (#2406).

On main each of the three passes assumed one traveller per family: the bank
pass and the mail pass asked the town slot for the leader, and the learn aim
aimed the leader alone and left the rest waiting for the lead. In individual
mode (individual.py, #2395) a member that needs a banker, a mailbox or a
trainer walks there itself.

The pure half is tested on its own. The bridge half drives the real
`_bank_once`, `_mail_once` and `_reconcile_learn_aims` with every read
stubbed, and records which writer each pass reached: the per-member aim
(`travel.aim_only_statements`, an empty column only) or the family's one
traveller through the town slot. None touches a database.
"""

import asyncio
import json
import os
import time
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import bank
    import bankbags
    import individual
    import learnaim
    import mailrun
    import travel


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()

NAMES = ["Bork", "Grug", "Og", "Ugga"]
GRUG = {individual.ENV: "Grug"}
APART = {"Bork": "quest", "Grug": "quest", "Og": "craft", "Ugga": "train"}
LINKED = dict(APART, Bork="dungeon:deadmines")
TRAINER = travel.resolve(learnaim.TRAINER_ROLE)
MINING, HERBALISM = 186, 182


# --- the pure half ------------------------------------------------------------


class AMemberAimIsWrittenIntoAnEmptyColumnOnly(unittest.TestCase):
    def test_a_ground_aim_is_a_target_for_a_members_own_walk(self):
        aim = travel.ground_aim(1, -7203.1, -3821.1, 8.6)
        sql, params = travel.aim_only_statements(["Og"], aim)[0]
        self.assertIn("WHERE travel_npc = %s AND name IN (%s)", sql)
        self.assertEqual((aim, travel.NONE, "Og"), params)

    def test_a_ground_aim_too_long_for_the_column_is_refused(self):
        with self.assertRaises(ValueError):
            travel.aim_only_statements(["Og"], "at:1:" + "9" * 40)

    def test_something_that_is_no_target_is_still_refused(self):
        with self.assertRaises(ValueError):
            travel.aim_only_statements(["Og"], "no-such-place")


class EachMembersBankErrandIsJudgedOnItsOwnFacts(unittest.TestCase):
    def steps(self, **kw):
        facts = dict(wanting=(), at_counter={}, outstanding={})
        facts.update(kw)
        return bank.member_errand_steps(NAMES, **facts)

    def test_a_member_with_work_and_no_banker_in_reach_is_aimed(self):
        steps = self.steps(wanting=["Og"])
        self.assertEqual(bank.BANK_ERRAND_AIM, steps["Og"])

    def test_nobody_else_is_aimed_for_that_members_work(self):
        steps = self.steps(wanting=["Og"])
        others = {n: s for n, s in steps.items() if n != "Og"}
        self.assertEqual({bank.BANK_ERRAND_RELEASE}, set(others.values()))

    def test_a_member_at_the_counter_with_work_holds_for_its_rows(self):
        steps = self.steps(wanting=["Og"], at_counter={"Og": True})
        self.assertEqual(bank.BANK_ERRAND_HOLD, steps["Og"])

    def test_unanswered_rows_hold_that_members_errand_only(self):
        steps = self.steps(outstanding={"Ugga": 2})
        self.assertEqual(bank.BANK_ERRAND_HOLD, steps["Ugga"])
        self.assertEqual(bank.BANK_ERRAND_RELEASE, steps["Bork"])

    def test_a_queue_that_cannot_be_read_holds(self):
        steps = self.steps(wanting=["Og"], outstanding={"Og": -1})
        self.assertEqual(bank.BANK_ERRAND_HOLD, steps["Og"])

    def test_one_members_far_walk_never_defers_another(self):
        """The split rule is the family trip's; nobody waits for anybody here."""
        steps = self.steps(wanting=["Og", "Ugga"], at_counter={"Ugga": True})
        self.assertEqual(bank.BANK_ERRAND_AIM, steps["Og"])
        self.assertEqual(bank.BANK_ERRAND_HOLD, steps["Ugga"])


def _learn_rows():
    return [
        learnaim.Row("Grug", leads=True, wanted=(MINING,)),
        learnaim.Row("Og", learn_skill=MINING, wanted=(MINING,)),
        learnaim.Row("Ugga", learn_skill=HERBALISM, wanted=(HERBALISM,)),
        learnaim.Row("Bork", learn_skill=MINING, travel_npc="vendor", wanted=(MINING,)),
    ]


class TheLearnAimActsPerMember(unittest.TestCase):
    def test_every_member_with_an_unwalked_errand_is_aimed(self):
        plan = learnaim.plan(_learn_rows(), individual=True)
        self.assertEqual(("Og", "Ugga"), plan.aims)
        self.assertEqual((), plan.waiting, "nobody waits for the lead")

    def test_a_member_already_walking_somewhere_is_not_aimed(self):
        plan = learnaim.plan(_learn_rows(), individual=True)
        self.assertNotIn("Bork", plan.aims)

    def test_the_write_is_the_empty_column_aim_and_names_only_them(self):
        plan = learnaim.plan(_learn_rows(), individual=True)
        self.assertEqual(
            travel.aim_only_statements(["Og", "Ugga"], learnaim.TRAINER_ROLE),
            learnaim.statements(plan),
        )

    def test_no_statement_can_touch_a_member_it_does_not_name(self):
        plan = learnaim.plan(_learn_rows(), individual=True)
        for sql, _params in learnaim.statements(plan):
            self.assertIn("name", sql.split("WHERE", 1)[1])
            self.assertNotIn("NOT IN", sql)

    def test_the_report_names_every_member_aimed(self):
        said = learnaim.report(learnaim.plan(_learn_rows(), individual=True))
        self.assertIn("individual: aimed Og, Ugga", said)

    def test_a_linked_family_still_waits_for_the_lead(self):
        plan = learnaim.plan(_learn_rows())
        self.assertEqual((), plan.aims)
        self.assertEqual("", plan.aim)
        self.assertEqual(("Og", "Ugga"), plan.waiting)
        self.assertEqual([], learnaim.statements(plan))

    def test_a_linked_familys_leader_keeps_its_guarded_aim(self):
        rows = [learnaim.Row("Grug", learn_skill=MINING, leads=True, wanted=(MINING,))]
        sql, params = learnaim.statements(learnaim.plan(rows))[0]
        self.assertIn("AND learn_skill = %s AND travel_npc = ''", sql)
        self.assertEqual((learnaim.TRAINER_ROLE, "Grug", MINING), params)


# --- the bridge half ----------------------------------------------------------


class _Connection:
    """The four statements a bank place is written and ended with, over a
    world's columns and records, with a rollback that takes them back."""

    def __init__(self, world):
        self.world, self.rowcount, self.before = world, 0, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def begin(self):
        self.before = (dict(self.world.columns), dict(self.world.places))

    def commit(self):
        self.before = None

    def rollback(self):
        self.world.columns, self.world.places = self.before

    def execute(self, sql, params):
        columns, places = self.world.columns, self.world.places
        self.rowcount = 0
        if "SET travel_npc = %s" in sql:
            place, held, name = params
            if columns.get(name, "") == held:
                columns[name], self.rowcount = place, 1
                self.world.member_aims.append(([name], place))
        elif "SET travel_npc = ''" in sql:
            name, place = params
            if columns.get(name, "") == place:
                columns[name], self.rowcount = "", 1
                self.world.released.append((name, place))
        elif sql.startswith("INSERT INTO overseer_bridge_memo"):
            if self.world.record_fails:
                raise bridge.pymysql.err.MySQLError(1205, "lock wait timeout")
            _kind, name, value, since, _expires = params
            places[name] = (json.loads(value), since)
        elif sql.startswith("DELETE FROM overseer_bridge_memo"):
            places.pop(params[1], None)
        else:
            raise AssertionError("an unknown statement: " + sql)


class _World:
    """The reads every pass makes, stubbed, and the writers it reached."""

    def __init__(self, jobs=None, queue_owns=False, in_run=False):
        self.jobs = dict(APART if jobs is None else jobs)
        self.queue_owns = queue_owns
        self.in_run = in_run
        self.member_aims, self.slot_claims, self.released = [], [], []
        self.learn_statements, self.inserted = [], []
        self.asked = []
        # name -> what its travel column holds, and the bridge's own record of
        # the bank places it wrote: name -> (place, since).
        self.columns, self.places = {}, {}
        self.spot = None
        self.town_errand = False
        self.deaths, self.death_reads = [], 0
        self.record_fails = False
        self.banker_reads = 0

    def bridge_self(self):
        this = bridge.Bridge.__new__(bridge.Bridge)
        this._bank_family_movement = {}

        async def mid_run(names):
            self.asked.append("run")
            return self.in_run

        async def claim(claimant, character, aim, **kwargs):
            self.slot_claims.append((claimant, character, aim))
            return True

        async def exit_route(*args):
            return False

        async def settled(names):
            return {}

        this._mid_run = mid_run
        this._claim_town_slot = claim
        this._bank_exit_route = exit_route
        this._settled_positions = settled
        this._cohort_town_slot = lambda cohort=None: None
        this._town_slot = types.SimpleNamespace(learn_waits="")
        return this

    def queue_owns_job(self, family=None, dungeon=False):
        self.asked.append("queue")
        return self.queue_owns

    def aim_members_alone(self, names, target):
        """The empty-column write: a held column is not written."""
        self.member_aims.append((list(names), target))
        landed = [n for n in names if not self.columns.get(n)]
        self.columns.update(dict.fromkeys(landed, target))
        return len(landed)

    def release(self, name, aim):
        """The exact-text hand-back: another text is not touched."""
        self.released.append((name, aim))
        if self.columns.get(name, aim) != aim:
            return False
        self.columns[name] = ""
        return True

    def banker_rows(self, maps):
        self.banker_reads += 1
        return None if self.spot is None else [self.spot]

    def recent_deaths(self, names):
        self.death_reads += 1
        return self.deaths

    def connect(self):
        return _Connection(self)

    def common(self):
        log = types.SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            debug=lambda *a, **k: None,
            exception=lambda *a, **k: None,
        )
        return dict(
            log=log,
            _STANDIN_OUT=frozenset(),
            _family_of=lambda cohort=None: (list(NAMES), "Grug"),
            _individual_family=lambda cohort=None: (
                "Grug" if individual.families() else None
            ),
            _standing_jobs=lambda family=None: dict(self.jobs),
            _queue_owns_job=self.queue_owns_job,
            _aim_members_alone=self.aim_members_alone,
            _economy_aimable=lambda claimant, names: tuple(names),
            _member_death_disc_refusals=lambda names, aim: {},
            _release_trade_errand=self.release,
            _connect=self.connect,
            _fetch_banker_rows=self.banker_rows,
            _fetch_recent_deaths=self.recent_deaths,
            _travel_columns=lambda names: {n: self.columns.get(n, "") for n in names},
            _town_errand_underway=lambda leader: self.town_errand,
            _memo_read=lambda kind: dict(self.places),
        )


def _og_deposit():
    return bank.Move("Og", "deposit", 501, "Rough Stone", 5, "kept in the bank")


def _run_bank(world, counter=(), environ=GRUG, work=True, owed=0, out=()):
    this = world.bridge_self()
    plan = bank.Plan(moves=(_og_deposit(),) if work else ())
    facts = [bankbags.Facts(name=n, worn=(10, 10, 10, 10)) for n in NAMES]
    here = {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0}
    with (
        mock.patch.dict(os.environ, environ),
        mock.patch.multiple(
            bridge,
            _pass_completed=lambda name: True,
            _plan_bank=lambda names: plan,
            _log_changed=lambda *a, **k: None,
            _recent_bank_keys=lambda minutes: set(),
            _fetch_positions=lambda names: {n: here for n in names},
            _fetch_bank_bag_facts=lambda names: list(facts),
            _fetch_town=lambda name: types.SimpleNamespace(banker=name in counter),
            _outstanding_bank_moves=lambda names: owed,
            _current_travel_npc=lambda name: world.columns.get(name, ""),
            _nearest_banker_yards=lambda name: 80.0,
            _insert_bank=lambda move, command: (
                world.inserted.append((move.character, command)) or 1
            ),
            **dict(world.common(), _STANDIN_OUT=frozenset(out)),
        ),
    ):
        asyncio.run(this._bank_once())
    return world


class TheBankPassActsPerMember(unittest.TestCase):
    def test_the_member_with_bank_work_is_aimed_and_the_leader_is_not(self):
        world = _run_bank(_World())
        self.assertEqual([(["Og"], "banker")], world.member_aims)
        self.assertEqual([], world.slot_claims, "the leader walked for Og")

    def test_the_run_and_the_queue_are_asked_before_the_aim_is_written(self):
        world = _run_bank(_World())
        self.assertIn("queue", world.asked)
        self.assertIn("run", world.asked)

    def test_only_a_members_own_banker_errand_is_handed_back(self):
        world = _run_bank(_World())
        self.assertEqual(
            [("Bork", "banker"), ("Grug", "banker"), ("Ugga", "banker")],
            world.released,
        )

    def test_a_member_at_a_banker_has_its_row_written_and_is_not_aimed(self):
        world = _run_bank(_World(), counter=("Og",))
        self.assertEqual([], world.member_aims)
        self.assertEqual(["Og"], [who for who, _command in world.inserted])

    def test_a_linked_family_sends_its_leader_as_on_main(self):
        world = _run_bank(_World(jobs=LINKED))
        self.assertEqual([], world.member_aims)
        self.assertEqual([("bank", "Grug", "banker")], world.slot_claims)

    def test_a_queue_that_owns_the_job_sends_the_leader_as_on_main(self):
        world = _run_bank(_World(queue_owns=True))
        self.assertEqual([], world.member_aims)
        self.assertEqual([("bank", "Grug", "banker")], world.slot_claims)

    def test_a_family_the_setting_does_not_name_is_unchanged(self):
        world = _run_bank(_World(), environ={individual.ENV: ""})
        self.assertEqual([], world.member_aims)
        self.assertEqual([("bank", "Grug", "banker")], world.slot_claims)
        self.assertEqual([], [a for a in world.asked if a == "queue"])


def _spot(yards):
    """A banker `yards` from where every member of `_run_bank` stands."""
    return {
        "map_id": 0,
        "x": float(yards),
        "y": 0.0,
        "z": 61.5,
        "enemy_group": 0,
        "name": "a banker",
    }


FAR = _spot(2600)
FAR_AIM = travel.ground_aim(0, 2600.0, 0.0, 61.5)
OTHER_PLACE = travel.ground_aim(0, 900.0, 40.0, 12.0)


class AFarBankerIsWalkedToAsAPlace(unittest.TestCase):
    """The module walks nobody to the word `banker` from beyond 1,500 yards."""

    def world(self, spot=FAR, column="", own="", age=60.0, **kw):
        world = _World(**kw)
        world.spot = spot
        if column:
            world.columns["Og"] = column
        if own:
            world.places["Og"] = (own, time.time() - age)
        return world

    def handed_back(self, world):
        return [aim for name, aim in world.released if name == "Og"]

    def test_beyond_the_limit_the_member_is_aimed_at_the_bankers_place(self):
        world = _run_bank(self.world())
        self.assertEqual([(["Og"], FAR_AIM)], world.member_aims)
        self.assertEqual(FAR_AIM, world.places["Og"][0], "nobody could hand it back")

    def test_at_the_limit_the_word_is_kept_and_a_yard_further_it_is_not(self):
        for yards, aim in (
            (1500, "banker"),
            (1501, travel.ground_aim(0, 1501.0, 0.0, 61.5)),
        ):
            with self.subTest(yards=yards):
                world = _run_bank(self.world(spot=_spot(yards)))
                self.assertEqual([(["Og"], aim)], world.member_aims)

    def test_a_word_left_in_the_column_does_not_keep_the_place_out(self):
        world = _run_bank(self.world(column="banker"))
        self.assertEqual(["banker"], self.handed_back(world))
        self.assertEqual(FAR_AIM, world.columns["Og"])

    def test_a_word_over_an_old_record_is_cleared_in_the_same_pass(self):
        world = _run_bank(self.world(column="banker", own=OTHER_PLACE))
        self.assertEqual(FAR_AIM, world.columns["Og"])
        self.assertEqual(FAR_AIM, world.places["Og"][0])

    def test_a_walk_under_way_is_left_alone(self):
        world = _run_bank(self.world(column=FAR_AIM, own=FAR_AIM))
        self.assertEqual([], self.handed_back(world))
        self.assertEqual([], world.member_aims)
        self.assertEqual(FAR_AIM, world.columns["Og"])

    def test_within_the_limit_its_place_gives_way_to_the_word(self):
        """The word ends at the counter and holds the member there."""
        world = _run_bank(self.world(spot=_spot(700), column=FAR_AIM, own=FAR_AIM))
        self.assertEqual([FAR_AIM], self.handed_back(world))
        self.assertEqual("banker", world.columns["Og"])
        self.assertNotIn("Og", world.places)

    def test_a_place_left_in_the_column_is_taken_back(self):
        """The module lets go of a walk and leaves the text; the next pass asks
        again, so the module sees the column empty in between."""
        age = bank.MEMBER_WALK_SECONDS + 1
        world = _run_bank(self.world(column=FAR_AIM, own=FAR_AIM, age=age))
        self.assertEqual([FAR_AIM], self.handed_back(world))
        self.assertEqual("", world.columns["Og"])
        self.assertEqual([], world.member_aims)
        world = _run_bank(world)
        self.assertEqual(FAR_AIM, world.columns["Og"])

    def test_at_the_banker_the_place_gives_way_and_the_row_is_written(self):
        """A place ends without a hold; the word is what keeps the member there."""
        world = _run_bank(
            self.world(spot=_spot(4), column=FAR_AIM, own=FAR_AIM), counter=("Og",)
        )
        self.assertEqual("banker", world.columns["Og"])
        self.assertNotIn("Og", world.places)
        self.assertEqual(["Og"], [who for who, _command in world.inserted])

    def test_an_unanswered_row_does_not_keep_a_walk_that_is_over(self):
        near = self.world(spot=_spot(700), column=FAR_AIM, own=FAR_AIM)
        self.assertEqual("banker", _run_bank(near, owed=1).columns["Og"])
        late = self.world(column=FAR_AIM, own=FAR_AIM, age=bank.MEMBER_WALK_SECONDS + 1)
        self.assertEqual("", _run_bank(late, owed=-1).columns["Og"])

    def test_an_unread_banker_table_leaves_a_walk_alone(self):
        world = _run_bank(self.world(spot=None, column=FAR_AIM, own=FAR_AIM))
        self.assertEqual(FAR_AIM, world.columns["Og"])

    def test_a_member_that_sits_out_gives_its_place_back(self):
        world = _run_bank(self.world(column=FAR_AIM, own=FAR_AIM), out=("Og",))
        self.assertEqual("", world.columns["Og"])
        self.assertNotIn("Og", world.places)

    def test_a_record_that_cannot_be_written_takes_the_aim_back(self):
        """Nobody would own the place, so nobody could end the walk."""
        world = self.world()
        world.record_fails = True
        with self.assertRaises(bridge.pymysql.err.MySQLError):
            _run_bank(world)
        self.assertEqual("", world.columns.get("Og", ""))
        self.assertEqual({}, world.places)

    def test_the_town_errands_word_is_not_released(self):
        """The family's town errand aims its leader at `banker` too."""
        world = self.world()
        world.town_errand = True
        world.columns["Grug"] = "banker"
        _run_bank(world)
        self.assertEqual("banker", world.columns["Grug"])
        self.assertNotIn("Grug", [name for name, _aim in world.released])

    def test_the_bankers_are_read_once_for_the_family(self):
        world = self.world(column=FAR_AIM, own=FAR_AIM)
        world.columns["Ugga"] = FAR_AIM
        world.places["Ugga"] = (FAR_AIM, time.time() - 60.0)
        self.assertEqual(1, _run_bank(world).banker_reads)

    def test_two_deaths_near_the_road_stop_a_new_start(self):
        """Whoever killed them, and for a family whose standing aims the vendor
        pass does not judge."""

        def died(x, y):
            return {"map_id": 0, "x": x, "y": y, "killer_name": "a hostile"}

        for deaths, sent in (
            ([died(900.0, 100.0), died(1400.0, -200.0)], False),
            ([died(900.0, 100.0)], True),
            ([died(900.0, 900.0), died(1400.0, -900.0)], True),
            (None, True),
        ):
            with self.subTest(deaths=deaths):
                world = self.world()
                world.deaths = deaths
                _run_bank(world)
                self.assertEqual(FAR_AIM if sent else "", world.columns.get("Og", ""))
                self.assertEqual(sent, "Og" in world.places)
                self.assertEqual(1, world.death_reads)

    def test_the_deaths_are_read_only_before_a_far_walk(self):
        for world in (
            self.world(spot=_spot(700)),
            self.world(column=FAR_AIM, own=FAR_AIM),
        ):
            self.assertEqual(0, _run_bank(world).death_reads)

    def test_a_banker_of_the_other_side_is_passed_over(self):
        here = {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0, "race": 2}
        theirs = dict(_spot(1700), enemy_group=bridge.situation.HORDE_MASK)
        with mock.patch.object(
            bridge, "_fetch_banker_rows", lambda maps: [theirs, FAR]
        ):
            places = bridge._far_banker_places(["Og"], {"Og": here})
        self.assertEqual({"Og": FAR_AIM}, places)

    def test_a_member_with_no_bank_work_left_gives_its_place_back(self):
        world = _World()
        world.spot = FAR
        world.columns["Ugga"] = FAR_AIM
        world.places["Ugga"] = (FAR_AIM, time.time() - 60.0)
        _run_bank(world, work=False)
        self.assertEqual("", world.columns["Ugga"])
        self.assertNotIn("Ugga", world.places)

    def test_a_place_the_pass_did_not_write_is_never_touched(self):
        """Another pass's place, even at the banker's own spot, stays."""
        for column in (OTHER_PLACE, FAR_AIM):
            with self.subTest(column=column):
                world = _run_bank(self.world(column=column))
                self.assertEqual(column, world.columns["Og"])
                self.assertNotIn(column, self.handed_back(world))
                self.assertNotIn("Og", world.places)

    def test_a_newer_aim_over_its_own_place_stays_and_the_record_goes(self):
        world = _run_bank(self.world(column=OTHER_PLACE, own=FAR_AIM))
        self.assertEqual(OTHER_PLACE, world.columns["Og"])
        self.assertNotIn("Og", world.places)

    def test_a_family_linked_again_on_the_way_gives_the_place_back(self):
        for why, kw in (
            ("a dungeon job", {"jobs": LINKED}),
            ("the campaign queue", {"queue_owns": True}),
            ("a run", {"in_run": True}),
        ):
            with self.subTest(why=why):
                world = _run_bank(self.world(column=FAR_AIM, own=FAR_AIM, **kw))
                self.assertEqual("", world.columns["Og"])
                self.assertNotIn("Og", world.places)
                self.assertEqual([], world.member_aims)

    def test_a_linked_family_loses_no_place_the_pass_did_not_write(self):
        world = _run_bank(self.world(column=OTHER_PLACE, own=FAR_AIM, jobs=LINKED))
        self.assertEqual(OTHER_PLACE, world.columns["Og"])

    def test_no_banker_read_keeps_the_word_as_before(self):
        world = _run_bank(self.world(spot=None))
        self.assertEqual([(["Og"], "banker")], world.member_aims)


class TheVendorSweepLetsAFarBankWalkGoOn(unittest.TestCase):
    """The vendor pass gives back every place a member who does not lead holds,
    each 5 minutes; a far walk took 6 to 10 (dev realm, 2026-12-18 to 12-22)."""

    def sweep(self, own=FAR_AIM, age=60.0, run_doors=False, **kw):
        world = _World(**kw)
        world.columns = {"Og": FAR_AIM, "Ugga": OTHER_PLACE}
        if own:
            world.places["Og"] = (own, time.time() - age)
        this = world.bridge_self()

        async def none_deadly(names):
            return 0

        this._release_deadly_standing_aims = none_deadly
        # Both places have stood long enough to be swept (#4736).
        stood = time.monotonic() - bridge.townslot.STALE_AIM_SECONDS
        this._stranded_aims_seen = {
            "Grug": {name: (aim, stood) for name, aim in world.columns.items()}
        }
        this._claims = types.SimpleNamespace(
            stranded_nonleader_aims=bridge.townslot.stranded_nonleader_aims,
            stranded_aims_far_from_doors=lambda aims, leader, **kw: ("Og", "Ugga"),
        )
        with (
            mock.patch.dict(os.environ, GRUG),
            mock.patch.multiple(
                bridge,
                _standing_travel_aims=lambda: dict(world.columns),
                _raid_door_walk=lambda leader, aim: False,
                _active_dungeon_run=lambda names: {"map_id": 36},
                _dungeon_doors=lambda map_id: ["a door"],
                **world.common(),
            ),
        ):
            asyncio.run(
                this._release_stranded_ground_errands(
                    list(NAMES), "Grug", run_doors=run_doors
                )
            )
        return world.columns

    def test_the_walk_goes_on_and_any_other_place_is_still_given_back(self):
        self.assertEqual({"Og": FAR_AIM, "Ugga": ""}, self.sweep())

    def test_a_place_that_is_not_its_own_or_is_too_old_is_given_back(self):
        for kw in (
            {"own": ""},
            {"own": OTHER_PLACE},
            {"age": bank.MEMBER_WALK_SECONDS + 1},
        ):
            with self.subTest(**kw):
                self.assertEqual("", self.sweep(**kw)["Og"])

    def test_a_linked_family_and_a_run_keep_the_sweep_as_it_was(self):
        for kw in ({"jobs": LINKED}, {"queue_owns": True}, {"run_doors": True}):
            with self.subTest(**kw):
                self.assertEqual("", self.sweep(**kw)["Og"])


BOX = {"map_id": 1, "x": 100.0, "y": 0.0, "z": 5.0, "d2": 0.0}
BOX_AIM = travel.ground_aim(1, 100.0, 0.0, 5.0)


def _run_mail(world, standing=None, environ=GRUG):
    this = world.bridge_self()
    far = {"map_id": 1, "pos_x": 900.0, "pos_y": 0.0, "pos_z": 5.0}
    standing = standing or {}
    takes = (
        mailrun.Take("Og", mailrun.TAKE_MONEY, 7, 0, "copper waiting"),
        mailrun.Take("Ugga", mailrun.TAKE_MONEY, 8, 0, "copper waiting"),
    )
    with (
        mock.patch.dict(os.environ, environ),
        mock.patch.object(
            bridge.mailrun, "letters_from_rows", lambda rows, names: ["a letter"]
        ),
        mock.patch.object(
            bridge.mailrun, "plan", lambda *a, **k: mailrun.Plan(takes=takes)
        ),
        mock.patch.object(bridge.mailrun, "gear_waiting", lambda letters: {}),
        mock.patch.multiple(
            bridge,
            _fetch_mail=lambda names: [],
            _recent_mail_keys=lambda minutes: set(),
            _fetch_free_slots=lambda names: {},
            _fetch_positions=lambda names: {n: standing.get(n, far) for n in names},
            _nearest_mailbox=lambda name, skip=None: dict(BOX),
            _mail_range_refusals=lambda names, minutes: set(),
            _dues_fund_tab=lambda names: False,
            _insert_mail=lambda take, command: (
                world.inserted.append((take.character, command)) or 1
            ),
            **world.common(),
        ),
    ):
        asyncio.run(this._mail_once())
    return world


class TheMailPassActsPerMember(unittest.TestCase):
    def test_each_taker_is_aimed_at_its_own_mailbox(self):
        world = _run_mail(_World())
        self.assertEqual([(["Og"], BOX_AIM), (["Ugga"], BOX_AIM)], world.member_aims)
        self.assertEqual([], world.slot_claims, "the leader walked for them")

    def test_a_taker_already_at_a_mailbox_is_not_aimed(self):
        at_box = {"map_id": 1, "pos_x": 100.0, "pos_y": 0.0, "pos_z": 5.0}
        world = _run_mail(_World(), standing={"Og": at_box})
        self.assertEqual([(["Ugga"], BOX_AIM)], world.member_aims)

    def test_a_linked_family_sends_its_leader_as_on_main(self):
        world = _run_mail(_World(jobs=LINKED))
        self.assertEqual([], world.member_aims)
        self.assertEqual([("mail", "Grug", BOX_AIM)], world.slot_claims)

    def test_a_queue_that_owns_the_job_sends_the_leader_as_on_main(self):
        world = _run_mail(_World(queue_owns=True))
        self.assertEqual([], world.member_aims)
        self.assertEqual([("mail", "Grug", BOX_AIM)], world.slot_claims)


def _run_learn(world, environ=GRUG):
    this = world.bridge_self()
    with (
        mock.patch.dict(os.environ, environ),
        mock.patch.multiple(
            bridge,
            _learn_aim_rows=_learn_rows,
            _run_learn_aim_plan=lambda statements: (
                world.learn_statements.append(list(statements)) or len(statements)
            ),
            **world.common(),
        ),
    ):
        asyncio.run(this._reconcile_learn_aims())
    return world


class TheLearnTripActsPerMember(unittest.TestCase):
    def test_every_member_with_an_unwalked_errand_is_aimed(self):
        world = _run_learn(_World())
        self.assertEqual(
            [travel.aim_only_statements(["Og", "Ugga"], learnaim.TRAINER_ROLE)],
            world.learn_statements,
        )

    def test_a_linked_family_aims_nobody_but_its_leader(self):
        world = _run_learn(_World(jobs=LINKED))
        self.assertEqual([[]], world.learn_statements)

    def test_a_run_in_progress_aims_nobody_but_its_leader(self):
        world = _run_learn(_World(in_run=True))
        self.assertEqual([[]], world.learn_statements)

    def test_a_family_the_setting_does_not_name_is_unchanged(self):
        world = _run_learn(_World(), environ={individual.ENV: ""})
        self.assertEqual([[]], world.learn_statements)


if __name__ == "__main__":
    unittest.main()
