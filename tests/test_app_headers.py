"""Contract tests for structured pageHead headers across all routed views (#748).

Verifies that:
- Every routed view module in app/router.js (all 15 dashboard views plus
  notfound.js) imports and calls pageHead from app/ui.js, and app/views/_members.js
  does not define a private head() helper.
- Every one of the 28 routed dashboard surfaces renders <header class="page-head">
  with a non-empty <h1> and a non-empty dynamic <p class="summary"> above tabs
  and detail tables when reads are populated, and keeps <header class="page-head">
  with <h1> and a non-empty loading or notMeasured() summary when reads are
  loading or unavailable.
"""

from html.parser import HTMLParser
import json
import pathlib
import re
import shutil
import unittest

from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
VIEWS = APP / "views"

# Fictional realm used by router.js and view fixtures (matches test_app_shell.py).
REALM = {
    "families": [
        {"key": "Grug", "names": ["Grug", "Bork"]},
        {"key": "Zug", "names": ["Zug", "Oz"]},
    ],
    "guilds": [
        {"name": "Cave", "family": "Grug"},
        {"name": "Bonkers", "family": "Zug"},
    ],
}

# Minimal browser globals so views that register window/document listeners at
# module load (now.js -> streams.js, guild.js/run.js -> _runs.js) run in Node.
BROWSER_SHIM = """
const noop = () => {};
globalThis.window = globalThis;
globalThis.location = { hash: "#/now" };
globalThis.addEventListener = noop;
globalThis.matchMedia = () => ({ matches: false, addEventListener: noop });
globalThis.localStorage = { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.document = {
  addEventListener: noop, removeEventListener: noop,
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  createElement: () => ({ style: {}, setAttribute: noop, appendChild: noop }),
  documentElement: { setAttribute: noop, getAttribute: () => null },
  head: { appendChild: noop }, body: { appendChild: noop },
};
"""

# All 36 routed surfaces across the 26 routed dashboard view modules in app/router.js
# (notfound.js is the fallback view, tested separately). nextserver is the
# #/next/server preview from #4125, not a nav section; nextclips/nextchat/nextcouncil
# are the #4126 previews beside the production surfaces.
SURFACES = [
    ("now", "#/now"),
    ("family", "#/now/family/grug"),
    ("map", "#/now/map"),
    ("server", "#/now/server"),
    ("guild", "#/guilds/cave"),
    ("guild", "#/guilds/cave/runs"),
    ("guild", "#/guilds/cave/chronicle"),
    ("runs", "#/runs"),
    ("guilds", "#/guilds"),
    ("attention", "#/attention"),
    ("run", "#/runs/391"),
    ("members", "#/members"),
    ("gear", "#/members/gear"),
    ("gear", "#/members/gear/upgrades"),
    ("gear", "#/members/gear/table"),
    ("member", "#/m/Grug"),
    ("quests", "#/quests"),
    ("quests", "#/quests/42"),
    ("gearchanges", "#/gear-changes"),
    ("raid", "#/raid/mc/cave"),
    ("economy", "#/economy"),
    ("economy", "#/economy/auction"),
    ("economy", "#/economy/trades"),
    ("economy", "#/economy/professions"),
    ("economy", "#/economy/bank"),
    ("nexteconomy", "#/next/economy"),
    ("nexteconomy", "#/next/economy/cave"),
    ("nextloot", "#/next/loot"),
    ("nextmap", "#/next/map"),
    ("nextclips", "#/next/clips"),
    ("nextchat", "#/next/chat"),
    ("nextcouncil", "#/next/council"),
    ("gaming", "#/gaming"),
    ("operator", "#/operator"),
    ("nextserver", "#/next/server"),
    ("testraids", "#/test-raids"),
]


def _routed_views():
    """Return every view name referenced by app/router.js."""
    src = (APP / "router.js").read_text(encoding="utf-8")
    return sorted(set(re.findall(r'view:\s*"([a-z]+)"', src)))


