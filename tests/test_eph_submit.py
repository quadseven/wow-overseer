"""eph submit: suspended Jobs only, honest refusals, nothing created on a refusal."""

import base64
import io
import json
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

from eph_fakes import (
    BRIDGE, DB, FIX, OLD, OLD_BRIDGE, OLD_DB, OLD_WS, SHA, WS, FakeCluster, FakeGh,
    make_cfg,
)  # fmt: skip
from ephemeral import confmerge, dispatch, ghx, kube, submit

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUZZLER = (
    ROOT / "data" / "decrees" / "brd-guzzler-exit-zero-patron-deaths.yaml"
).read_text(encoding="utf-8")
GIB = 1024**3
CHECKED = GUZZLER.replace("issue: TODO", "issue: 12").replace(
    "commit: TODO", f"commit: {FIX}"
)
CONTROL = {
    "control_worldserver": OLD_WS, "control_dbimport": OLD_DB, "control_pin": OLD,
}  # fmt: skip
BRIDGE_ON = GUZZLER.replace("bridge: off", 'bridge: "on"')
WITH_BRIDGE = {**CONTROL, "control_bridge": OLD_BRIDGE}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_cfg(self.tmp.name)
        self.cluster = FakeCluster()
        self.kube = kube.Kubectl("wow-ephemeral", runner=self.cluster)
        self.fake_gh = FakeGh()
        for repo in ("quadseven/mod-dungeon-clear", "quadseven/wow-overseer"):
            self.fake_gh.answers[("GET", f"repos/{repo}")] = {"default_branch": "main"}
            self.fake_gh.answers[("GET", f"repos/{repo}/compare/{FIX}...main")] = {
                "status": "ahead"
            }
        self.gh = ghx.Gh(self.fake_gh)
        self.decree = pathlib.Path(self.tmp.name) / "d.yaml"
        self.dist(OLD, "Overseer.RequireClient", "Overseer.Raid.RequireHeadClient")

    def dist(self, pin, *keys):
        """Serve the module dist at `pin` with `keys` as documented defaults."""
        text = "".join(f"#{key} = 1\n" for key in keys)
        path = f"repos/quadseven/mod-overseer/contents/conf/mod_overseer.conf.dist?ref={pin}"
        self.fake_gh.answers[("GET", path)] = {
            "encoding": "base64",
            "content": base64.b64encode(text.encode()).decode(),
        }

    def clock(self):
        self.t = getattr(self, "t", 1000.0) + 1
        return self.t

    def write(self, text):
        self.decree.write_bytes(text.encode("utf-8"))

    def submit(self, text=GUZZLER, **args):
        self.write(text)
        return submit.submit(
            self.cfg, self.kube, self.gh, self.decree, args,
            clock=self.clock, out=lambda *_: None,
            image_env=getattr(self, "image_env", None),
            resolves=getattr(self, "resolves", None),
        )  # fmt: skip

    def compare(self, pin, status):
        path = f"repos/quadseven/mod-dungeon-clear/compare/{FIX}...{pin}"
        self.fake_gh.answers[("GET", path)] = {"status": status}


