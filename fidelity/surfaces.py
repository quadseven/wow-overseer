"""The overseer outputs a scenario can be replayed through (#2281).

A surface is an existing production read path, called unchanged over a
reader, plus a projection of its output into the claim vocabulary the
fixture's `expect` uses. Nothing here decides what the realm credited.
"""

from __future__ import annotations

import re

import guildrun
from apiv2 import chronicle, goal
from apiv2 import run as apiv2_run

_BOSSES = re.compile(r"(\d+) of (\d+) bosses")
_CLEARED = re.compile(r" cleared ")


def run_chronicle(args: dict, reader) -> dict:
    """The Chronicle feed for `args["guilds"]`, as GET /api/v2/chronicle builds it."""
    maps = {int(k): v for k, v in (args.get("maps") or {}).items()}
    payload = chronicle.build(
        reader,
        list(args["guilds"]),
        maps,
        args.get("kin") or [],
        days=args.get("days", chronicle.DAYS),
    )
    if args.get("run") is not None:
        run = int(args["run"])
        payload["items"] = [item for item in payload["items"] if item.get("run") == run]
    return payload


def claims_chronicle(payload: dict) -> dict:
    """Per run in the feed: the boss count it tells and whether it says cleared.

    A run's `kind` is "clear" for every run that finished on its last boss,
    side bosses standing, so what the feed says to a reader is its sentence.
    """
    runs = []
    for item in payload["items"]:
        if "run" not in item:
            continue
        counted = _BOSSES.search(item["text"])
        runs.append(
            {
                "run": item["run"],
                "credited": int(counted.group(1)) if counted else None,
                "of": int(counted.group(2)) if counted else None,
                "clear": bool(_CLEARED.search(item["text"])),
            }
        )
    return {"runs": sorted(runs, key=lambda r: r["run"])}


def run_run(args: dict, reader) -> dict:
    """One run's gear as GET /api/v2/run reads it: the run by id, then its gear
    over the same reader. The boss read is not loot, so it is not asked."""
    view = guildrun.by_id(reader, int(args["run"]))
    gear = apiv2_run._gear(reader, view) if view is not None else []
    return {"run": view, "gear": gear}


def _item_order(claim: dict) -> tuple:
    return (claim["member"], claim["entry"], claim["source"])


def claims_run(payload: dict) -> dict:
    """Per gear item: who it landed on, which item, and how it got there
    (`looted`, `equipped` or `won by loot council`), sorted stably."""
    items = [
        {"member": item["member"], "entry": item["entry"], "source": item["source"]}
        for item in payload["gear"]
    ]
    return {"items": sorted(items, key=_item_order)}


def run_goal(args: dict, reader) -> dict:
    """One guild's goal page as GET /api/v2/goal builds it, uncached."""
    return goal.build(reader, str(args["guild"]))


def claims_goal(payload: dict) -> dict:
    """The goal page's run tallies, and nothing else the page reports."""
    return {"runs": dict(payload["runs"])}


def default_args(surface: str, guilds: list, run_id: int | None = None) -> dict:
    """What the recorder asks `surface` for `guilds`: the site's own dungeon
    names, and no family (so no first-kill items, which need the live roster).
    The run surface is asked for one run id and nothing else, and the goal
    surface for exactly one guild."""
    if surface == "run":
        if run_id is None:
            raise ValueError("the run surface needs a run id")
        return {"run": int(run_id)}
    if surface == "goal":
        if len(guilds) != 1:
            raise ValueError("the goal surface needs exactly one guild")
        return {"guild": str(guilds[0])}
    if surface != "chronicle":
        raise KeyError(surface)
    import achievements

    return {
        "guilds": list(guilds),
        "maps": {str(k): v for k, v in achievements.MAP_NAMES.items()},
    }


SURFACES = {
    "chronicle": (run_chronicle, claims_chronicle),
    "run": (run_run, claims_run),
    "goal": (run_goal, claims_goal),
}
