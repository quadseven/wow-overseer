"""Unit tests for tools/log_watcher.py."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from tools import log_watcher


def _fmt_ts(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%d %H:%M:%S")


def _lava_line(epoch: int, name: str, again: bool = False) -> str:
    ts = _fmt_ts(epoch)
    if again:
        return (
            f"{ts} WARN [module.overseer] overseer: "
            f"'{name}' is in lava again 7 s after its last wade-out"
        )
    return (
        f"{ts} WARN [module.overseer] overseer: "
        f"'{name}' stands in lava at (-7849.2, -1277.7, 128.1) "
        f"and walks 16 yards to dry ground (-7836.1, -1269.4, 130.2)"
    )


class TestLogWatcherParser(unittest.TestCase):
    def test_2026_12_06_zug_lava_fixture_emits_one_alert_and_no_duplicate_in_window(
        self,
    ):
        # 2026-12-06 17:00-18:00 UTC lava wading evidence for Zug, plus a
        # character below the 5-in-10m threshold.
        base = int(datetime(2026, 12, 6, 17, 49, 3, tzinfo=UTC).timestamp())
        lines = [
            "2026-12-06 17:49:03 WARN [module.overseer] overseer: 'Zug' stands in lava at (-7849.2, -1277.7, 128.1) and walks 16 yards to dry ground (-7836.1, -1269.4, 130.2)",
            "2026-12-06 17:49:10 WARN [module.overseer] overseer: 'Zug' is in lava again 7 s after its last wade-out",
            "2026-12-06 17:49:18 WARN [module.overseer] overseer: 'Zug' stands in lava at (-7849.0, -1277.5, 128.1) and walks 16 yards to dry ground (-7836.0, -1269.2, 130.2)",
            "2026-12-06 17:49:25 WARN [module.overseer] overseer: 'Zug' is in lava again 7 s after its last wade-out",
            "2026-12-06 17:49:33 WARN [module.overseer] overseer: 'Zug' stands in lava at (-7848.8, -1277.1, 128.1) and walks 16 yards to dry ground (-7835.8, -1269.0, 130.2)",
            "2026-12-06 17:49:40 WARN [module.overseer] overseer: 'Zug' is in lava again 7 s after its last wade-out",
            "2026-12-06 17:52:00 WARN [module.overseer] overseer: 'Zug' stands in lava at (-7848.5, -1277.0, 128.1) and walks 16 yards to dry ground (-7835.5, -1268.9, 130.2)",
            # Quiet character: only 2 hits, below threshold.
            "2026-12-06 17:49:05 WARN [module.overseer] overseer: 'Uzza' stands in lava at (-7849.2, -1277.7, 128.1) and walks 16 yards to dry ground (-7836.1, -1269.4, 130.2)",
            "2026-12-06 17:49:12 WARN [module.overseer] overseer: 'Uzza' is in lava again 7 s after its last wade-out",
        ]

        alerts = log_watcher.parse_log_lines(lines)
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert.character, "Zug")
        self.assertEqual(alert.signature, "lava")
        self.assertEqual(alert.count, 7)
        self.assertEqual(alert.owning_ticket, "quadseven/mod-overseer#1573")
        self.assertIn("quadseven/mod-overseer#1573", alert.format_line())
        self.assertIn("Zug", alert.format_line())

        # First runner pass emits the alert and records state.
        emitted_first, state = log_watcher.filter_alerts(alerts, {})
        self.assertEqual(len(emitted_first), 1)

        # Five minutes later (still inside the 10-minute window): more lava
        # lines arrive, but no duplicate alert is emitted.
        later_lines = lines + [
            _lava_line(base + 300, "Zug"),
            _lava_line(base + 307, "Zug", again=True),
        ]
        alerts_second = log_watcher.parse_log_lines(later_lines)
        emitted_second, state_after = log_watcher.filter_alerts(alerts_second, state)
        self.assertEqual(emitted_second, [])
        self.assertEqual(state_after, state)

    def test_lava_threshold_and_window_boundaries(self):
        base = int(datetime(2026, 12, 6, 17, 0, 0, tzinfo=UTC).timestamp())

        # 4 hits in 10 minutes -> no alert.
        four_hits = [_lava_line(base + i * 30, "Oz") for i in range(4)]
        self.assertEqual(log_watcher.parse_log_lines(four_hits), [])

        # 5 hits spread 3 minutes apart (12 minutes total) -> never 5 in 10m.
        spread_hits = [_lava_line(base + i * 180, "Oz") for i in range(5)]
        self.assertEqual(log_watcher.parse_log_lines(spread_hits), [])

        # 5 hits inside 10 minutes -> 1 alert.
        five_hits = [_lava_line(base + i * 120, "Oz") for i in range(5)]
        alerts = log_watcher.parse_log_lines(five_hits)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].character, "Oz")
        self.assertEqual(alerts[0].count, 5)

    def test_lava_realerts_after_window_elapses_but_not_on_stale_lines(self):
        base = int(datetime(2026, 12, 6, 17, 0, 0, tzinfo=UTC).timestamp())
        burst1 = [_lava_line(base + i * 10, "Zug") for i in range(5)]

        emitted1, state = log_watcher.filter_alerts(
            log_watcher.parse_log_lines(burst1), {}
        )
        self.assertEqual(len(emitted1), 1)

        # Re-reading the exact same log slice later produces no duplicate.
        emitted_stale, state = log_watcher.filter_alerts(
            log_watcher.parse_log_lines(burst1), state
        )
        self.assertEqual(emitted_stale, [])

        # A fresh burst > 10 minutes after the first alert's last_at re-alerts.
        burst2 = [_lava_line(base + 700 + i * 10, "Zug") for i in range(5)]
        emitted2, _ = log_watcher.filter_alerts(
            log_watcher.parse_log_lines(burst1 + burst2), state
        )
        self.assertEqual(len(emitted2), 1)
        self.assertEqual(emitted2[0].last_at, base + 740)

    def test_walk_restarts_threshold_and_dedup(self):
        lines_below = [
            "2026-12-06 17:10:00 WARN [module.overseer] overseer: 'Zrog' waiting: a way there; the walk has ended and restarted 4 times",
        ]
        self.assertEqual(log_watcher.parse_log_lines(lines_below), [])

        lines_hit = [
            "2026-12-06 17:10:00 WARN [module.overseer] overseer: 'Zrog' waiting: a way there; the walk has ended and restarted 5 times",
            "2026-12-06 17:12:00 WARN [module.overseer] overseer: 'Zrog' waiting: a way there; the walk has ended and restarted 7 times",
        ]
        alerts = log_watcher.parse_log_lines(lines_hit)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].character, "Zrog")
        self.assertEqual(alerts[0].signature, "walk_restart")
        self.assertEqual(alerts[0].count, 7)

        emitted, state = log_watcher.filter_alerts(alerts, {})
        self.assertEqual(len(emitted), 1)
        # Another restart 3 minutes later stays suppressed inside the window.
        lines_more = lines_hit + [
            "2026-12-06 17:15:00 WARN [module.overseer] overseer: 'Zrog' waiting: a way there; the walk has ended and restarted 8 times",
        ]
        emitted_again, _ = log_watcher.filter_alerts(
            log_watcher.parse_log_lines(lines_more), state
        )
        self.assertEqual(emitted_again, [])

    def test_repeated_refusals_threshold_distinctness_and_window(self):
        base = int(datetime(2026, 12, 6, 17, 0, 0, tzinfo=UTC).timestamp())

        # 9 identical refusals in an hour -> below threshold.
        nine = [
            f"{_fmt_ts(base + i * 60)} WARN [module.overseer] overseer: 'Grug' invite refused: is already in a group"
            for i in range(9)
        ]
        self.assertEqual(log_watcher.parse_log_lines(nine), [])

        # 10th arrives (even without 'refused:' prefix) -> triggers alert.
        ten = nine + [
            f"{_fmt_ts(base + 9 * 60)} WARN [module.overseer] overseer: 'Grug' is already in a group."
        ]
        alerts = log_watcher.parse_log_lines(ten)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].character, "Grug")
        self.assertEqual(alerts[0].signature, "refusal")
        self.assertEqual(alerts[0].signature_key, "refusal:is already in a group")
        self.assertEqual(alerts[0].count, 10)

        # Two different refusal texts (5 each) do not combine to reach 10.
        mixed = [
            f"{_fmt_ts(base + i * 60)} WARN [module.overseer] overseer: 'Grug' refused: is already in a group"
            for i in range(5)
        ] + [
            f"{_fmt_ts(base + 300 + i * 60)} WARN [module.overseer] overseer: 'Grug' cannot move Hearthstone to a vendor"
            for i in range(5)
        ]
        self.assertEqual(log_watcher.parse_log_lines(mixed), [])

        # 10 vendor refusals in 1 hour -> alerts.
        vendor_ten = [
            f"{_fmt_ts(base + i * 120)} WARN [module.overseer] overseer: 'Grug' cannot move Hearthstone to a vendor"
            for i in range(10)
        ]
        vendor_alerts = log_watcher.parse_log_lines(vendor_ten)
        self.assertEqual(len(vendor_alerts), 1)
        self.assertEqual(
            vendor_alerts[0].signature_key,
            "refusal:cannot move Hearthstone to a vendor",
        )

        # 10 identical refusals spread over > 1 hour (7 min apart = 63 min) -> no alert.
        spread = [
            f"{_fmt_ts(base + i * 420)} WARN [module.overseer] overseer: 'Grug' refused: is already in a group"
            for i in range(10)
        ]
        self.assertEqual(log_watcher.parse_log_lines(spread), [])

    def test_kubelet_prefixed_lines_parse_cleanly(self):
        base = int(datetime(2026, 12, 6, 17, 49, 0, tzinfo=UTC).timestamp())
        lines = [
            f"2026-12-06T17:49:{i * 5:02d}.123456Z stdout F {_lava_line(base + i * 5, 'Zug')}"
            for i in range(5)
        ]
        alerts = log_watcher.parse_log_lines(lines)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].character, "Zug")


class TestLogWatcherRunner(unittest.TestCase):
    def test_run_once_persists_state_and_jsonl_without_duplicates(self):
        base = int(datetime(2026, 12, 6, 17, 49, 0, tzinfo=UTC).timestamp())
        lines = [_lava_line(base + i * 10, "Zug") for i in range(5)]

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            output_path = Path(tmp) / "alerts.jsonl"

            first = log_watcher.run_once(
                lines, state_path=state_path, output_path=output_path
            )
            self.assertEqual(len(first), 1)
            self.assertTrue(state_path.exists())
            records = [
                json.loads(row)
                for row in output_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["character"], "Zug")
            self.assertEqual(records[0]["owning_ticket"], "quadseven/mod-overseer#1573")

            # Second run 5 minutes later inside the window emits nothing.
            more_lines = lines + [_lava_line(base + 300, "Zug", again=True)]
            second = log_watcher.run_once(
                more_lines, state_path=state_path, output_path=output_path
            )
            self.assertEqual(second, [])
            self.assertEqual(
                len(output_path.read_text(encoding="utf-8").splitlines()), 1
            )

    def test_upsert_living_comment_creates_then_updates_in_place(self):
        base = int(datetime(2026, 12, 6, 17, 49, 0, tzinfo=UTC).timestamp())
        alert = log_watcher.parse_log_lines(
            [_lava_line(base + i * 10, "Zug") for i in range(5)]
        )[0]

        calls: list[list[str]] = []

        def fake_gh_create(argv, timeout=60):
            calls.append(argv)
            if "api" in argv and "comments" in argv[-1]:
                return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        action = log_watcher.upsert_living_comment(
            "quadseven/mod-overseer#1573", alert, runner=fake_gh_create
        )
        self.assertEqual(action, "created")
        self.assertEqual(calls[1][:4], ["gh", "issue", "comment", "1573"])

        calls.clear()
        existing = json.dumps(
            [{"id": 999, "body": "<!-- log-watcher:Zug:lava -->\nold body"}]
        )

        def fake_gh_update(argv, timeout=60):
            calls.append(argv)
            if argv[1:3] == ["api", "--paginate"]:
                return subprocess.CompletedProcess(argv, 0, stdout=existing, stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        action = log_watcher.upsert_living_comment(
            "quadseven/mod-overseer#1573", alert, runner=fake_gh_update
        )
        self.assertEqual(action, "updated")
        self.assertIn("PATCH", calls[1])
        self.assertIn("repos/quadseven/mod-overseer/issues/comments/999", calls[1])

    def test_read_log_lines_supports_kubectl_and_helper(self):
        seen: list[list[str]] = []

        def fake_run(argv, timeout=120):
            seen.append(argv)
            return subprocess.CompletedProcess(
                argv, 0, stdout="line1\nline2\n", stderr=""
            )

        out = log_watcher.read_log_lines(
            namespace="wow-dev", since="65m", runner=fake_run
        )
        self.assertEqual(out, ["line1", "line2"])
        self.assertEqual(
            seen[0],
            [
                "kubectl",
                "-n",
                "wow-dev",
                "logs",
                "-l",
                "app=worldserver",
                "--prefix=false",
                "-c",
                "worldserver",
                "--since=65m",
            ],
        )

        seen.clear()
        out = log_watcher.read_log_lines(
            log_helper="/usr/local/bin/realm-logs", since="65m", runner=fake_run
        )
        self.assertEqual(out, ["line1", "line2"])
        self.assertEqual(
            seen[0], ["/usr/local/bin/realm-logs", "cat", "worldserver", "65m"]
        )


class TestLogWatcherInCluster(unittest.TestCase):
    """The in-cluster reader talks to the Kubernetes API with a fake opener."""

    def test_parse_since_accepts_seconds_minutes_and_hours(self):
        self.assertEqual(log_watcher.parse_since("90s"), 90)
        self.assertEqual(log_watcher.parse_since("65m"), 3900)
        self.assertEqual(log_watcher.parse_since("2h"), 7200)
        for bad in ("", "65", "x", "10d", "-5m"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                log_watcher.parse_since(bad)

    def test_in_cluster_reader_picks_running_pod_and_asks_for_since_seconds(self):
        calls: list[tuple[str, dict]] = []

        def opener(url, headers):
            calls.append((url, headers))
            if "/pods?" in url:
                body = {
                    "items": [
                        {"metadata": {"name": "ws-old"}, "status": {"phase": "Failed"}},
                        {
                            "metadata": {"name": "ws-new"},
                            "status": {"phase": "Running"},
                        },
                    ]
                }
                return 200, json.dumps(body).encode()
            return 200, b"line a\nline b\n"

        lines = log_watcher.read_log_lines_in_cluster(
            namespace="wow-dev",
            since="65m",
            api_base="https://api.example.internal:6443",
            token="tok-123",
            opener=opener,
        )
        self.assertEqual(lines, ["line a", "line b"])
        self.assertEqual(len(calls), 2)
        list_url, list_headers = calls[0]
        self.assertEqual(
            list_url,
            "https://api.example.internal:6443/api/v1/namespaces/wow-dev/pods"
            "?labelSelector=app%3Dworldserver",
        )
        log_url, _ = calls[1]
        self.assertEqual(
            log_url,
            "https://api.example.internal:6443/api/v1/namespaces/wow-dev/pods/ws-new/log"
            "?container=worldserver&sinceSeconds=3900",
        )
        self.assertEqual(list_headers.get("Authorization"), "Bearer tok-123")

    def test_in_cluster_reader_without_token_sends_no_authorization(self):
        seen: list[dict] = []

        def opener(url, headers):
            seen.append(headers)
            if "/pods?" in url:
                return 200, json.dumps(
                    {
                        "items": [
                            {"metadata": {"name": "ws"}, "status": {"phase": "Running"}}
                        ]
                    }
                ).encode()
            return 200, b"x\n"

        log_watcher.read_log_lines_in_cluster(
            namespace="ns", api_base="http://127.0.0.1:8001", token=None, opener=opener
        )
        self.assertTrue(all("Authorization" not in h for h in seen))

    def test_in_cluster_reader_error_names_status_and_path_not_the_token(self):
        seen: list[dict[str, str]] = []

        def opener(url, headers):
            seen.append(headers)
            return 403, b'{"message":"forbidden"}'

        with self.assertRaises(RuntimeError) as ctx:
            log_watcher.read_log_lines_in_cluster(
                namespace="wow-dev",
                api_base="https://api.example.internal:6443",
                token="tok-secret-value",
                opener=opener,
            )
        # The token really was supplied, so the absence check below is meaningful.
        self.assertEqual(seen[0].get("Authorization"), "Bearer tok-secret-value")
        message = str(ctx.exception)
        self.assertIn("403", message)
        self.assertIn("/pods", message)
        self.assertNotIn("tok-secret-value", message)

    def test_default_api_base_honors_configured_api_url(self):
        with mock.patch.dict(
            os.environ, {"LOG_WATCHER_API_URL": "http://127.0.0.1:8001"}, clear=False
        ):
            self.assertEqual(log_watcher._default_api_base(), "http://127.0.0.1:8001")

    def test_default_opener_rejects_non_http_schemes(self):
        for url in ("file:///etc/passwd", "ftp://example.internal/log"):
            with self.subTest(url=url), self.assertRaises(ValueError) as ctx:
                log_watcher._default_opener(url, {})
            self.assertIn("HTTP", str(ctx.exception))

    def test_default_opener_uses_configured_https_ca_and_http_without_tls(self):
        class _Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return b"ok"

        with (
            mock.patch.object(
                log_watcher.urllib.request, "urlopen", return_value=_Response()
            ) as urlopen,
            mock.patch.object(
                log_watcher.ssl, "create_default_context"
            ) as create_context,
        ):
            status, body = log_watcher._default_opener(
                "https://api.example.internal:6443/x",
                {"Accept": "application/json"},
                ca_file="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt",
            )
            self.assertEqual((status, body), (200, b"ok"))
            create_context.assert_called_once_with(
                cafile="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
            )
            self.assertIs(
                urlopen.call_args.kwargs["context"], create_context.return_value
            )

            create_context.reset_mock()
            log_watcher._default_opener("http://127.0.0.1:8001/x", {})
            create_context.assert_not_called()
            self.assertIsNone(urlopen.call_args.kwargs["context"])

    def test_reader_with_default_opener_refuses_non_http_api_base(self):
        with self.assertRaises(ValueError) as ctx:
            log_watcher.read_log_lines_in_cluster(
                namespace="wow-dev", api_base="file:///tmp/logs"
            )
        self.assertIn("HTTP", str(ctx.exception))

    def test_in_cluster_reader_refuses_when_no_worldserver_pod_runs(self):
        def opener(url, headers):
            return 200, json.dumps(
                {
                    "items": [
                        {"metadata": {"name": "ws"}, "status": {"phase": "Pending"}}
                    ]
                }
            ).encode()

        with self.assertRaises(RuntimeError) as ctx:
            log_watcher.read_log_lines_in_cluster(
                namespace="wow-dev",
                api_base="https://api.example.internal:6443",
                token="t",
                opener=opener,
            )
        self.assertIn("no running", str(ctx.exception))


class TestErrandNamesAreNotCharacters(unittest.TestCase):
    def test_errand_name_is_not_read_as_the_character(self):
        line = (
            "2026-12-08 10:31:14 WARN [module.overseer] overseer: the family is NOT "
            "waiting for Uzza (catch-up aim refused: errand 'banker' is outstanding), "
            "Zork (catch-up aim refused: errand 'banker' is outstanding)"
        )
        self.assertIsNone(log_watcher._extract_character(line))

    def test_named_character_still_found_after_an_errand_name(self):
        line = (
            "2026-12-08 10:31:24 INFO [module.overseer] overseer: hunt 'hunt-spawn "
            "creature:11476 item:4306 count:60 max:480' for 'Zinja' refused: the "
            "character is in an instance"
        )
        self.assertEqual(log_watcher._extract_character(line), "Zinja")
        self.assertEqual(
            log_watcher._extract_refusal(line), "the character is in an instance"
        )

    def test_refusal_text_stops_at_the_closing_paren(self):
        line = (
            "2026-12-08 10:31:14 WARN [module.overseer] overseer: 'Zork' (catch-up aim "
            "refused: errand 'banker' is outstanding), Zrog (catch-up aim refused: "
            "errand 'banker' is outstanding)"
        )
        self.assertEqual(
            log_watcher._extract_refusal(line), "errand 'banker' is outstanding"
        )

    def test_plain_refusal_keeps_balanced_parentheses(self):
        line = (
            "2026-12-08 10:31:24 WARN [module.overseer] overseer: 'Zug' "
            "refused: cannot use item (soulbound)"
        )
        self.assertEqual(
            log_watcher._extract_refusal(line), "cannot use item (soulbound)"
        )

    def test_member_list_refusal_keeps_balanced_inner_parentheses(self):
        line = (
            "2026-12-08 10:31:24 WARN [module.overseer] overseer: 'Zork' (catch-up aim "
            "refused: cannot use item (soulbound)), Zrog (catch-up aim refused: "
            "cannot use item (soulbound))"
        )
        self.assertEqual(
            log_watcher._extract_refusal(line), "cannot use item (soulbound)"
        )


if __name__ == "__main__":
    unittest.main()
