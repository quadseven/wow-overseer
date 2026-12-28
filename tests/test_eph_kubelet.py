"""The direct kubelet read: its trust, its token, and the way back to the proxy."""

import http.server
import json
import shutil
import ssl
import subprocess
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import sandbox_caps
from eph_fakes import FakeCluster, make_cfg
from ephemeral import dispatch, kube, kubelet

GIB = 1024**3


def summary(free=0.9):
    fs = {"availableBytes": int(100 * GIB * free), "capacityBytes": 100 * GIB}
    return {"node": {"fs": fs}, "pods": []}


class FakeKubelet:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def summary(self, address):
        self.asked.append(address)
        if address not in self.answers:
            raise kube.KubeError("the kubelet answered 403")
        return self.answers[address]


class WayTest(unittest.TestCase):
    """The dispatcher asks the kubelet first and the proxy when that fails."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.c, self.logs = FakeCluster(), []
        self.c.node_memory.update({"node-a": "16Gi", "node-b": "16Gi"})
        self.c.node_stats.update({"node-a": summary(), "node-b": summary()})
        self.cfg = make_cfg(tmp.name)

    def dispatcher(self, direct):
        k = kube.Kubectl("wow-ephemeral", runner=self.c)
        return dispatch.Dispatcher(self.cfg, k, out=self.logs.append, kubelet=direct)

    def proxied(self):
        return [argv[-1] for argv, _ in self.c.calls if "/proxy/" in argv[-1]]

    def said(self):
        return [x for x in self.logs if x.startswith("node stats of")]

    def test_a_node_the_kubelet_answers_for_is_not_read_through_the_proxy(self):
        direct = FakeKubelet({"ip-of-node-a": summary(0.5)})
        d = self.dispatcher(direct)
        self.assertEqual(d._node_disk("node-a"), (50 * GIB, 100 * GIB))
        self.assertEqual(direct.asked, ["ip-of-node-a"])
        self.assertEqual(self.proxied(), [])
        self.assertEqual(self.said(), ["node stats of node-a read through the kubelet"])

    def test_a_kubelet_that_refuses_leaves_the_node_readable_through_the_proxy(self):
        d = self.dispatcher(FakeKubelet({}))
        self.assertEqual(d._node_disk("node-a"), (90 * GIB, 100 * GIB))
        self.assertEqual(len(self.proxied()), 1)
        self.assertIn(
            "not the kubelet (KubeError: the kubelet answered 403)", self.said()[0]
        )

    def test_a_node_without_an_address_goes_through_the_proxy(self):
        direct = FakeKubelet({})
        d = self.dispatcher(direct)
        with patch.object(dispatch, "node_address", side_effect=KeyError("status")):
            self.assertEqual(d._node_disk("node-a"), (90 * GIB, 100 * GIB))
        self.assertEqual(direct.asked, [])

    def test_the_way_is_logged_when_it_changes_and_not_every_tick(self):
        direct = FakeKubelet({})
        d = self.dispatcher(direct)
        for answers in (
            {},
            {},
            {"ip-of-node-a": summary()},
            {"ip-of-node-a": summary()},
        ):
            direct.answers = answers
            d._stats = {}
            d._node_summary("node-a")
        self.assertEqual(len(self.said()), 2)
        self.assertTrue(self.said()[1].endswith("read through the kubelet"))

    def test_an_error_that_reads_differently_each_tick_is_logged_once(self):
        direct = FakeKubelet({})
        d = self.dispatcher(direct)
        for n in range(3):
            direct.summary = Mock(side_effect=kube.KubeError(f"no answer after {n} s"))
            d._stats = {}
            d._node_summary("node-a")
        self.assertEqual(len(self.said()), 1)
        self.assertIn("no answer after 0 s", self.said()[0])

    def test_without_a_direct_reader_nothing_changes(self):
        self.assertEqual(
            self.dispatcher(None)._node_disk("node-b"), (90 * GIB, 100 * GIB)
        )
        self.assertEqual(len(self.proxied()), 1)


class InClusterTest(unittest.TestCase):
    def test_only_a_pod_without_a_kubeconfig_reads_directly(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(kubelet, "ACCOUNT", Path(tmp)),
        ):
            cfg = types.SimpleNamespace(kubeconfig="")
            self.assertIsNone(kubelet.in_cluster(cfg))
            (Path(tmp) / "token").write_text("t")
            self.assertIsInstance(kubelet.in_cluster(cfg), kubelet.Kubelet)
            self.assertIsNone(
                kubelet.in_cluster(types.SimpleNamespace(kubeconfig="/x"))
            )


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("Authorization")))
        status, body = self.server.answer
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a certificate")
class TrustTest(unittest.TestCase):
    """A real TLS server on this machine, with certificates made for the test."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        for name, address in (("right", "127.0.0.1"), ("other", "127.0.0.2")):
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                 "-nodes", "-days", "2", "-subj", f"/CN={name}", "-addext", f"subjectAltName=IP:{address}",
                 "-keyout", str(cls.dir / f"{name}.key"), "-out", str(cls.dir / f"{name}.crt")],
                check=True, capture_output=True, timeout=30,
            )  # fmt: skip

    def serve(self, cert, trusted, answer=(200, json.dumps(summary()).encode())):
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        server.seen, server.answer = [], answer
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.dir / f"{cert}.crt", self.dir / f"{cert}.key")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.handle_error = lambda *a: None
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        account = tempfile.TemporaryDirectory()
        self.addCleanup(account.cleanup)
        shutil.copy(self.dir / f"{trusted}.crt", Path(account.name) / "ca.crt")
        (Path(account.name) / "token").write_text("made-up-token\n")
        return server, kubelet.Kubelet(account.name, server.server_port)

    def test_a_trusted_kubelet_gets_the_token_and_gives_the_summary(self):
        server, direct = self.serve("right", "right")
        self.assertEqual(direct.summary("127.0.0.1"), summary())
        self.assertEqual(server.seen, [("/stats/summary", "Bearer made-up-token")])

    def test_a_certificate_of_another_authority_never_sees_the_token(self):
        server, direct = self.serve("right", "other")
        with self.assertRaisesRegex(kube.KubeError, "certificate verify failed"):
            direct.summary("127.0.0.1")
        self.assertEqual(server.seen, [])

    def test_a_certificate_for_another_address_never_sees_the_token(self):
        server, direct = self.serve("other", "other")
        with self.assertRaisesRegex(kube.KubeError, "certificate"):
            direct.summary("127.0.0.1")
        self.assertEqual(server.seen, [])

    def test_a_refusal_a_redirect_and_a_broken_answer_are_kube_errors(self):
        for answer, said in (
            ((403, b"no"), "403"),
            ((302, b""), "302"),
            ((200, b"<html>"), "JSON"),
        ):
            with self.subTest(said):
                server, direct = self.serve("right", "right", answer)
                with self.assertRaisesRegex(kube.KubeError, said):
                    direct.summary("127.0.0.1")
                self.assertEqual(len(server.seen), 1)

    def test_a_kubelet_that_is_not_there_or_a_missing_account_is_a_kube_error(self):
        server, direct = self.serve("right", "right")
        (direct.account / "token").unlink()
        with self.assertRaisesRegex(kube.KubeError, "did not answer"):
            direct.summary("127.0.0.1")
        self.assertEqual(server.seen, [])


if __name__ == "__main__":
    unittest.main()