def _populated_reads():
    """Minimal fictional server read payloads covering all 28 routed surfaces."""
    roster_members = [
        {
            "name": "Grug",
            "cls": "Warrior",
            "class": "Warrior",
            "level": 60,
            "guild": "Cave",
            "family": "Grug",
            "online": True,
            "ghost": False,
            "alive": True,
            "stuck": False,
            "zone": "Orgrimmar",
            "doing": "Guarding camp",
            "role": "tank",
            "ilvl": 64,
            "score": 820,
        },
        {
            "name": "Bork",
            "cls": "Priest",
            "class": "Priest",
            "level": 58,
            "guild": "Cave",
            "family": "Grug",
            "online": True,
            "ghost": False,
            "alive": True,
            "stuck": False,
            "zone": "Orgrimmar",
            "doing": "Healing party",
            "role": "healer",
            "ilvl": 59,
            "score": 710,
        },
        {
            "name": "Zug",
            "cls": "Mage",
            "class": "Mage",
            "level": 60,
            "guild": "Bonkers",
            "family": "Zug",
            "online": True,
            "ghost": False,
            "alive": True,
            "stuck": False,
            "zone": "Ironforge",
            "doing": "Crafting water",
            "role": "dps",
            "ilvl": 62,
            "score": 780,
        },
    ]
    guild_payload = {
        "guild": "Cave",
        "count": 2,
        "online": 2,
        "faction": "Horde",
        "gaining": [],
        "levels": [60, 58],
        "deaths": {"ghosts": [], "total": 0, "killers": []},
        "class_quests": {"done": 2, "open": 0, "blocked": 0, "rows": []},
        "dungeons": [],
    }
    run_record = {
        "id": 391,
        "guild": "Cave",
        "dungeon": "Ragefire Chasm",
        "instance": "Ragefire Chasm",
        "state": "ended",
        "outcome": "cleared",
        "bosses_done": 4,
        "bosses_total": 4,
        "deaths": 1,
        "started_at": "2026-12-13T10:00:00Z",
        "ended_at": "2026-12-13T10:25:00Z",
        "duration_s": 1500,
        "members": [
            {"name": "Grug", "class": "Warrior", "level": 60, "role": "tank"},
            {"name": "Bork", "class": "Priest", "level": 58, "role": "healer"},
        ],
    }
    return {
        "/api/realm": {
            **REALM,
            "realm": "Test Realm",
            "online": 3,
        },
        "/api/eye": {
            "generated_at": "2026-12-13T12:00:00Z",
            "worldserver": {"up": True, "players": 3, "uptime_s": 7200},
            "tiers": [
                {
                    "key": "worldserver",
                    "label": "Worldserver",
                    "state": "ON",
                    "hue": "ok",
                    "headline": "Up 2h",
                },
                {
                    "key": "bridge",
                    "label": "Bridge",
                    "state": "ON",
                    "hue": "ok",
                    "headline": "Healthy",
                },
            ],
            "ok": True,
        },
        "/api/v2/roll": {"in_progress": False, "state": "idle"},
        "/api/wall": {
            "families": [
                {
                    "key": "Grug",
                    "name": "Grug",
                    "online": 2,
                    "total": 2,
                    "zone": "Orgrimmar",
                    "members": roster_members[:2],
                },
                {
                    "key": "Zug",
                    "name": "Zug",
                    "online": 1,
                    "total": 1,
                    "zone": "Ironforge",
                    "members": roster_members[2:],
                },
            ],
        },
        "/api/v2/roster": {"members": roster_members, "count": len(roster_members)},
        "/api/v3/now": {
            "generated_at": 1700000000,
            "version": "3",
            "partial": False,
            "sources": {
                "shell": {"state": "ok"},
                "eye": {"state": "ok"},
                "roster": {"state": "ok"},
                "runs": {"state": "ok"},
                "readiness": {"state": "ok"},
            },
            "unknowns": [],
            "data": {
                "shell": {"families": [], "guilds": []},
                "realm": {
                    "verdict": {"tone": "ok", "label": "Realm is up"},
                    "worst_tier": None,
                    "tiers": [{"key": "REALM", "state": "ON"}],
                    "strip": [{"label": "IN WORLD", "value": 3}],
                    "honest": "",
                },
                "attention": [],
                "attention_total": 0,
                "guilds": [],
                "runs": [],
                "families": [],
                "recent_runs": [],
            },
        },
        "/api/v3/test-raids": {
            "generated_at": 1700000000,
            "partial": False,
            "sources": {"records": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {"raids": []},
        },
        "/api/v3/server": {
            "generated_at": 1700000000,
            "partial": False,
            "sources": {"eye": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "verdict": {
                    "tone": "ok",
                    "label": "Realm up",
                    "tiers_on": 1,
                    "tiers_total": 1,
                    "stale": False,
                },
                "eye": {
                    "checked_at": 1700000000,
                    "stale": False,
                    "tiers": [
                        {
                            "tier": "world",
                            "state": "ON",
                            "value": "up",
                            "headline": "World up",
                            "switch": "",
                            "expanded": False,
                        }
                    ],
                    "strip": [],
                },
                "whats_live": {
                    "expanded": False,
                    "checked_at": 1700000000,
                    "bridge": {},
                    "realm": {"state": "UP"},
                    "prs": [],
                    "unmeasured": [],
                },
                "upstream": {
                    "expanded": False,
                    "checked_at": 1700000000,
                    "state": "ready",
                    "rows": [],
                },
            },
        },
        "/api/v3/attention": {
            "data": {
                "attention": [
                    {
                        "id": "stuck:Grug",
                        "kind": "stuck",
                        "severity": 2,
                        "tone": "warn",
                        "subject": "Grug",
                        "problem": "Waiting for a vendor within reach",
                        "since": 1700000000,
                        "guild": "Cave",
                        "family": "Grug",
                        "to": {"type": "member", "id": "Grug"},
                        "zone": "Orgrimmar",
                        "class": "Warrior",
                        "level": 60,
                    }
                ],
                "attention_total": 1,
                "families": [],
                "runs": [],
                "recent_runs": [],
            }
        },
        "/shapes.json": {
            "Kalimdor": {"zones": [], "bounds": [0, 0, 100, 100]},
            "Eastern Kingdoms": {"zones": [], "bounds": [0, 0, 100, 100]},
        },
        "/api/map": {
            "dots": [
                {
                    "name": "Grug",
                    "class": "Warrior",
                    "level": 60,
                    "guild": "Cave",
                    "family": "Grug",
                    "continent": "Kalimdor",
                    "zone": "Orgrimmar",
                    "x": 50,
                    "y": 50,
                    "online": True,
                    "alive": True,
                }
            ],
            "players": [
                {
                    "name": "Grug",
                    "class": "Warrior",
                    "level": 60,
                    "guild": "Cave",
                    "family": "Grug",
                    "map": 1,
                    "zone": "Orgrimmar",
                    "x": 1600,
                    "y": -4400,
                    "online": True,
                    "alive": True,
                },
            ],
            "instances": [],
        },
        "/api/v2/achievements": {"items": [], "earned": 0, "total": 0},
        "/api/v2/achievements?guild=cave": {"items": [], "earned": 0, "total": 0},
        "/api/live": {"streams": []},
        "/api/spectate": {"active": None},
        "/api/agenda?family=Grug": {
            "family": "Grug",
            "doing": "Clearing Ragefire Chasm",
            "goal": "Reach level 60",
            "stalled": False,
            "members": roster_members[:2],
        },
        "/api/agenda?family=Zug": {
            "family": "Zug",
            "doing": "Questing in Dun Morogh",
            "goal": "Finish class quest",
            "stalled": False,
            "members": roster_members[2:],
        },
        "/api/family?family=Grug": {
            "family": "Grug",
            "members": roster_members[:2],
            "level": 59,
            "zone": "Orgrimmar",
            "doing": "Clearing Ragefire Chasm",
        },
        "/api/family?family=Zug": {
            "family": "Zug",
            "members": roster_members[2:],
            "level": 60,
            "zone": "Ironforge",
            "doing": "Questing in Dun Morogh",
        },
        "/api/levelroute?family=Grug": {"steps": []},
        "/api/needs?family=Grug": {"items": []},
        "/api/questlog?family=Grug": {"quests": []},
        "/api/auras": {"members": []},
        "/api/meter": {"members": []},
        "/api/v2/zone-danger": {"zones": [], "measured": True},
        "/api/v2/upstream": {"components": []},
        "/api/v2/whats-live": {"items": []},
        "/api/v2/guild?guild=cave": guild_payload,
        "/api/v2/guild?guild=bonkers": {
            **guild_payload,
            "guild": "Bonkers",
            "count": 1,
            "online": 1,
        },
        "/api/v2/series?guild=cave": {"points": []},
        "/api/v2/series?guild=bonkers": {"points": []},
        "/api/v2/stuck": {"items": [], "count": 0},
        "/api/guildruns": [run_record],
        "/api/v2/run?id=391": {"run": run_record},
        "/api/v2/dungeonups?family=grug": {"items": []},
        "/api/runtimeline": {"events": []},
        "/api/guildseats": {"seats": []},
        "/api/v2/chronicle": {"items": []},
        "/api/v2/chronicle?guild=cave": {"items": []},
        "/api/loot": {"stories": [], "empty": "none", "basis": ""},
        "/api/clips": {"clips": []},
        "/api/recap": {"families": []},
        "/api/council": {"families": []},
        "/api/guildchat?guild=Cave": {"guild": "Cave", "ready": True, "asks": []},
        "/api/v2/journeys?guild=cave": {"journeys": []},
        "/api/armory": {
            "families": [
                {
                    "family": "Grug",
                    "members": [
                        {
                            "name": "Grug",
                            "class": "Warrior",
                            "level": 60,
                            "ilvl": 64,
                            "slots": {},
                        }
                    ],
                }
            ],
        },
        "/api/guildgear": {
            "members": [
                {
                    "name": "Grug",
                    "guild": "Cave",
                    "family": "Grug",
                    "class": "Warrior",
                    "level": 60,
                    "role": "tank",
                    "ilvl": 64,
                    "score": 820,
                    "slots": {},
                },
                {
                    "name": "Bork",
                    "guild": "Cave",
                    "family": "Grug",
                    "class": "Priest",
                    "level": 58,
                    "role": "healer",
                    "ilvl": 59,
                    "score": 710,
                    "slots": {},
                },
            ],
        },
        "/api/upgrades?name=Grug": {
            "name": "Grug",
            "slots": [
                {
                    "slot": "Head",
                    "worn": {
                        "entry": 100,
                        "name": "Iron Helm",
                        "quality": 2,
                        "score": 30,
                    },
                    "best": {
                        "entry": 200,
                        "name": "Valor Helm",
                        "quality": 3,
                        "score": 55,
                    },
                    "delta": 25,
                }
            ],
        },
        "/api/v2/questers": {
            "members": [{"name": "Grug", "completed": 12, "active": 3}]
        },
        "/api/v2/quests": {
            "totals": {"quests": 120, "completed": 95, "broken": 2, "taken": 10},
            "quests": [
                {
                    "id": 42,
                    "title": "Test Quest",
                    "level": 20,
                    "zone_name": "Barrens",
                    "status": "completed",
                    "faction": "horde",
                }
            ],
            "total": 1,
        },
        "/api/v2/quests/42": {
            "quest": {
                "id": 42,
                "title": "Test Quest",
                "level": 20,
                "zone_name": "Barrens",
                "status": "completed",
                "faction": "horde",
            },
            "attempts": [{"who": "Grug", "outcome": "completed"}],
        },
        "/api/v2/gear/changes": {
            "changes": [
                {
                    "name": "Grug",
                    "class": "Warrior",
                    "guild": "Cave",
                    "slot": "Head",
                    "old_item": {"entry": 100, "name": "Iron Helm", "quality": 2},
                    "new_item": {"entry": 200, "name": "Valor Helm", "quality": 3},
                    "at": "2026-12-13T11:00:00Z",
                }
            ],
            "count": 1,
        },
        "/api/raidgoals": {
            "line": "Molten Core requires 40 level-60 attuned raiders.",
            "guilds": [
                {
                    "guild": "Cave",
                    "headline": "Cave has 2 of 40 seated raiders ready for Molten Core.",
                    "ready": 2,
                    "target": 40,
                    "blockers": [],
                    "gates": [],
                    "milestones": [],
                    "raiders": [],
                }
            ],
        },
        "/api/v2/raidteams?guild=cave": {
            "guild": "Cave",
            "gaps": {"tanks": 0, "healers": 0, "damage": 1},
            "seats": [
                [
                    {
                        "name": "Grug",
                        "approved": "Grug",
                        "seat": "tank",
                        "class": "Warrior",
                    },
                    {
                        "name": "Bork",
                        "approved": "Bork",
                        "seat": "healer",
                        "class": "Priest",
                    },
                ]
            ],
            "members": {
                "Grug": {
                    "level": 60,
                    "class": "Warrior",
                    "attuned": True,
                    "fire_resistance": 150,
                },
                "Bork": {
                    "level": 58,
                    "class": "Priest",
                    "attuned": False,
                    "fire_resistance": 40,
                },
            },
        },
        "/api/v2/ragnaros?guild=cave": {
            "guild": "Cave",
            "ready": 1,
            "total": 2,
            "blockers": [],
            "roster": [
                [
                    {
                        "name": "Grug",
                        "class": "Warrior",
                        "seat": "tank",
                        "level": 60,
                        "class_quests": True,
                        "attuned": False,
                        "fire_resistance": 0,
                    }
                ]
            ],
        },
        "/api/wealth": {
            "members": [
                {
                    "name": "Grug",
                    "class": "Warrior",
                    "present": True,
                    "money": {"total": 150000},
                    "room": {"percent": 50, "tone": ""},
                    "capacity": {"used": 8, "slots": 16},
                    "containers": [],
                    "guild": "Cave",
                },
                {
                    "name": "Bork",
                    "class": "Priest",
                    "present": True,
                    "money": {"total": 100000},
                    "room": {"percent": 40, "tone": ""},
                    "capacity": {"used": 6, "slots": 16},
                    "containers": [],
                    "guild": "Cave",
                },
            ],
            "sides": [{"family": "Grug", "guild": "Cave", "names": ["Grug", "Bork"]}],
            "family": {
                "Grug": {"money": {"total": 250000}},
                "finding": {
                    "lead": "All bags have room",
                    "detail": "2 members checked",
                    "tone": "ok",
                },
            },
            "auctions": {
                "listings": [
                    {
                        "item": {
                            "entry": 2589,
                            "name": "Linen Cloth",
                            "quality": 1,
                            "icon": "inv_fabric_linen_01",
                            "count": 20,
                        },
                        "owner": "Grug",
                        "has_bid": False,
                        "start": {"total": 150},
                        "bid": {"total": 0},
                        "buyout_label": "2s",
                        "buyout": {"total": 200},
                        "expires_at": None,
                    }
                ],
                "any": True,
                "tracked": False,
                "caveat": "Live only.",
            },
        },
        "/api/trades": {
            "family": "Grug",
            "line": "Grug",
            "trades": [
                {
                    "skill": 164,
                    "name": "blacksmithing",
                    "held": True,
                    "holders": [{"who": "Grug", "value": 275}],
                    "assigned": ["Grug"],
                    "missing": [],
                    "missing_count": 0,
                    "trainer_line": "trained",
                }
            ],
        },
        "/api/client/guildbank?name=Grug": {
            "guild": "Cave",
            "gold_copper": 500000,
            "tabs": [{"name": "Mats", "used": 12, "capacity": 98, "items": []}],
        },
        "/api/client/guildbank?name=Zug": {
            "guild": "Bonkers",
            "gold_copper": 300000,
            "tabs": [{"name": "Mats", "used": 8, "capacity": 98, "items": []}],
        },
        "/api/v2/operator": {"enabled": True},
        "/api/decree": {"recent": [], "pending": []},
        "/api/v3/loot?limit=30": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"loot": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "stories": [
                    {
                        "id": 101,
                        "id_kind": "item_guid",
                        "item": {
                            "entry": 19019,
                            "name": "Azure Blade",
                            "quality": 4,
                            "quality_name": "epic",
                        },
                        "guild": "Cave",
                        "line": "Grug won Azure Blade in Molten Core.",
                        "at": "2026-12-13T11:55:00Z",
                        "since": "2026-12-13T11:50:00Z",
                    }
                ],
                "empty": "Nothing notable in the last fortnight.",
                "basis": "notable drops from the last 14 days",
                "page": {
                    "limit": 30,
                    "returned": 1,
                    "next_cursor": None,
                    "more_in_window": False,
                    "source_limit": 2000,
                    "source_rows": 1,
                    "source_stories": 1,
                    "source_at_limit": False,
                },
            },
        },
        "/api/v3/economy": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"guilds": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "guilds": [
                    {
                        "name": "Cave",
                        "members": 2,
                        "purse_copper": 10000,
                        "bank_money_copper": 5000,
                        "bank": {"tabs": 1, "stacks": 2},
                        "auctions": {
                            "live_listings": 1,
                            "listings_with_bid": 0,
                            "live_bids": 0,
                            "completed_sales": None,
                        },
                        "trades": {
                            "trades_held": 1,
                            "holdings": 1,
                            "professions": [
                                {
                                    "skill": 171,
                                    "name": "Alchemy",
                                    "holders": 1,
                                    "best_skill": 300,
                                    "capped_holders": 1,
                                }
                            ],
                        },
                    }
                ],
                "basis": {"purse": "saved character money"},
            },
        },
        "/api/v3/guildbank": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"guildbank": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "guild": "Cave",
                "tabs": [{"tab": 0, "name": "Mats", "used_in_read": 1, "total": 98}],
                "items": [
                    {
                        "tab": 0,
                        "tab_name": "Mats",
                        "slot": 0,
                        "entry": 2589,
                        "name": "Linen Cloth",
                        "count": 20,
                        "quality": 1,
                        "quality_name": "common",
                        "category": "cloth",
                        "icon": None,
                    }
                ],
                "item_total": 1,
                "items_in_read": 1,
                "matched_in_read": 1,
                "truncated": False,
                "next_cursor": None,
            },
        },
        "/api/v3/map": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"map": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "continent": "0",
                "continents": [
                    {"id": "0", "name": "Eastern Kingdoms", "placed": 1},
                ],
                "members": [
                    {
                        "name": "Grug",
                        "level": 60,
                        "map_id": 0,
                        "faction": "horde",
                        "zone": "Elwynn Forest",
                        "combat": False,
                        "bot": True,
                        "age_seconds": 5,
                        "continent": "0",
                        "u": 0.5,
                        "v": 0.5,
                        "placement": "measured",
                        "instance": False,
                    }
                ],
                "instance_members": [],
                "other_continents": [],
                "unplaced_members": [],
                "freshest_seconds": 5,
            },
        },
        "/api/v3/clips?limit=30": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"clips": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "clips": [
                    {
                        "id": 101,
                        "at": "2026-12-13T11:55:00Z",
                        "kind": "loot",
                        "character": "Grug",
                        "view_owner": "Grug",
                        "subject": "Azure Blade",
                        "url": "/clips/clip-101.mp4",
                    }
                ],
                "empty": "No clips have been saved yet.",
                "page": {
                    "limit": 30,
                    "returned": 1,
                    "next_cursor": None,
                    "more_in_window": False,
                    "source_limit": 200,
                    "source_clips": 1,
                    "source_at_limit": False,
                },
            },
        },
        "/api/v3/chat?channel=guild&guild=cave&limit=50&hours=24": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"chat": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "channel": "guild",
                "guild": "Cave",
                "order": "newest first",
                "markup": "stripped",
                "lines": [
                    {
                        "id": 101,
                        "speaker": "Grug",
                        "channel": "guild",
                        "text": "Hello the guild.",
                        "at": "2026-12-13T11:55:00Z",
                    }
                ],
                "page": {
                    "limit": 50,
                    "hours": 24,
                    "returned": 1,
                    "raw_scanned": 1,
                    "addon_dropped": 0,
                    "older_raw_rows": False,
                    "next_cursor": None,
                },
            },
        },
        "/api/v3/council?family=Grug": {
            "generated_at": 1700000000,
            "version": "x",
            "partial": False,
            "sources": {"council": {"state": "ok", "checked_at": 1700000000}},
            "unknowns": [],
            "data": {
                "family": "Grug",
                "families": ["Grug", "Zug"],
                "title": "Grug's family, Horde",
                "faction": "Horde",
                "members": ["Grug", "Bork"],
                "holds_council": True,
                "state": "sitting",
                "note": "",
                "quiet": "",
                "undecided": "",
                "sitting": {
                    "lines": [
                        {
                            "who": "Grug",
                            "hue": "gold",
                            "text": "We should raid.",
                            "at": "2026-12-13T11:55:00Z",
                            "thought_id": 1,
                        }
                    ],
                    "spoke": ["Grug"],
                    "first_thought_id": 1,
                    "last_thought_id": 1,
                    "may_be_cut": False,
                },
                "consensus": {
                    "label": "DECIDED BY THE COUNCIL",
                    "decision": "Run Molten Core.",
                    "beneficiary": "Grug",
                    "kind": "raid",
                    "proposer": "Grug",
                    "spoke": 2,
                    "speakers": ["Grug", "Bork"],
                    "silent": [],
                    "family": 2,
                    "who_line": "Grug proposed; Bork spoke.",
                    "when_line": "5m ago",
                    "in_effect": True,
                    "next_line": "Muster at eight.",
                    "sitting": [],
                    "older": [],
                    "at": "2026-12-13T11:55:00Z",
                },
                "source": {"rows": 1, "limit": 2000, "at_limit": False},
            },
        },
    }


