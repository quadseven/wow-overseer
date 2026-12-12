"""Pure payload builder for the live map: snapshot rows -> JSON-shaped dict.

The HTTP adapter (map_server.py) does IO and nothing else; everything the
page renders is decided here, which is the test seam.
"""

from __future__ import annotations

import places
from core import _ALLIANCE_RACES, _HORDE_RACES
from transform import CONTINENT_IDS, Geometry


def _member(r: dict, age: int) -> dict:
    return {
        "name": r["name"],
        "level": r["level"],
        "map_id": int(r["map_id"]),
        "faction": "alliance"
        if r["race"] in _ALLIANCE_RACES
        else "horde"
        if r["race"] in _HORDE_RACES
        else "neutral",
        "combat": bool(r["in_combat"]),
        "bot": bool(r["is_bot"]),
        "age_seconds": age,
    }


def build_payload(rows: list[dict], geo: Geometry) -> dict:
    dots = []
    unplaced_members = []
    freshest = None
    for r in rows:
        age = int(r["age_seconds"])
        freshest = age if freshest is None else min(freshest, age)
        member = _member(r, age)
        placed = geo.placement(r["map_id"], r["pos_x"], r["pos_y"])
        if placed is None:
            # Named, with only the facts the snapshot recorded: no dot, no
            # placement and no guessed position ride with an unplaced member.
            unplaced_members.append({**member, "zone": places.map_name(r["map_id"])})
            continue
        continent, u, v, placement = placed
        # An exile region key is not its map id, so instance is judged by
        # the recorded map, never by comparing the two.
        in_instance = int(r["map_id"]) not in CONTINENT_IDS
        dots.append(
            {
                **member,
                "continent": continent,
                "u": round(u, 4),
                "v": round(v, 4),
                "placement": placement,
                # Inside an instance the zone is the instance: "The
                # Deadmines", never "inside an instance".
                "zone": geo.zone_name(r["map_id"], r["pos_x"], r["pos_y"])
                if not in_instance
                else places.map_name(r["map_id"]),
                "instance": in_instance,
            }
        )
    return {
        "dots": dots,
        "unplaced": len(unplaced_members),
        "unplaced_members": unplaced_members,
        "freshest_seconds": freshest,
    }
