"""The guild's social layer: asks and answers in guild chat (#568), and groups
formed only from accepted answers (#569).

Decided in #521: a member with a real need asks in guild chat, free guildmates
who would gain answer yes, at most two helpers up to ten levels above come for
goodwill, and the coordinator turns an ask and its yeses into a group, the tank
leading and the proposer credited. Nobody is ever seated who did not say yes.
These pin the pure decisions in guildsocial.py, and the bridge wiring as source.
"""

import asyncio
import datetime
import types
import pathlib
import re
import unittest
from dataclasses import replace
from unittest.mock import patch

import familycarry
import guildrun
import guildsocial as gs
import jev
import seatlift
from test_jev_items import FakeJev

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

WARRIOR, PALADIN, ROGUE, PRIEST, SHAMAN, MAGE, WARLOCK = 1, 2, 4, 5, 7, 8, 9
PROTECTION = "12301"
HOLY = "14913"
RESTORATION = "16188"
HUMAN = 1
WESTFALL, STORMWIND, DARKSHORE, DARNASSUS = 40, 1519, 148, 1657
# By the Deadmines' door (entrances.json, map 36), in Westfall.
NEAR = (-11100.0, 1600.0)
NOW = datetime.datetime(2026, 10, 4, 20, 0, 0)
DOORS = guildrun.doors()
DEADMINES = next(d for d in DOORS if d.keyword == "deadmines")
ENTRANCES = {"36": {"map": 0, "x": -11208.5, "y": 1685.34}}


def mate(name, level, class_id, guild="Cave", **kw):
    x, y = kw.pop("at", NEAR)
    row = {
        "name": name,
        "level": level,
        "class_id": class_id,
        "map_id": 0,
        "race": HUMAN,
        "zone_id": WESTFALL,
        "in_combat": 0,
        "health": 300,
        "group_leader": 0,
        "guild_name": guild,
        "talent_spells": None,
        "target_tree": "",
        "pos_x": x,
        "pos_y": y,
        "worn_slots": 6,
        "has_weapon": 1,
    }
    row.update(kw)
    return gs.mate_from_row(row)


def ask(id_, asker, roles="tank,healer,dps,dps", **kw):
    row = {
        "id": id_,
        "guild": "Cave",
        "asker": asker,
        "kind": "dungeon",
        "target": "deadmines",
        "target_label": "The Deadmines",
        "roles_needed": roles,
        "reason": "",
        "said": "",
        "created_at": NOW - datetime.timedelta(minutes=2),
        "expires_at": NOW + datetime.timedelta(minutes=8),
        "state": "open",
        "run_id": None,
    }
    row.update(kw)
    return gs.ask_from_row(row)


def yes(id_, ask_id, member, role, stance="need", state="yes"):
    return gs.answer_from_row(
        {
            "id": id_,
            "ask_id": ask_id,
            "member": member,
            "role": role,
            "stance": stance,
            "said": "",
            "state": state,
        }
    )


def cape_need(name):
    return gs.Need(
        member=name,
        keyword="deadmines",
        item="Cape of the Black Baron",
        entry=5193,
        gain=12.0,
        slot="cloak",
    )


def plan(
    mates, asks=(), answers=(), needs=None, held=None, room=2, can_form=True, **kw
):
    return gs.plan_pass(
        list(mates),
        dict(held or {}),
        list(asks),
        list(answers),
        dict(needs or {}),
        DOORS,
        ENTRANCES,
        NOW,
        room=room,
        can_form=can_form,
        **kw,
    )


def five():
    """An asker and four guildmates who answered: a shielded Protection
    warrior, a Holy priest and two damage dealers."""
    return [
        mate("Auren", 20, ROGUE),
        mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        mate("Healy", 20, PRIEST, talent_spells=HOLY),
        mate("Zappy", 19, MAGE),
        mate("Locky", 20, WARLOCK),
    ]


def five_yeses():
    return [
        yes(1, 7, "Tanky", "tank"),
        yes(2, 7, "Healy", "healer"),
        yes(3, 7, "Zappy", "dps"),
        yes(4, 7, "Locky", "dps"),
    ]


class TheSwitch(unittest.TestCase):
    def test_on_unless_turned_off(self):
        self.assertTrue(gs.enabled({}))
        self.assertTrue(gs.enabled({"GUILD_SOCIAL": "on"}))
        for off in ("off", "0", "false", "no", "OFF"):
            self.assertFalse(gs.enabled({"GUILD_SOCIAL": off}))

    def test_the_bridge_runs_one_picker_never_both(self):
        loop = BRIDGE[BRIDGE.index("async def _guild_run_loop") :]
        loop = loop[: loop.index("async def _guild_run_once")]
        self.assertIn("if guildsocial.enabled():", loop)
        branch = loop[loop.index("if guildsocial.enabled():") :]
        self.assertLess(
            branch.index("await self._guild_social_once()"),
            branch.index("else:"),
        )
        self.assertLess(
            branch.index("else:"), branch.index("await self._guild_run_once()")
        )
        self.assertEqual(loop.count("await self._guild_run_once()"), 1)


class TheTablesKeepTheContract(unittest.TestCase):
    """The site's guild-chat feed (#570) reads these columns as written."""

    def test_the_ask_table(self):
        for column in (
            "id INT NOT NULL AUTO_INCREMENT",
            "guild VARCHAR(32)",
            "asker VARCHAR(12)",
            "kind ENUM('dungeon','quest','battleground','deathloop')",
            "target VARCHAR(64)",
            "target_label VARCHAR(96)",
            "roles_needed VARCHAR(32)",
            "reason VARCHAR(160)",
            "said VARCHAR(255)",
            "created_at DATETIME",
            "expires_at DATETIME",
            "state ENUM('open','filled','ran','expired','cancelled')",
            "run_id INT NULL",
        ):
            self.assertIn(column, gs.ASK_TABLE_SQL)
        self.assertIn("KEY idx_created (created_at)", gs.ASK_TABLE_SQL)

    def test_asks_read_uses_indexable_union_branches(self):
        sql = " ".join(gs.ASKS_SQL.split())
        self.assertIn("WHERE state IN ('open', 'filled') UNION SELECT", sql)
        self.assertIn("WHERE created_at > NOW() - INTERVAL %s MINUTE ORDER BY id", sql)
        self.assertNotIn(" OR ", sql)
        self.assertNotIn("UNION ALL", sql)
        self.assertEqual(sql.count("SELECT id, guild, asker, kind"), 2)

    def test_the_answer_table(self):
        for column in (
            "id INT NOT NULL AUTO_INCREMENT",
            "ask_id INT",
            "member VARCHAR(12)",
            "role ENUM('tank','healer','dps')",
            "stance ENUM('need','help','carry','pug')",
            "said VARCHAR(255)",
            "created_at DATETIME",
            "state ENUM('yes','seated','declined','withdrawn')",
        ):
            self.assertIn(column, gs.ANSWER_TABLE_SQL)

    def test_a_fresh_answer_table_already_knows_every_stance(self):
        # A fresh CREATE must not lean on the ALTER that follows it to learn
        # the pug stance (#1512): both declare the same stance ENUM.
        def stances(sql):
            m = re.search(r"stance ENUM\(([^)]*)\)", sql)
            self.assertIsNotNone(m, sql)
            return [v.strip().strip("'") for v in m.group(1).split(",")]

        self.assertEqual(stances(gs.ANSWER_TABLE_SQL), stances(gs.ANSWER_STANCE_SQL))
        self.assertIn("pug", stances(gs.ANSWER_TABLE_SQL))

    def test_a_fresh_ask_table_already_knows_every_kind(self):
        # A fresh CREATE must not lean on the ALTER that follows it to learn
        # the deathloop kind (#2277): both declare the same kind ENUM.
        def kinds(sql):
            m = re.search(r"kind ENUM\(([^)]*)\)", sql)
            self.assertIsNotNone(m, sql)
            return [v.strip().strip("'") for v in m.group(1).split(",")]

        self.assertEqual(kinds(gs.ASK_TABLE_SQL), kinds(gs.ASK_KIND_SQL))
        self.assertIn("deathloop", kinds(gs.ASK_TABLE_SQL))
        self.assertEqual(gs.KIND_DEATHLOOP, "deathloop")

    def test_the_bridge_creates_both_and_credits_the_proposer(self):
        store = BRIDGE[BRIDGE.index("def _ensure_guild_run_store") :]
        store = store[: store.index("_GUILD_RUN_MEMBERS_SQL = ")]
        self.assertIn("guildsocial.ASK_TABLE_SQL", store)
        self.assertIn("guildsocial.ASK_KIND_SQL", store)
        self.assertIn("guildsocial.ANSWER_TABLE_SQL", store)
        self.assertIn("guildsocial.ANSWER_STANCE_SQL", store)
        self.assertIn("ADD COLUMN proposer VARCHAR(12)", store)