class ControlAutoTest(Base):
    """--control auto fills the control images from a history file the deploy side writes."""

    def setUp(self):
        super().setUp()
        self.resolves = lambda ref: True
        self.history = pathlib.Path(self.tmp.name) / "history.json"
        newest = {
            "worldserver": WS,
            "dbimport": DB,
            "pin": SHA,
            "dungeon_clear_commit": SHA,
        }
        older = {
            "worldserver": OLD_WS,
            "dbimport": OLD_DB,
            "pin": OLD,
            "dungeon_clear_commit": OLD,
        }
        self.history.write_text(json.dumps([newest, older]), encoding="utf-8")
        self.compare(SHA, "ahead")  # the live pin and the newest set carry the fix
        self.compare(OLD, "behind")

    def auto(self, text=CHECKED, **args):
        return self.submit(
            text, control="auto", control_history=str(self.history), **args
        )

    def test_auto_takes_the_newest_set_without_the_fix(self):
        rec = self.auto()
        self.assertEqual(rec["presence"]["control"], {"pin": OLD, "state": "absent"})
        control = [
            j for j in self.cluster.of("jobs")
            if j["metadata"]["labels"]["eph/arm"] == "control"
        ]  # fmt: skip
        self.assertEqual(len(control), 3)
        for job in control:
            images = json.dumps(job)
            self.assertIn(OLD_WS, images)
            self.assertIn(OLD_DB, images)
        self.assertTrue(
            any("--control auto" in d and OLD in d for d in rec["fidelity_deltas"])
        )

    def test_auto_refuses_when_the_digests_no_longer_resolve(self):
        self.resolves = lambda ref: ref not in (OLD_WS, OLD_DB)
        with self.assertRaisesRegex(submit.SubmitError, "do not resolve"):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_auto_runs_treatment_alone_when_every_set_has_the_fix(self):
        # The no-control rule: the fix predates the whole history, so no control
        # can ever exist. The treatment arm runs alone and the record says so.
        self.compare(OLD, "ahead")
        rec = self.auto()
        self.assertTrue(rec["no_control"])
        self.assertEqual(rec["runs_wanted"], {"treatment": 3})
        self.assertEqual({r["arm"] for r in rec["runs"]}, {"treatment"})
        self.assertTrue(any("control arm: none" in d for d in rec["fidelity_deltas"]))
        self.assertEqual(len(self.cluster.of("jobs")), 3)

    def test_auto_refuses_when_the_fix_cannot_be_checked(self):
        # An unreadable comparison is not proof the fix predates every set: refuse.
        self.compare(OLD, "")
        with self.assertRaisesRegex(submit.SubmitError, "could not be checked"):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_named_arm_is_never_widened_to_treatment_alone(self):
        self.compare(OLD, "ahead")
        with self.assertRaisesRegex(submit.NoControlError, "lacks the fix"):
            self.auto(arm="control")
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_auto_and_explicit_control_images_are_refused_together(self):
        with self.assertRaisesRegex(submit.SubmitError, "--control auto"):
            self.auto(control_worldserver=OLD_WS)
        with self.assertRaisesRegex(submit.SubmitError, "--control-bridge"):
            self.auto(control_bridge=OLD_BRIDGE)
        self.assertEqual(self.cluster.of("jobs"), [])

    def write_history(self, *entries):
        # These tests cover dist and bridge handling, not fix judging. Their sets
        # carry no dungeon-clear build, so the commit a mod-dungeon-clear fix is
        # judged by defaults to the set's pin (the setUp compare answers use the
        # same values).
        self.history.write_text(
            json.dumps([{"dungeon_clear_commit": e["pin"], **e} for e in entries]),
            encoding="utf-8",
        )

    @staticmethod
    def inventory():
        return {
            "worldserver": OLD_WS,
            "platform": "linux/amd64",
            "groups": {
                "playerbots": [
                    "AiPlayerbot.Enabled",
                    "AiPlayerbot.MaxRandomBots",
                    "AiPlayerbot.MinRandomBots",
                ],
                "overseer": [
                    "Overseer.HeadlessRoster",
                    "Overseer.RequireClient",
                    "Overseer.Raid.RequireHeadClient",
                ],
                "worldserver": ["MaxPlayerLevel"],
                "ollama-chat": ["OllamaChat.Enable"],
            },
        }

    def select_inventory(self, inventory):
        self.write_history(
            {"worldserver": WS, "dbimport": DB, "pin": SHA, "dist_inventory": None},
            {
                "worldserver": OLD_WS,
                "dbimport": OLD_DB,
                "pin": OLD,
                "dist_inventory": inventory,
            },
        )

    def inputs(self, record, arm):
        run = next(r["run_id"] for r in record["runs"] if r["arm"] == arm)
        return next(
            c["data"]
            for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"].get("labels", {}).get("eph/run") == run
        )

    def test_auto_without_an_inventory_reads_the_entry_pin_dist(self):
        self.dist(OLD, "Overseer.RequireClient")
        record = self.auto()
        keys = confmerge.parse(
            self.inputs(record, "control")["overseer.overrides.conf"]
        )
        self.assertNotIn("Overseer.Raid.RequireHeadClient", keys)
        self.assertIn(
            "Overseer.Raid.RequireHeadClient",
            confmerge.parse(
                self.inputs(record, "treatment")["overseer.overrides.conf"]
            ),
        )

    def test_selected_control_uses_its_inventory_and_treatment_keeps_its_bytes(self):
        self.cluster.put(
            "configmaps",
            "base-realm",
            "overseer-overrides-h1",
            {"data": {"overseer.overrides.conf": "Overseer.ObsoleteExample = 1\n"}},
        )
        baseline = self.auto(arm="treatment")
        archive_path = self.history.with_suffix(".tar")
        files = {
            "worldserver": "worldserver.conf.dist",
            "playerbots": "modules/playerbots.conf.dist",
            "overseer": "modules/mod_overseer.conf.dist",
            "ollama-chat": "modules/mod_ollama_chat.conf.dist",
        }
        with tarfile.open(archive_path, "w") as archive:
            for group, keys in self.inventory()["groups"].items():
                content = "".join(f"# {key} = 1\n" for key in keys).encode("utf-8")
                entry = tarfile.TarInfo(f"azerothcore/env/ref/etc/{files[group]}")
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
        inventory = subprocess.run(
            [
                sys.executable, "-m", "ephemeral.controlconfig",
                "--archive", str(archive_path), "--worldserver", OLD_WS,
            ],
            check=True, capture_output=True, text=True,
        )  # fmt: skip
        self.select_inventory(json.loads(inventory.stdout))
        record = self.auto()

        control = self.inputs(record, "control")
        bots = confmerge.parse(control["playerbots.overrides.conf"])
        self.assertEqual(
            bots,
            {
                "AiPlayerbot.Enabled": "1",
                "AiPlayerbot.MaxRandomBots": "0",
                "AiPlayerbot.MinRandomBots": "0",
            },
        )
        self.assertNotIn("Overseer.ObsoleteExample", control["overseer.overrides.conf"])
        self.assertIn("Appender.EphModule", control["worldserver.overrides.conf"])
        self.assertIn("Logger.module.overseer", control["worldserver.overrides.conf"])
        self.assertEqual(
            self.inputs(record, "treatment"), self.inputs(baseline, "treatment")
        )
        self.assertTrue(
            any(
                OLD_WS in line
                and "overseer" in line
                and "Overseer.ObsoleteExample" in line
                for line in record["fidelity_deltas"]
            )
        )

    def test_inventory_refuses_a_missing_baseline_setting_before_creating_jobs(self):
        inventory = self.inventory()
        inventory["groups"]["overseer"].remove("Overseer.RequireClient")
        self.select_inventory(inventory)
        with self.assertRaisesRegex(
            submit.SubmitError, "lacks required keys: Overseer.RequireClient"
        ):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_explicit_override_is_required_even_when_it_matches_the_live_value(self):
        inventory = self.inventory()
        inventory["groups"]["overseer"].remove("Overseer.HeadlessRoster")
        self.select_inventory(inventory)
        decree = CHECKED.replace(
            "config: {}", 'config: {Overseer.HeadlessRoster: "Grug,Zug"}'
        )
        with self.assertRaisesRegex(
            submit.SubmitError, "lacks required keys: Overseer.HeadlessRoster"
        ):
            self.auto(decree)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_inventory_refuses_an_absent_active_optional_module(self):
        self.cluster.put(
            "configmaps",
            "base-realm",
            "dungeon-clear-overrides-h1",
            {"data": {"dungeon-clear.overrides.conf": "DungeonClear.Rest = 1\n"}},
        )
        deployment = self.cluster.objs[("deployments", "base-realm", "worldserver")]
        deployment["spec"]["template"]["spec"]["volumes"].append(
            {
                "name": "dungeon-clear-overrides",
                "configMap": {"name": "dungeon-clear-overrides-h1"},
            }
        )
        self.select_inventory(self.inventory())
        with self.assertRaisesRegex(
            submit.SubmitError, "active override group dungeon-clear"
        ):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_invalid_inventory_is_refused_before_writes(self):
        for inventory in (
            None,
            {**self.inventory(), "worldserver": WS},
            {**self.inventory(), "platform": "linux/arm64"},
            {**self.inventory(), "groups": {"unrecognized": []}},
            {**self.inventory(), "groups": {"overseer": [False]}},
            {**self.inventory(), "groups": {"overseer": ["Overseer.A\n"]}},
            {**self.inventory(), "groups": {"overseer": ["Overseer.A", "Overseer.A"]}},
        ):
            with self.subTest(inventory=inventory):
                self.select_inventory(inventory)
                with self.assertRaisesRegex(submit.SubmitError, "dist_inventory"):
                    self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])
        self.assertFalse(any("create" in cmd for cmd, _ in self.cluster.calls))

    def test_inventory_refuses_a_mixed_random_bot_prefix(self):
        inventory = self.inventory()
        inventory["groups"]["playerbots"].append("Playerbots.MinRandomBots")
        self.select_inventory(inventory)
        with self.assertRaisesRegex(submit.SubmitError, "both random bot key prefixes"):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_inventory_refuses_a_prefix_rename_that_would_duplicate_a_key(self):
        self.cluster.put(
            "configmaps",
            "base-realm",
            "playerbots-overrides-h1",
            {
                "data": {
                    "playerbots.overrides.conf": "Playerbots.Enabled = 1\nAiPlayerbot.Enabled = 0\n"
                }
            },
        )
        self.select_inventory(self.inventory())
        with self.assertRaisesRegex(
            submit.SubmitError, "would duplicate: AiPlayerbot.Enabled"
        ):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_inventory_and_explicit_config_fidelity_flags_are_refused_together(self):
        self.select_inventory(self.inventory())
        for args in (
            {"control_drop_keys": "Overseer.HeadlessRoster"},
            {"control_playerbots_prefix": "AiPlayerbot"},
        ):
            with (
                self.subTest(args=args),
                self.assertRaisesRegex(
                    submit.SubmitError, "dist_inventory cannot be combined"
                ),
            ):
                self.auto(**args)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_history_without_inventory_preserves_the_manual_drop_and_prefix(self):
        record = self.auto(
            control_drop_keys="Overseer.HeadlessRoster",
            control_playerbots_prefix="AiPlayerbot",
        )
        control = self.inputs(record, "control")
        self.assertNotIn("Overseer.HeadlessRoster", control["overseer.overrides.conf"])
        self.assertIn("AiPlayerbot.MaxRandomBots", control["playerbots.overrides.conf"])

    def test_treatment_only_does_not_consult_the_control_inventory(self):
        self.select_inventory(None)
        record = self.auto(arm="treatment")
        self.assertEqual({r["arm"] for r in record["runs"]}, {"treatment"})

    def test_auto_with_the_bridge_on_takes_the_chosen_sets_bridge(self):
        self.write_history(
            {
                "worldserver": OLD_WS,
                "dbimport": OLD_DB,
                "pin": OLD,
                "bridge": OLD_BRIDGE,
            }
        )
        self.submit(
            CHECKED.replace("bridge: off", 'bridge: "on"'),
            control="auto", control_history=str(self.history),
        )  # fmt: skip
        for job in self.cluster.of("jobs"):
            want = {"control": OLD_BRIDGE, "treatment": BRIDGE}
            self.assertEqual(
                _bridge(job)["image"], want[job["metadata"]["labels"]["eph/arm"]]
            )

    def test_auto_with_the_bridge_on_refuses_a_set_without_a_live_bridge(self):
        on = CHECKED.replace("bridge: off", 'bridge: "on"')
        self.write_history({"worldserver": OLD_WS, "dbimport": OLD_DB, "pin": OLD})
        with self.assertRaisesRegex(submit.SubmitError, "bridge"):
            self.submit(on, control="auto", control_history=str(self.history))
        self.write_history(
            {
                "worldserver": OLD_WS,
                "dbimport": OLD_DB,
                "pin": OLD,
                "bridge": OLD_BRIDGE,
            }
        )
        self.resolves = lambda ref: ref != OLD_BRIDGE
        with self.assertRaisesRegex(submit.SubmitError, "bridge"):
            self.submit(on, control="auto", control_history=str(self.history))
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_auto_needs_a_readable_history_list(self):
        self.history.unlink()
        with self.assertRaisesRegex(submit.SubmitError, "history"):
            self.auto()
        self.history.write_text('{"not": "a list"}', encoding="utf-8")
        with self.assertRaisesRegex(submit.SubmitError, "history"):
            self.auto()
        with self.assertRaisesRegex(submit.SubmitError, "history"):
            self.submit(CHECKED, control="auto")
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_the_default_resolver_reads_the_registry_and_fails_closed(self):
        from unittest import mock

        from ephemeral import imagecommit

        resolves = submit.default_resolves(self.cfg, self.kube)
        with mock.patch.object(imagecommit, "image_env", return_value={}):
            self.assertTrue(resolves(OLD_WS))
        gone = imagecommit.RegistryError("registry answered 404")
        with mock.patch.object(imagecommit, "image_env", side_effect=gone):
            self.assertFalse(resolves(OLD_WS))
        self.assertFalse(resolves("not-a-digest-ref"))
        broken = kube.KubeError("forbidden: secrets")
        with (
            mock.patch.object(self.kube, "get", side_effect=broken),
            self.assertRaises(kube.KubeError),
        ):
            resolves(OLD_WS)

    def test_an_unknown_control_mode_is_refused(self):
        with self.assertRaisesRegex(submit.SubmitError, "auto"):
            self.submit(CHECKED, control="manual", control_history=str(self.history))


