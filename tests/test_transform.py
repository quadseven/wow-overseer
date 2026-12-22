"""Coordinate-transform tests pinned to real, known places.

Orgrimmar and Stormwind world coordinates are common knowledge for 3.3.5
(any GM `.gps` in those cities reproduces them within a few yards). The
assertions are positional truths - which half of which continent - so a
sign flip or axis swap in the transform fails loudly, while small numeric
drift does not.
"""

import unittest

from transform import Geometry

# .gps readings, city centers, 3.3.5a
ORGRIMMAR = (1573.0, -4399.0)  # map 1  (x north+, y west+)
STORMWIND = (-8842.0, 626.0)  # map 0
STOCKADE_MAP = 34  # instance inside Stormwind


class TransformTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geo = Geometry.load(".")

    def test_regions_present(self):
        self.assertEqual(
            set(self.geo.continents),
            {"0", "1", "530", "571", "quelthalas", "azuremyst"},
        )

    def test_every_zone_fits_inside_its_region(self):
        # THE invariant the first review caught being violated: a zone
        # rectangle outside its region's extent renders characters
        # off-canvas, invisibly and uncounted.
        for key, region in self.geo.continents.items():
            for z in region["zones"]:
                self.assertLessEqual(z["left"], region["left"], (key, z["name"]))
                self.assertGreaterEqual(z["right"], region["right"], (key, z["name"]))
                self.assertLessEqual(z["top"], region["top"], (key, z["name"]))
                self.assertGreaterEqual(z["bottom"], region["bottom"], (key, z["name"]))

    def test_blood_elves_route_to_quelthalas_not_outland(self):
        # Silvermoon City, physically map 530: .gps ~ (9738, -7454)
        placed = self.geo.place(530, 9738.0, -7454.0)
        self.assertIsNotNone(placed)
        key, u, v = placed
        self.assertEqual(key, "quelthalas")
        self.assertTrue(0.0 <= u <= 1.0 and 0.0 <= v <= 1.0, (u, v))
        self.assertEqual(self.geo.zone_name(530, 9738.0, -7454.0), "SilvermoonCity")

    def test_outland_proper_still_routes_to_outland(self):
        # Shattrath: .gps ~ (-1863, 5419)
        key, u, v = self.geo.place(530, -1863.0, 5419.0)
        self.assertEqual(key, "530")
        self.assertTrue(0.0 < u < 1.0 and 0.0 < v < 1.0, (u, v))

    def test_point_outside_every_region_clamps_instead_of_vanishing(self):
        key, u, v = self.geo.place(1, 99999.0, 99999.0)
        self.assertEqual(key, "1")
        self.assertTrue(0.0 <= u <= 1.0 and 0.0 <= v <= 1.0, (u, v))

    def test_orgrimmar_lands_in_east_kalimdor(self):
        u, v = self.geo.to_fraction(1, *ORGRIMMAR)
        self.assertTrue(0.0 < u < 1.0 and 0.0 < v < 1.0, (u, v))
        self.assertGreater(u, 0.5, "Orgrimmar is on Kalimdor's eastern side")
        self.assertLess(v, 0.55, "Orgrimmar is in Kalimdor's northern half")

    def test_stormwind_lands_in_southwest_ek(self):
        u, v = self.geo.to_fraction(0, *STORMWIND)
        self.assertTrue(0.0 < u < 1.0 and 0.0 < v < 1.0, (u, v))
        self.assertLess(u, 0.5, "Stormwind is on EK's western side")
        self.assertGreater(v, 0.6, "Stormwind is in EK's southern half")

    def test_axis_orientation_is_wow_not_screen(self):
        # +y is WEST: a more-westerly point must have a SMALLER u.
        u_west, _ = self.geo.to_fraction(0, 0.0, 2000.0)
        u_east, _ = self.geo.to_fraction(0, 0.0, -2000.0)
        self.assertLess(u_west, u_east)
        # +x is NORTH: a more-northerly point must have a SMALLER v.
        _, v_north = self.geo.to_fraction(0, 2000.0, 0.0)
        _, v_south = self.geo.to_fraction(0, -2000.0, 0.0)
        self.assertLess(v_north, v_south)

    def test_instance_dwellers_surface_at_their_entrance(self):
        placed = self.geo.place(STOCKADE_MAP, 0.0, 0.0)  # inside coords irrelevant
        self.assertIsNotNone(placed)
        continent, u, v = placed
        self.assertEqual(continent, "0")
        su, sv = self.geo.to_fraction(0, *STORMWIND)
        self.assertLess(
            abs(u - su) + abs(v - sv), 0.05, "Stockade surfaces beside Stormwind"
        )

    def test_continent_dwellers_place_directly(self):
        self.assertEqual(
            self.geo.place(1, *ORGRIMMAR), ("1", *self.geo.to_fraction(1, *ORGRIMMAR))
        )

    def test_unknown_instance_places_nowhere(self):
        self.assertIsNone(self.geo.place(99999, 0.0, 0.0))

    def test_zone_lookup_names_the_right_zone(self):
        # "Ogrimmar" is not a bug here: WorldMapArea.dbc genuinely spells its
        # internal name that way (a well-known Blizzard typo). We pin the
        # client's own data, not the display spelling.
        self.assertEqual(self.geo.zone_name(1, *ORGRIMMAR), "Ogrimmar")
        self.assertEqual(self.geo.zone_name(0, *STORMWIND), "Stormwind")


