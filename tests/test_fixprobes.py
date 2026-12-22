"""Every file in fixprobes/ holds one probe that can fail (#4453).

The refusal test runs over the package, so a probe that its fix's own past already
passes cannot merge. Each probe's own rows are in tests/test_fixprobe_<number>.py.
"""

import itertools
import pathlib
import sys
import tempfile
import unittest

import fixproof
import fixprobes
from _probe_world import World
from fixproof import NO_CHANCE
from liveproof.run import check_select_only

HERE = pathlib.Path(__file__).parent


class TheFile(unittest.TestCase):
    def test_no_probe_is_refused(self):
        for probe in fixprobes.PROBES:
            with self.subTest(pr=probe.pr):
                self.assertEqual(fixproof.refusals(probe), [])

    def test_every_file_is_read_and_no_two_share_a_number(self):
        read = [p.pr for p in fixprobes.PROBES]
        files = {p.stem for p in (HERE.parent / "fixprobes").glob("[!_]*.py")}
        self.assertEqual(files, {"pr%d" % pr for pr in read})
        self.assertEqual(read, sorted(set(read)))

    def test_the_fixes_the_ticket_names_each_have_one(self):
        read = {p.pr for p in fixprobes.PROBES}
        self.assertLessEqual({4439, 4440, 4442, 4444, 4445, 4446}, read)

    def test_each_probe_has_a_test_of_its_own_rows(self):
        for probe in fixprobes.PROBES:
            with self.subTest(pr=probe.pr):
                self.assertTrue((HERE / ("test_fixprobe_%d.py" % probe.pr)).is_file())

    def test_every_read_is_one_plain_select(self):
        for probe in fixprobes.PROBES:
            for sql in (
                *fixproof.count_sql(probe, 1, 2),
                fixproof.shown_sql(probe, 1, 2),
            ):
                with self.subTest(pr=probe.pr, sql=sql[:60]):
                    check_select_only(sql)
                    self.assertNotIn("{", sql)

    def test_every_probe_reads_no_chance_on_an_empty_realm(self):
        for probe in fixprobes.PROBES:
            with self.subTest(pr=probe.pr):
                world = World(self, probe)
                self.assertEqual(world.counts(), (0, 0))
                self.assertEqual(world.verdict(), NO_CHANCE)


class Collecting(unittest.TestCase):
    """What the package refuses, wherever the bad file stands among good ones."""

    PROBE = (
        "from fixproof import Probe, at_least\n"
        "%s = Probe(pr=%d, ticket=1, what='w', covers='c', chances='', effects='',\n"
        "    expect=at_least(1), hours=1, before=0, before_chances=1)\n"
    )
    names = itertools.count()

    def collect(self, **files):
        """The probe numbers of a package that holds pr10, pr30 and `files`."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        package = "probes_under_test_%d" % next(self.names)
        path = pathlib.Path(folder.name) / package
        path.mkdir()
        good = {"pr10": self.PROBE % ("PROBE", 10), "pr30": self.PROBE % ("PROBE", 30)}
        for name, text in {"__init__": "", **good, **files}.items():
            (path / (name + ".py")).write_text(text, encoding="utf-8")
        sys.path.insert(0, folder.name)
        self.addCleanup(sys.path.remove, folder.name)
        return [p.pr for p in fixprobes.collect(package, [str(path)])]

    def test_the_order_is_by_number(self):
        found = self.collect(pr9=self.PROBE % ("PROBE", 9))
        self.assertEqual(found, [9, 10, 30])

    def test_a_file_with_no_probe_is_refused(self):
        for name in ("pr5", "pr20", "pr40"):
            with (
                self.subTest(name),
                self.assertRaisesRegex(ValueError, name + " holds 0 probes"),
            ):
                self.collect(**{name: "PROBE = None\n"})

    def test_a_file_with_two_probes_is_refused(self):
        two = self.PROBE % ("PROBE", 20) + self.PROBE % ("OTHER", 21)
        with self.assertRaisesRegex(ValueError, "pr20 holds 2 probes"):
            self.collect(pr20=two)

    def test_two_probes_with_one_number_are_refused(self):
        for name in ("pr5", "pr20", "pr40"):
            with (
                self.subTest(name),
                self.assertRaisesRegex(ValueError, name + " holds the probe of #10"),
            ):
                self.collect(**{name: self.PROBE % ("PROBE", 10)})

    def test_a_name_that_is_no_pull_request_is_refused(self):
        for name in ("4470", "pr-20", "_pr20", "pr020", "seat_sale"):
            with (
                self.subTest(name),
                self.assertRaisesRegex(ValueError, "a probe's file is pr<number>.py"),
            ):
                self.collect(**{name: self.PROBE % ("PROBE", 20)})


if __name__ == "__main__":
    unittest.main()
