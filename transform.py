"""World-coordinate -> map-fraction transforms for the live map.

Geometry comes from the committed zones.json + entrances.json sitting flat
beside this module (the image build's shared-dir copy takes top-level files
only - tools/gen_geometry.py documents the generation and the axis
convention: +X north, +Y west, hence both axes flip into screen fractions).

Regions are almost continents: maps 0/1/530/571 plus the two exile regions
(Quel'Thalas, Azuremyst) that are physically on map 530 but far outside
Outland proper. place() routes a map-530 character to whichever region's
extent contains them.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import places

CONTINENT_IDS = {0, 1, 530, 571}


def _inside(region: dict, x: float, y: float) -> bool:
    return (
        region["right"] <= y <= region["left"]
        and region["bottom"] <= x <= region["top"]
    )


def _fraction(region: dict, x: float, y: float) -> tuple[float, float]:
    u = (region["left"] - y) / (region["left"] - region["right"])
    v = (region["top"] - x) / (region["top"] - region["bottom"])
    return u, v


def _index_regions(continents: dict) -> dict[int, tuple[tuple[str, dict], ...]]:
    exiles: dict[int, list[tuple[str, dict]]] = {}
    own: dict[int, tuple[str, dict]] = {}
    for key, region in continents.items():
        parent = region.get("parent_map")
        if parent is not None:
            exiles.setdefault(parent, []).append((key, region))
        try:
            map_id = int(key)
        except (TypeError, ValueError):
            continue
        if str(map_id) == key and region:
            own[map_id] = (key, region)
    out: dict[int, tuple[tuple[str, dict], ...]] = {}
    for map_id in set(exiles) | set(own):
        items = list(exiles.get(map_id, ()))
        if map_id in own:
            items.append(own[map_id])
        out[map_id] = tuple(items)
    return out


def _index_zones_by_id(continents: dict) -> dict[int, str]:
    out: dict[int, str] = {}
    for region in continents.values():
        for z in region.get("zones", ()):
            area_id = z.get("area_id")
            if area_id is not None and area_id not in out:
                out[area_id] = z["name"]
    return out


def _index_zones_by_map(
    regions_by_map: dict[int, tuple[tuple[str, dict], ...]],
) -> tuple[
    dict[int, tuple[tuple[float, float, float, float, str], ...]], dict[int, str]
]:
    zones_by_map: dict[int, tuple[tuple[float, float, float, float, str], ...]] = {}
    fallback_by_map: dict[int, str] = {}
    for map_id, regions in regions_by_map.items():
        fallback = None
        boxes = []
        idx = 0
        for _, region in regions:
            fallback = fallback or region.get("name")
            for z in region.get("zones", ()):
                area = (z["left"] - z["right"]) * (z["top"] - z["bottom"])
                boxes.append(
                    (
                        area,
                        idx,
                        z["right"],
                        z["left"],
                        z["bottom"],
                        z["top"],
                        z["name"],
                    )
                )
                idx += 1
        if fallback:
            fallback_by_map[map_id] = fallback
        boxes.sort()
        zones_by_map[map_id] = tuple(
            (right, left, bottom, top, name)
            for _, _, right, left, bottom, top, name in boxes
        )
    return zones_by_map, fallback_by_map


def _index_instance_placements(
    entrances: dict,
    regions_by_map: dict[int, tuple[tuple[str, dict], ...]],
    place_continent,
) -> dict[int, tuple[str, float, float, str] | None]:
    def _resolve(inst_map: int, seen: set[int]) -> tuple[str, float, float, str] | None:
        if inst_map in seen:
            return None
        entrance = entrances.get(str(inst_map))
        if not entrance:
            return None
        target = entrance["map"]
        if target in CONTINENT_IDS:
            if target not in regions_by_map:
                return None
            placed = place_continent(target, entrance["x"], entrance["y"])
            if placed is None:
                return None
            key, u, v, kind = placed
            named = (
                "instance_entrance_clamped"
                if kind == "clamped"
                else "instance_entrance"
            )
            return key, u, v, named
        seen.add(inst_map)
        return _resolve(target, seen)

    out: dict[int, tuple[str, float, float, str] | None] = {}
    for key, entrance in entrances.items():
        if not entrance:
            continue
        try:
            inst_map = int(key)
        except (TypeError, ValueError):
            continue
        if str(inst_map) == key and inst_map not in CONTINENT_IDS:
            out[inst_map] = _resolve(inst_map, set())
    return out


@dataclass(frozen=True)
class Geometry:
    continents: dict
    entrances: dict
    _regions_by_map: dict[int, tuple[tuple[str, dict], ...]] = field(
        init=False, repr=False, compare=False
    )
    _zones_by_id: dict[int, str] = field(init=False, repr=False, compare=False)
    _zones_by_map: dict[int, tuple[tuple[float, float, float, float, str], ...]] = (
        field(init=False, repr=False, compare=False)
    )
    _fallback_by_map: dict[int, str] = field(init=False, repr=False, compare=False)
    _instance_placements: dict[int, tuple[str, float, float, str] | None] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        regions_by_map = _index_regions(self.continents)
        zones_by_id = _index_zones_by_id(self.continents)
        zones_by_map, fallback_by_map = _index_zones_by_map(regions_by_map)
        object.__setattr__(self, "_regions_by_map", regions_by_map)
        object.__setattr__(self, "_zones_by_id", zones_by_id)
        object.__setattr__(self, "_zones_by_map", zones_by_map)
        object.__setattr__(self, "_fallback_by_map", fallback_by_map)
        object.__setattr__(
            self,
            "_instance_placements",
            _index_instance_placements(
                self.entrances, regions_by_map, self._place_continent
            ),
        )

    @classmethod
    def load(cls, static_dir: str) -> "Geometry":
        with open(os.path.join(static_dir, "zones.json")) as f:
            continents = json.load(f)["continents"]
        with open(os.path.join(static_dir, "entrances.json")) as f:
            entrances = json.load(f)
        return cls(continents=continents, entrances=entrances)

    def _regions_for(self, map_id: int):
        """Exile regions first (smaller, specific), then the map itself."""
        return self._regions_by_map.get(map_id, ())

    def to_fraction(self, map_id: int, x: float, y: float) -> tuple[float, float]:
        return _fraction(self.continents[str(map_id)], x, y)

    def _place_continent(
        self, map_id: int, x: float, y: float
    ) -> tuple[str, float, float, str] | None:
        fallback = None
        for key, region in self._regions_by_map.get(map_id, ()):
            if _inside(region, x, y):
                return key, *_fraction(region, x, y), "measured"
            fallback = (key, region)
        if fallback is None:
            return None
        key, region = fallback
        u, v = _fraction(region, x, y)
        return key, min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0), "clamped"

    def placement(self, map_id: int, x: float, y: float):
        """(region_key, u, v, kind) for any character position, or None.

        Continent dwellers place in whichever region contains them (exile
        regions checked first); a point in none of them clamps into the
        map's own region rather than drawing off-canvas. Instance dwellers
        surface at their instance's overworld entrance; an instance with no
        known entrance places nowhere, so the caller can name those instead
        of guessing. The kind is the honest part a dot alone cannot say:
        measured inside a region, clamped to a region edge, or an instance
        entrance, with a clamped entrance named as both. No zone center is
        ever invented here.
        """
        if map_id in CONTINENT_IDS:
            return self._place_continent(map_id, x, y)
        return self._instance_placements.get(map_id)

    def place(self, map_id: int, x: float, y: float):
        """(region_key, u, v) for any character position, or None."""
        placed = self.placement(map_id, x, y)
        return None if placed is None else placed[:3]

    def zone_by_id(self, zone_id) -> str | None:
        """The zone the WORLD says a character is in, by its area id.

        The core writes `GetZoneId()` into the snapshot beside the position,
        and that id is the game's own answer. zone_name() below is a guess
        from bounding rectangles, and the rectangles overlap: Felwood's box
        is smaller than Winterspring's and covers the west of it, so a
        character standing in Winterspring was captioned "in Felwood". None
        when the id is 0 or not a zone this file draws, so the caller can
        fall back to the guess rather than print nothing.
        """
        try:
            wanted = int(zone_id or 0)
        except (TypeError, ValueError):
            return None
        if not wanted:
            return None
        return self._zones_by_id.get(wanted)

    def zone_name(self, map_id: int, x: float, y: float) -> str:
        """Smallest zone rectangle containing the point, or the region name.

        Zone rectangles overlap (subzones inside parents); smallest wins.
        Exile-region zones are searched too - they belong to map 530.

        A map with no region is an instance, a battleground, an arena or a
        boat, and zones.json holds none of them: it is named by its map
        (places.MAP_NAMES), "The Deadmines" for map 36. This said "an unknown
        place" for every one of them, and the event narration printed it.
        """
        for right, left, bottom, top, name in self._zones_by_map.get(map_id, ()):
            if right <= y <= left and bottom <= x <= top:
                return (
                    name or self._fallback_by_map.get(map_id) or places.map_name(map_id)
                )
        return self._fallback_by_map.get(map_id) or places.map_name(map_id)