class WhoAsks(unittest.TestCase):
    def test_a_free_member_with_a_need_asks_in_guild_chat(self):
        out = plan([mate("Auren", 20, ROGUE)], needs={"Auren": [cape_need("Auren")]})
        self.assertEqual(len(out.posts), 1)
        post = out.posts[0]
        self.assertEqual(
            (post.asker, post.target, post.kind), ("Auren", "deadmines", "dungeon")
        )
        self.assertEqual(post.target_label, "The Deadmines")
        # The asker plays damage, so it asks for everyone else.
        self.assertEqual(post.roles_needed, "tank,healer,dps,dps")
        self.assertEqual(post.reason, "Cape of the Black Baron for my cloak slot")
        self.assertIn("The Deadmines", post.said)
        self.assertIn("Cape of the Black Baron", post.said)
        self.assertEqual(post.state, "open")
        self.assertLessEqual(len(post.said), 255)

    def test_a_tank_asks_for_the_other_four(self):
        tank = mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        out = plan([tank], needs={"Tanky": [cape_need("Tanky")]})
        self.assertEqual(out.posts[0].roles_needed, "healer,dps,dps,dps")

    def test_no_need_no_ask(self):
        self.assertEqual(plan([mate("Auren", 20, ROGUE)]).posts, ())

    def test_a_held_member_does_not_ask(self):
        for why in (
            "in combat",
            "a family member",
            "on a guild job",
            "resting after a run",
        ):
            out = plan(
                [mate("Auren", 20, ROGUE)],
                needs={"Auren": [cape_need("Auren")]},
                held={"Auren": why},
            )
            self.assertEqual(out.posts, (), why)

    def test_one_open_ask_per_member(self):
        out = plan(
            [mate("Auren", 20, ROGUE)],
            asks=[ask(7, "Auren", target="wailing")],
            needs={"Auren": [cape_need("Auren")]},
        )
        self.assertEqual(out.posts, ())

    def test_not_again_so_soon_after_an_ask_came_to_nothing(self):
        old = ask(
            7,
            "Auren",
            state="expired",
            created_at=NOW - datetime.timedelta(minutes=gs.ASK_COOLDOWN_MINUTES - 1),
        )
        out = plan(
            [mate("Auren", 20, ROGUE)],
            asks=[old],
            needs={"Auren": [cape_need("Auren")]},
        )
        self.assertEqual(out.posts, ())
        older = ask(
            7,
            "Auren",
            state="expired",
            created_at=NOW - datetime.timedelta(minutes=gs.ASK_COOLDOWN_MINUTES + 1),
        )
        out = plan(
            [mate("Auren", 20, ROGUE)],
            asks=[older],
            needs={"Auren": [cape_need("Auren")]},
        )
        # Past the short bar, the SAME door is still under the long repeat
        # bar (#1636); test_guildchat_realism pins the door opening again
        # after it, and another door being asked in the meantime.
        self.assertEqual(out.posts, ())

    def test_no_ask_while_every_group_the_realm_may_run_is_out(self):
        out = plan(
            [mate("Auren", 20, ROGUE)], needs={"Auren": [cape_need("Auren")]}, room=0
        )
        self.assertEqual(out.posts, ())

    def test_new_asks_a_pass_go_strongest_need_first(self):
        weak = gs.Need("Bree", "deadmines", "Gloves", entry=1, gain=2.0, slot="gloves")
        strong = gs.Need(
            "Cole", "wailing", "Robe", entry=2, gain=1.0, preraid=True, slot="chest"
        )
        out = plan(
            [mate("Bree", 20, ROGUE), mate("Cole", 20, MAGE)],
            needs={"Bree": [weak], "Cole": [strong]},
        )
        # Two new asks a guild a pass (NEW_ASKS_PER_PASS), strongest need first.
        self.assertEqual([p.asker for p in out.posts], ["Cole", "Bree"])

    def test_a_door_the_guild_does_not_use_is_never_asked_for(self):
        # Ragefire Chasm stands in Orgrimmar: never an Alliance guild's door.
        need = gs.Need("Auren", "ragefire", "Cloak", entry=3, gain=5.0, slot="cloak")
        out = plan([mate("Auren", 16, ROGUE)], needs={"Auren": [need]})
        self.assertEqual(out.posts, ())

    def test_lines_are_varied(self):
        lines = {
            gs.ask_line(
                name, DEADMINES, ["tank", "healer", "dps", "dps"], cape_need(name)
            )
            for name in (
                "Auren",
                "Bree",
                "Cole",
                "Dain",
                "Eria",
                "Faro",
                "Gwen",
                "Hale",
            )
        }
        self.assertGreaterEqual(len(lines), 3)
        for line in lines:
            self.assertTrue(line.isascii())
            self.assertNotIn(chr(0x2014), line)

    def test_roles_in_words(self):
        self.assertEqual(
            gs.roles_words(["tank", "healer", "dps", "dps"]),
            "a tank, a healer and 2 dps",
        )
        self.assertEqual(gs.roles_words(["dps"]), "a dps")


class AFamilyCampaignIsSaidToo(unittest.TestCase):
    def test_the_head_says_its_campaign_once_and_it_runs_as_before(self):
        row = {
            "family": "Grug",
            "keyword": "gnomeregan",
            "guild_name": "Cave",
            "started_at": NOW - datetime.timedelta(minutes=1),
        }
        out = plan([], campaigns=[row])
        self.assertEqual(len(out.posts), 1)
        post = out.posts[0]
        self.assertEqual(
            (post.asker, post.target, post.state), ("Grug", "gnomeregan", "ran")
        )
        self.assertIn("Gnomeregan", post.said)
        said = ask(9, "Grug", target="gnomeregan", state="ran", created_at=NOW)
        self.assertEqual(plan([], asks=[said], campaigns=[row]).posts, ())
        stale = dict(row, started_at=NOW - datetime.timedelta(hours=3))
        self.assertEqual(plan([], campaigns=[stale]).posts, ())


