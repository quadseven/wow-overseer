"""A node's stats summary, asked of its kubelet directly.

The API server's node proxy gives the same answer, but its right (`nodes/proxy`)
reaches every pod on the node. The kubelet itself asks only for `nodes/stats`.

Used inside the cluster only: the pod's own account signs in, and the cluster's CA,
which every pod carries, must have signed the kubelet's certificate for the node's
address. There is no way to switch that check off.
"""

import http.client
import json
import ssl
from pathlib import Path

from .kube import KubeError

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
PORT = 10250
# Short: a tick asks several nodes in turn, inside the dispatcher's 60 second lease.
TIMEOUT_SECONDS = 5


class Kubelet:
    def __init__(self, account=ACCOUNT, port=PORT):
        self.account, self.port = Path(account), port

    def summary(self, address):
        """The stats summary of the node at `address`, or KubeError."""
        try:
            trust = ssl.create_default_context(cafile=str(self.account / "ca.crt"))
            # Read each time: the cluster replaces the token while the pod runs.
            token = (self.account / "token").read_text(encoding="utf-8").strip()
            conn = http.client.HTTPSConnection(
                address, self.port, timeout=TIMEOUT_SECONDS, context=trust
            )
            try:
                # http.client follows no redirect, so the token goes nowhere else.
                conn.request(
                    "GET",
                    "/stats/summary",
                    headers={"Authorization": f"Bearer {token}"},
                )
                answer = conn.getresponse()
                body = answer.read()
            finally:
                conn.close()
        except (OSError, http.client.HTTPException) as exc:
            raise KubeError(f"the kubelet did not answer: {exc}") from exc
        if answer.status != 200:
            raise KubeError(f"the kubelet answered {answer.status}")
        try:
            return json.loads(body)
        except ValueError as exc:
            raise KubeError("the kubelet did not answer JSON") from exc


def in_cluster(cfg):
    """The direct reader for a pod in the cluster; None with a kubeconfig or no account."""
    if cfg.kubeconfig or not (ACCOUNT / "token").is_file():
        return None
    return Kubelet()
