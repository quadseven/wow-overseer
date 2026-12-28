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


def verbs(action):
    return [str(row[2]).split(" ", 1)[0] for row in action.rows]


class ThePlannerRefusesAMageWhoCannotOpenThePortal(unittest.TestCase):
    def test_no_portal_spell_never_starts(self):
        action = raidferry.plan(
            facts(
                [mage(spells=(3563,), portal_runes=0, teleport_runes=0), person("Pax")]
            )
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.rows, ())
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
        self.assertEqual(action.rows, ())
        self.assertIn("no rune of portals", action.why)

    def test_below_portal_level_never_starts(self):
        action = raidferry.plan(facts([mage(level=39), person("Pax")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.rows, ())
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
                self.assertEqual(action.rows, ())
                self.assertIn(phrase, action.why)

    def test_an_alliance_race_is_not_a_horde_portal_mage(self):
        action = raidferry.plan(facts([mage(race=1), person("Pax")]))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("race cannot learn", action.why)

    def test_alliance_guilds_are_not_this_ferry(self):
        action = raidferry.plan(facts(party(), faction="alliance"))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.rows, ())
        self.assertIn("Horde only", action.why)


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
        action = raidferry.plan(
            facts(
                [
                    mage(),
                    person("Pax", role="dps", yards_from_meeting=40.0),
                    person(
                        "Zed", role="healer", yards_from_meeting=40.0, on_roster=True
                    ),
                ]
            )
        )
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.leader, "Pax")
        self.assertIn("Zed", action.passengers)
        self.assertNotEqual(action.leader, action.mage)


class OneFerryAtATimeAndNoRealmCrossing(unittest.TestCase):
    def test_a_guild_with_a_ferry_already_running_starts_none(self):
        action = raidferry.plan(facts(party(), running=True))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertEqual(action.rows, ())
        self.assertIn("a ferry already runs", action.why)

    def test_a_failure_waits_thirty_minutes_and_a_later_pass_may_go(self):
        refused = raidferry.plan(facts(party(), failed_at=NOW - 29 * 60))
        self.assertEqual(refused.word, raidferry.NONE)
        self.assertIn("the last ferry failed", refused.why)
        allowed = raidferry.plan(facts(party(), failed_at=NOW - 31 * 60))
        self.assertEqual(allowed.word, raidferry.FERRY)
        fresh = raidferry.plan(facts(party(), failed_at=None))
        self.assertEqual(fresh.word, raidferry.FERRY)

    def test_no_row_takes_a_realm_crossing(self):
        action = raidferry.plan(facts(party()))
        self.assertFalse(raidferry.crosses(action))
        for verb in verbs(action):
            self.assertNotIn(verb, ("cross-to-map", "ride"))
        ridden = raidferry.Action(
            word=raidferry.FERRY,
            rows=(("Pax", "job", "ride orgrimmar"),),
        )
        self.assertTrue(raidferry.crosses(ridden))
        sailed = raidferry.Action(
            word=raidferry.FERRY,
            rows=(("Pax", "job", "cross-to-map 0"),),
        )
        self.assertTrue(raidferry.crosses(sailed))

    def test_the_switch_is_on_unless_it_is_turned_off(self):
        self.assertTrue(raidferry.enabled({}))
        self.assertTrue(raidferry.enabled({raidferry.ENV_SWITCH: "1"}))
        for raw in ("0", "off", "false", "no", "OFF", "False"):
            self.assertFalse(raidferry.enabled({raidferry.ENV_SWITCH: raw}))