class WhoAnswers(unittest.TestCase):
    def test_free_guildmates_who_would_gain_say_yes_by_their_tree(self):
        out = plan(five(), asks=[ask(7, "Auren")])
        # The scarce seats answer first, each by the tree it plays, and one
        # pass now fills the rest of the ask (ANSWERS_PER_PASS).
        self.assertEqual(
            [(r.member, r.role, r.stance) for r in out.replies][:2],
            [("Healy", "healer", "need"), ("Tanky", "tank", "need")],
        )
        self.assertEqual({r.role for r in out.replies[2:]}, {"dps"})
        for reply in out.replies:
            self.assertTrue(reply.said)
            self.assertEqual(reply.ask_id, 7)

    def test_the_ask_nearest_a_full_group_takes_the_scarce_tank(self):
        """2026-10-05: the one free tank went to the older ask, which also
        lacked a healer, and neither group ever formed."""
        crowd = [
            mate("Auren", 20, ROGUE),
            mate("Bram", 20, ROGUE),
            mate("Healy", 20, PRIEST, talent_spells=HOLY),
            mate("Zappy", 19, MAGE),
            mate("Locky", 20, WARLOCK),
            mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        ]
        asks = [ask(6, "Auren"), ask(7, "Bram")]
        answers = [
            yes(1, 7, "Healy", "healer"),
            yes(2, 7, "Zappy", "dps"),
            yes(3, 7, "Locky", "dps"),
        ]
        out = plan(crowd, asks=asks, answers=answers)
        tank = [(r.ask_id, r.member) for r in out.replies if r.role == "tank"]
        self.assertEqual(tank, [(7, "Tanky")])

    def test_two_helpers_on_one_ask_do_not_say_the_same_nonempty_line(self):
        # Two helpers answering one ask in the same pass must not emit an
        # identical sentence; both keep their yes replies (#3683).
        crowd = [
            mate("Auren", 20, ROGUE),
            mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
            mate("Healy", 20, PRIEST, talent_spells=HOLY),
            mate("Ed", 19, MAGE),
            mate("Hal", 20, WARLOCK),
        ]
        answers = [yes(1, 7, "Tanky", "tank"), yes(2, 7, "Healy", "healer")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        lines = [r.said for r in out.replies]
        # both seats are accepted
        self.assertEqual(len(out.replies), 2)
        # no nonempty line repeats across helpers on the same ask
        spoken = [line for line in lines if line]
        self.assertEqual(len(spoken), len(set(spoken)))

    def test_answers_trickle_until_the_seats_are_full(self):
        crowd = five()
        answers = [yes(1, 7, "Tanky", "tank"), yes(2, 7, "Healy", "healer")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(sorted(r.member for r in out.replies), ["Locky", "Zappy"])
        self.assertEqual({r.role for r in out.replies}, {"dps"})

    def test_a_warrior_without_a_shield_does_not_take_the_tank_seat(self):
        crowd = [
            mate("Auren", 20, ROGUE),
            mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=0),
        ]
        out = plan(crowd, asks=[ask(7, "Auren")])
        # It plays a tank whatever seat it is given, so it sits out (a second
        # tank in a damage seat pulls and taunts against the group's tank).
        self.assertEqual(out.replies, ())

    def test_a_member_of_another_guild_never_answers(self):
        crowd = [mate("Auren", 20, ROGUE), mate("Other", 20, MAGE, guild="Bonkers")]
        self.assertEqual(plan(crowd, asks=[ask(7, "Auren")]).replies, ())

    def test_a_busy_member_never_answers(self):
        crowd = [mate("Auren", 20, ROGUE), mate("Zappy", 20, MAGE)]
        for why in (
            "in combat",
            "in a guild run",
            "on a guild job",
            "inside an instance",
        ):
            out = plan(crowd, asks=[ask(7, "Auren")], held={"Zappy": why})
            self.assertEqual(out.replies, (), why)

    def test_far_away_and_questing_still_answers_the_finder_brings_it(self):
        # 2026-10-05: the walk to the door made every far member say no, but
        # a guild run goes in by the dungeon finder and nobody walks.
        far = mate("Zappy", 20, MAGE, map_id=1, zone_id=DARKSHORE, at=(6400.0, 400.0))
        out = plan([mate("Auren", 20, ROGUE), far], asks=[ask(7, "Auren")])
        self.assertEqual([r.member for r in out.replies], ["Zappy"])

    def test_idle_in_town_on_the_same_continent_means_yes(self):
        town = mate("Zappy", 20, MAGE, zone_id=STORMWIND, at=(-8800.0, 640.0))
        out = plan([mate("Auren", 20, ROGUE), town], asks=[ask(7, "Auren")])
        self.assertEqual([r.member for r in out.replies], ["Zappy"])

    def test_outside_the_band_and_not_a_helper_means_no(self):
        low = mate("Tiny", 14, MAGE)
        out = plan([mate("Auren", 20, ROGUE), low], asks=[ask(7, "Auren")])
        self.assertEqual(out.replies, ())

    def test_a_member_far_above_the_door_is_refused_because_its_kills_are_gray(self):
        # Level-matched seats (guildrun.gray_cutoff): a level 40 in the Deadmines
        # (mobs 17 to 26) makes every kill gray and halves the group's experience.
        out = plan(
            [mate("Auren", 26, ROGUE), mate("Ancient", 40, MAGE)],
            asks=[ask(7, "Auren")],
        )
        self.assertEqual(out.replies, ())
        # The carry's worth is unchanged; the seat rule is what refuses it.
        self.assertEqual(
            gs.worth(mate("Ancient", 40, MAGE), DEADMINES, gs.CARRY, ENTRANCES), 1.0
        )

    def test_nobody_far_above_the_door_carries_an_ask(self):
        out = plan(
            [
                mate("Auren", 26, ROGUE),
                mate("Ancient", 40, MAGE),
                mate("Elder", 41, WARLOCK),
            ],
            asks=[ask(7, "Auren")],
        )
        self.assertEqual([r for r in out.replies if r.stance == "carry"], [])

    def test_helpers_just_above_a_narrow_door_at_most_two(self):
        # The Scarlet Library's mobs run 33 to 38: a level 40 is not yet gray to
        # them (cutoff 31), a level 43 is (cutoff 34).
        crowd = [mate("Auren", 35, ROGUE)] + [
            mate("Old%s" % c, 40, MAGE, zone_id=STORMWIND, at=NEAR) for c in "abc"
        ]
        library = ask(7, "Auren", target="scarlet-library")
        out = plan(crowd, asks=[library])
        self.assertEqual(len(out.replies), 2)
        self.assertEqual({r.stance for r in out.replies}, {"help"})
        more = plan(
            crowd,
            asks=[library],
            answers=[
                yes(1, 7, "Olda", "dps", "help"),
                yes(2, 7, "Oldb", "dps", "help"),
            ],
        )
        self.assertEqual(more.replies, ())
        gray = plan([mate("Auren", 35, ROGUE), mate("Tall", 43, MAGE)], asks=[library])
        self.assertEqual(gray.replies, ())

    def test_an_upgrade_there_is_said_in_the_answer(self):
        # Idle in Darnassus, across the sea: the finder brings it in, and an
        # upgrade there is what it says yes for.
        far = mate("Zappy", 20, MAGE, map_id=1, zone_id=DARNASSUS, at=(9900.0, 2400.0))
        out = plan(
            [mate("Auren", 20, ROGUE), far],
            asks=[ask(7, "Auren")],
            needs={"Zappy": [cape_need("Zappy")]},
        )
        self.assertEqual([r.member for r in out.replies], ["Zappy"])
        self.assertIn("Cape of the Black Baron", out.replies[0].said)

    def test_an_asker_does_not_answer_another_ask(self):
        crowd = [mate("Auren", 20, ROGUE), mate("Bree", 20, MAGE)]
        asks = [ask(7, "Auren"), ask(8, "Bree", target="wailing")]
        self.assertEqual(plan(crowd, asks=asks).replies, ())


class FormedOnlyFromAnswers(unittest.TestCase):
    def test_an_ask_with_enough_yeses_forms_and_the_tank_leads(self):
        out = plan(five(), asks=[ask(7, "Auren")], answers=five_yeses())
        form = out.form
        self.assertIsNotNone(form)
        comp = form.composition
        self.assertEqual(comp.tank.name, "Tanky")
        self.assertEqual(comp.healer.name, "Healy")
        self.assertEqual(sorted(m.name for m in comp.dps), ["Auren", "Locky", "Zappy"])
        self.assertTrue(
            comp.command("deadmines").startswith("finder-run deadmines Healy ")
        )
        self.assertEqual(form.seated, (1, 2, 3, 4))
        self.assertEqual(form.declined, ())
        self.assertIn("Auren's Deadmines group", form.said)

    def test_nobody_who_did_not_say_yes_is_seated(self):
        # A better tank stands free and idle, and said nothing.
        crowd = five() + [
            mate(
                "Shieldy",
                22,
                WARRIOR,
                talent_spells=PROTECTION,
                has_shield=1,
                zone_id=STORMWIND,
            ),
            mate("Bystander", 20, MAGE, zone_id=STORMWIND),
        ]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=five_yeses())
        names = set(out.form.composition.names)
        self.assertEqual(names, {"Auren", "Tanky", "Healy", "Zappy", "Locky"})

    def test_short_of_a_healer_nothing_forms(self):
        answers = [a for a in five_yeses() if a.role != "healer"]
        out = plan(five(), asks=[ask(7, "Auren")], answers=answers)
        self.assertIsNone(out.form)

    def test_a_healer_without_armor_is_not_seated(self):
        crowd = five()
        crowd[2] = mate("Healy", 20, PRIEST, talent_spells=HOLY, worn_slots=1)
        out = plan(crowd, asks=[ask(7, "Auren")], answers=five_yeses())
        self.assertIsNone(out.form)

    def test_a_surplus_yes_is_declined(self):
        crowd = five() + [mate("Extra", 20, MAGE)]
        answers = five_yeses() + [yes(5, 7, "Extra", "dps")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(out.form.declined, (5,))

    def test_a_yes_who_left_withdraws_and_nothing_forms(self):
        out = plan(
            five(),
            asks=[ask(7, "Auren")],
            answers=five_yeses(),
            held={"Zappy": "inside an instance"},
        )
        self.assertIsNone(out.form)
        self.assertEqual(out.withdraw, (3,))

    def test_a_yes_in_combat_is_waited_for(self):
        out = plan(
            five(),
            asks=[ask(7, "Auren")],
            answers=five_yeses(),
            held={"Zappy": "in combat"},
        )
        self.assertIsNone(out.form)
        self.assertEqual(out.withdraw, ())

    def test_the_realm_spacing_holds_a_full_ask_as_filled(self):
        out = plan(five(), asks=[ask(7, "Auren")], answers=five_yeses(), can_form=False)
        self.assertIsNone(out.form)
        self.assertEqual(out.filled, (7,))

    def test_helpers_count_in_the_key_and_stay_out_of_the_band(self):
        crowd = five()
        crowd[4] = mate("Locky", DEADMINES.ceiling + 4, WARLOCK)
        answers = five_yeses()[:3] + [yes(4, 7, "Locky", "dps", "help")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(out.form.helpers, ("Locky",))
        self.assertTrue(out.form.key.endswith("+1help"))
        self.assertEqual(out.form.band, "20-24")

    def test_the_proposer_tanking_says_it_plainly(self):
        line = gs.formed_line("Tanky", "Tanky", DEADMINES)
        self.assertNotIn("Tanky's", line)
        self.assertIn("The Deadmines", line)


def replace_shield(m):
    return mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1)


class ATankOrHealerTreeNeverFillsADamageSeat(unittest.TestCase):
    """A bot plays its spent tree whatever seat it is given: a Protection
    warrior runs tank, tank assist and pull, a Holy priest runs heal. Seated as
    damage, the first is a second tank against the group's tank and the second
    is a healer where damage was meant. Runs 247, 256 and 265 had Protection
    warriors in damage seats and wiped."""

    def test_a_second_protection_warrior_does_not_answer_for_damage(self):
        crowd = five() + [
            mate("Shieldy", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        ]
        answers = [yes(1, 7, "Tanky", "tank"), yes(2, 7, "Healy", "healer")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(sorted(r.member for r in out.replies), ["Locky", "Zappy"])

    def test_a_second_healer_does_not_answer_for_damage(self):
        crowd = five() + [mate("Holy2", 20, PRIEST, talent_spells=HOLY)]
        answers = [yes(1, 7, "Tanky", "tank"), yes(2, 7, "Healy", "healer")]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(sorted(r.member for r in out.replies), ["Locky", "Zappy"])

    def test_a_damage_yes_from_a_tank_tree_is_not_seated(self):
        crowd = five() + [
            mate("Shieldy", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        ]
        answers = [
            yes(1, 7, "Tanky", "tank"),
            yes(2, 7, "Healy", "healer"),
            yes(3, 7, "Shieldy", "dps"),
            yes(4, 7, "Zappy", "dps"),
        ]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertIsNone(out.form)

    def test_the_same_group_forms_with_a_real_damage_dealer(self):
        crowd = five() + [
            mate("Shieldy", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        ]
        answers = [
            yes(1, 7, "Tanky", "tank"),
            yes(2, 7, "Healy", "healer"),
            yes(3, 7, "Shieldy", "dps"),
            yes(4, 7, "Zappy", "dps"),
            yes(5, 7, "Locky", "dps"),
        ]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(
            set(out.form.composition.names),
            {"Auren", "Tanky", "Healy", "Zappy", "Locky"},
        )
        self.assertEqual(out.form.declined, (3,))

    def test_a_restoration_shaman_is_not_seated_as_the_healer(self):
        """Its yes was the road past the coordinator's own rule (#2422)."""
        crowd = [m for m in five() if m.member.name != "Healy"] + [
            mate("Bluk", 20, SHAMAN, talent_spells=RESTORATION)
        ]
        answers = [
            yes(1, 7, "Tanky", "tank"),
            yes(2, 7, "Bluk", "healer"),
            yes(3, 7, "Zappy", "dps"),
            yes(4, 7, "Locky", "dps"),
        ]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertIsNone(out.form)

    def test_another_healer_takes_the_seat_a_shaman_said_yes_to_first(self):
        crowd = five() + [mate("Bluk", 20, SHAMAN, talent_spells=RESTORATION)]
        answers = [yes(9, 7, "Bluk", "healer")] + [
            yes(10 + a.id, 7, a.member, a.role) for a in five_yeses()
        ]
        out = plan(crowd, asks=[ask(7, "Auren")], answers=answers)
        self.assertEqual(out.form.composition.healer.name, "Healy")

    def test_a_restoration_shaman_neither_answers_nor_asks(self):
        shaman = mate("Bluk", 20, SHAMAN, talent_spells=RESTORATION)
        self.assertTrue(shaman.member.plays(guildrun.HEALER))
        self.assertFalse(gs.can_take(shaman.member, gs.HEALER))
        self.assertFalse(gs.seatable(shaman.member))
        crowd = [m for m in five() if m.member.name != "Healy"] + [shaman]
        out = plan(crowd, asks=[ask(7, "Auren")])
        self.assertNotIn("Bluk", {r.member for r in out.replies})
        out = plan([shaman], needs={"Bluk": [cape_need("Bluk")]})
        self.assertEqual(out.posts, ())

    def test_the_seat_lift_and_the_family_carry_seat_no_shaman_healer(self):
        """The other two places that build a group of five."""
        people = {m.member.name: m.member for m in five()}
        shaman = mate("Bluk", 20, SHAMAN, talent_spells=RESTORATION).member
        self.assertIsNone(seatlift._first([shaman], gs.HEALER, DEADMINES))
        guest = mate("Guest", 20, ROGUE).member
        rest = [people[n] for n in ("Tanky", "Zappy", "Locky")]
        for healer, found in ((people["Healy"], True), (shaman, False)):
            rosters = familycarry._rosters("Tanky", rest + [healer], guest)
            self.assertEqual(any(True for _ in rosters), found, healer.name)

    def test_no_other_file_builds_a_group_of_five(self):
        """The rule on one road was no rule: a new place that builds a group goes
        through guildrun.may_heal (or can_take) first and is then named here."""
        builders = {
            path.name
            for path in HERE.glob("*.py")
            if re.search(r"(?<!class )\bComposition\(", path.read_text("utf-8"))
        }
        self.assertEqual(
            builders, {"familycarry.py", "guildrun.py", "guildsocial.py", "seatlift.py"}
        )

    def test_an_enhancement_shaman_still_answers_for_damage(self):
        crowd = [m for m in five() if m.member.name != "Zappy"] + [
            mate("Zapp", 20, SHAMAN)
        ]
        out = plan(crowd, asks=[ask(7, "Auren")])
        self.assertIn("Zapp", {r.member for r in out.replies})

    def test_an_unshielded_tank_tree_does_not_ask(self):
        # It would sit in a damage seat as a second tank; it asks once it has
        # a shield.
        tank = mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=0)
        out = plan([tank], needs={"Tanky": [cape_need("Tanky")]})
        self.assertEqual(out.posts, ())
        shielded = replace_shield(tank)
        out = plan([shielded], needs={"Tanky": [cape_need("Tanky")]})
        self.assertEqual(len(out.posts), 1)


class AsksEnd(unittest.TestCase):
    def test_an_unanswered_ask_expires_silently(self):
        # #1636: the asker used to announce the lapse ("Never mind ..."),
        # which was half of the ask / never-mind / ask-again cycle in the
        # guild feed. The ask still closes and its yeses are withdrawn.
        old = ask(7, "Auren", expires_at=NOW - datetime.timedelta(seconds=1))
        out = plan(
            [mate("Auren", 20, ROGUE), mate("Zappy", 20, MAGE)],
            asks=[old],
            answers=[yes(1, 7, "Zappy", "dps")],
        )
        self.assertEqual(len(out.expire), 1)
        ask_id, asker, line = out.expire[0]
        self.assertEqual((ask_id, asker), (7, "Auren"))
        self.assertEqual(line, "")
        self.assertEqual(out.withdraw, (1,))
        self.assertEqual(out.replies, ())

    def test_an_asker_who_left_cancels_but_combat_does_not(self):
        out = plan(
            [mate("Auren", 20, ROGUE)],
            asks=[ask(7, "Auren")],
            held={"Auren": "inside an instance"},
        )
        self.assertEqual(out.cancel, (7,))
        out = plan(
            [mate("Auren", 20, ROGUE)],
            asks=[ask(7, "Auren")],
            held={"Auren": "in combat"},
        )
        self.assertEqual(out.cancel, ())


class WhatAMemberNeeds(unittest.TestCase):
    """A boss drop the member can use now that scores higher for its spec."""

    ENCOUNTERS = [{"map_id": 36, "creature": 639, "name": "Edwin VanCleef"}]

    def drop(self, **kw):
        row = {
            "Item": 5193,
            "creature": 639,
            "item_name": "Cape of the Black Baron",
            "item_level": 24,
            "required_level": 17,
            "allowable_class": -1,
            "class": 4,
            "subclass": 1,
            "inventory_type": 16,
            "armor": 21,
            "stat_type1": 3,
            "stat_value1": 10,
        }
        row.update(kw)
        return row

    def needs(self, member, drop):
        drops = gs.index_drops(self.ENCOUNTERS, [drop])
        # A leather chest, so recap knows the armor it can wear.
        chest = {
            "name": member.name,
            "slot": 4,
            "entry": 1,
            "item_name": "Tunic",
            "item_level": 10,
            "class": 4,
            "subclass": 2,
            "inventory_type": 5,
        }
        gear = gs.gear_by_name(
            [
                {
                    "name": member.name,
                    "level": member.member.level,
                    "class_id": member.member.class_id,
                }
            ],
            [chest],
            [],
        )
        member = gs.Mate(member.member, member.x, member.y, gear[member.name])
        return gs.needs_for(member, drops, DOORS, "Alliance")

    def test_an_empty_cloak_slot_and_a_cloak_at_the_door(self):
        found = self.needs(mate("Auren", 20, ROGUE), self.drop())
        self.assertEqual(
            [(n.keyword, n.entry, n.slot) for n in found],
            [("deadmines", 5193, "cloak")],
        )
        self.assertGreater(found[0].gain, 0)

    def test_a_drop_for_another_class_is_no_need(self):
        self.assertEqual(
            self.needs(mate("Auren", 20, ROGUE), self.drop(allowable_class=128)), []
        )

    def test_a_wing_is_not_credited_with_another_wings_drop(self):
        # Judgment 434319 (#3532): Scarlet Armory was tagged as serving
        # Whitemane's Chapeau. The wings share map 189; Whitemane is the
        # Cathedral's boss and Herod the Armory's.
        encounters = [
            {"map_id": 189, "creature": 3975, "name": "Herod"},
            {"map_id": 189, "creature": 3977, "name": "High Inquisitor Whitemane"},
        ]
        chapeau = self.drop(
            Item=7720,
            creature=3977,
            item_name="Whitemane's Chapeau",
            item_level=44,
            required_level=39,
            inventory_type=1,
        )
        self.ENCOUNTERS = encounters
        found = self.needs(mate("Coiffure", 40, ROGUE), chapeau)
        keywords = [n.keyword for n in found if n.entry == 7720]
        self.assertEqual(keywords, ["scarlet-cathedral"])

    def test_one_item_two_wings_drop_is_credited_to_both(self):
        encounters = [
            {"map_id": 189, "creature": 3975, "name": "Herod"},
            {"map_id": 189, "creature": 3977, "name": "High Inquisitor Whitemane"},
        ]
        rows = [self.drop(creature=3975), self.drop(creature=3977)]
        kept = gs.index_drops(encounters, rows)[189]
        self.assertEqual(sorted(row["creature"] for row, _boss in kept), [3975, 3977])

    def test_a_drop_above_its_level_is_no_need(self):
        self.assertEqual(
            self.needs(mate("Auren", 20, ROGUE), self.drop(required_level=25)), []
        )

    def test_a_door_above_its_level_is_no_need(self):
        self.assertEqual(self.needs(mate("Auren", 15, ROGUE), self.drop()), [])

    def test_a_dungeon_quest_in_the_log_is_a_need(self):
        quests = gs.quests_by_name(
            [
                {
                    "name": "Auren",
                    "quest": 214,
                    "title": "Red Silk Bandanas",
                    "zone": 1581,
                }
            ]
        )
        found = gs.needs_for(
            mate("Auren", 20, ROGUE), {}, DOORS, "Alliance", quests["Auren"]
        )
        self.assertEqual([(n.keyword, n.quest) for n in found], [("deadmines", 214)])
        line = gs.ask_line("Auren", DEADMINES, ["tank", "healer"], found[0])
        self.assertIn("Red Silk Bandanas", line)
        self.assertEqual(gs.ask_reason(found[0]), "the quest Red Silk Bandanas")

    def test_a_pre_raid_pick_ranks_first(self):
        plain = gs.Need("A", "deadmines", "x", entry=1, gain=50.0)
        pick = gs.Need("A", "scholomance", "y", entry=2, gain=1.0, preraid=True)
        quest = gs.Need("A", "wailing", "z", quest=9)
        self.assertEqual(
            sorted([quest, plain, pick], key=lambda n: n.rank), [pick, plain, quest]
        )


ATTUNEMENT_ROW = {
    "name": "Seeker",
    "quest": 7848,
    "title": "Attunement to the Core",
    # Not Blackrock Depths' quest zone: the need must not hang on the world
    # filing the quest under that dungeon.
    "zone": 2717,
}


def seeker_needs(level=60, rows=(ATTUNEMENT_ROW,)):
    quests = gs.quests_by_name(list(rows)).get("Seeker", ())
    return gs.needs_for(mate("Seeker", level, MAGE), {}, DOORS, "Alliance", quests)


def scholomance_need(name):
    return gs.Need(name, "scholomance", "Robe", entry=2, gain=6.0, slot="chest")


class ASeatHoldingTheAttunementAsksForBlackrockDepths(unittest.TestCase):
    """#4101: a raid seat holding Attunement to the Core without its Core
    Fragment is proposed for a Blackrock Depths run. At the level cap
    guildrun.fitting_doors keeps only the doors nearest 60, so the quest never
    made Blackrock Depths a need, and the seat never asked for it."""

    def test_the_quest_read_takes_the_attunement_whatever_its_zone(self):
        for quest in (7487, 7848):
            self.assertIn(str(quest), gs.QUESTS_SQL)
        self.assertEqual(gs.QUESTS_SQL.count("{zones}"), 1)
        self.assertEqual(gs.QUESTS_SQL.count("{holes}"), 1)

    def test_a_level_60_holder_needs_blackrock_depths_first(self):
        found = seeker_needs()
        self.assertEqual(
            [(n.keyword, n.quest, n.attunement) for n in found],
            [("blackrock-depths", 7848, True)],
        )
        self.assertEqual(gs.ask_reason(found[0]), "the quest Attunement to the Core")

    def test_the_fragment_ranks_ahead_of_a_pre_raid_pick(self):
        (fragment,) = seeker_needs()
        pick = gs.Need("Seeker", "scholomance", "y", entry=2, gain=9.0, preraid=True)
        self.assertEqual(
            sorted([pick, fragment], key=lambda n: n.rank), [fragment, pick]
        )

    def test_no_quest_or_a_level_below_the_door_is_no_need(self):
        self.assertEqual(seeker_needs(rows=()), [])
        self.assertEqual(seeker_needs(level=50), [])

    def test_no_blackrock_depths_door_is_no_need(self):
        doors = [d for d in DOORS if d.keyword != gs.ATTUNEMENT_DOOR]
        self.assertEqual(len(doors), len(DOORS) - 1)
        quests = gs.quests_by_name([ATTUNEMENT_ROW])["Seeker"]
        seeker = mate("Seeker", 60, MAGE)
        self.assertIsNone(gs.attunement_need(seeker, doors, "Alliance", quests))
        self.assertEqual(gs.needs_for(seeker, {}, doors, "Alliance", quests), [])

    def test_the_holder_asks_for_blackrock_depths(self):
        needs = {"Seeker": seeker_needs() + [scholomance_need("Seeker")]}
        out = plan([mate("Seeker", 60, MAGE)], needs=needs)
        self.assertEqual([p.target for p in out.posts], ["blackrock-depths"])
        self.assertIn("Attunement to the Core", out.posts[0].said)

    def test_a_cleared_door_is_still_asked_for_the_fragment(self):
        needs = {"Seeker": seeker_needs() + [scholomance_need("Seeker")]}
        out = plan(
            [mate("Seeker", 60, MAGE)],
            needs=needs,
            cleared={("Cave", "blackrock-depths")},
        )
        self.assertEqual([p.target for p in out.posts], ["blackrock-depths"])

    def test_a_holder_answers_the_guilds_blackrock_depths_ask_as_a_need(self):
        needs = {"Seeker": seeker_needs() + [scholomance_need("Seeker")]}
        out = plan(
            [mate("Seeker", 60, MAGE), mate("Delver", 60, ROGUE)],
            asks=[ask(7, "Delver", target="blackrock-depths")],
            needs=needs,
        )
        self.assertEqual(
            [(r.ask_id, r.member, r.stance) for r in out.replies],
            [(7, "Seeker", gs.NEED)],
        )
        self.assertEqual(out.posts, ())

    def test_holders_share_a_run_ahead_of_equally_valuable_dungeon_quests(self):
        names = ("Seeker", "Vesper", "Wisp")
        (fragment,) = seeker_needs()
        needs = {name: [replace(fragment, member=name)] for name in names}
        for name in ("Aster", "Bramble"):
            needs[name] = [gs.Need(name, "blackrock-depths", "Ordinary quest", quest=1)]
        mates = [
            mate("Seeker", 60, PRIEST, talent_spells=HOLY),
            mate("Shield", 60, WARRIOR, talent_spells=PROTECTION, has_shield=1),
            mate("Lockpick", 60, ROGUE, lockpicking=250),
            *(mate(name, 60, MAGE) for name in ("Aster", "Bramble", "Vesper", "Wisp")),
        ]
        the_ask = ask(7, "Seeker", "tank,dps,dps,dps", target="blackrock-depths")
        for surplus in (False, True):
            with self.subTest(surplus_holder=surplus):
                if surplus:
                    mates.append(mate("Zinnia", 60, MAGE))
                    needs["Zinnia"] = [replace(fragment, member="Zinnia")]
                first = plan(mates, asks=[the_ask], needs=needs)
                answers = [
                    yes(i, r.ask_id, r.member, r.role, r.stance)
                    for i, r in enumerate(first.replies, 1)
                ]
                form = plan(mates, asks=[the_ask], answers=answers, needs=needs).form
                self.assertIsNotNone(form)
                self.assertCountEqual(
                    form.composition.names, (*names, "Shield", "Lockpick")
                )

    def test_the_guilds_own_ask_and_the_repeat_bar_still_hold(self):
        needs = {"Seeker": seeker_needs() + [scholomance_need("Seeker")]}
        seeker = mate("Seeker", 60, MAGE)
        board = gs._board([seeker], {}, [], needs, DOORS, ENTRANCES, NOW)
        asked = {("Cave", "blackrock-depths")}
        self.assertEqual(
            gs._fragment_first(board, "Seeker", seeker, "Cave", asked, []), []
        )
        lapsed = ask(
            8,
            "Seeker",
            target="blackrock-depths",
            state="expired",
            created_at=NOW - datetime.timedelta(minutes=gs.ASK_COOLDOWN_MINUTES + 1),
        )
        out = plan([mate("Seeker", 60, MAGE)], asks=[lapsed], needs=needs)
        self.assertEqual([p.target for p in out.posts], ["scholomance"])


def ended(keyword, outcome, shape="class-tank/class-healer", band="20-24"):
    return {
        "keyword": keyword,
        "band": band,
        "composition": shape,
        "state": "ended",
        "outcome": outcome,
        "deaths": 4,
        "ended_at": NOW - datetime.timedelta(hours=1),
    }


def robe_need(name):
    return gs.Need(name, "wailing", "Robe", entry=2, gain=6.0, slot="chest")


class TheDoorsRecordGatesTheAsk(unittest.TestCase):
    """#584: an ask consults the door's record for the shape of group the
    guild can seat (a real tank or not, a real healer or not), counting the
    runs the finder turned away, and never asks for a door failing for it."""

    def asks_for(self, rows, mates=None):
        out = plan(
            mates or [mate("Auren", 20, ROGUE)],
            needs={"Auren": [cape_need("Auren"), robe_need("Auren")]},
            records=guildrun.shape_records(rows, NOW),
        )
        return [p.target for p in out.posts if p.asker == "Auren"]

    def test_a_door_failing_for_the_shape_is_not_asked_for(self):
        rows = [ended("deadmines", "wiped")] * guildrun.FAILING_RUNS
        self.assertEqual(self.asks_for(rows), ["wailing"])

    def test_the_finder_turning_groups_away_closes_the_door(self):
        rows = [ended("deadmines", "not entered")] * guildrun.TURNED_AWAY_RUNS
        self.assertEqual(self.asks_for(rows), ["wailing"])

    def test_another_shapes_failures_do_not(self):
        # Five free guildmates seat a real tank and a real healer: the class
        # tank's wipes are not this group's record.
        rows = [ended("deadmines", "wiped")] * guildrun.FAILING_RUNS
        self.assertEqual(self.asks_for(rows, five()), ["deadmines"])
        shaped = [
            ended("deadmines", "wiped", shape="spec-tank/spec-healer")
        ] * guildrun.FAILING_RUNS
        self.assertEqual(self.asks_for(shaped, five()), ["wailing"])

    def test_every_door_failing_still_asks_for_the_best_need(self):
        # A failing door is a preference, not a ban: with every fitting door
        # failing, the guild still asks (Cave sat silent at 15 to 19 for hours
        # with Wailing Caverns failing for every shape).
        rows = [ended("deadmines", "wiped")] * guildrun.FAILING_RUNS + [
            ended("wailing", "refused")
        ] * guildrun.TURNED_AWAY_RUNS
        self.assertEqual(self.asks_for(rows), ["deadmines"])

    def cleared_asks(self, rows, cleared):
        out = plan(
            [mate("Auren", 20, ROGUE)],
            needs={"Auren": [cape_need("Auren"), robe_need("Auren")]},
            records=guildrun.shape_records(rows, NOW),
            cleared=cleared,
        )
        return [p.target for p in out.posts if p.asker == "Auren"]

    def test_a_cleared_door_ranks_below_one_the_guild_has_not_cleared(self):
        # Bonkers cleared Ragefire twice and Jev kept choosing it over
        # Wailing Caverns: level order means the uncleared door is asked for.
        self.assertEqual(self.cleared_asks([], {("Cave", "deadmines")}), ["wailing"])

    def test_an_uncleared_failing_door_beats_a_cleared_one(self):
        rows = [ended("wailing", "wiped")] * guildrun.FAILING_RUNS
        self.assertEqual(self.cleared_asks(rows, {("Cave", "deadmines")}), ["wailing"])

    def test_another_guilds_clear_does_not_count(self):
        self.assertEqual(
            self.cleared_asks([], {("Bonkers", "deadmines")}), ["deadmines"]
        )

    def test_a_cleared_door_is_still_asked_for_when_nothing_else_fits(self):
        self.assertEqual(
            self.cleared_asks([], {("Cave", "deadmines"), ("Cave", "wailing")}),
            ["deadmines"],
        )

    def test_cleared_doors_reads_each_guilds_clears(self):
        rows = [
            dict(ended("ragefire", "cleared"), guild="Bonkers"),
            dict(ended("wailing", "wiped"), guild="Bonkers"),
            dict(ended("deadmines", "cleared"), guild=""),
        ]
        self.assertEqual(guildrun.cleared_doors(rows), {("Bonkers", "ragefire")})

    def test_only_the_lowest_uncleared_door_is_offered(self):
        # Cave's ask went to Shadowfang Keep (floor 22) over the Deadmines
        # (floor 17) it had never cleared: level order offers only the lowest.
        sfk = gs.Need(
            "Auren", "shadowfang", "Sword", entry=3, gain=9.0, slot="mainhand"
        )
        out = plan(
            [mate("Auren", 24, ROGUE)],
            needs={"Auren": [sfk, cape_need("Auren")]},
            records=guildrun.shape_records([], NOW),
        )
        post = [p for p in out.posts if p.asker == "Auren"][0]
        self.assertEqual([o.door.keyword for o in post.options], ["deadmines"])

    def test_a_cleared_lower_door_lets_the_next_one_up_be_asked(self):
        sfk = gs.Need(
            "Auren", "shadowfang", "Sword", entry=3, gain=9.0, slot="mainhand"
        )
        out = plan(
            [mate("Auren", 24, ROGUE)],
            needs={"Auren": [sfk, cape_need("Auren")]},
            records=guildrun.shape_records([], NOW),
            cleared={("Cave", "deadmines")},
        )
        post = [p for p in out.posts if p.asker == "Auren"][0]
        self.assertEqual([o.door.keyword for o in post.options], ["shadowfang"])

    def recipe_ask(self, recipes=None):
        temple = gs.Need("Auren", "sunken-temple", "Ring", entry=4, gain=9.0)
        spire = gs.Need("Auren", "lower-blackrock-spire", "Belt", entry=5, gain=3.0)
        out = plan(
            [mate("Auren", 55, ROGUE)],
            needs={"Auren": [temple, spire]},
            records=guildrun.shape_records([], NOW),
            recipes=recipes,
        )
        return [p for p in out.posts if p.asker == "Auren"][0]

    def test_a_raid_recipe_nobody_knows_is_asked_for_first(self):
        # #893: level order asks for the Sunken Temple; a door dropping a raid
        # recipe nobody in the guild knows, within the slack, goes first and
        # the ask's reason names it. The Temple is still offered beside it.
        self.assertEqual(self.recipe_ask().target, "sunken-temple")
        recipe = "Recipe: Greater Fire Protection Potion"
        post = self.recipe_ask({"Cave": {229: (recipe,)}})
        self.assertEqual(post.target, "lower-blackrock-spire")
        self.assertEqual(post.reason, "for %s (nobody knows it)" % recipe)
        self.assertEqual(
            [o.door.keyword for o in post.options],
            ["lower-blackrock-spire", "sunken-temple"],
        )
        self.assertIn(recipe, gs.door_criteria(post)["lower-blackrock-spire"])
        # Another guild's gap does not move Cave's ask.
        other = self.recipe_ask({"Bonkers": {229: (recipe,)}})
        self.assertEqual(other.target, "sunken-temple")

    def test_a_recipe_door_outside_the_options_is_ignored(self):
        spire = next(d for d in DOORS if d.keyword == "lower-blackrock-spire")
        temple = next(d for d in DOORS if d.keyword == "sunken-temple")
        recipe = "Recipe: Greater Fire Protection Potion"
        board = types.SimpleNamespace(recipes={"Cave": {temple.map_id: (recipe,)}})
        member = types.SimpleNamespace(level=56)
        need = gs.Need("Auren", spire.keyword, "Belt", entry=5, gain=3.0)
        option = gs.DoorOption(need, spire, guildrun.NO_SHAPE_RECORD)
        with patch.object(guildrun, "fitting_doors", return_value=[temple]):
            self.assertIsNone(gs._recipe_option(board, member, "Cave", "", [option]))

    def preraid_ask(self, level, needs, recipes=None):
        out = plan(
            [mate("Auren", level, ROGUE)],
            needs={"Auren": needs},
            records=guildrun.shape_records([], NOW),
            recipes=recipes,
        )
        return [p for p in out.posts if p.asker == "Auren"][0]

    def test_at_the_cap_the_top_preraid_need_is_asked_for_ahead_of_the_recipe(self):
        # #3751: a capped asker levels nothing and its pre-raid list is the
        # Molten Core goal's next sub-goal, so its highest pre-raid need (the
        # Depths' Hand of Justice) outranks the Scholomance flask recipe
        # nobody knows. The recipe door is still offered behind it, named.
        hand = gs.Need(
            "Auren",
            "blackrock-depths",
            "Hand of Justice",
            entry=17178,
            gain=9.0,
            preraid=True,
            slot="trinket",
        )
        talisman = gs.Need(
            "Auren",
            "scholomance",
            "Talisman of Ephemeral Power",
            entry=18422,
            gain=3.0,
            preraid=True,
            slot="trinket",
        )
        flask = "Recipe: Flask of Supreme Power"
        post = self.preraid_ask(60, [hand, talisman], {"Cave": {289: (flask,)}})
        self.assertEqual(post.target, "blackrock-depths")
        self.assertEqual(
            post.reason,
            "Hand of Justice, a pre-raid pick for my trinket slot",
        )
        self.assertEqual(
            [o.door.keyword for o in post.options], ["blackrock-depths", "scholomance"]
        )
        self.assertIn(flask, gs.door_criteria(post)["scholomance"])

    def test_below_the_cap_the_recipe_door_is_still_asked_for_first(self):
        # #893 as it stands: at 56 the recipe hunt leads and the Depths need
        # waits behind it. The flask's Scholomance fits only from 58 up, so
        # this is the Spire's fire potion recipe, as the test above.
        hand = gs.Need(
            "Auren",
            "blackrock-depths",
            "Hand of Justice",
            entry=17178,
            gain=9.0,
            preraid=True,
            slot="trinket",
        )
        pendant = gs.Need(
            "Auren",
            "lower-blackrock-spire",
            "Black Veil Pendant",
            entry=3,
            gain=3.0,
            preraid=True,
            slot="neck",
        )
        potion = "Recipe: Greater Fire Protection Potion"
        post = self.preraid_ask(56, [hand, pendant], {"Cave": {229: (potion,)}})
        self.assertEqual(post.target, "lower-blackrock-spire")
        self.assertEqual(post.reason, "for %s (nobody knows it)" % potion)
        self.assertEqual(
            [o.door.keyword for o in post.options],
            ["lower-blackrock-spire", "blackrock-depths"],
        )

    def test_a_recipe_door_that_is_also_the_top_need_is_offered_once(self):
        # #3751: with the Talisman leading and the flask recipe behind the
        # same door, the ask asks once, for the item the member wants.
        talisman = gs.Need(
            "Auren",
            "scholomance",
            "Talisman of Ephemeral Power",
            entry=18422,
            gain=9.0,
            preraid=True,
            slot="trinket",
        )
        flask = "Recipe: Flask of Supreme Power"
        post = self.preraid_ask(60, [talisman], {"Cave": {289: (flask,)}})
        self.assertEqual(post.target, "scholomance")
        self.assertEqual([o.door.keyword for o in post.options], ["scholomance"])
        self.assertEqual(
            post.reason,
            "Talisman of Ephemeral Power, a pre-raid pick for my trinket slot",
        )

    def test_a_healthy_door_still_wins_over_a_failing_better_need(self):
        rows = [ended("deadmines", "wiped")] * guildrun.FAILING_RUNS
        out = plan(
            [mate("Auren", 20, ROGUE)],
            needs={"Auren": [cape_need("Auren"), robe_need("Auren")]},
            records=guildrun.shape_records(rows, NOW),
        )
        post = [p for p in out.posts if p.asker == "Auren"][0]
        self.assertEqual([o.door.keyword for o in post.options], ["wailing"])

    def test_the_post_carries_each_door_and_its_record(self):
        rows = [ended("wailing", "not entered")] * 2
        out = plan(
            [mate("Auren", 20, ROGUE)],
            needs={"Auren": [cape_need("Auren"), robe_need("Auren")]},
            records=guildrun.shape_records(rows, NOW),
        )
        post = out.posts[0]
        self.assertEqual((post.band, post.shape), ("20-24", "class-tank/class-healer"))
        self.assertEqual(
            [o.door.keyword for o in post.options], ["deadmines", "wailing"]
        )
        self.assertEqual(post.options[1].record.turned_away, 2)


def two_door_post():
    """Auren's ask: Deadmines first by its need, Wailing Caverns also open,
    with two groups the finder turned away there."""
    rows = [ended("wailing", "not entered")] * 2
    out = plan(
        [mate("Auren", 20, ROGUE)],
        needs={"Auren": [cape_need("Auren"), robe_need("Auren")]},
        records=guildrun.shape_records(rows, NOW),
    )
    return out.posts[0]


def nonfailing_best_need_post():
    """A synthetic weapon need where the preferred door has little history."""
    doors = {door.keyword: door for door in DOORS}
    options = (
        gs.DoorOption(
            gs.Need(
                member="Asker",
                keyword="deadmines",
                item="Practice Axe",
                slot="weapon",
            ),
            doors["deadmines"],
            guildrun.ShapeRecord(went_in=1, cleared=0, deaths=2),
        ),
        gs.DoorOption(
            gs.Need(
                member="Asker",
                keyword="wailing",
                item="Practice Shoulders",
                slot="shoulders",
            ),
            doors["wailing"],
            guildrun.ShapeRecord(went_in=4, cleared=4, deaths=6),
        ),
    )
    post = gs.Post(
        guild="Test Guild",
        asker="Asker",
        kind=gs.KIND_DUNGEON,
        target="",
        target_label="",
        roles_needed="tank,healer",
        reason="",
        said="",
        options=options,
        band="20-24",
        shape="class-tank/class-healer",
    )
    return gs.asking_for(post, options[0])


class JevChoosesTheDoor(unittest.TestCase):
    """#584: one Jev question per new ask with more than one door, at
    guildrun's floor; below it the best need's door stands."""

    def post(self):
        return two_door_post()

    def choose(self, fake, post=None):
        client = jev.Client("k", transport=fake)
        return asyncio.run(gs.choose_door(client, post or self.post(), environ={}))

    def test_a_confident_answer_may_skip_a_failing_best_need_door(self):
        post = self.post()
        best, *others = post.options
        best = replace(
            best,
            record=guildrun.ShapeRecord(turned_away=5, streak=5),
        )
        self.assertTrue(best.record.failing)
        post = replace(post, options=(best, *others))
        fake = FakeJev(picks={"door": "wailing"}, confidence=0.9)
        post, judgment = self.choose(fake, post)
        self.assertEqual(len(fake.requests), 1)
        criteria = fake.requests[0]["questions"]["door"]["criteria"]
        self.assertEqual(set(criteria), {"deadmines", "wailing"})
        self.assertIn("turned 2 groups away", criteria["wailing"])
        self.assertIn("class-tank/class-healer", criteria["deadmines"])
        self.assertEqual(post.target, "wailing")
        self.assertNotEqual(post.target, best.door.keyword)
        self.assertIn("Robe", post.said)
        self.assertEqual(post.reason, "Robe for my chest slot")
        self.assertEqual((judgment.kind, judgment.acted), (gs.KIND_ASK_DOOR, jev.JEV))

    def test_below_the_floor_the_best_need_stands(self):
        post, judgment = self.choose(FakeJev(picks={"door": "wailing"}, confidence=0.3))
        self.assertEqual(post.target, "deadmines")
        self.assertEqual(judgment.acted, jev.HEURISTIC)
        self.assertEqual(judgment.jev, "wailing")

    def test_a_confident_choice_cannot_skip_a_nonfailing_best_need(self):
        # A synthetic low-history best-need door must remain preferred.
        post, judgment = self.choose(
            FakeJev(picks={"door": "wailing"}, confidence=0.9),
            nonfailing_best_need_post(),
        )
        self.assertFalse(post.options[0].record.failing)
        self.assertEqual(judgment.jev, "wailing")
        self.assertEqual(judgment.acted, jev.HEURISTIC)
        self.assertEqual(post.target, "deadmines")
        self.assertIn("Practice Axe", post.said)

    def test_an_answer_naming_a_door_not_offered_keeps_the_heuristics(self):
        # jev.parse admits only offered options; a client that returned one
        # anyway must still leave the best need's door, never fail the pass.
        class Stray:
            async def ask(self, *_a, **_k):
                stray = jev.Choice("ragefire", {"ragefire": 1.0}, 0.99)
                return jev.Outcome(jev.ANSWERED, 5, answers={"door": stray})

        post, judgment = asyncio.run(gs.choose_door(Stray(), self.post(), environ={}))
        self.assertEqual(post.target, "deadmines")
        self.assertEqual(judgment.acted, jev.HEURISTIC)

    def test_one_door_asks_nothing(self):
        fake = FakeJev()
        one = self.post()
        one = replace(one, options=one.options[:1])
        post, judgment = self.choose(fake, one)
        self.assertIsNone(judgment)
        self.assertEqual(fake.requests, [])
        self.assertEqual(post, one)

    def test_door_question_ranks_stated_best_need_ahead_of_clear_rate(self):
        fake = FakeJev(picks={"door": "deadmines"}, confidence=0.9)
        post, _judgment = self.choose(fake)
        req = fake.requests[0]
        self.assertEqual(req["state"]["stated_best_need"], post.reason)
        self.assertEqual(req["state"]["stated_best_need_door"], "deadmines")
        criteria = req["questions"]["door"]["criteria"]
        self.assertIn("serves the asker's stated best need", criteria["deadmines"])
        self.assertNotIn("serves the asker's stated best need", criteria["wailing"])
        self.assertIn(
            "Rank the asker's stated best need ahead of historical clear rate",
            req["questions"]["door"]["instructions"],
        )

    def test_the_bridge_asks_before_it_writes(self):
        once = BRIDGE[BRIDGE.index("async def _guild_social_once") :]
        once = once[: once.index("async def _campaign_queue_loop")]
        self.assertIn("records=records", once)
        self.assertIn("guildrun.shape_records(", once)
        self.assertLess(
            once.index("_guild_social_doors("),
            once.index("_write_guild_social"),
        )


class TheBridgeWritesItAsTheCoordinatorDid(unittest.TestCase):
    def test_the_run_row_credits_the_proposer_and_the_tank_gets_the_finder_row(self):
        start = BRIDGE[BRIDGE.index("def _start_social_run") :]
        start = start[: start.index("\ndef ")]
        self.assertIn("proposer", start)
        self.assertIn("form.ask.asker", start)
        self.assertIn("comp.command(door.keyword)", start)
        self.assertIn("VALUES (%s, %s, 'guild', %s)", start)
        self.assertIn("guildsocial.ASK_RAN_SQL", start)

    def test_every_line_is_said_in_guild_chat_by_its_speaker(self):
        write = BRIDGE[BRIDGE.index("def _write_guild_social") :]
        write = write[: write.index("\ndef ")]
        self.assertIn(
            'relay.SpeakCommand(name, "guild", text, "", guildsocial.SOURCE)', write
        )

    def test_askers_and_yeses_are_kept_off_guild_jobs(self):
        loop = BRIDGE[BRIDGE.index("async def _guild_run_loop") :]
        loop = loop[: loop.index("async def _guild_run_once")]
        self.assertIn('getattr(self, "_guild_social_names", ())', loop)


class TheGuildTabSaysWhoAsked(unittest.TestCase):
    def test_an_asked_run_names_its_proposer(self):
        view = guildrun.page(
            [
                {
                    "id": 1,
                    "guild": "Cave",
                    "band": "20-24",
                    "composition": "spec-tank/spec-healer",
                    "keyword": "deadmines",
                    "tank": "Tanky",
                    "proposer": "Auren",
                    "members": "Tanky:tank:warrior:21",
                    "dungeon_by": "ask",
                    "composition_by": "answers",
                    "state": "queued",
                }
            ]
        )
        lines = view["active"][0]["lines"]
        self.assertEqual(lines[0], "dungeon: Auren asked for it in guild chat")
        self.assertIn("answered yes", lines[1])


class AFinderRunCostsNoWalk(unittest.TestCase):
    """2026-10-05: a member far from the door, or across the sea, valued a
    finder run below what it was already doing, so asks drew nobody."""

    def far_mate(self, map_id):
        return mate(
            "Auren", 20, ROGUE, map_id=map_id, zone_id=DARKSHORE, at=(6400.0, 400.0)
        )

    def test_across_the_sea_a_member_still_values_the_xp(self):
        door = DEADMINES
        entrances = {str(door.map_id): {"map": 0, "x": -11208.5, "y": 1685.34}}
        net = gs.worth(self.far_mate(1), door, gs.XP_BAND, entrances)
        self.assertGreater(net, 0)
        self.assertEqual(net, gs.XP_BAND - gs.QUESTING)

    def test_the_walk_counts_again_if_runs_ever_walk_in(self):
        door = DEADMINES
        entrances = {str(door.map_id): {"map": 0, "x": -11208.5, "y": 1685.34}}
        old = gs.FINDER_TELEPORTS
        gs.FINDER_TELEPORTS = False
        try:
            self.assertLess(gs.worth(self.far_mate(1), door, gs.XP_BAND, entrances), 0)
        finally:
            gs.FINDER_TELEPORTS = old


class GuildsTakeTurns(unittest.TestCase):
    """2026-10-05: with room for one ask, Bonkers asked 13 times in an hour and
    Cave not once, because guilds were asked in alphabetical order."""

    def test_the_guild_that_asked_last_waits(self):
        earlier = NOW - datetime.timedelta(minutes=30)
        later = NOW - datetime.timedelta(minutes=5)
        asks = [
            types.SimpleNamespace(guild="Bonkers", created_at=later),
            types.SimpleNamespace(guild="Cave", created_at=earlier),
        ]
        self.assertEqual(gs._turn_order({"Bonkers", "Cave"}, asks), ["Cave", "Bonkers"])

    def test_a_guild_that_never_asked_goes_first(self):
        asks = [types.SimpleNamespace(guild="Bonkers", created_at=NOW)]
        self.assertEqual(gs._turn_order({"Bonkers", "Cave"}, asks), ["Cave", "Bonkers"])


class ManyGroupsAtOnce(unittest.TestCase):
    """2026-10-05: with the realm cap lifted, the pacing still let one group
    form at a time; a guild with 40 or more free members asks in parallel."""

    def test_a_guild_may_have_several_asks_open(self):
        # Several, not a noticeboard: #1636 lowered the 2026-10-05 cap of 8
        # after the guild channel read as mostly LFG posts.
        self.assertGreaterEqual(gs.MAX_OPEN_ASKS_PER_GUILD, 3)
        self.assertGreaterEqual(gs.NEW_ASKS_PER_PASS, 2)

    def test_one_pass_can_fill_an_ask(self):
        self.assertGreaterEqual(gs.ANSWERS_PER_PASS, 4)


# THE SEATS THAT CARRY A GROUP STAND AT ITS BOSSES' LEVEL (guildrun.carries).
# On wow-dev 0 of 57 guild runs cleared the Deadmines from 2026-10-07 to
# 10-09, and level-17 to 19 healers and tanks sat in most of them: the tank
# died first in 33 of 51.
CARRY_DOORS = guildrun.doors({}, {36: 20})


def carry_plan(mates, asks=(), answers=(), needs=None, **kw):
    return gs.plan_pass(
        list(mates),
        {},
        list(asks),
        list(answers),
        dict(needs or {}),
        CARRY_DOORS,
        ENTRANCES,
        NOW,
        room=2,
        can_form=True,
        **kw,
    )


def low_healer_five():
    """five(), with a level-19 Holy priest under the Deadmines' level-20
    bosses."""
    crowd = five()
    crowd[2] = mate("Healy", 19, PRIEST, talent_spells=HOLY)
    return crowd


class TheSeatsThatCarryStandAtTheBossesLevel(unittest.TestCase):
    def test_a_healer_under_the_bosses_level_is_not_seated(self):
        out = carry_plan(
            low_healer_five(), asks=[ask(7, "Auren")], answers=five_yeses()
        )
        self.assertIsNone(out.form)

    def test_a_tank_under_the_bosses_level_is_not_seated(self):
        crowd = five()
        crowd[1] = mate("Tanky", 19, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        out = carry_plan(crowd, asks=[ask(7, "Auren")], answers=five_yeses())
        self.assertIsNone(out.form)

    def test_at_the_bosses_level_the_same_group_forms(self):
        out = carry_plan(five(), asks=[ask(7, "Auren")], answers=five_yeses())
        self.assertIsNotNone(out.form)
        self.assertEqual(out.form.composition.healer.name, "Healy")

    def test_a_healer_under_it_leaves_the_seat_for_one_who_can(self):
        crowd = low_healer_five() + [mate("Mendy", 20, PRIEST, talent_spells=HOLY)]
        out = carry_plan(crowd, asks=[ask(7, "Auren")])
        healers = [r.member for r in out.replies if r.role == "healer"]
        self.assertEqual(healers, ["Mendy"])
        self.assertNotIn("Healy", [r.member for r in out.replies])

    def test_a_tank_under_it_does_not_ask_for_the_door(self):
        tank = mate("Tanky", 19, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        out = carry_plan([tank], needs={"Tanky": [cape_need("Tanky")]})
        self.assertEqual(out.posts, ())
        tank = mate("Tanky", 20, WARRIOR, talent_spells=PROTECTION, has_shield=1)
        out = carry_plan([tank], needs={"Tanky": [cape_need("Tanky")]})
        self.assertEqual(len(out.posts), 1)

    def test_damage_dealers_are_not_held_to_it(self):
        crowd = five()
        crowd[3] = mate("Zappy", 17, MAGE)
        out = carry_plan(crowd, asks=[ask(7, "Auren")], answers=five_yeses())
        self.assertIsNotNone(out.form)


class DungeonSourceNeeds(unittest.TestCase):
    """A named dungeon upgrade target is carried into run planning (#2208).

    Rune Band of Wizardry (22339) drops from NPC 16042 on map 229, which is
    not an instance_encounters credit entry: the encounter read never sees
    it, so needs_for produced no lower-blackrock-spire need for a mage with
    empty fingers. The source rows from the item book close that gap. The
    sample is chosen for wing=None in preraid.WING_BOSSES, so _drops_at
    credits it to the Spire door rather than to the Upper Spire, which has
    no door of its own.
    """

    SOURCE_NPC = 16042
    SOURCE_MAP = 229
    ENTRY = 22339

    def ring_drop(self, **kw):
        row = {
            "Item": self.ENTRY,
            "creature": self.SOURCE_NPC,
            "item_name": "Rune Band of Wizardry",
            "item_level": 63,
            "required_level": 58,
            "allowable_class": -1,
            "class": 4,
            "subclass": 1,
            "inventory_type": 11,  # finger
            "armor": 0,
            "stat_type1": 7,
            "stat_value1": 12,
            "stat_type2": 5,
            "stat_value2": 8,
        }
        row.update(kw)
        return row

    def empty_mage(self):
        # A level-60 mage with a graded cloth chest so recap can grade cloth,
        # and no rings worn: the band is an upgrade.
        raw = mate("Zappy", 60, MAGE)
        chest = {
            "name": "Zappy",
            "slot": 4,
            "entry": 1,
            "item_name": "Tunic",
            "item_level": 1,
            "class": 4,
            "subclass": 1,
            "inventory_type": 5,
            "armor": 20,
        }
        gear = gs.gear_by_name(
            [{"name": "Zappy", "level": 60, "class_id": MAGE}], [chest], []
        )
        return gs.Mate(member=raw.member, gear=gear["Zappy"])

    def spire(self):
        return next(d for d in DOORS if d.keyword == "lower-blackrock-spire")

    def needs_without_sources(self, mate_):
        # The old read: encounter bosses only, so NPC 16042 is absent.
        drops = gs.index_drops([], [self.ring_drop()])
        return gs.needs_for(mate_, drops, [self.spire()], "Alliance")

    def needs_with_sources(self, mate_):
        items = {
            str(self.ENTRY): {
                "name": "Rune Band of Wizardry",
                "sources": [
                    {
                        "type": "dungeon",
                        "map": self.SOURCE_MAP,
                        "instance": "Blackrock Spire",
                        "npcs": [self.SOURCE_NPC],
                    },
                ],
            }
        }
        encounters = gs.source_encounter_rows(items)
        self.assertEqual(
            encounters,
            [
                {
                    "map_id": self.SOURCE_MAP,
                    "creature": self.SOURCE_NPC,
                    "name": "Rune Band of Wizardry",
                }
            ],
        )
        drops = gs.index_drops(encounters, [self.ring_drop()])
        return gs.needs_for(mate_, drops, [self.spire()], "Alliance")

    def test_without_source_rows_the_named_target_is_not_a_need(self):
        found = self.needs_without_sources(self.empty_mage())
        self.assertEqual(
            [n for n in found if n.entry == self.ENTRY],
            [],
            "the encounter-only read must not see NPC 16042 (the red half)",
        )

    def test_with_source_rows_the_named_target_becomes_a_spire_need(self):
        found = self.needs_with_sources(self.empty_mage())
        hits = [n for n in found if n.entry == self.ENTRY]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].keyword, "lower-blackrock-spire")
        self.assertGreater(hits[0].gain, 0)

    def test_the_item_book_names_every_dungeon_source_npc_once(self):
        import gearscore

        rows = gs.source_encounter_rows(gearscore.load_item_book())
        self.assertGreater(len(rows), 100)
        keys = [(r["map_id"], r["creature"]) for r in rows]
        self.assertEqual(len(keys), len(set(keys)))
        # The samples the ticket names are in the book's dungeon sources.
        by_npc = {r["creature"]: r["map_id"] for r in rows}
        self.assertEqual(by_npc.get(10363), 229)  # Spellweaver's Turban
        self.assertEqual(by_npc.get(10997), 329)  # Diana's Pearl Necklace
        self.assertEqual(by_npc.get(10509), 229)  # Briarwood Reed
        self.assertEqual(by_npc.get(16042), 229)  # Rune Band of Wizardry


if __name__ == "__main__":
    unittest.main()