class PickNodeTest(Base):
    """Without --node a run goes to the lean node with room, not the first listed."""

    def publish(self, free, age=0):
        """Write the dispatcher's published free-memory map, `age` seconds old."""
        doc = {"at": dispatch._micro(time.time() - age), "free": free}
        self.cluster.put("configmaps", "wow-ephemeral", dispatch.NODE_MEMORY_MAP, {
            "data": {"free.json": json.dumps(doc)}})  # fmt: skip

    def test_a_node_with_room_beats_the_first_listed_node_without(self):
        self.publish({"node-a": 4 * GIB, "node-b": 32 * GIB})
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-b")

    def test_the_first_node_wins_when_it_has_the_most_room(self):
        self.publish({"node-a": 32 * GIB, "node-b": 4 * GIB})
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-a")

    def test_config_order_is_kept_without_a_published_map(self):
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-a")

    def test_config_order_is_kept_on_a_stale_map(self):
        self.publish({"node-a": 4 * GIB, "node-b": 32 * GIB}, age=16 * 60)
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-a")

    def test_a_node_the_map_leaves_out_is_not_picked(self):
        self.publish({"node-a": None, "node-b": 4 * GIB})
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-b")

    def test_a_node_at_its_cap_is_skipped(self):
        self.publish({"node-a": 4 * GIB, "node-b": 32 * GIB})
        self.cfg.nodes["node-b"].max_worlds = 0
        self.assertEqual(submit._pick_node(self.cfg, "lean", None, self.kube), "node-a")

    def test_explicit_node_is_unchanged(self):
        self.publish({"node-a": 4 * GIB, "node-b": 32 * GIB})
        self.assertEqual(
            submit._pick_node(self.cfg, "lean", "node-a", self.kube), "node-a"
        )
        with self.assertRaises(submit.SubmitError):
            submit._pick_node(self.cfg, "full", "node-b", self.kube)

    def test_a_class_only_one_node_takes_still_goes_there(self):
        self.publish({"node-a": 4 * GIB, "node-b": 32 * GIB})
        self.assertEqual(submit._pick_node(self.cfg, "full", None, self.kube), "node-a")


