"""Who a guild mage carries to the raid's continent, and in what order (#4748).

The planner is pure: facts in, one action out. These tests name the refusals
the ticket requires (no spell, no rune, too low, not free, not a cap seat, or
already on the raid's continent), the click order (a passenger leads and the
mage goes last), and the recovery when a step fails or the party comes apart.
Names here are invented.
"""

import unittest

import raidferry


GUILD = "Redguild"
NOW = 10_000.0
MEETING = 424242
WALK = 20_000


def person(name, **kw):
    base = dict(
        guild=GUILD,
        faction="horde",
        race=2,
        class_id=1,
        level=60,
        map_id=1,
        raid_map=0,
        online=True,
        alive=True,
        in_combat=False,
        grouped=False,
        follows=False,
        on_roster=False,
        family_campaign=False,
        spells=(),
        portal_runes=0,
        teleport_runes=0,
        role="dps",
        yards_from_meeting=40.0,
        busy=False,
    )
    base.update(kw)
    return raidferry.Seat(name=name, **base)


def mage(name="Mageo", **kw):
    base = dict(
        class_id=8,
        level=40,
        raid_map=None,
        spells=(11418, 3563),
        portal_runes=1,
        teleport_runes=1,
        yards_from_meeting=15.0,
        role="dps",
    )
    base.update(kw)
    return person(name, **base)


def facts(seats, **kw):
    base = dict(
        guild=GUILD,
        faction="horde",
        now=NOW,
        meeting_guid=MEETING,
        walk_cap=WALK,
        running=False,
        failed_at=None,
        taken=(),
    )
    base.update(kw)
    return raidferry.Facts(seats=tuple(seats), **base)


def party():
    """A portal mage and two seats on Kalimdor whose raid is on the east."""
    return [
        mage(),
        person("Pax", role="healer", yards_from_meeting=30.0),
        person("Bev", role="dps", yards_from_meeting=50.0),
    ]