class _HeaderParser(HTMLParser):
    """Extract the first <header class="page-head"> and its position vs tabs/tables."""

    def __init__(self):
        super().__init__()
        self.events = []
        self._in_header = False
        self._header_depth = 0
        self._in_h1 = False
        self._in_summary = False
        self.header_found = False
        self.h1_parts = []
        self.summary_parts = []
        self.summary_found = False

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if tag == "header" and "page-head" in classes and not self.header_found:
            self.header_found = True
            self._in_header = True
            self._header_depth = 1
            self.events.append("page-head")
            return
        if self._in_header:
            if tag == "header":
                self._header_depth += 1
            elif tag == "h1":
                self._in_h1 = True
            elif tag == "p" and "summary" in classes and not self.summary_found:
                self._in_summary = True
                self.summary_found = True
            return
        if tag == "nav" and "tabs" in classes:
            self.events.append("tabs")
        elif tag == "table":
            self.events.append("table")

    def handle_endtag(self, tag):
        if not self._in_header:
            return
        if tag == "h1":
            self._in_h1 = False
        elif tag == "p" and self._in_summary:
            self._in_summary = False
        elif tag == "header":
            self._header_depth -= 1
            if self._header_depth <= 0:
                self._in_header = False

    def handle_data(self, data):
        if self._in_h1:
            self.h1_parts.append(data)
        if self._in_summary:
            self.summary_parts.append(data)