class WhoRidesAndInWhatOrder(unittest.TestCase):
    def test_the_leader_is_a_passenger_and_the_mage_goes_last(self):
        action = raidferry.plan(facts(party()))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.leader, "Pax")
        self.assertNotEqual(action.leader, action.mage)
        self.assertEqual(action.passengers, ("Pax", "Bev"))
        self.assertEqual(action.click_order, ("Pax", "Bev"))
        self.assertNotIn(action.mage, action.click_order)
        walks = [row for row in action.rows if row[1] == "job"]
        self.assertEqual([row[0] for row in walks], ["Pax", "Bev", "Mageo"])
        for row in walks:
            self.assertIn("creature:%d" % MEETING, row[2])
            self.assertNotIn("creature:4661", row[2])
            self.assertTrue(row[2].startswith("walk-to-spawn"))
        ups = [row for row in action.rows if str(row[2]).startswith("party-up")]
        self.assertEqual(len(ups), 1)
        self.assertEqual(ups[0][0], "Pax")
        self.assertTrue(str(ups[0][2]).endswith("Mageo"))
        self.assertEqual(
            [row for row in action.rows if row[1] == "cast"],
            [("Mageo", "cast", "11418")],
        )
        clicks = [row[0] for row in action.rows if row[2] == "use-portal"]
        self.assertEqual(clicks, ["Pax", "Bev"])
        self.assertEqual(action.rows[-1], ("Pax", "guild", "party-disband"))
        self.assertEqual(set(action.hold), {"Pax", "Bev", "Mageo"})

    def test_a_mage_who_holds_a_seat_clicks_last(self):
        action = raidferry.plan(
            facts(
                [
                    mage(level=60, raid_map=0, yards_from_meeting=12.0),
                    person("Pax", role="healer"),
                ]
            )
        )
        self.assertTrue(action.mage_holds_seat)
        self.assertEqual(action.leader, "Pax")
        self.assertEqual(action.click_order, ("Pax", "Mageo"))
        clicks = [row for row in action.rows if row[2] == "use-portal"]
        self.assertEqual(
            [(row[0], row[1], row[2]) for row in clicks],
            [
                ("Pax", "quest", "use-portal"),
                ("Mageo", "quest", "use-portal"),
            ],
        )
        self.assertEqual(clicks[-1][0], action.mage)

    def test_a_near_mage_and_a_seat_mage_are_equal_and_closer_wins(self):
        action = raidferry.plan(
            facts(
                [
                    mage("Nera", yards_from_meeting=10.0),
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=400.0),
                    person("Pax"),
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
                ]
            )
        )
        self.assertEqual(action.mage, "Sela")
        self.assertEqual(action.click_order[-1], "Sela")

    def test_a_seat_mage_beats_a_mage_with_neither_bonus(self):
        action = raidferry.plan(
            facts(
                [
                    mage("Luma", yards_from_meeting=200.0),
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=800.0),
                    person("Pax"),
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
        self.assertEqual(action.leader, "Zed")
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
        self.assertEqual(action.leader, "Nix")
        self.assertEqual(action.passengers[0], "Nix")
        self.assertIn("Yara", action.passengers)

    def test_the_meeting_place_must_have_been_read(self):
        action = raidferry.plan(facts(party(), meeting_guid=None))
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("the meeting place was not read", action.why)


class ALoneMageTeleportsWhenNobodyCanRide(unittest.TestCase):
    def test_a_seat_mage_with_nobody_to_carry_teleports(self):
        action = raidferry.plan(
            facts([mage(level=60, raid_map=0, teleport_runes=1, portal_runes=1)])
        )
        self.assertEqual(action.word, raidferry.TELEPORT)
        self.assertEqual(action.rows, (("Mageo", "cast", "3563"),))
        self.assertEqual(action.click_order, ("Mageo",))
        self.assertEqual(action.hold, ("Mageo",))
        self.assertFalse(raidferry.crosses(action))

    def test_a_portal_party_is_chosen_over_teleporting_the_mage_away(self):
        action = raidferry.plan(facts([mage(level=60, raid_map=0), person("Pax")]))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("Pax", action.hold)
        self.assertIn("Mageo", action.hold)

    def test_passengers_wait_when_only_a_teleport_mage_can_move(self):
        action = raidferry.plan(
            facts(
                [
                    mage(
                        spells=(3563,),
                        portal_runes=0,
                        teleport_runes=1,
                        level=60,
                        raid_map=0,
                    ),
                    person("Pax"),
                ]
            )
        )
        self.assertEqual(action.word, raidferry.TELEPORT)
        self.assertEqual(action.hold, ("Mageo",))
        self.assertNotIn("Pax", action.hold)

    def test_a_seat_mage_without_a_teleport_rune_does_not_go_alone(self):
        action = raidferry.plan(
            facts([mage(level=60, raid_map=0, portal_runes=0, teleport_runes=0)])
        )
        self.assertEqual(action.word, raidferry.NONE)
        self.assertIn("rune", action.why)

    def test_two_seat_mages_form_a_portal_and_the_closer_one_casts(self):
        # A portal party beats teleporting either mage away, so the closer
        # mage carries the other.
        action = raidferry.plan(
            facts(
                [
                    mage("Sela", level=60, raid_map=0, yards_from_meeting=400.0),
                    mage("Nera", level=60, raid_map=0, yards_from_meeting=10.0),
                ]
            )
        )
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.mage, "Nera")
        self.assertEqual(action.leader, "Sela")
        self.assertEqual(action.click_order, ("Sela", "Nera"))


class AFailedStepEndsTheFerry(unittest.TestCase):
    def _begun(self, seats=None):
        action = raidferry.plan(facts(seats or party()))
        self.assertEqual(action.word, raidferry.FERRY)
        return raidferry.begin(action)

    def test_a_missed_meeting_ends_it_and_names_the_reason(self):
        run = raidferry.feed(self._begun(), {"arrived": False, "why": "stood too far"})
        self.assertTrue(run.done)
        self.assertTrue(run.ending.failed)
        self.assertTrue(run.ending.disband)
        self.assertEqual(run.ending.crossed, ())
        self.assertIn("crossed nobody", run.ending.log)
        self.assertIn("stood too far", run.ending.log)
        self.assertIn("Pax", run.ending.log)

    def test_a_refused_invite_ends_it(self):
        run = self._begun()
        while raidferry.next_row(run)[1] == "job":
            run = raidferry.feed(run, {"arrived": True, "why": "arrived"})
        why = "a helper is more than 100 yards from the leader"
        run = raidferry.feed(run, {"formed": False, "why": why})
        self.assertTrue(run.ending.failed)
        self.assertTrue(run.ending.disband)
        self.assertIn(why, run.ending.log)
        self.assertIn("crossed nobody", run.ending.log)

    def test_a_refused_cast_ends_it(self):
        run = _through_cast(self._begun(), outcome=None)
        self.assertTrue(run.ending.failed)
        self.assertTrue(run.ending.disband)
        self.assertIn("missing a reagent", run.ending.log)

    def test_a_row_that_was_not_written_ends_it(self):
        run = raidferry.feed(
            self._begun(), {"written": False, "why": "the row was not written"}
        )
        self.assertTrue(run.ending.failed)
        self.assertIn("the row was not written", run.ending.log)

    def test_everyone_who_clicks_through_has_crossed(self):
        run = _through_cast(self._begun())
        while not run.done:
            row = raidferry.next_row(run)
            self.assertEqual(row[2], "use-portal")
            run = raidferry.feed(run, {"status": "applied", "detail": ""})
            if run.awaiting_party:
                run = raidferry.note_party(run, True)
        self.assertFalse(run.ending.failed)
        self.assertEqual(run.ending.crossed, ("Pax", "Bev"))
        self.assertTrue(run.ending.disband)
        self.assertNotIn("did not cross", run.ending.log)
        self.assertTrue(run.ending.log.startswith("raid ferry:"))

    def test_the_leader_crossing_first_is_an_order_fault(self):
        run = _through_cast(self._begun())
        run = raidferry.feed(
            run, {"status": "error", "detail": "the party leader crosses first"}
        )
        self.assertTrue(run.ending.failed)
        self.assertEqual(run.ending.crossed, ())
        self.assertIn("the party leader crosses first", run.ending.log)
        self.assertTrue(run.ending.disband)

    def test_not_in_party_before_anyone_crosses_ends_it(self):
        run = _through_cast(self._begun())
        run = raidferry.feed(
            run,
            {
                "status": "error",
                "detail": "the character is not in the portal owner's party",
            },
        )
        self.assertTrue(run.ending.failed)
        self.assertFalse(run.reformed)


class ThePartyIsReformedOnceAndThePortalRecastOnce(unittest.TestCase):
    def _seated_mage(self):
        return [
            mage(level=60, raid_map=0),
            person("Pax", role="healer", yards_from_meeting=30.0),
            person("Bev", yards_from_meeting=50.0),
        ]

    def test_the_party_is_reformed_once_under_the_next_passenger(self):
        run = _through_cast(raidferry.begin(raidferry.plan(facts(self._seated_mage()))))
        self.assertEqual(raidferry.next_row(run)[0], "Pax")
        run = raidferry.feed(run, {"status": "applied", "detail": ""})
        run = raidferry.note_party(run, False)
        self.assertTrue(run.reformed)
        self.assertFalse(run.done)
        reform = raidferry.next_row(run)
        self.assertEqual(reform[0], "Bev")
        self.assertTrue(str(reform[2]).startswith("party-up"))
        self.assertTrue(str(reform[2]).endswith("Mageo"))
        run = raidferry.feed(run, {"formed": True, "why": "formed"})
        run = raidferry.feed(run, {"status": "applied", "detail": ""})
        self.assertTrue(run.awaiting_party)
        run = raidferry.note_party(run, False)
        self.assertTrue(run.done)
        self.assertTrue(run.ending.failed)
        self.assertIn("the party ended again after one reform", run.ending.log)
        self.assertEqual(run.ending.crossed, ("Pax", "Bev"))
        self.assertIn("Mageo", run.ending.log)

    def test_a_click_outside_the_party_reforms_once_after_someone_is_through(self):
        run = _through_cast(raidferry.begin(raidferry.plan(facts(party()))))
        run = raidferry.feed(run, {"status": "applied", "detail": ""})
        run = raidferry.note_party(run, True)
        run = raidferry.feed(
            run,
            {
                "status": "error",
                "detail": "the character is not in the portal owner's party",
            },
        )
        self.assertTrue(run.reformed)
        self.assertFalse(run.done)
        self.assertTrue(str(raidferry.next_row(run)[2]).startswith("party-up"))

    def test_only_the_mage_left_clicks_as_the_owner(self):
        run = _through_cast(raidferry.begin(raidferry.plan(facts(self._seated_mage()))))
        run = raidferry.feed(run, {"status": "applied", "detail": ""})
        run = raidferry.note_party(run, True)
        run = raidferry.feed(run, {"status": "applied", "detail": ""})
        run = raidferry.note_party(run, False)
        self.assertFalse(run.reformed)
        self.assertFalse(run.done)
        self.assertEqual(raidferry.next_row(run), ("Mageo", "quest", "use-portal"))

    def test_a_gone_portal_is_recast_once(self):
        run = _through_cast(raidferry.begin(raidferry.plan(facts(party()))))
        run = raidferry.feed(
            run, {"status": "error", "detail": "no portal stands within reach"}
        )
        self.assertFalse(run.done)
        self.assertTrue(run.recast)
        self.assertEqual(raidferry.next_row(run), ("Mageo", "cast", "11418"))
        run = raidferry.feed(run, {"status": "applied", "outcome": "made", "why": ""})
        self.assertEqual(raidferry.next_row(run)[2], "use-portal")
        run = raidferry.feed(
            run, {"status": "error", "detail": "no portal stands within reach"}
        )
        self.assertTrue(run.ending.failed)
        self.assertIn("no portal stands within reach", run.ending.log)

    def test_a_teleport_that_moves_the_mage_needs_no_party(self):
        action = raidferry.plan(facts([mage(level=60, raid_map=0)]))
        run = raidferry.begin(action)
        self.assertEqual(raidferry.next_row(run), ("Mageo", "cast", "3563"))
        run = raidferry.feed(run, {"status": "applied", "outcome": "moved", "why": ""})
        self.assertFalse(run.ending.failed)
        self.assertFalse(run.ending.disband)
        self.assertEqual(run.ending.crossed, ("Mageo",))
        self.assertNotIn("did not cross", run.ending.log)

    def test_a_refused_teleport_does_not_disband(self):
        action = raidferry.plan(facts([mage(level=60, raid_map=0)]))
        run = raidferry.feed(
            raidferry.begin(action),
            {
                "status": "error",
                "why": "the character is missing a reagent for that spell",
            },
        )
        self.assertTrue(run.ending.failed)
        self.assertFalse(run.ending.disband)
        self.assertIn("missing a reagent", run.ending.log)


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