class SubmitTest(Base):
    def _run_conf(self, suffix):
        cm = next(
            c for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"]["name"].endswith(suffix)
        )  # fmt: skip
        return cm["data"]["playerbots.overrides.conf"]

    def test_the_free_realm_ids_are_read_from_the_cluster_once(self):
        """The realm range is 100 ids; reading the used ones per id was a hundred kubectl calls."""
        self.submit(**CONTROL)
        listed = [
            c for c, _ in self.cluster.calls
            if "configmaps" in c and any(a.startswith("eph/realm") or a == "-l" for a in c)
        ]  # fmt: skip
        self.assertEqual(len(listed), 1, listed)

    def test_a_control_prefix_renames_only_the_control_arms_playerbots_keys(self):
        rec = self.submit(control_playerbots_prefix="AiPlayerbot", **CONTROL)
        for suffix in ("-c1", "-c2", "-c3"):
            keys = confmerge.parse(self._run_conf(suffix))
            self.assertIn("AiPlayerbot.Enabled", keys)
            self.assertIn("AiPlayerbot.MaxRandomBots", keys)
            self.assertFalse([k for k in keys if k.startswith("Playerbots.")], suffix)
        for suffix in ("-t1", "-t2", "-t3"):
            keys = confmerge.parse(self._run_conf(suffix))
            self.assertIn("Playerbots.Enabled", keys)
            self.assertFalse([k for k in keys if k.startswith("AiPlayerbot.")], suffix)
        self.assertTrue(any("AiPlayerbot" in d for d in rec["fidelity_deltas"]))

    def test_the_rename_keeps_values_and_leaves_comments_and_other_keys(self):
        lines = [
            "# Playerbots.Enabled is documented here",
            "Playerbots.Enabled = 1",
            "Overseer.X = 2",
            "",
        ]
        out = confmerge.rename_prefix(
            chr(10).join(lines), "Playerbots.", "AiPlayerbot."
        )
        lines[1] = "AiPlayerbot.Enabled = 1"
        self.assertEqual(out, chr(10).join(lines))

    def _conf(self, suffix, group="overseer"):
        cm = next(
            c for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"]["name"].endswith(suffix)
        )  # fmt: skip
        return cm["data"][f"{group}.overrides.conf"]

    def test_a_named_cast_member_is_added_to_the_headless_roster_in_both_arms(self):
        # The world logs in only Overseer.HeadlessRoster names; a quester or raid
        # seat named in the cast must be listed or it never logs in.
        text = GUZZLER.replace(
            "arrange:\n",
            '  - who: Kellan\n    set: {alive: true}\n    ceiling: "alive only"\narrange:\n',
            1,
        )
        rec = self.submit(text, **CONTROL)
        for suffix in ("-c1", "-t1"):
            keys = confmerge.parse(self._conf(suffix))
            self.assertEqual(keys["Overseer.HeadlessRoster"], '"Grug,Zug,Kellan"')
        self.assertTrue(
            any("headless roster: Kellan" in d for d in rec["fidelity_deltas"])
        )

    def test_a_family_only_cast_leaves_the_headless_roster_alone(self):
        rec = self.submit(**CONTROL)
        self.assertEqual(
            confmerge.parse(self._conf("-t1"))["Overseer.HeadlessRoster"],
            '"Grug,Zug"',
        )
        self.assertFalse(any("headless roster" in d for d in rec["fidelity_deltas"]))

    def test_control_drop_keys_removes_them_from_the_control_arm_only(self):
        rec = self.submit(
            control_drop_keys="Overseer.HeadlessRoster,Playerbots.Enabled", **CONTROL
        )
        for suffix in ("-c1", "-c2", "-c3"):
            self.assertNotIn("Overseer.HeadlessRoster", self._conf(suffix))
            self.assertNotIn("Playerbots.Enabled", self._conf(suffix, "playerbots"))
            self.assertIn("Playerbots.MaxRandomBots", self._conf(suffix, "playerbots"))
        for suffix in ("-t1", "-t2", "-t3"):
            self.assertIn("Overseer.HeadlessRoster", self._conf(suffix))
            self.assertIn("Playerbots.Enabled", self._conf(suffix, "playerbots"))
        delta = [
            d for d in rec["fidelity_deltas"] if "control arm" in d and "dropped" in d
        ]
        self.assertTrue(
            delta
            and "Overseer.HeadlessRoster" in delta[0]
            and "Playerbots.Enabled" in delta[0]
        )

    def test_drop_keys_and_the_prefix_compose(self):
        self.submit(
            control_playerbots_prefix="AiPlayerbot",
            control_drop_keys="Playerbots.Enabled",
            **CONTROL,
        )
        keys = confmerge.parse(self._conf("-c1", "playerbots"))
        self.assertNotIn("AiPlayerbot.Enabled", keys)
        self.assertIn("AiPlayerbot.MaxRandomBots", keys)

    def test_a_control_dist_that_predates_a_baseline_key_loses_it_on_the_control_arm_only(
        self,
    ):
        self.dist(OLD, "Overseer.RequireClient", "Overseer.HeadlessRoster")
        rec = self.submit(**CONTROL)
        for suffix in ("-c1", "-c2", "-c3"):
            keys = confmerge.parse(self._conf(suffix))
            self.assertNotIn("Overseer.Raid.RequireHeadClient", keys)
            self.assertIn("Overseer.RequireClient", keys)
        for suffix in ("-t1", "-t2", "-t3"):
            self.assertIn(
                "Overseer.Raid.RequireHeadClient", confmerge.parse(self._conf(suffix))
            )
        delta = [d for d in rec["fidelity_deltas"] if "baseline keys dropped" in d]
        self.assertEqual(len(delta), 1)
        self.assertIn("Overseer.Raid.RequireHeadClient", delta[0])
        self.assertNotIn("Overseer.RequireClient,", delta[0])
        self.assertIn(OLD, delta[0])

    def test_a_dist_that_has_every_baseline_key_drops_nothing(self):
        rec = self.submit(**CONTROL)
        self.assertFalse(
            any("baseline keys dropped" in d for d in rec["fidelity_deltas"])
        )
        self.assertIn(
            "Overseer.Raid.RequireHeadClient", confmerge.parse(self._conf("-c1"))
        )

    def test_a_decree_config_key_missing_from_the_control_dist_is_kept(self):
        # Not a baseline key, so it is never dropped here: seed-conf keeps refusing it.
        decree = CHECKED.replace(
            "config: {}", 'config: {Overseer.HeadlessRoster: "Grug,Zug"}'
        )
        self.dist(OLD, "Overseer.RequireClient")
        rec = self.submit(decree, **CONTROL)
        keys = confmerge.parse(self._conf("-c1"))
        self.assertIn("Overseer.HeadlessRoster", keys)
        self.assertNotIn("Overseer.Raid.RequireHeadClient", keys)
        delta = [d for d in rec["fidelity_deltas"] if "baseline keys dropped" in d]
        self.assertNotIn("HeadlessRoster", delta[0])

    def test_an_unreadable_dist_refuses_and_names_the_pin(self):
        del self.fake_gh.answers[
            (
                "GET",
                f"repos/quadseven/mod-overseer/contents/conf/mod_overseer.conf.dist?ref={OLD}",
            )
        ]
        with self.assertRaisesRegex(submit.SubmitError, f"control pin {OLD}"):
            self.submit(**CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_dist_answer_without_content_refuses(self):
        path = f"repos/quadseven/mod-overseer/contents/conf/mod_overseer.conf.dist?ref={OLD}"
        self.fake_gh.answers[("GET", path)] = {"type": "dir"}
        with self.assertRaisesRegex(submit.SubmitError, f"control pin {OLD}"):
            self.submit(**CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_key_already_named_by_drop_keys_is_not_dropped_twice(self):
        self.dist(OLD, "Overseer.RequireClient")
        rec = self.submit(
            control_drop_keys="Overseer.Raid.RequireHeadClient", **CONTROL
        )
        self.assertFalse(
            any("baseline keys dropped" in d for d in rec["fidelity_deltas"])
        )
        self.assertNotIn(
            "Overseer.Raid.RequireHeadClient", confmerge.parse(self._conf("-c1"))
        )

    def test_the_treatment_arm_alone_reads_no_dist(self):
        self.dist(OLD, "Overseer.RequireClient")
        self.submit(arm="treatment")
        self.assertFalse(
            any("contents/conf" in " ".join(argv) for argv, _ in self.fake_gh.calls)
        )

    def test_a_malformed_drop_key_is_refused_and_creates_nothing(self):
        for bad in ("Overseer.X;DROP", "", "Overseer.A,,B", "has space"):
            with self.assertRaisesRegex(submit.SubmitError, "drop-keys"):
                self.submit(control_drop_keys=bad, **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_without_the_prefix_nothing_changes(self):
        self.submit(**CONTROL)
        self.assertIn("Playerbots.Enabled", self._run_conf("-c1"))
        self.assertNotIn("AiPlayerbot", self._run_conf("-c1"))

    def test_a_malformed_prefix_is_refused_and_creates_nothing(self):
        for bad in ("Ai Playerbot", "AiPlayerbot.", "", "x" + chr(10) + "y"):
            with self.assertRaisesRegex(submit.SubmitError, "prefix"):
                self.submit(control_playerbots_prefix=bad, **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_creates_six_suspended_jobs_with_owned_run_configs(self):
        rec = self.submit(**CONTROL)
        jobs = self.cluster.of("jobs")
        self.assertEqual(len(jobs), 6)
        self.assertTrue(all(j["spec"]["suspend"] is True for j in jobs))
        self.assertEqual(
            [r["run_id"][7:] for r in rec["runs"]], ["c1", "t1", "c2", "t2", "c3", "t3"]
        )
        cms = [
            c for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"]["name"].startswith("eph-run-")
        ]  # fmt: skip
        self.assertEqual(len(cms), 6)
        owner = cms[0]["metadata"]["ownerReferences"][0]
        self.assertIn(owner["uid"], [j["metadata"]["uid"] for j in jobs])
        self.assertEqual(cms[0]["data"]["decree.yaml"], GUZZLER)

    def test_arms_use_their_own_images_and_the_node_claim(self):
        rec = self.submit(**CONTROL)
        by = {r["arm"]: r["images"] for r in rec["runs"]}
        self.assertEqual(by["treatment"], {"worldserver": WS, "dbimport": DB})
        self.assertEqual(by["control"], {"worldserver": OLD_WS, "dbimport": OLD_DB})
        text = json.dumps(self.cluster.of("jobs")[0])
        self.assertIn("client-data-a", text)
        self.assertNotIn("{{", text)

    def test_newest_template_is_resolved_and_the_job_names_it_by_digest(self):
        import base64
        from unittest import mock

        from test_eph_imagecommit import (
            CREDS,
            TPL,
            TPL_MANIFEST,
            NewestTemplateTest,
            TemplateRegistry,
        )

        self.cfg.template_images["lean"] = f"{TPL}:newest"
        self.cfg.template_pull_secret = "template-reader"
        auth = base64.b64encode(":".join(CREDS).encode()).decode()
        docker_config = json.dumps({"auths": {TPL.split("/")[0]: {"auth": auth}}})
        self.cluster.put(
            "secrets",
            "wow-ephemeral",
            "template-reader",
            {
                "data": {
                    ".dockerconfigjson": base64.b64encode(
                        docker_config.encode()
                    ).decode()
                }
            },
        )
        reg = TemplateRegistry(NewestTemplateTest.TAGS, basic=True)
        with mock.patch("ephemeral.imagecommit.urlfetch", reg):
            rec = self.submit(**CONTROL)
        self.assertFalse(any("/token?" in url for url in reg.calls))
        import hashlib

        want = f"{TPL}@sha256:" + hashlib.sha256(TPL_MANIFEST).hexdigest()
        self.assertEqual(rec["template_image"], want)
        for job in self.cluster.of("jobs"):
            self.assertIn(want, json.dumps(job))
            self.assertNotIn(":newest", json.dumps(job))

    def test_an_explicit_template_tag_still_works_without_the_registry(self):
        rec = self.submit(**CONTROL)
        self.assertEqual(rec["template_image"], "registry.example.com/t:lean-1")

    def test_realm_ids_are_unique_and_in_range(self):
        rec = self.submit(**CONTROL)
        ids = [r["realm_id"] for r in rec["runs"]]
        self.assertEqual(len(set(ids)), 6)
        self.assertTrue(all(1 <= i <= 255 for i in ids))
        again = self.submit(**CONTROL)
        self.assertFalse(set(ids) & {r["realm_id"] for r in again["runs"]})

    def test_merged_config_replaces_keys_and_lists_deltas(self):
        rec = self.submit(**CONTROL)
        cm = next(
            c for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"]["name"].endswith("-c1")
        )  # fmt: skip
        text = cm["data"]["playerbots.overrides.conf"]
        self.assertEqual(text.count("Playerbots.MaxRandomBots"), 1)
        self.assertIn("Playerbots.MaxRandomBots = 0", text)
        self.assertEqual(confmerge.parse(text)["Playerbots.Enabled"], "1")
        self.assertIn("Playerbots.MaxRandomBots: 2600 -> 0", rec["fidelity_deltas"])
        self.assertIn(
            "clients: none (every character is headless)", rec["fidelity_deltas"]
        )

    def test_record_is_saved_for_collect(self):
        rec = self.submit(**CONTROL)
        p = submit.record_path(self.cfg, rec["decree_id"], rec["batch"])
        saved = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(saved["batch"], rec["batch"])

    def test_dry_run_creates_nothing(self):
        self.submit(dry_run=True, **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_treatment_only_needs_no_control_images(self):
        rec = self.submit(arm="treatment")
        self.assertEqual({r["arm"] for r in rec["runs"]}, {"treatment"})

    def test_control_arm_without_images_is_refused_and_creates_nothing(self):
        with self.assertRaisesRegex(submit.SubmitError, "control"):
            self.submit()
        self.assertEqual(self.cluster.of("jobs"), [])

    def _db_upgrade(self, job):
        spec = job["spec"]["template"]["spec"]
        c = next(c for c in spec["initContainers"] if c["image"] in (DB, OLD_DB))
        return c["image"], {e["name"]: e["value"] for e in c["env"]}

    def test_a_control_arm_rebuilds_the_world_database_with_its_own_db_import(self):
        """The template's world database is the live one; the old worldserver needs its era's tables.
        Characters and auth keep the live schema, so the old db-import is limited to the world."""
        self.submit(**CONTROL)
        seen = {"control": 0, "treatment": 0}
        for job in self.cluster.of("jobs"):
            arm = job["metadata"]["labels"]["eph/arm"]
            image, env = self._db_upgrade(job)
            if arm == "control":
                self.assertEqual(image, OLD_DB)
                self.assertEqual(env["EPH_RESET_WORLD"], "1")
                self.assertEqual(env["AC_UPDATES_ENABLE_DATABASES"], "4")
            else:
                self.assertEqual(image, DB)
                self.assertEqual(env["EPH_RESET_WORLD"], "0")
                self.assertEqual(env["AC_UPDATES_ENABLE_DATABASES"], "7")
            seen[arm] += 1
        self.assertEqual(seen, {"control": 3, "treatment": 3})

    def test_a_control_arm_needs_its_db_import_by_digest(self):
        no_db = {k: v for k, v in CONTROL.items() if k != "control_dbimport"}
        with self.assertRaisesRegex(submit.SubmitError, "control-dbimport"):
            self.submit(**no_db)
        with self.assertRaisesRegex(submit.SubmitError, "sha256"):
            self.submit(
                **{**CONTROL, "control_dbimport": "registry.example.com/db:latest"}
            )
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_control_image_must_be_a_digest(self):
        bad = {**CONTROL, "control_worldserver": "registry.example.com/ws:latest"}
        with self.assertRaisesRegex(submit.SubmitError, "sha256"):
            self.submit(**bad)

    def test_pr_images_are_refused(self):
        pr = GUZZLER.replace(
            "image: follow-dev", "image: {pr: quadseven/mod-overseer#5}"
        )
        with self.assertRaisesRegex(submit.SubmitError, "follow-dev"):
            self.submit(pr, **CONTROL)

    def test_a_decree_that_does_not_lint_is_refused(self):
        with self.assertRaisesRegex(submit.SubmitError, "lint"):
            self.submit(GUZZLER.replace("class: lean", "class: huge"), **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_wrong_fix_presence_is_refused(self):
        self.compare(SHA, "behind")  # treatment lacks the fix
        with self.assertRaisesRegex(submit.SubmitError, "treatment"):
            self.submit(CHECKED, **CONTROL)
        self.compare(SHA, "ahead")
        self.compare(OLD, "ahead")  # control already has it
        with self.assertRaisesRegex(submit.SubmitError, "control"):
            self.submit(CHECKED, **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_right_fix_presence_is_recorded_as_checked(self):
        self.compare(SHA, "ahead")
        self.compare(OLD, "diverged")
        rec = self.submit(CHECKED, **CONTROL)
        self.assertEqual(rec["presence"]["treatment"]["state"], "present")
        self.assertEqual(rec["presence"]["control"]["state"], "absent")

    def test_todo_fix_is_recorded_unchecked(self):
        rec = self.submit(**CONTROL)
        self.assertEqual(rec["presence"]["treatment"]["state"], "unchecked")

    def test_unknown_template_token_is_refused(self):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        cm["data"]["job.yaml"] += "{{SURPRISE}}"
        with self.assertRaisesRegex(submit.SubmitError, "SURPRISE"):
            self.submit(**CONTROL)

    def test_unsuspended_template_is_refused(self):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        cm["data"]["job.yaml"] = cm["data"]["job.yaml"].replace(
            '"suspend": true', '"suspend": false'
        )
        with self.assertRaisesRegex(submit.SubmitError, "suspended"):
            self.submit(**CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_base_image_must_be_a_digest(self):
        dep = self.cluster.objs[("deployments", "base-realm", "worldserver")]
        dep["spec"]["template"]["spec"]["containers"][0]["image"] = (
            "registry.example.com/ws:latest"
        )
        with self.assertRaisesRegex(submit.SubmitError, "digest"):
            self.submit(**CONTROL)

    def test_full_class_never_lands_on_a_lean_only_node(self):
        with self.assertRaisesRegex(submit.SubmitError, "class"):
            self.submit(
                GUZZLER.replace("class: lean", "class: full"), node="node-b", **CONTROL
            )

    def test_failed_run_config_removes_its_job(self):
        self.cluster.fail["eph-run"] = 1
        with self.assertRaises(kube.KubeError):
            self.submit(**CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])


class ModuleLogTest(Base):
    """The world writes the module's and the bots' log lines to the file the judge reads."""

    def worldserver_conf(self, rid_suffix="-c1"):
        cm = next(
            c for c in self.cluster.of("configmaps", "wow-ephemeral")
            if c["metadata"]["name"].endswith(rid_suffix)
        )  # fmt: skip
        return cm["data"]["worldserver.overrides.conf"]

    def setUp(self):
        super().setUp()
        cm = self.cluster.objs[("configmaps", "base-realm", "worldserver-overrides-h1")]
        cm["data"]["worldserver.overrides.conf"] = (
            "MaxPlayerLevel = 60\nAppender.Overseer = 1,6,7\n"
            "Logger.module.overseer = 6,Overseer\n"
        )

    def test_a_file_appender_writes_the_file_the_judge_reads(self):
        from ephemeral import podpaths

        self.submit(**CONTROL)
        conf = confmerge.parse(self.worldserver_conf())
        kind, level, _flags, name, mode = (
            conf["Appender.EphModule"].strip('"').split(",")
        )
        self.assertEqual(kind, "2")  # a file appender
        self.assertEqual(level, "6")
        self.assertEqual(name, podpaths.LOG_NAME)
        self.assertEqual(mode, "w")

    def test_the_judge_resolves_that_same_file_from_the_pods_logs_directory(self):
        from ephemeral import podpaths

        self.submit(**CONTROL)
        conf = confmerge.parse(self.worldserver_conf())
        written = conf["Appender.EphModule"].strip('"').split(",")[3]
        self.assertEqual(
            podpaths.log_path(None, {"EPH_LOGS_DIR": "/logs"}), "/logs/Module.log"
        )
        self.assertEqual(
            podpaths.log_path(None, {"EPH_LOGS_DIR": "/logs"}), "/logs/" + written
        )

    def test_the_module_and_the_bots_log_to_it_and_keep_their_other_appenders(self):
        self.submit(**CONTROL)
        conf = confmerge.parse(self.worldserver_conf())
        self.assertEqual(
            conf["Logger.module.overseer"].strip('"'), "6,Overseer EphModule"
        )
        self.assertIn("EphModule", conf["Logger.playerbots"])
        self.assertIn("Console", conf["Logger.playerbots"])

    def test_each_key_appears_once_even_when_the_base_file_set_it(self):
        self.submit(**CONTROL)
        text = self.worldserver_conf()
        for key in (
            "Logger.module.overseer",
            "Appender.EphModule",
            "Appender.Overseer",
        ):
            self.assertEqual(text.count(key + " "), 1, key)

    def test_the_change_is_listed_as_a_fidelity_delta(self):
        rec = self.submit(**CONTROL)
        self.assertTrue(
            any(d.startswith("Appender.EphModule:") for d in rec["fidelity_deltas"])
        )


def _names(job, key):
    return [c["name"] for c in job["spec"]["template"]["spec"].get(key, [])]


def _bridge(job):
    return next(
        c for c in job["spec"]["template"]["spec"]["initContainers"]
        if c["name"] == "bridge"
    )  # fmt: skip


class BridgeTest(Base):
    """bridge: on adds the sidecar at the arm's own digest; bridge: off renders without it (#2776)."""

    def jobs_by_arm(self):
        return {j["metadata"]["labels"]["eph/arm"]: j for j in self.cluster.of("jobs")}

    def test_bridge_off_renders_no_sidecar_pull_secret_or_placeholder(self):
        self.submit(**CONTROL)
        for job in self.cluster.of("jobs"):
            self.assertNotIn("bridge", _names(job, "initContainers"))
            pull = job["spec"]["template"]["spec"]["imagePullSecrets"]
            self.assertEqual(pull, [{"name": "registry-pull"}])
            self.assertNotIn("BRIDGE", json.dumps(job).upper().replace("BRIDGE:", ""))

    def test_bridge_off_needs_no_bridge_deployment_or_image(self):
        del self.cluster.objs[("deployments", "base-realm", "wow-overseer")]
        rec = self.submit(**CONTROL)
        self.assertTrue(all("bridge" not in r["images"] for r in rec["runs"]))

    def test_bridge_on_gives_each_arm_its_own_digest(self):
        rec = self.submit(BRIDGE_ON, **WITH_BRIDGE)
        jobs = self.jobs_by_arm()
        self.assertEqual(_bridge(jobs["treatment"])["image"], BRIDGE)
        self.assertEqual(_bridge(jobs["control"])["image"], OLD_BRIDGE)
        by = {r["arm"]: r["images"]["bridge"] for r in rec["runs"]}
        self.assertEqual(by, {"treatment": BRIDGE, "control": OLD_BRIDGE})

    def test_bridge_on_adds_the_pull_secret_and_keeps_the_rest_of_the_job(self):
        self.submit(BRIDGE_ON, **WITH_BRIDGE)
        job = self.jobs_by_arm()["treatment"]
        pull = [p["name"] for p in job["spec"]["template"]["spec"]["imagePullSecrets"]]
        self.assertEqual(pull, ["registry-pull", "ghcr"])
        self.assertEqual(
            _names(job, "initContainers"), ["worldserver", "mysql", "bridge", "x"]
        )

    def test_treatment_bridge_can_be_pinned_by_flag(self):
        other = "registry.example.com/bridge@sha256:" + "8" * 64
        self.submit(BRIDGE_ON, arm="treatment", treatment_bridge=other)
        self.assertEqual(_bridge(self.cluster.of("jobs")[0])["image"], other)

    def test_a_control_arm_with_bridge_on_needs_a_control_bridge(self):
        with self.assertRaisesRegex(submit.SubmitError, "control-bridge"):
            self.submit(BRIDGE_ON, **CONTROL)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_bridge_images_must_be_digests(self):
        for args in (
            {**CONTROL, "control_bridge": "registry.example.com/bridge:latest"},
            {**CONTROL, "control_bridge": OLD_BRIDGE, "treatment_bridge": "x:latest"},
        ):
            with self.assertRaisesRegex(submit.SubmitError, "bridge.*sha256"):
                self.submit(BRIDGE_ON, **args)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_the_base_bridge_image_must_be_a_digest(self):
        dep = self.cluster.objs[("deployments", "base-realm", "wow-overseer")]
        dep["spec"]["template"]["spec"]["containers"][0]["image"] = "x:latest"
        with self.assertRaisesRegex(submit.SubmitError, "bridge.*digest"):
            self.submit(BRIDGE_ON, arm="treatment")

    def test_a_template_without_the_sidecar_is_refused_not_downgraded(self):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        doc = json.loads(cm["data"]["job.yaml"])
        spec = doc["spec"]["template"]["spec"]
        spec["initContainers"] = [
            c for c in spec["initContainers"] if c["name"] != "bridge"
        ]
        cm["data"]["job.yaml"] = json.dumps(doc).replace("{{BRIDGE_IMAGE}}", "")
        cm["data"]["tokens.txt"] = cm["data"]["tokens.txt"].replace(
            "BRIDGE_IMAGE: x", ""
        )
        with self.assertRaisesRegex(submit.SubmitError, "no bridge sidecar"):
            self.submit(BRIDGE_ON, arm="treatment")
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_sidecar_that_reaches_a_secret_or_the_api_is_refused(self):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        for bad in (
            {
                "env": [
                    {
                        "name": "T",
                        "valueFrom": {"secretKeyRef": {"name": "s", "key": "k"}},
                    }
                ]
            },
            {"volumeMounts": [{"name": "api-token", "mountPath": "/x"}]},
            {"ports": [{"containerPort": 8080}]},
        ):
            doc = json.loads(cm["data"]["job.yaml"])
            for c in doc["spec"]["template"]["spec"]["initContainers"]:
                if c["name"] == "bridge":
                    c.update(bad)
            saved = cm["data"]["job.yaml"]
            cm["data"]["job.yaml"] = json.dumps(doc)
            with self.assertRaisesRegex(submit.SubmitError, "bridge sidecar must be"):
                self.submit(BRIDGE_ON, arm="treatment")
            cm["data"]["job.yaml"] = saved
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_sidecar_with_any_other_path_to_secret_data_is_refused(self):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        saved = cm["data"]["job.yaml"]
        cases = {
            "envFrom secret": (
                {"envFrom": [{"secretRef": {"name": "s"}}]},
                [],
            ),
            "mount of a secret volume": (
                {"volumeMounts": [{"name": "creds", "mountPath": "/c"}]},
                [{"name": "creds", "secret": {"secretName": "s"}}],
            ),
            "mount of a projected volume": (
                {"volumeMounts": [{"name": "proj", "mountPath": "/p"}]},
                [
                    {
                        "name": "proj",
                        "projected": {"sources": [{"secret": {"name": "s"}}]},
                    }
                ],
            ),
        }
        for label, (patch, volumes) in cases.items():
            doc = json.loads(saved)
            spec = doc["spec"]["template"]["spec"]
            spec["volumes"] += volumes
            for c in spec["initContainers"]:
                if c["name"] == "bridge":
                    c.update(patch)
            cm["data"]["job.yaml"] = json.dumps(doc)
            with self.assertRaisesRegex(
                submit.SubmitError, "bridge sidecar must be", msg=label
            ):
                self.submit(BRIDGE_ON, arm="treatment")
        cm["data"]["job.yaml"] = saved
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_a_sidecar_may_mount_the_run_and_tmp_volumes_and_a_plain_configmap_env(
        self,
    ):
        cm = self.cluster.objs[("configmaps", "wow-ephemeral", "eph-world-template")]
        doc = json.loads(cm["data"]["job.yaml"])
        spec = doc["spec"]["template"]["spec"]
        spec["volumes"] += [
            {"name": "run", "emptyDir": {}},
            {"name": "tmp", "emptyDir": {}},
        ]
        for c in spec["initContainers"]:
            if c["name"] == "bridge":
                c["volumeMounts"] = [
                    {"name": "run", "mountPath": "/run/eph", "readOnly": True},
                    {"name": "tmp", "mountPath": "/scratch"},
                ]
        cm["data"]["job.yaml"] = json.dumps(doc)
        self.submit(BRIDGE_ON, arm="treatment")
        self.assertEqual(len(self.cluster.of("jobs")), 3)

    def test_the_dispatcher_counts_the_sidecar_requests(self):
        self.submit(BRIDGE_ON, **WITH_BRIDGE)
        on = self.jobs_by_arm()["treatment"]
        for j in self.cluster.of("jobs"):
            self.cluster.objs.pop(("jobs", "wow-ephemeral", j["metadata"]["name"]))
        self.submit(**CONTROL)
        off = self.jobs_by_arm()["treatment"]
        for field, expected in (
            ("requests.cpu", 50),
            ("requests.memory", 192 * 1024**2),
        ):
            with self.subTest(field=field):
                self.assertEqual(
                    dispatch._job_quota_usage(on, field)
                    - dispatch._job_quota_usage(off, field),
                    expected,
                )

    def test_the_fidelity_deltas_say_what_the_bridge_is(self):
        rec = self.submit(BRIDGE_ON, **WITH_BRIDGE)
        text = "; ".join(rec["fidelity_deltas"])
        self.assertIn("bridge: on", text)
        self.assertNotIn("bridge: off", text)
        off = self.submit(**CONTROL)
        self.assertIn("bridge: off", "; ".join(off["fidelity_deltas"]))


BRIDGE_FIX = (
    BRIDGE_ON.replace("issue: TODO", "issue: 12")
    .replace("commit: TODO", f"commit: {FIX}")
    .replace("quadseven/mod-dungeon-clear", "quadseven/wow-overseer")
)


class OffBranchFixTest(Base):
    def setUp(self):
        super().setUp()
        self.compare(SHA, "diverged")
        self.repo_path = "repos/quadseven/mod-dungeon-clear"
        self.branch_path = f"{self.repo_path}/compare/{FIX}...main"
        self.pulls_path = f"{self.repo_path}/commits/{FIX}/pulls?per_page=100"
        self.fake_gh.answers[("GET", self.branch_path)] = {"status": "diverged"}
        self.fake_gh.answers[("GET", self.pulls_path)] = [[]]
        self.refusal = (
            f"fix.commit {FIX} is not on quadseven/mod-dungeon-clear's default branch main; "
            "replace the branch commit with a commit on the default branch"
        )

    def test_off_branch_fix_names_the_commit_and_creates_nothing(self):
        with self.assertRaises(submit.SubmitError) as caught:
            self.submit(CHECKED, arm="treatment")
        self.assertEqual(str(caught.exception), self.refusal)
        self.assertEqual(self.cluster.of("jobs"), [])
        self.assertFalse(any("apply" in argv for argv, _ in self.cluster.calls))

    def test_off_branch_refusal_includes_reported_merge_commit(self):
        self.fake_gh.answers[("GET", self.pulls_path)] = [
            [],
            [{"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": "e" * 40}],
        ]
        with self.assertRaises(submit.SubmitError) as caught:
            self.submit(CHECKED, arm="treatment")
        self.assertEqual(
            str(caught.exception), self.refusal + "; pull merge commit: " + "e" * 40
        )
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_unmerged_or_missing_merge_commits_are_not_suggested(self):
        for pull in (
            {"merged_at": None, "merge_commit_sha": "e" * 40},
            {"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": None},
            {"merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": ""},
        ):
            with self.subTest(pull=pull):
                self.fake_gh.answers[("GET", self.pulls_path)] = [[pull]]
                with self.assertRaises(submit.SubmitError) as caught:
                    self.submit(CHECKED, arm="treatment")
                self.assertEqual(str(caught.exception), self.refusal)

    def test_missing_pull_lookup_still_refuses_the_branch_commit(self):
        del self.fake_gh.answers[("GET", self.pulls_path)]
        with self.assertRaises(submit.SubmitError) as caught:
            self.submit(CHECKED, arm="treatment")
        self.assertEqual(str(caught.exception), self.refusal)

    def test_reachable_diverged_control_is_absent_on_a_slash_named_default_branch(self):
        self.fake_gh.answers[("GET", self.repo_path)] = {
            "default_branch": "release/stable"
        }
        path = f"{self.repo_path}/compare/{FIX}...release%2Fstable"
        self.compare(OLD, "diverged")
        for status in ("ahead", "identical"):
            with self.subTest(status=status):
                self.fake_gh.answers[("GET", path)] = {"status": status}
                rec = self.submit(CHECKED, arm="control", **CONTROL)
                self.assertEqual(rec["presence"]["control"]["state"], "absent")

    def test_reachable_diverged_treatment_keeps_the_image_refusal(self):
        self.fake_gh.answers[("GET", self.branch_path)] = {"status": "ahead"}
        with self.assertRaises(submit.SubmitError) as caught:
            self.submit(CHECKED, arm="treatment")
        self.assertEqual(
            str(caught.exception),
            "fix presence is wrong for the treatment image: expected present, found absent",
        )
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_default_branch_behind_the_fix_also_refuses_it(self):
        self.fake_gh.answers[("GET", self.branch_path)] = {"status": "behind"}
        self.compare(OLD, "diverged")
        with self.assertRaises(submit.SubmitError) as caught:
            self.submit(CHECKED, arm="control", **CONTROL)
        self.assertEqual(str(caught.exception), self.refusal)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_unknown_default_branch_reachability_is_not_reported_as_off_branch(self):
        for response in ({}, {"status": "unknown"}):
            with self.subTest(response=response):
                self.fake_gh.answers[("GET", self.branch_path)] = response
                with self.assertRaisesRegex(
                    submit.SubmitError, "cannot verify fix.commit"
                ):
                    self.submit(CHECKED, arm="treatment")
        self.assertEqual(self.cluster.of("jobs"), [])


class BridgePinTest(Base):
    """A bridge fix proves presence from the commit baked into each arm's bridge image (no manual pins)."""

    def setUp(self):
        super().setUp()
        self.asked = []
        self.commits = {BRIDGE: SHA, OLD_BRIDGE: OLD}

        def image_env(ref, name):
            self.asked.append((ref, name))
            return self.commits.get(ref)

        self.image_env = image_env

    def compare(self, pin, status):
        path = f"repos/quadseven/wow-overseer/compare/{FIX}...{pin}"
        self.fake_gh.answers[("GET", path)] = {"status": status}

    def test_the_map_has_the_bridge_repo(self):
        from ephemeral import runcfg

        self.assertEqual(
            runcfg.DEFAULT_FIX_PIN_ENV["quadseven/wow-overseer"], "OVERSEER_COMMIT"
        )

    def test_both_arms_are_checked_from_their_own_images(self):
        self.compare(SHA, "ahead")
        self.compare(OLD, "diverged")
        rec = self.submit(BRIDGE_FIX, **WITH_BRIDGE)
        self.assertEqual(rec["presence"]["treatment"], {"pin": SHA, "state": "present"})
        self.assertEqual(rec["presence"]["control"], {"pin": OLD, "state": "absent"})
        self.assertIn((BRIDGE, "OVERSEER_COMMIT"), self.asked)
        self.assertIn((OLD_BRIDGE, "OVERSEER_COMMIT"), self.asked)

    def test_a_control_image_that_already_has_the_fix_is_refused(self):
        self.compare(SHA, "ahead")
        self.compare(OLD, "ahead")
        with self.assertRaisesRegex(submit.SubmitError, "control"):
            self.submit(BRIDGE_FIX, **WITH_BRIDGE)
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_an_explicit_pin_beats_the_image(self):
        other = "e" * 40
        self.compare(other, "diverged")
        self.compare(SHA, "ahead")
        rec = self.submit(BRIDGE_FIX, **{**WITH_BRIDGE, "control_pin": other})
        self.assertEqual(rec["presence"]["control"]["pin"], other)

    def test_an_image_whose_commit_cannot_be_read_is_unchecked_not_an_error(self):
        self.commits = {}
        rec = self.submit(BRIDGE_FIX, **WITH_BRIDGE)
        self.assertEqual(rec["presence"]["treatment"]["state"], "unchecked")
        self.assertEqual(rec["presence"]["control"]["state"], "unchecked")

    def test_a_malformed_commit_from_an_image_is_not_trusted(self):
        self.commits = {BRIDGE: "not-a-sha", OLD_BRIDGE: "abc"}
        rec = self.submit(BRIDGE_FIX, **WITH_BRIDGE)
        self.assertEqual(rec["presence"]["treatment"]["state"], "unchecked")

    def test_other_repos_still_read_the_worldserver_pins_not_the_image(self):
        self.submit(CHECKED, arm="treatment")
        self.assertEqual(self.asked, [])


class ConfMergeTest(unittest.TestCase):
    def test_value_rendering(self):
        self.assertEqual(confmerge.render_value(True), "1")
        self.assertEqual(confmerge.render_value("a,b"), '"a,b"')
        self.assertEqual(confmerge.render_value("2.5"), "2.5")
        with self.assertRaises(confmerge.ConfError):
            confmerge.render_value('x"y')

    def test_unknown_prefix_goes_to_worldserver(self):
        self.assertEqual(confmerge.group_of("MaxPlayerLevel"), "worldserver")
        self.assertEqual(confmerge.group_of("Overseer.X"), "overseer")


if __name__ == "__main__":
    unittest.main()


BRD_TEXT = (ROOT / "data" / "decrees" / "brd-skipped-boss-final-sweep.yaml").read_text(
    encoding="utf-8"
)
BRD_FIX = "467b53ceb29387d244f37880326a21e40dfd1036"
VOONE_TEXT = (
    ROOT / "data" / "decrees" / "lbrs-skipped-voone-revisited-by-final-sweep.yaml"
).read_text(encoding="utf-8")
VOONE_FIX = "eef2d41bbb19550fd30748631ed649547e2f305f"
DC_NEW, DC_OLD, NEW_PIN = "e" * 40, "f" * 40, "9" * 40


class DungeonClearAuto(Base):
    """A mod-dungeon-clear fix: the dungeon-clear commit judges presence; the overseer pin stays the baseline."""

    def setUp(self):
        super().setUp()
        self.resolves = lambda ref: True
        self.history = pathlib.Path(self.tmp.name) / "history.json"
        self.write_history(
            {"worldserver": WS, "dbimport": DB, "pin": NEW_PIN, "dungeon_clear_commit": DC_NEW},
            {"worldserver": OLD_WS, "dbimport": OLD_DB, "pin": OLD, "dungeon_clear_commit": DC_OLD},
        )  # fmt: skip
        # The overseer pin reads absent here, which is the wrong question.
        self.compare(NEW_PIN, "behind")
        self.compare(DC_NEW, "ahead")  # the dungeon-clear commit holds the fix
        self.compare(DC_OLD, "behind")
        self.compare(SHA, "ahead")  # the live dungeon-clear pin, for the treatment arm

    def write_history(self, *entries):
        self.history.write_text(json.dumps(list(entries)), encoding="utf-8")

    def auto(self, text=CHECKED, **args):
        return self.submit(
            text, control="auto", control_history=str(self.history), **args
        )  # fmt: skip

    def test_newest_set_without_the_dungeon_clear_fix_is_picked(self):
        rec = self.auto()
        self.assertEqual(rec["presence"]["control"], {"pin": DC_OLD, "state": "absent"})
        control = [
            j for j in self.cluster.of("jobs")
            if j["metadata"]["labels"]["eph/arm"] == "control"
        ]  # fmt: skip
        self.assertEqual(len(control), 3)
        self.assertTrue(all(OLD_WS in json.dumps(j) for j in control))

    def test_control_baseline_reads_the_overseer_pin_not_the_fix_commit(self):
        rec = self.auto()
        self.assertTrue(any(f"ref={OLD}" in str(c) for c in self.fake_gh.calls))
        self.assertFalse(any(f"ref={DC_OLD}" in str(c) for c in self.fake_gh.calls))
        self.assertTrue(any(f"pin {OLD}" in d for d in rec["fidelity_deltas"]))

    def test_every_set_with_the_dungeon_clear_fix_runs_treatment_alone(self):
        self.compare(DC_OLD, "ahead")
        rec = self.auto()
        self.assertTrue(rec["no_control"])
        self.assertEqual(rec["runs_wanted"], {"treatment": 3})
        self.assertEqual({r["arm"] for r in rec["runs"]}, {"treatment"})

    def test_sets_missing_the_dungeon_clear_commit_refuse_and_create_nothing(self):
        self.write_history(
            {"worldserver": WS, "dbimport": DB, "pin": NEW_PIN},
            {"worldserver": OLD_WS, "dbimport": OLD_DB, "pin": OLD},
        )
        with self.assertRaisesRegex(submit.SubmitError, "could not be checked"):
            self.auto()
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_brd_decree_dry_run_plans_its_six_runs_under_control_auto(self):
        # The supported fixture: the BRD decree on main, judged by its dungeon-clear commit.
        for pin, status in ((DC_NEW, "ahead"), (DC_OLD, "behind"), (SHA, "ahead")):
            path = f"repos/quadseven/mod-dungeon-clear/compare/{BRD_FIX}...{pin}"
            self.fake_gh.answers[("GET", path)] = {"status": status}
        rec = self.auto(BRD_TEXT, dry_run=True)
        self.assertEqual(len(rec["runs"]), 6)
        self.assertEqual(rec["presence"]["control"], {"pin": DC_OLD, "state": "absent"})
        self.assertEqual(
            {r["arm"] for r in rec["runs"]}, {"control", "treatment"}
        )  # fmt: skip
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_voone_decree_dry_run_plans_its_six_runs_under_control_auto(self):
        # The #3639 decree: fix eef2d41b, picked from a history that carries dungeon_clear_commit.
        for pin, status in ((DC_NEW, "ahead"), (DC_OLD, "behind"), (SHA, "ahead")):
            path = f"repos/quadseven/mod-dungeon-clear/compare/{VOONE_FIX}...{pin}"
            self.fake_gh.answers[("GET", path)] = {"status": status}
        rec = self.auto(VOONE_TEXT, dry_run=True)
        self.assertEqual(len(rec["runs"]), 6)
        self.assertEqual(rec["presence"]["control"], {"pin": DC_OLD, "state": "absent"})
        self.assertEqual({r["arm"] for r in rec["runs"]}, {"control", "treatment"})
        self.assertEqual(self.cluster.of("jobs"), [])

    def test_voone_decree_refuses_a_history_without_the_field(self):
        self.write_history(
            {"worldserver": WS, "dbimport": DB, "pin": NEW_PIN},
            {"worldserver": OLD_WS, "dbimport": OLD_DB, "pin": OLD},
        )
        with self.assertRaisesRegex(submit.SubmitError, "could not be checked"):
            self.auto(VOONE_TEXT, dry_run=True)