def inspect_header(markup):
    """Parse rendered view markup and return header contract facts."""
    parser = _HeaderParser()
    parser.feed(markup)
    h1_text = " ".join("".join(parser.h1_parts).split())
    summary_text = " ".join("".join(parser.summary_parts).split())
    first_content = next(
        (idx for idx, kind in enumerate(parser.events) if kind in ("tabs", "table")),
        None,
    )
    head_index = (
        parser.events.index("page-head") if "page-head" in parser.events else None
    )
    above_content = head_index is not None and (
        first_content is None or head_index < first_content
    )
    return {
        "has_header": parser.header_found,
        "h1": h1_text,
        "has_summary": parser.summary_found,
        "summary": summary_text,
        "above_content": above_content,
    }


def validate_surface_header(markup, label, require_summary=True):
    """Validate that rendered markup satisfies the #748 pageHead contract."""
    info = inspect_header(markup)
    if not info["has_header"]:
        raise AssertionError(f"{label}: missing <header class='page-head'>")
    if not info["h1"]:
        raise AssertionError(f"{label}: missing or empty <h1> inside page-head")
    if not info["above_content"]:
        raise AssertionError(
            f"{label}: <header class='page-head'> must appear above tabs and tables"
        )
    if not require_summary:
        return info
    if not info["has_summary"]:
        raise AssertionError(f"{label}: missing <p class='summary'> inside page-head")
    summary = info["summary"]
    if not summary or summary in ("0", "-"):
        raise AssertionError(
            f"{label}: header summary must be non-empty plain language, got {summary!r}"
        )
    if not summary.isascii():
        raise AssertionError(f"{label}: header summary must be ASCII-only: {summary!r}")
    return info