class ZoneById(unittest.TestCase):
    def setUp(self):
        from transform import Geometry

        self.geo = Geometry.load(".")

    def test_a_zone_id_names_its_zone(self):
        self.assertEqual(self.geo.zone_by_id(618), "Winterspring")
        self.assertEqual(self.geo.zone_by_id("361"), "Felwood")

    def test_nothing_usable_is_none(self):
        for bad in (None, 0, "", "x", 999999):
            self.assertIsNone(self.geo.zone_by_id(bad), bad)


class GeometryIndexEquivalenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geo = Geometry.load(".")

    @staticmethod
    def _linear_regions(continents: dict, map_id: int):
        out = [
            (key, region)
            for key, region in continents.items()
            if region.get("parent_map") == map_id
        ]
        own = continents.get(str(map_id))
        if own:
            out.append((str(map_id), own))
        return out

    @classmethod
    def _linear_zone_name(cls, continents: dict, map_id: int, x: float, y: float):
        best = None
        best_area = None
        fallback = None
        for _, region in cls._linear_regions(continents, map_id):
            fallback = fallback or region["name"]
            for z in region["zones"]:
                if z["right"] <= y <= z["left"] and z["bottom"] <= x <= z["top"]:
                    area = (z["left"] - z["right"]) * (z["top"] - z["bottom"])
                    if best_area is None or area < best_area:
                        best, best_area = z["name"], area
        return best or fallback

    def test_every_zone_center_matches_independent_linear_scan(self):
        for key, region in self.geo.continents.items():
            map_id = region.get("parent_map")
            if map_id is None:
                map_id = int(key)
            for z in region["zones"]:
                cx = (z["top"] + z["bottom"]) / 2.0
                cy = (z["left"] + z["right"]) / 2.0
                expected_zone = self._linear_zone_name(
                    self.geo.continents, map_id, cx, cy
                )
                self.assertEqual(
                    self.geo.zone_name(map_id, cx, cy),
                    expected_zone,
                    (map_id, z["name"]),
                )
                placed = self.geo.place(map_id, cx, cy)
                self.assertIsNotNone(placed, (map_id, z["name"]))
                area_id = z.get("area_id")
                if area_id:
                    self.assertEqual(
                        self.geo.zone_by_id(area_id), z["name"], (area_id, z["name"])
                    )

    def test_overlapping_boxes_pick_smallest_zone(self):
        # Felwood's box overlaps the west side of Winterspring and is smaller.
        self.assertEqual(self.geo.zone_name(1, 6000.0, -2000.0), "Felwood")
        self.assertEqual(self.geo.zone_name(1, 7500.0, -4500.0), "Winterspring")

    def test_exile_regions_on_map_530_ordered_before_outland(self):
        region_keys = [key for key, _ in self.geo._regions_for(530)]
        self.assertEqual(region_keys, ["azuremyst", "quelthalas", "530"])
        placed = self.geo.place(530, -4000.0, -12000.0)
        self.assertIsNotNone(placed)
        self.assertEqual(placed[0], "azuremyst")
        self.assertEqual(self.geo.zone_name(530, -4000.0, -12000.0), "TheExodar")
        # Out-of-box point on map 530 clamps to "530" and falls back to first region name.
        clamped = self.geo.place(530, 99999.0, 99999.0)
        self.assertEqual(clamped, ("530", 0.0, 0.0))
        self.assertEqual(self.geo.zone_name(530, 99999.0, 99999.0), "Azuremyst Isles")

    def test_zero_area_zone_on_map_571(self):
        # Dalaran has a zero-area box (0, 0, 0, 0) on map 571.
        self.assertEqual(self.geo.zone_name(571, 0.0, 0.0), "Dalaran")
        self.assertEqual(self.geo.zone_by_id(4395), "Dalaran")

    def test_out_of_bounds_clamping_and_fallback(self):
        self.assertEqual(self.geo.place(0, 99999.0, 99999.0), ("0", 0.0, 0.0))
        self.assertEqual(self.geo.zone_name(0, 99999.0, 99999.0), "Eastern Kingdoms")
        self.assertIsNone(self.geo.place(99999, 0.0, 0.0))

    def test_direct_construction_populates_indexes_and_preserves_equality(self):
        continents = {
            "0": {
                "name": "Alpha",
                "left": 100.0,
                "right": 0.0,
                "top": 100.0,
                "bottom": 0.0,
                "zones": [
                    {
                        "name": "FirstTie",
                        "area_id": 10,
                        "left": 50.0,
                        "right": 0.0,
                        "top": 50.0,
                        "bottom": 0.0,
                    },
                    {
                        "name": "SecondTie",
                        "area_id": 10,
                        "left": 50.0,
                        "right": 0.0,
                        "top": 50.0,
                        "bottom": 0.0,
                    },
                    {
                        "name": "SmallInner",
                        "area_id": 11,
                        "left": 20.0,
                        "right": 10.0,
                        "top": 20.0,
                        "bottom": 10.0,
                    },
                ],
            },
            "exile": {
                "name": "Exile Isle",
                "parent_map": 0,
                "left": 200.0,
                "right": 150.0,
                "top": 200.0,
                "bottom": 150.0,
                "zones": [
                    {
                        "name": "ExileZone",
                        "area_id": 12,
                        "left": 190.0,
                        "right": 160.0,
                        "top": 190.0,
                        "bottom": 160.0,
                    }
                ],
            },
        }
        entrances = {"34": {"map": 0, "x": 50.0, "y": 50.0}}
        geo = Geometry(continents=continents, entrances=entrances)
        other = Geometry(continents=continents, entrances=entrances)

        self.assertEqual(geo, other)
        self.assertEqual([k for k, _ in geo._regions_by_map[0]], ["exile", "0"])
        self.assertEqual(
            geo._zones_by_id, {10: "FirstTie", 11: "SmallInner", 12: "ExileZone"}
        )
        self.assertEqual(
            [name for *_, name in geo._zones_by_map[0]],
            ["SmallInner", "ExileZone", "FirstTie", "SecondTie"],
        )
        self.assertEqual(geo.zone_name(0, 15.0, 15.0), "SmallInner")
        self.assertEqual(geo.zone_name(0, 40.0, 40.0), "FirstTie")
        self.assertEqual(geo.zone_by_id(10), "FirstTie")
        self.assertEqual(geo.place(34, 0.0, 0.0), ("0", 0.5, 0.5))

    def test_place_continent_without_regions_returns_none(self):
        geo = Geometry(continents={}, entrances={})
        self.assertIsNone(geo.place(0, 0.0, 0.0))
