"""The gaming section model (app/models/gaming.js), for #2075.

Pure functions over the existing /api/family, /api/realm, /api/loot and
/api/recap reads, run under node the way test_app_models.py runs its models.
No new data source: every figure comes from those payloads.
"""

import json
import shutil
import unittest

from test_app_shell import node_module

NODE = unittest.skipUnless(shutil.which("node"), "node is needed")


def run(script):
    return node_module(
        "models/gaming.js", "console.log(JSON.stringify(" + script + "));"
    )


def read(data=None, at=100, error=None, saved=False):
    value = {"at": at, "error": error, "failures": 1 if error else 0, "saved": saved}
    if data is not None:
        value["data"] = data
    return json.dumps(value)


@NODE
class GamingModel(unittest.TestCase):
    def test_families_use_the_real_member_shape_and_roster_level_fallback(self):
        got = run(
            "M.families([%s,%s],%s).map(f=>[f.family,f.members.map(m=>"
            "[m.name,m.level,m.class,m.activity])])"
            % (
                read(
                    {
                        "family": "Grug",
                        "members": [
                            {
                                "name": "Grug",
                                "level": 42,
                                "class": "Warrior",
                                "present": True,
                                "zone": "Elwynn",
                                "condition": "ok",
                            },
                            {"name": "Wug", "class": "Mage", "present": False},
                        ],
                    }
                ),
                read(
                    {
                        "family": "Zug",
                        "members": [
                            {"name": "Zug", "class": "Druid", "present": False},
                        ],
                    }
                ),
                read(
                    {
                        "members": [
                            {
                                "name": "Grug",
                                "level": 42,
                                "doing": "Following the head",
                            },
                            {"name": "Wug", "level": 17, "class": "Mage"},
                            {"name": "Zug", "level": 60, "class": "Druid"},
                        ]
                    }
                ),
            )
        )
        self.assertEqual(
            got,
            [
                [
                    "Grug",
                    [
                        ["Grug", 42, "Warrior", "Elwynn, Following the head"],
                        ["Wug", 17, "Mage", "offline"],
                    ],
                ],
                ["Zug", [["Zug", 60, "Druid", "offline"]]],
            ],
        )

    def test_a_family_level_absent_from_both_reads_is_not_measured(self):
        got = run(
            "M.families([%s],%s)[0].members[0].level"
            % (
                read(
                    {
                        "family": "Grug",
                        "members": [
                            {"name": "Wug", "class": "Mage", "present": False},
                        ],
                    }
                ),
                read({"members": []}),
            )
        )
        self.assertIsNone(got)

    def test_guild_readiness_counts_only_the_guilds_own_roster(self):
        got = run(
            "M.guilds(%s,%s).map(g=>[g.name,g.size,g.at60,g.headline])"
            % (
                read({"guilds": [{"name": "Cave"}, {"name": "Bonkers"}]}),
                read(
                    {
                        "members": [
                            {"name": "A", "level": 60, "guild": "Cave"},
                            {"name": "B", "level": 60, "guild": "Cave"},
                            {"name": "C", "level": 12, "guild": "Cave"},
                            {"name": "D", "level": 60, "guild": "Bonkers"},
                            {"name": "E", "level": 60},
                        ]
                    }
                ),
            )
        )
        self.assertEqual(
            got,
            [
                ["Cave", 3, 2, "2 at level 60"],
                ["Bonkers", 1, 1, "1 at level 60"],
            ],
        )

    def test_a_zone_is_named_with_its_spaces(self):
        family = {
            "family": "Grug",
            "members": [
                {"name": "Grug", "present": True, "zone": "SearingGorge"},
                {"name": "Og", "present": True, "zone": "Elwynn"},
            ],
        }
        roster = {
            "members": [
                {"name": "Grug", "doing": "Hunting"},
                {"name": "Og", "doing": "Hunting"},
            ]
        }
        got = run(
            "M.families([%s],%s)[0].members.map(m=>m.activity)"
            % (read(family), read(roster))
        )
        self.assertEqual(got, ["Searing Gorge, Hunting", "Elwynn, Hunting"])

    def test_an_unread_roster_does_not_report_zero_raid_ready(self):
        got = run(
            "M.guilds(%s,{data:undefined,at:0,error:null})[0]"
            % read({"guilds": [{"name": "Cave"}]})
        )
        self.assertEqual(
            [got["size"], got["at60"], got["headline"]],
            [None, None, "levels not measured"],
        )

    def test_moments_keep_the_server_story_and_link_to_its_chronicle(self):
        epic = (
            "Avenah looted Staff from Boss in Blackrock Depths and gave it to Grog "
            "by overseer command, then Grog equipped it."
        )
        legendary = (
            "Wug was awarded Blade from Lucifron in Molten Core by the loot council."
        )
        got = run(
            "M.moments(%s).map(m=>[m.item.name,m.line,m.at,m.href])"
            % read(
                {
                    "stories": [
                        {
                            "item": {"name": "Staff", "quality": 4},
                            "guild": "Cave",
                            "line": epic,
                            "at": "2026-11-01T10:00:00",
                        },
                        {
                            "item": {"name": "Blade", "quality": 5},
                            "guild": "Bonkers",
                            "line": legendary,
                            "at": "2026-11-01T09:00:00",
                        },
                        {
                            "item": {"name": "Rare", "quality": 3},
                            "guild": "Cave",
                            "line": "Sogg looted Rare.",
                            "at": "2026-11-01T08:00:00",
                        },
                    ]
                }
            )
        )
        self.assertEqual(
            got,
            [
                [
                    "Staff",
                    epic,
                    "2026-11-01T10:00:00",
                    "#/guilds/cave/chronicle?kind=loot",
                ],
                [
                    "Blade",
                    legendary,
                    "2026-11-01T09:00:00",
                    "#/guilds/bonkers/chronicle?kind=loot",
                ],
            ],
        )

    def test_moments_merge_chronicle_first_kills_clears_and_level_milestones(self):
        got = run(
            "M.moments(%s,%s).map(m=>[m.kind,m.line,m.href])"
            % (
                read(
                    {
                        "stories": [
                            {
                                "item": {"name": "Staff", "quality": 4},
                                "guild": "Cave",
                                "line": "Grug won Staff from a boss and equipped it.",
                                "at": "2026-11-01T10:00:00",
                            }
                        ]
                    }
                ),
                read(
                    {
                        "items": [
                            {
                                "kind": "first_kill",
                                "at": 1793527200,
                                "guild": "Cave",
                                "text": "Grug landed the family's first kill of Hogger.",
                            },
                            {
                                "kind": "clear",
                                "at": 1793527100,
                                "guild": "Bonkers",
                                "text": "Bonkers cleared Blackrock Depths, 6 of 6 bosses down.",
                            },
                            {
                                "kind": "level",
                                "at": 1793527000,
                                "guild": "Cave",
                                "text": "Reached a new level: Grug 55 and Wug 58.",
                            },
                            {
                                "kind": "level",
                                "at": 1793526900,
                                "guild": "Cave",
                                "text": "Wug reached level 44.",
                            },
                            {
                                "kind": "death",
                                "at": 1793526800,
                                "guild": "Cave",
                                "text": "Wug died in a dungeon.",
                            },
                        ]
                    }
                ),
            )
        )
        self.assertEqual(
            got,
            [
                [
                    "loot",
                    "Grug won Staff from a boss and equipped it.",
                    "#/guilds/cave/chronicle?kind=loot",
                ],
                [
                    "first_kill",
                    "Grug landed the family's first kill of Hogger.",
                    "#/guilds/cave/chronicle?kind=levels",
                ],
                [
                    "clear",
                    "Bonkers cleared Blackrock Depths, 6 of 6 bosses down.",
                    "#/guilds/bonkers/chronicle?kind=levels",
                ],
                [
                    "level",
                    "Reached a new level: Grug 55 and Wug 58.",
                    "#/guilds/cave/chronicle?kind=levels",
                ],
            ],
        )

    def test_recap_links_a_run_to_its_own_page(self):
        got = run(
            "M.recap(%s,%s)"
            % (
                read(
                    {
                        "family": "Grug",
                        "live": True,
                        "headline": "Grug is in Blackrock Depths",
                        "run": {
                            "id": 42,
                            "dungeon": "Blackrock Depths",
                            "leader": "Grug",
                            "started_at": "2026-11-01T10:00:00",
                        },
                        "progress": {"line": "2 of 6 bosses down"},
                        "party_line": "5 inside",
                    }
                ),
                read({"guilds": [{"name": "Cave", "family": "Grug"}]}),
            )
        )
        self.assertEqual(
            [got["family"], got["dungeon"], got["progressLine"], got["href"]],
            ["Grug", "Blackrock Depths", "2 of 6 bosses down", "#/runs/42"],
        )

    def test_sync_uses_the_oldest_read_and_marks_a_failed_refresh_stale(self):
        got = run(
            "(()=>{const good=[%s,%s];const bad=[%s,%s];"
            "return [M.syncState(good,1000),M.syncState(bad,1000)];})()"
            % (
                read({"ok": True}, at=100),
                read({"ok": True}, at=200),
                read({"ok": True}, at=100, error="no answer"),
                read({"ok": True}, at=200),
            )
        )
        self.assertEqual(got[0]["lastSync"], 100)
        self.assertEqual(got[0]["state"], "fresh")
        self.assertEqual(got[1]["lastSync"], 100)
        self.assertEqual(got[1]["state"], "stale")
        self.assertTrue(got[1]["stale"])

    def test_saved_or_overdue_data_is_visible_as_such(self):
        got = run(
            "(()=>{const saved=[%s];const old=[%s];"
            "return [M.syncState(saved,1000),M.syncState(old,86500000)];})()"
            % (
                read({"ok": True}, at=100, saved=True),
                read({"ok": True}, at=100),
            )
        )
        self.assertEqual([got[0]["state"], got[1]["state"]], ["saved", "stale"])

    def test_a_first_failure_has_no_successful_sync_time(self):
        got = run("M.syncState([%s],1000)" % read(error="no answer"))
        self.assertIsNone(got["lastSync"])
        self.assertEqual(got["state"], "error")

    def test_a_partial_first_sync_marks_available_data_stale_when_a_read_fails(self):
        got = run(
            "M.syncState([%s,%s],1000)" % (read({"ok": True}), read(error="no answer"))
        )
        self.assertIsNone(got["lastSync"])
        self.assertTrue(got["stale"])
        self.assertEqual(got["state"], "stale")