def _resolve_surfaces():
    """Resolve all 28 surface hashes through app/router.js."""
    hashes = [h for _, h in SURFACES]
    return node_module(
        "router.js",
        """
const out = %s.map((hash) => {
  const parsed = M.parse(hash);
  const resolved = M.resolve(parsed);
  return { hash, query: parsed.query, ...resolved };
});
console.log(JSON.stringify(out));
"""
        % json.dumps(hashes),
        realm=REALM,
    )


def _render_view_states(view, routes, populated_reads):
    """Render one view's resolved routes under populated, loading, and failed states."""
    script = """
const mod = M.default;
const API = await import(APP_ROOT + "api.js");
const routes = %s;
const populated = %s;
const lookup = (map, path) => {
  if (Object.prototype.hasOwnProperty.call(map, path)) {
    return { data: map[path], at: 1, error: null, failures: 0, loading: false };
  }
  const base = path.split("?")[0];
  if (Object.prototype.hasOwnProperty.call(map, base)) {
    return { data: map[base], at: 1, error: null, failures: 0, loading: false };
  }
  return { data: undefined, at: 0, error: null, failures: 0, loading: true };
};
const out = {};
for (const route of routes) {
  const base = {
    view: route.view,
    section: route.section,
    params: route.params,
    query: route.query,
    hash: route.hash,
    isPhone: false,
    previousVisit: 0,
  };
  const loading = String(mod.render({
    ...base,
    get: () => ({ data: undefined, at: 0, error: null, failures: 0, loading: true }),
  }));
  const failed = String(mod.render({
    ...base,
    get: () => ({ data: undefined, at: 0, error: "503", failures: 1, loading: false }),
  }));
  out[route.hash] = { loading, failed };
}
globalThis.fetch = async (url) => {
  const r = lookup(populated, url);
  if (r.data !== undefined) {
    return { ok: true, status: 200, json: async () => r.data, text: async () => JSON.stringify(r.data) };
  }
  return { ok: false, status: 503, text: async () => "unavailable" };
};
const toSeed = new Set();
for (const route of routes) {
  const ctx = {
    view: route.view,
    section: route.section,
    params: route.params,
    query: route.query,
    hash: route.hash,
    isPhone: false,
    previousVisit: 0,
    get: (p) => lookup(populated, p),
  };
  if (typeof mod.reads === "function") {
    for (const p of mod.reads(ctx)) toSeed.add(p);
  }
}
await Promise.all([...toSeed].map((p) => API.load(p).catch(() => {})));
for (const route of routes) {
  const base = {
    view: route.view,
    section: route.section,
    params: route.params,
    query: route.query,
    hash: route.hash,
    isPhone: false,
    previousVisit: 0,
  };
  out[route.hash].populated = String(mod.render({ ...base, get: (p) => lookup(populated, p) }));
}
console.log(JSON.stringify(out));
process.exit(0);
""" % (
        json.dumps(routes),
        json.dumps(populated_reads),
    )
    return node_module(f"views/{view}.js", script, realm=REALM, setup=BROWSER_SHIM)