class ThePlannerRefusesAMageWhoCannotOpenThePortal(unittest.TestCase):
    def test_no_portal_spell_never_starts(self):
        action = raidferry.plan(
            facts(
                [mage(spells=(3563,), portal_runes=0, teleport_runes=0), person("Pax")]
            )
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.walks, ())
        self.assertIn("has not learned Portal: Undercity", action.why)

    def test_no_rune_of_portals_never_starts(self):
        action = raidferry.plan(
            facts(
                [
                    mage(portal_runes=0, teleport_runes=0),
                    person("Pax"),
                ]
            )
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.walks, ())
        self.assertIn("no rune of portals", action.why)

    def test_below_portal_level_never_starts(self):
        action = raidferry.plan(facts([mage(level=39), person("Pax")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.walks, ())
        self.assertIn("below the level", action.why)

    def test_a_mage_who_is_not_free_never_starts(self):
        flags = (
            ("offline", {"online": False}, "is offline"),
            ("dead", {"alive": False}, "is dead"),
            ("in combat", {"in_combat": True}, "is in combat"),
            ("grouped", {"grouped": True}, "already in a group"),
            ("following", {"follows": True}, "is following"),
            ("busy", {"busy": True}, "already held"),
            ("family campaign", {"family_campaign": True}, "family campaign"),
        )
        for label, kw, phrase in flags:
            with self.subTest(label=label):
                action = raidferry.plan(facts([mage(**kw), person("Pax")]))
                self.assertEqual(action.word, raidferry.NONE, label)
                self.assertEqual(action.walks, ())
                self.assertIn(phrase, action.why)

    def test_the_reason_names_the_mage_that_could_open_it_but_for_a_hold(self):
        bare = mage("Ada", portal_runes=0, teleport_runes=0)
        held = mage("Mageo", busy=True)
        action = raidferry.plan(facts([bare, held, person("Pax"), person("Bev")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.why, "Mageo: the character is already held")

    def test_an_alliance_race_is_not_a_horde_portal_mage(self):
        action = raidferry.plan(facts([mage(race=1), person("Pax")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("race cannot learn", action.why)

    def test_a_faction_without_a_route_has_no_ferry(self):
        action = raidferry.plan(facts(party(), faction="neutral"))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("no portal route", action.why)

    def test_only_a_far_walk_that_got_nowhere_is_stranded(self):
        def answer(start=2442.0, now=2438.0, outcome="stalled"):
            return {"outcome": outcome, "start_yards": start, "yards_now": now}

        self.assertTrue(raidferry.stranded(answer()))
        self.assertTrue(raidferry.stranded(answer(now=2600.0)))
        for said in (
            answer(now=2300.0),
            answer(start=300.0, now=299.0),
            answer(outcome="died"),
            {"outcome": "stalled", "start_yards": 2442.0},
            None,
        ):
            self.assertFalse(raidferry.stranded(said), said)

    def test_an_alliance_guild_casts_its_own_portal(self):
        lumo = mage("Lumo", race=1, spells=(10059, 3561))
        seats = [lumo, person("Tib", race=3), person("Wen", race=4)]
        action = raidferry.plan(facts(seats, faction="alliance"))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertFalse(action.hop)
        run = raidferry.gathered(raidferry.begin(action), set(action.hold), {})
        run = raidferry.feed(run, {"Tib": {"formed": True}})
        self.assertEqual(raidferry.next_rows(run), (("Lumo", "cast", "10059"),))

    def test_an_alliance_mage_left_alone_teleports_to_stormwind(self):
        lumo = mage("Lumo", race=1, level=60, raid_map=0, spells=(10059, 3561))
        run = raidferry.begin(raidferry.plan(facts([lumo], faction="alliance")))
        self.assertEqual(raidferry.next_rows(run), (("Lumo", "cast", "3561"),))


class ThePlannerCarriesOnlyCapSeatsOffTheRaidContinent(unittest.TestCase):
    def test_below_the_cap_is_not_a_passenger_even_with_a_raid_map(self):
        action = raidferry.plan(facts([mage(), person("Pax", level=59, raid_map=0)]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("below the cap", action.why)

    def test_no_raid_continent_is_not_a_passenger_even_at_the_cap(self):
        action = raidferry.plan(facts([mage(), person("Pax", level=60, raid_map=None)]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("is not a raid seat", action.why)

    def test_a_seat_already_on_the_raid_continent_is_not_carried(self):
        action = raidferry.plan(facts([mage(), person("Pax", map_id=0, raid_map=0)]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("already stands on the raid's continent", action.why)

    def test_a_kalimdor_raid_cannot_be_helped_by_this_portal(self):
        action = raidferry.plan(facts([mage(), person("Pax", map_id=1, raid_map=1)]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("cannot be helped by Portal: Undercity", action.why)

    def test_a_seat_off_kalimdor_is_not_carried(self):
        action = raidferry.plan(facts([mage(), person("Pax", map_id=409, raid_map=0)]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("off Kalimdor", action.why)

    def test_nobody_on_the_roster_may_lead(self):
        action = raidferry.plan(
            facts(
                [mage(), person("Pax", on_roster=True), person("Bev", on_roster=True)]
            )
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("nobody may lead", action.why)

    def test_a_roster_seat_may_still_ride_when_someone_else_leads(self):
        zed = person("Zed", role="healer", on_roster=True)
        action = raidferry.plan(facts([mage(), person("Pax"), zed]))
        self.assertEqual(action.passengers, ("Pax", "Zed"))
        self.assertEqual(action.roster, ("Zed",))

    def test_one_seat_alone_is_not_worth_a_portal(self):
        action = raidferry.plan(facts([mage(), person("Pax")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("one seat alone", action.why)


class OneFerryAtATime(unittest.TestCase):
    def test_a_guild_with_a_ferry_already_running_starts_none(self):
        action = raidferry.plan(facts(party(), running=True))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.walks, ())
        self.assertIn("a ferry already runs", action.why)

    def test_a_failure_waits_thirty_minutes_and_a_later_pass_may_go(self):
        refused = raidferry.plan(facts(party(), failed_at=NOW - 29 * 60))
        self.assertEqual(refused.word, raidferry.NONE)
        self.assertIn("the last ferry failed", refused.why)
        allowed = raidferry.plan(facts(party(), failed_at=NOW - 31 * 60))
        self.assertEqual(allowed.word, raidferry.FERRY)
        fresh = raidferry.plan(facts(party(), failed_at=None))
        self.assertEqual(fresh.word, raidferry.FERRY)

    def test_the_switch_is_on_unless_it_is_turned_off(self):
        self.assertTrue(raidferry.enabled({}))
        self.assertTrue(raidferry.enabled({raidferry.ENV_SWITCH: "1"}))
        for raw in ("0", "off", "false", "no", "OFF", "False"):
            self.assertFalse(raidferry.enabled({raidferry.ENV_SWITCH: raw}))


class WhoRidesAndInWhatOrder(unittest.TestCase):
    def test_everybody_walks_to_the_inn_that_was_read(self):
        action = raidferry.plan(facts(party()))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.passengers, ("Pax", "Bev"))
        self.assertFalse(action.mage_crosses)
        self.assertEqual([name for name, _ in action.walks], ["Pax", "Bev", "Mageo"])
        for _name, command in action.walks:
            self.assertTrue(command.startswith("walk-to-spawn creature:424242 "))
            self.assertIn("stay:", command)
        self.assertEqual(set(action.hold), {"Pax", "Bev", "Mageo"})

    def test_only_a_long_walk_asks_for_a_far_walk_turn(self):
        far = person("Fay", yards_from_meeting=4000.0)
        walks = dict(raidferry.plan(facts([*party(), far])).walks)
        self.assertNotIn("max:", walks["Pax"])
        self.assertIn("max:20000", walks["Fay"])

    def test_a_far_mage_teleports_to_the_city_and_keeps_a_rune(self):
        riders = party()[1:]
        far = dict(spells=(11418, 3567), yards_from_meeting=8000.0)
        action = raidferry.plan(facts([mage(teleport_runes=2, **far), *riders]))
        self.assertTrue(action.hop)
        self.assertNotIn("max:", dict(action.walks)["Mageo"])
        last_rune = raidferry.plan(facts([mage(teleport_runes=1, **far), *riders]))
        self.assertFalse(last_rune.hop)
        self.assertIn("max:20000", dict(last_rune.walks)["Mageo"])

    def test_a_mage_who_holds_a_seat_crosses_too(self):
        seated = mage(level=60, raid_map=0, yards_from_meeting=12.0)
        action = raidferry.plan(facts([seated, person("Pax")]))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertTrue(action.mage_crosses)
        self.assertEqual(action.passengers, ("Pax",))

    def test_a_near_mage_and_a_seat_mage_are_equal_and_closer_wins(self):
        action = raidferry.plan(
            facts(
                [
                    mage("Nera", yards_from_meeting=10.0),
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=400.0),
                    person("Pax"),
                    person("Bev"),
                ]
            )
        )
        self.assertEqual(action.mage, "Nera")

    def test_at_equal_yards_the_seat_holder_casts(self):
        action = raidferry.plan(
            facts(
                [
                    mage("Nera", yards_from_meeting=50.0),
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=50.0),
                    person("Pax"),
                    person("Bev"),
                ]
            )
        )
        self.assertEqual(action.mage, "Sela")

    def test_a_seat_mage_beats_a_mage_with_neither_bonus(self):
        action = raidferry.plan(
            facts(
                [
                    mage("Luma", yards_from_meeting=700.0),
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=800.0),
                    person("Pax"),
                    person("Bev"),
                ]
            )
        )
        self.assertEqual(action.mage, "Sela")

    def test_a_healer_at_equal_yards_takes_a_seat_and_the_last_name_drops(self):
        riders = [
            person(name, yards_from_meeting=25.0)
            for name in ("Ava", "Bea", "Cal", "Dee", "Eve")
        ]
        riders.append(person("Zed", role="healer", yards_from_meeting=25.0))
        action = raidferry.plan(facts([mage(), *riders]))
        self.assertEqual(action.passengers, ("Zed", "Ava", "Bea", "Cal"))
        self.assertNotIn("Eve", action.passengers)
        self.assertNotIn("Dee", action.passengers)

    def test_a_closer_seat_beats_a_far_healer(self):
        action = raidferry.plan(
            facts(
                [
                    mage(),
                    person("Yara", role="healer", yards_from_meeting=400.0),
                    person("Nix", role="dps", yards_from_meeting=10.0),
                ]
            )
        )
        self.assertEqual(action.passengers[0], "Nix")
        self.assertIn("Yara", action.passengers)

    def test_the_meeting_place_must_have_been_read(self):
        action = raidferry.plan(facts(party(), meeting_guid=None))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("the meeting place was not read", action.why)


class ALoneMageTeleportsWhenNobodyCanRide(unittest.TestCase):
    def test_a_seat_mage_with_nobody_to_carry_teleports(self):
        action = raidferry.plan(facts([mage(level=60, raid_map=0)]))
        self.assertEqual(action.word, raidferry.TELEPORT)
        self.assertEqual(action.hold, ("Mageo",))
        run = raidferry.begin(action)
        self.assertEqual(raidferry.next_rows(run), (("Mageo", "cast", "3563"),))
        moved = {"Mageo": {"status": "applied", "outcome": "moved"}}
        run = raidferry.feed(run, moved)
        self.assertEqual(run.ending.crossed, ("Mageo",))
        self.assertFalse(run.ending.failed)
        self.assertFalse(run.ending.disband)

    def test_a_refused_teleport_carried_nobody(self):
        run = raidferry.begin(raidferry.plan(facts([mage(level=60, raid_map=0)])))
        why = "the character is missing a reagent for that spell"
        run = raidferry.feed(run, {"Mageo": {"status": "error", "detail": why}})
        self.assertTrue(run.ending.failed)
        self.assertIn(why, run.ending.log)

    def test_a_teleport_refused_for_the_moment_is_asked_again_and_bounded(self):
        moving = {"Mageo": {"status": "error", "detail": "character is moving"}}
        run = raidferry.begin(raidferry.plan(facts([mage(level=60, raid_map=0)])))
        for _ in range(raidferry.MAX_CASTS - 1):
            run = raidferry.feed(run, moving)
            self.assertFalse(run.done)
            self.assertEqual(run.pause, raidferry.RETRY_SECONDS)
            self.assertEqual(
                raidferry.next_rows(run),
                (("Mageo", "cast", str(3563)),),
            )
        run = raidferry.feed(run, moving)
        self.assertTrue(run.ending.failed)
        self.assertIn("character is moving", run.ending.log)

    def test_a_portal_mage_stays_for_a_seat_that_is_busy_this_minute(self):
        seats = [mage(level=60, raid_map=0), person("Pax", busy=True)]
        self.assertEqual(raidferry.plan(facts(seats)).word, raidferry.NONE)

    def test_a_mage_without_the_portal_teleports_past_waiting_seats(self):
        alone = mage(spells=(3563,), portal_runes=0, level=60, raid_map=0)
        action = raidferry.plan(facts([alone, person("Pax")]))
        self.assertEqual(action.word, raidferry.TELEPORT)
        self.assertEqual(action.hold, ("Mageo",))

    def test_a_seat_mage_without_a_teleport_rune_does_not_go_alone(self):
        action = raidferry.plan(
            facts([mage(level=60, raid_map=0, portal_runes=0, teleport_runes=0)])
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("rune", action.why)

    def test_the_closer_of_two_seat_mages_carries_the_other(self):
        sela = mage("Sela", level=60, raid_map=0, yards_from_meeting=400.0)
        nera = mage("Nera", level=60, raid_map=0, yards_from_meeting=10.0)
        action = raidferry.plan(facts([sela, nera]))
        self.assertEqual((action.mage, action.passengers), ("Nera", ("Sela",)))


class Realm:
    """The worldserver's own rules of a portal and a party, for driving a run.

    A follower may not click while the party's leader stands on this map, a
    portal serves its caster and the caster's party only, and `breaks` is how
    many crossings of a leader the party poll catches between two maps.
    """

    def __init__(self, breaks=0, lasts=99, fights=0):
        self.breaks, self.lasts, self.fights = breaks, lasts, fights
        self.party, self.leader, self.portal = set(), "", 0
        self.away, self.rows = set(), []

    def answer(self, rows):
        self.rows.append(rows)
        return {row[0]: self._one(*row) for row in rows}

    def _one(self, name, kind, command):
        if kind == "guild":
            if self.fights:
                self.fights -= 1
                return {"formed": False, "why": "the leader is in combat"}
            self.leader = name
            self.party = {name, *command.split()[1:]}
            return {"formed": True}
        if kind == "cast":
            self.portal = self.lasts
            return {"status": "applied", "outcome": "made"}
        return self._click(name)

    def _click(self, name):
        if self.portal <= 0:
            return {"status": "error", "detail": raidferry.NO_PORTAL}
        if name != "Mageo" and name not in self.party:
            return {"status": "error", "detail": raidferry.NOT_IN_PARTY}
        if name in self.party - {self.leader} and self.leader not in self.away:
            why = "the party leader crosses first"
            return {"status": "error", "detail": why}
        self.portal -= 1
        self.away.add(name)
        if name == self.leader and self.breaks:
            self.breaks -= 1
            self.party = set()
        return {"status": "applied", "detail": ""}


def drive(action, realm, arrived=None, missed=None):
    run = raidferry.begin(action)
    here = {name for name, _ in action.walks} if arrived is None else arrived
    run = raidferry.gathered(run, here, missed or {})
    for _ in range(40):
        if run.done:
            return run.ending
        run = raidferry.feed(run, realm.answer(raidferry.next_rows(run)))
    raise AssertionError("the ferry did not end")


class ARunCarriesWhoItCan(unittest.TestCase):
    def full(self, **kw):
        riders = [person(name) for name in ("Ava", "Bea", "Cal", "Dee")]
        return raidferry.plan(facts([mage(level=60, raid_map=0, **kw), *riders]))

    def test_the_leader_goes_first_and_the_rest_click_at_once(self):
        realm = Realm()
        ending = drive(self.full(), realm)
        self.assertEqual(ending.crossed, ("Ava", "Bea", "Cal", "Dee", "Mageo"))
        self.assertEqual(ending.missed, ())
        self.assertFalse(ending.failed)
        clicks = [
            [row[0] for row in rows] for rows in realm.rows if rows[0][1] == "quest"
        ]
        self.assertEqual(clicks, [["Ava"], ["Bea", "Cal", "Dee"], ["Mageo"]])

    def test_a_mage_without_a_seat_stays(self):
        ending = drive(raidferry.plan(facts(party())), Realm())
        self.assertEqual(ending.crossed, ("Pax", "Bev"))
        self.assertEqual(ending.missed, ())

    def test_a_party_the_poll_ended_is_formed_again(self):
        realm = Realm(breaks=2)
        ending = drive(self.full(), realm)
        self.assertEqual(len(ending.crossed), 5)
        ups = [rows[0][0] for rows in realm.rows if rows[0][1] == "guild"]
        self.assertEqual(ups, ["Ava", "Bea", "Cal"])

    def test_a_portal_that_closed_is_opened_again_with_a_second_rune(self):
        ending = drive(self.full(portal_runes=2), Realm(lasts=3))
        self.assertEqual(len(ending.crossed), 5)

    def test_no_portal_is_opened_without_a_rune(self):
        realm = Realm(lasts=3)
        ending = drive(self.full(portal_runes=1), realm)
        self.assertEqual(ending.crossed, ("Ava", "Bea", "Cal"))
        self.assertEqual([one[0] for one in ending.missed], ["Dee", "Mageo"])
        self.assertIn(raidferry.NO_PORTAL, ending.log)
        self.assertFalse(ending.failed)
        self.assertEqual(sum(1 for rows in realm.rows if rows[0][1] == "cast"), 1)

    def test_who_did_not_arrive_is_left_out(self):
        here = {"Bea", "Cal", "Mageo"}
        ending = drive(self.full(), Realm(), here, {"Ava": "character is dead"})
        self.assertEqual(ending.crossed, ("Bea", "Cal", "Mageo"))
        self.assertEqual(
            ending.missed, (("Ava", "character is dead"), ("Dee", "still on the way"))
        )

    def test_no_mage_no_ferry(self):
        ending = drive(self.full(), Realm(), {"Ava", "Bea"}, {"Mageo": "it is dead"})
        self.assertTrue(ending.failed)
        self.assertFalse(ending.disband)
        self.assertIn("it is dead", ending.log)

    def test_a_fight_is_waited_out_and_bounded(self):
        self.assertEqual(len(drive(self.full(), Realm(fights=2)).crossed), 5)
        ending = drive(self.full(), Realm(fights=99))
        self.assertTrue(ending.failed)
        self.assertIn("in combat", ending.log)

    def test_a_helper_the_invite_refuses_is_left_out(self):
        run = raidferry.gathered(
            raidferry.begin(self.full()), {"Ava", "Bea", "Cal", "Dee", "Mageo"}, {}
        )
        why = "'Cal': a helper is more than 100 yards from the leader"
        run = raidferry.feed(
            run, {"Ava": {"formed": False, "why": why, "helper": "Cal"}}
        )
        self.assertEqual(run.waiting, ("Ava", "Bea", "Dee"))
        self.assertEqual(run.phase, raidferry.FORM)

    def test_a_click_never_answered_ends_the_ferry(self):
        run = raidferry.gathered(
            raidferry.begin(self.full()), set(self.full().hold), {}
        )
        for _ in range(40):
            if run.done:
                break
            first = raidferry.next_rows(run)[0]
            good = {"formed": True, "status": "applied", "outcome": "made"}
            run = raidferry.feed(run, {} if first[1] == "quest" else {first[0]: good})
        self.assertTrue(run.ending.failed)
        self.assertTrue(run.ending.disband)

    def test_a_party_may_leave_with_a_leader_the_mage_and_two_who_cross(self):
        plan = raidferry.plan(facts([*party(), person("Zed", on_roster=True)]))
        self.assertTrue(raidferry.may_leave(plan, {"Mageo", "Pax", "Zed"}))
        self.assertFalse(raidferry.may_leave(plan, {"Mageo", "Pax"}))
        self.assertFalse(raidferry.may_leave(plan, {"Mageo", "Zed"}))
        self.assertFalse(raidferry.may_leave(plan, {"Pax", "Bev", "Zed"}))


class CampaignJobsThatArmAPartyGate(unittest.TestCase):
    def test_a_dungeon_or_a_town_run_is_armed_and_farm_is_not(self):
        self.assertTrue(raidferry.campaign_armed("dungeon"))
        self.assertTrue(raidferry.campaign_armed("dungeon:deadmines"))
        self.assertTrue(raidferry.campaign_armed("town run"))
        self.assertFalse(raidferry.campaign_armed("farm"))
        self.assertFalse(raidferry.campaign_armed("craft"))
        self.assertFalse(raidferry.campaign_armed(""))


def _through_cast(run, outcome="made"):
    """Walk, invite, and cast. `outcome` None refuses the cast."""
    while not run.done:
        row = raidferry.next_row(run)
        if row[1] == "job":
            run = raidferry.feed(run, {"arrived": True, "why": "arrived"})
            continue
        if str(row[2]).startswith("party-up"):
            run = raidferry.feed(run, {"formed": True, "why": "formed"})
            continue
        if row[1] == "cast":
            if outcome is None:
                return raidferry.feed(
                    run,
                    {
                        "status": "error",
                        "why": "the character is missing a reagent for that spell",
                    },
                )
            return raidferry.feed(
                run, {"status": "applied", "outcome": outcome, "why": ""}
            )
        break
    return run


if __name__ == "__main__":
    unittest.main()
