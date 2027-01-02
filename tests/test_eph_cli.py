"""The runner commands exist, fail closed without a config, and say why."""

import io
import pathlib
import unittest
from contextlib import redirect_stdout

from ephemeral import __main__ as cli


class CliTest(unittest.TestCase):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(list(argv))
        return code, buf.getvalue()

    def test_commands_refuse_without_a_config(self):
        import os

        os.environ.pop("EPH_CONFIG", None)
        for argv in (
            ("submit", "x.yaml"),
            ("dispatch", "--once"),
            ("collect", "--dry-run"),
        ):
            code, out = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("no runner config", out)

    def test_dispatch_standby_flag_reaches_the_loop_and_sigterm_ends_it_cleanly(self):
        import signal
        from unittest import mock

        seen = {}

        class FakeDispatcher:
            def __init__(self, cfg, k, owner=None, on_tick=None, kubelet=None):
                seen.update(kubelet=kubelet)

            def run(self, interval=15, once=False, standby=False):
                seen.update(interval=interval, once=once, standby=standby)
                try:
                    cli._stop_signal(signal.SIGTERM, None)
                except KeyboardInterrupt:
                    return 0

        with (
            mock.patch("ephemeral.__main__._runner", lambda a: (None, None, None)),
            mock.patch("ephemeral.dispatch.Dispatcher", FakeDispatcher),
            mock.patch("ephemeral.kubelet.in_cluster", return_value="direct"),
            mock.patch("ephemeral.dispatchlock.acquire"),
            mock.patch("ephemeral.dispatchlock.release"),
            mock.patch("signal.signal") as sig,
        ):
            code, _ = self.run_cli(
                "dispatch", "--standby", "--owner", "x", "--interval", "7"
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            seen,
            {"kubelet": "direct", "interval": 7, "once": False, "standby": True},
        )
        sig.assert_called_once_with(signal.SIGTERM, cli._stop_signal)

    def test_submit_passes_the_bridge_images_through(self):
        from unittest import mock

        seen = {}

        def fake_submit(cfg, k, gh, decree, opts):
            seen.update(opts)

        with (
            mock.patch("ephemeral.__main__._runner", lambda a: (None, None, None)),
            mock.patch("ephemeral.submit.submit", fake_submit),
        ):
            code, _ = self.run_cli(
                "submit", "d.yaml", "--control-bridge", "c@sha256:" + "1" * 64,
                "--treatment-bridge", "t@sha256:" + "2" * 64,
            )  # fmt: skip
        self.assertEqual(code, 0)
        self.assertEqual(seen["control_bridge"], "c@sha256:" + "1" * 64)
        self.assertEqual(seen["treatment_bridge"], "t@sha256:" + "2" * 64)

    def test_submit_passes_control_auto_and_its_history_through(self):
        from unittest import mock

        seen = {}

        def fake_submit(cfg, k, gh, decree, opts):
            seen.update(opts)

        with (
            mock.patch("ephemeral.__main__._runner", lambda a: (None, None, None)),
            mock.patch("ephemeral.submit.submit", fake_submit),
        ):
            code, _ = self.run_cli(
                "submit", "d.yaml", "--control", "auto", "--control-history", "h.json"
            )
        self.assertEqual(code, 0)
        self.assertEqual(seen["control"], "auto")
        self.assertEqual(seen["control_history"], "h.json")

    def test_submit_due_hands_the_count_and_auto_control_to_submit_due(self):
        from unittest import mock

        seen = {}

        def fake_submit_due(cfg, gh, count, opts, submit_fn, errors, out=print):
            seen.update(count=count, opts=opts)
            return [("r", 1, "a")], []

        with (
            mock.patch("ephemeral.__main__._runner", lambda a: (None, None, None)),
            mock.patch("ephemeral.due.submit_due", fake_submit_due),
        ):
            code, _ = self.run_cli(
                "submit", "--due", "2", "--control-history", "h.json"
            )
            bad, _ = self.run_cli("submit", "--due", "2")
            both, _ = self.run_cli(
                "submit", "d.yaml", "--due", "2", "--control-history", "h.json"
            )
            neither, _ = self.run_cli("submit")
        self.assertEqual(code, 0)
        self.assertEqual(seen["count"], 2)
        self.assertEqual(seen["opts"]["control_history"], "h.json")
        self.assertEqual((bad, both, neither), (2, 2, 2))

    def test_a_due_run_ends_as_failed_on_a_file_that_is_broken(self):
        from unittest import mock

        lint = "decree does not lint: error: decree.cast[0].set.at: [anchor] unknown"
        broken = "decree or anchors unreadable: line 1: not a mapping"
        for reason, expected in (
            (lint, 1),
            (broken, 1),
            ("no control image set resolves", 0),
        ):
            result = ([("r", 2, "b")], [("r", 1, "a", reason)])
            with (
                self.subTest(reason=reason),
                mock.patch("ephemeral.__main__._runner", lambda a: (None, None, None)),
                mock.patch("ephemeral.due.submit_due", mock.Mock(return_value=result)),
            ):
                code, out = self.run_cli(
                    "submit", "--due", "1", "--control-history", "h.json"
                )
                self.assertEqual(code, expected)
                self.assertIn("1 of 1 due decrees processed", out)

    def test_withdraw_writes_one_request_and_a_repeat_says_so(self):
        import tempfile
        from unittest import mock

        from eph_fakes import FakeCluster, make_cfg

        from ephemeral import kube

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cluster = FakeCluster()
        k = kube.Kubectl("wow-ephemeral", runner=cluster)
        with mock.patch(
            "ephemeral.__main__._runner", lambda a: (make_cfg(tmp.name), k, None)
        ):
            code, out = self.run_cli("withdraw", "abc123")
            self.assertEqual((code, out.strip()), (0, "abc123: requested"))
            code, out = self.run_cli("withdraw", "abc123")
            self.assertEqual((code, out.strip()), (0, "abc123: already requested"))
            code, out = self.run_cli("withdraw", "NOPE")
            self.assertEqual(code, 2)
        req = cluster.objs[("configmaps", "wow-ephemeral", "eph-withdraw-abc123")]
        self.assertEqual(req["metadata"]["labels"], {"eph/withdraw": "abc123"})

    def test_example_config_loads_once_filled_in(self):
        import json

        from ephemeral import runcfg

        example = (
            pathlib.Path(__file__).resolve().parent.parent
            / "ephemeral"
            / "eph.config.example.json"
        )
        raw = json.loads(example.read_text(encoding="utf-8"))
        raw["never_nodes"] = ["some-other-node"]
        raw["tools_image"] = "registry.example.com/t@sha256:" + "0" * 64
        cfg = runcfg.from_dict(raw)
        self.assertEqual(set(cfg.nodes), {"<node-name-1>", "<node-name-2>"})

    def test_config_refuses_a_never_node_and_a_tag_only_tools_image(self):
        from ephemeral import runcfg

        base = {
            "results_dir": "r", "source_namespace": "b", "tools_image": "x@sha256:" + "0" * 64,
            "template_images": {"lean": "a:1", "full": "b:1"},
            "nodes": {"n": {"claim": "c", "max_worlds": 1}},
        }  # fmt: skip
        runcfg.from_dict(base)
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**base, "never_nodes": ["n"]})
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**base, "tools_image": "x:latest"})
        with self.assertRaises(runcfg.ConfigError):
            runcfg.from_dict({**base, "surprise": 1})


if __name__ == "__main__":
    unittest.main()