class HeaderStructureContract(unittest.TestCase):
    """Static source checks enforcing #748 acceptance criteria across app/views/."""

    def test_every_routed_view_imports_and_calls_page_head(self):
        views = _routed_views()
        # Acceptance criterion (#748): all routed dashboard views (+ notfound)
        # import and call pageHead from app/ui.js instead of hand-rolling headers.
        self.assertEqual(len(views), 27, views)
        for view in views:
            src = (VIEWS / f"{view}.js").read_text(encoding="utf-8")
            self.assertRegex(
                src,
                r'import\s*\{[^}]*\bpageHead\b[^}]*\}\s*from\s*["\']\.\./ui\.js["\']',
                f"{view}.js must import pageHead from ../ui.js",
            )
            self.assertRegex(
                src,
                r"\bpageHead\s*\(",
                f"{view}.js must call pageHead()",
            )
            self.assertNotIn(
                '<header class="page-head',
                src,
                f"{view}.js must not hand-roll <header class='page-head'>",
            )

    def test_members_helper_does_not_define_private_head(self):
        # Acceptance criterion (#748): app/views/_members.js no longer defines head().
        src = (VIEWS / "_members.js").read_text(encoding="utf-8")
        self.assertNotRegex(src, r"\bfunction\s+head\s*\(")

    @unittest.skipUnless(
        shutil.which("node"), "node is needed to run the app's modules"
    )
    def test_surface_matrix_covers_every_dashboard_view(self):
        # Acceptance criterion (#748): every routed dashboard view, 36 routed surfaces.
        self.assertEqual(len(SURFACES), 36)
        covered_views = {view for view, _ in SURFACES}
        expected_views = set(_routed_views()) - {"notfound"}
        self.assertEqual(covered_views, expected_views)

        hashes = [h for _, h in SURFACES]
        resolved = node_module(
            "router.js",
            "console.log(JSON.stringify(%s.map((h) => M.resolve(M.parse(h)))));"
            % json.dumps(hashes),
            realm=REALM,
        )
        for (expected_view, hash_str), got in zip(SURFACES, resolved, strict=True):
            self.assertEqual(
                got.get("view"),
                expected_view,
                f"{hash_str} resolved to {got!r}, expected view {expected_view!r}",
            )


class HeaderContractChecker(unittest.TestCase):
    """Negative and positive unit tests for validate_surface_header."""

    def test_rejects_missing_page_head(self):
        with self.assertRaises(AssertionError):
            validate_surface_header(
                "<div><h1>Now</h1><p class='summary'>Ok.</p></div>", "x"
            )

    def test_rejects_missing_or_blank_h1(self):
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<header class="page-head"><p class="summary">Ok.</p></header>', "x"
            )
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<header class="page-head"><h1>   </h1><p class="summary">Ok.</p></header>',
                "x",
            )

    def test_rejects_missing_or_blank_summary(self):
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<header class="page-head"><h1>Now</h1></header>', "x"
            )
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<header class="page-head"><h1>Now</h1><p class="summary">   </p></header>',
                "x",
            )

    def test_rejects_placeholder_zero_or_dash_summary(self):
        for bad in ("0", "-"):
            with self.assertRaises(AssertionError):
                validate_surface_header(
                    f'<header class="page-head"><h1>Now</h1><p class="summary">{bad}</p></header>',
                    "x",
                )

    def test_rejects_page_head_after_tabs_or_table(self):
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<nav class="tabs"></nav><header class="page-head"><h1>Now</h1><p class="summary">Ok.</p></header>',
                "x",
            )
        with self.assertRaises(AssertionError):
            validate_surface_header(
                '<table></table><header class="page-head"><h1>Now</h1><p class="summary">Ok.</p></header>',
                "x",
            )

    def test_accepts_valid_page_head_above_tabs_and_table(self):
        info = validate_surface_header(
            '<header class="page-head"><h1>Now</h1><p class="summary">All clear.</p></header><nav class="tabs"></nav><table></table>',
            "x",
        )
        self.assertEqual(info["h1"], "Now")
        self.assertEqual(info["summary"], "All clear.")


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class RoutedSurfaceHeaders(unittest.TestCase):
    """Runtime contract tests rendering all 28 routed surfaces in Node."""

    def test_all_routed_surfaces_render_page_head_with_dynamic_summary(self):
        populated = _populated_reads()
        by_view = {}
        for route in _resolve_surfaces():
            by_view.setdefault(route["view"], []).append(route)

        for view, routes in by_view.items():
            rendered = _render_view_states(view, routes, populated)
            for route in routes:
                hash_str = route["hash"]
                states = rendered[hash_str]
                with self.subTest(surface=hash_str):
                    pop_info = validate_surface_header(
                        states["populated"], f"{hash_str} (populated)"
                    )
                    load_info = validate_surface_header(
                        states["loading"], f"{hash_str} (loading)"
                    )
                    fail_info = validate_surface_header(
                        states["failed"], f"{hash_str} (failed)"
                    )
                    # Acceptance criterion (#748): the summary is derived from
                    # server reads rather than a static placeholder, so the
                    # populated summary must differ from both the loading and
                    # failed/unavailable fallbacks.
                    self.assertNotEqual(
                        pop_info["summary"],
                        fail_info["summary"],
                        f"{hash_str}: populated summary matched failed fallback ({pop_info['summary']!r})",
                    )
                    self.assertNotEqual(
                        pop_info["summary"],
                        load_info["summary"],
                        f"{hash_str}: populated summary matched loading fallback ({pop_info['summary']!r})",
                    )

    def test_notfound_view_renders_page_head_with_h1(self):
        markup = node_module(
            "views/notfound.js",
            """
const out = M.default.render({ hash: "#/missing", params: {}, query: {}, get: () => ({}) });
console.log(JSON.stringify(String(out)));
""",
        )
        info = validate_surface_header(markup, "#/missing", require_summary=False)
        # Oracle source: app/views/notfound.js passes "Not found" as the first (title) argument of pageHead, which renders the h1.
        self.assertEqual(info["h1"], "Not found")
