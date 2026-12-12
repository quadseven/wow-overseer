"""Watch worldserver logs every 5 minutes for repeating per-character failures.

Reads worldserver log lines and flags repeating failure signatures per
character:

  - lava: 'stands in lava' or 'is in lava again', 5 or more in 10 minutes
    (owning ticket: quadseven/mod-overseer#1573)
  - walk_restart: 'the walk has ended and restarted N times' with N >= 5
  - refusal: the same refusal text repeated 10 or more times in an hour

The parser (`parse_log_lines`) and window deduplicator (`filter_alerts`) are
pure functions. The CLI runner feeds logs every 5 minutes, persists per-window
alert timestamps in a state file so no alert duplicates inside its window,
prints one line per alert, and optionally updates one living comment on the
owning GitHub ticket.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

SERVICE_ACCOUNT_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")

LAVA_WINDOW_SECONDS = 10 * 60
LAVA_THRESHOLD = 5
LAVA_OWNING_TICKET = "quadseven/mod-overseer#1573"

WALK_RESTART_WINDOW_SECONDS = 10 * 60
WALK_RESTART_THRESHOLD = 5

REFUSAL_WINDOW_SECONDS = 60 * 60
REFUSAL_THRESHOLD = 10

DEFAULT_SINCE = "65m"
DEFAULT_SELECTOR = "app=worldserver"
DEFAULT_CONTAINER = "worldserver"
LOG_COMMAND_TIMEOUT = 120
GH_TIMEOUT = 60

# Worldserver log timestamp: "2026-12-06 17:49:03 ..."
_WS_TS_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\b")
# Kubelet / ISO-8601 prefix: "2026-12-06T17:49:03.123456Z ..."
_ISO_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?Z?\b")

# Character names in overseer logs: "'Zug' ..." or "[DC:Zug]".
_CHAR_QUOTED_RE = re.compile(r"'([A-Za-z][A-Za-z0-9_-]{1,23})'")
# An errand name ("errand 'banker'") is not a character; it is scrubbed first.
_ERRAND_NAME_RE = re.compile(r"\berrand\s+'[^']*'")
_CHAR_DC_RE = re.compile(r"\[DC:([A-Za-z][A-Za-z0-9_-]{1,23})\]")

# Failure signatures.
_LAVA_RE = re.compile(r"\b(?:stands in lava|is in lava again)\b", re.IGNORECASE)
_WALK_RESTART_RE = re.compile(
    r"the walk has ended and restarted (\d+) times", re.IGNORECASE
)
_REFUSED_COLON_RE = re.compile(r"\brefused:\s*(.+)$", re.IGNORECASE)
_KNOWN_REFUSAL_RES = (
    re.compile(r"(is already in a group)", re.IGNORECASE),
    re.compile(r"(cannot move .+? to a vendor)", re.IGNORECASE),
)

_DURATION_RE = re.compile(r"^(\d+)([smh])$")
_TICKET_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclasses.dataclass(frozen=True)
class Alert:
    """One repeating failure alert for a character and signature."""

    character: str
    signature: str
    signature_key: str
    count: int
    window_seconds: int
    first_at: int
    last_at: int
    owning_ticket: str | None
    detail: str
    sample_line: str

    @property
    def state_key(self) -> str:
        return f"{self.character}:{self.signature_key}"

    def to_dict(self) -> dict:
        return {
            "character": self.character,
            "signature": self.signature,
            "signature_key": self.signature_key,
            "count": self.count,
            "window_seconds": self.window_seconds,
            "first_at": self.first_at,
            "first_at_iso": _iso(self.first_at),
            "last_at": self.last_at,
            "last_at_iso": _iso(self.last_at),
            "owning_ticket": self.owning_ticket,
            "detail": self.detail,
            "sample_line": self.sample_line,
        }

    def format_line(self) -> str:
        ticket_part = f" ({self.owning_ticket})" if self.owning_ticket else ""
        return f"[{_iso(self.last_at)}] {self.character} {self.signature}: {self.detail}{ticket_part}"


def _iso(epoch: int) -> str:
    return (
        datetime.fromtimestamp(epoch, UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _parse_timestamp(line: str) -> int | None:
    """Extract UTC epoch seconds from a worldserver or kubelet-prefixed log line."""
    match = _WS_TS_RE.search(line)
    if not match:
        match = _ISO_TS_RE.search(line)
    if not match:
        return None
    dt = datetime.strptime(f"{match.group(1)} {match.group(2)}", "%Y-%m-%d %H:%M:%S")
    return int(dt.replace(tzinfo=UTC).timestamp())


def _extract_character(line: str) -> str | None:
    """Extract the character name from a worldserver log line."""
    line = _ERRAND_NAME_RE.sub("errand", line)
    match = _CHAR_QUOTED_RE.search(line)
    if match:
        return match.group(1)
    match = _CHAR_DC_RE.search(line)
    if match:
        return match.group(1)
    return None


def _normalize_refusal(text: str) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", text).strip().rstrip(".")
    return cleaned


def _member_list_refusal_text(line: str, match: re.Match[str]) -> str:
    """Return the refusal text, stopping at the close of a wrapping member list.

    A member list wraps each refusal in parentheses, as in
    "'Zork' (refused: X), Zrog (refused: Y)". Only a paren opened *before* the
    refusal text belongs to the member list; a plain refusal with balanced
    parens ("cannot use item (soulbound)") keeps them.
    """
    prefix = line[: match.start(1)]
    depth = prefix.count("(") - prefix.count(")")
    if depth <= 0:
        return match.group(1)
    kept: list[str] = []
    for char in match.group(1):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                break
        kept.append(char)
    return "".join(kept)


def _extract_refusal(line: str) -> str | None:
    """Extract normalized refusal text from a log line, or None if not a refusal."""
    match = _REFUSED_COLON_RE.search(line)
    if match:
        text = _normalize_refusal(_member_list_refusal_text(line, match))
        return text or None
    for pattern in _KNOWN_REFUSAL_RES:
        match = pattern.search(line)
        if match:
            text = _normalize_refusal(match.group(1))
            return text or None
    return None


def _latest_sliding_window(
    events: list[tuple[int, str]],
    window_seconds: int,
    threshold: int,
) -> tuple[int, int, int, str] | None:
    """Return (count, first_at, last_at, sample_line) for the latest qualifying window.

    Events are sorted by timestamp. If multiple windows meet `threshold`,
    returns the latest qualifying window so a single pass over a log slice
    emits at most one alert per (character, signature_key).
    """
    if len(events) < threshold:
        return None
    ordered = sorted(events, key=lambda item: item[0])
    window: deque[tuple[int, str]] = deque()
    latest: tuple[int, int, int, str] | None = None
    for ts, line in ordered:
        window.append((ts, line))
        cutoff = ts - window_seconds
        while window and window[0][0] < cutoff:
            window.popleft()
        if len(window) >= threshold:
            latest = (len(window), window[0][0], ts, line)
    return latest


def _collect_events(
    lines: Iterable[str],
) -> tuple[
    dict[str, list[tuple[int, str]]],
    dict[str, list[tuple[int, int, str]]],
    dict[tuple[str, str], list[tuple[int, str]]],
]:
    """Scan log lines into per-character lava, walk-restart, and refusal buckets."""
    lava_events: dict[str, list[tuple[int, str]]] = {}
    walk_restarts: dict[str, list[tuple[int, int, str]]] = {}
    refusal_events: dict[tuple[str, str], list[tuple[int, str]]] = {}

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        ts = _parse_timestamp(line)
        character = _extract_character(line) if ts is not None else None
        if ts is None or not character:
            continue

        if _LAVA_RE.search(line):
            lava_events.setdefault(character, []).append((ts, line))
            continue

        restart_match = _WALK_RESTART_RE.search(line)
        if restart_match:
            restart_count = int(restart_match.group(1))
            if restart_count >= WALK_RESTART_THRESHOLD:
                walk_restarts.setdefault(character, []).append(
                    (ts, restart_count, line)
                )
            continue

        refusal = _extract_refusal(line)
        if refusal:
            refusal_events.setdefault((character, refusal), []).append((ts, line))

    return lava_events, walk_restarts, refusal_events


def parse_log_lines(lines: Iterable[str]) -> list[Alert]:
    """Parse worldserver log lines and return one alert per triggered (character, signature).

    Pure function: performs no I/O and depends only on timestamps in `lines`.
    """
    lava_events, walk_restarts, refusal_events = _collect_events(lines)
    alerts: list[Alert] = []

    for character, events in sorted(lava_events.items()):
        hit = _latest_sliding_window(events, LAVA_WINDOW_SECONDS, LAVA_THRESHOLD)
        if hit is not None:
            count, first_at, last_at, sample_line = hit
            alerts.append(
                Alert(
                    character=character,
                    signature="lava",
                    signature_key="lava",
                    count=count,
                    window_seconds=LAVA_WINDOW_SECONDS,
                    first_at=first_at,
                    last_at=last_at,
                    owning_ticket=LAVA_OWNING_TICKET,
                    detail=f"{count} lava events in 10m",
                    sample_line=sample_line,
                )
            )

    for character, restarts in sorted(walk_restarts.items()):
        ordered = sorted(restarts, key=lambda item: item[0])
        last_ts, _last_count, sample_line = ordered[-1]
        cutoff = last_ts - WALK_RESTART_WINDOW_SECONDS
        in_window = [row for row in ordered if row[0] >= cutoff]
        max_count = max(row[1] for row in in_window)
        alerts.append(
            Alert(
                character=character,
                signature="walk_restart",
                signature_key="walk_restart",
                count=max_count,
                window_seconds=WALK_RESTART_WINDOW_SECONDS,
                first_at=in_window[0][0],
                last_at=last_ts,
                owning_ticket=None,
                detail=f"walk ended and restarted {max_count} times",
                sample_line=sample_line,
            )
        )

    for (character, refusal), events in sorted(refusal_events.items()):
        hit = _latest_sliding_window(events, REFUSAL_WINDOW_SECONDS, REFUSAL_THRESHOLD)
        if hit is not None:
            count, first_at, last_at, sample_line = hit
            alerts.append(
                Alert(
                    character=character,
                    signature="refusal",
                    signature_key=f"refusal:{refusal}",
                    count=count,
                    window_seconds=REFUSAL_WINDOW_SECONDS,
                    first_at=first_at,
                    last_at=last_at,
                    owning_ticket=None,
                    detail=f"{count}x refusal in 60m: {refusal}",
                    sample_line=sample_line,
                )
            )

    alerts.sort(key=lambda a: (a.character, a.signature_key))
    return alerts


def filter_alerts(
    alerts: Iterable[Alert],
    state: dict[str, int],
) -> tuple[list[Alert], dict[str, int]]:
    """Drop alerts already reported inside their window and return updated state."""
    next_state = dict(state)
    emitted: list[Alert] = []
    for alert in alerts:
        previous = next_state.get(alert.state_key)
        if previous is not None and alert.last_at - previous < alert.window_seconds:
            continue
        emitted.append(alert)
        next_state[alert.state_key] = alert.last_at
    return emitted, next_state


def load_state(path: Path) -> dict[str, int]:
    """Load persisted alert timestamps from JSON, or empty dict if absent."""
    if not path.exists() or path.stat().st_size == 0:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"state file {path} must contain a JSON object")
    return {str(k): int(v) for k, v in raw.items()}


def save_state(path: Path, state: dict[str, int]) -> None:
    """Persist alert timestamps atomically to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(state, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def append_jsonl(path: Path, alerts: Iterable[Alert]) -> None:
    """Append emitted alerts as compact JSON Lines."""
    items = list(alerts)
    if not items:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        for alert in items:
            stream.write(
                json.dumps(alert.to_dict(), sort_keys=True, separators=(",", ":"))
            )
            stream.write("\n")


def _run_command(
    argv: list[str], *, timeout: int = LOG_COMMAND_TIMEOUT
) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        capture_output=True,
        check=False,
        text=True,
        errors="replace",
        timeout=timeout,
    )


def read_log_lines(
    *,
    log_file: str | None = None,
    log_helper: str | None = None,
    namespace: str | None = None,
    pod: str | None = None,
    selector: str = DEFAULT_SELECTOR,
    container: str = DEFAULT_CONTAINER,
    since: str = DEFAULT_SINCE,
    context: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = _run_command,
) -> list[str]:
    """Read worldserver log lines from a file, archive helper, or kubectl logs."""
    if log_file:
        if log_file == "-":
            return sys.stdin.read().splitlines()
        return Path(log_file).read_text(encoding="utf-8", errors="replace").splitlines()

    if log_helper:
        res = runner([log_helper, "cat", "worldserver", since])
        if res.returncode != 0:
            raise RuntimeError(
                f"log helper exited {res.returncode}: {res.stderr.strip()}"
            )
        return res.stdout.splitlines()

    if namespace:
        cmd = ["kubectl"]
        if context:
            cmd.extend(["--context", context])
        cmd.extend(["-n", namespace, "logs"])
        if pod:
            cmd.append(pod)
        else:
            cmd.extend(["-l", selector, "--prefix=false"])
        cmd.extend(["-c", container, f"--since={since}"])
        res = runner(cmd)
        if res.returncode != 0:
            raise RuntimeError(
                f"kubectl logs exited {res.returncode}: {res.stderr.strip()}"
            )
        return res.stdout.splitlines()

    raise ValueError(
        "one of --log-file, --log-helper (OVERSEER_REALM_LOGS), or --namespace is required"
    )


def parse_since(text: str) -> int:
    """Turn a lookback like 90s, 65m or 2h into seconds."""
    match = _DURATION_RE.match((text or "").strip())
    if not match:
        raise ValueError(f"invalid --since {text!r}; use Ns, Nm or Nh")
    return int(match.group(1)) * {"s": 1, "m": 60, "h": 3600}[match.group(2)]


def _default_api_base() -> str:
    """The API server base: LOG_WATCHER_API_URL, else the in-cluster service address."""
    override = os.environ.get("LOG_WATCHER_API_URL")
    if override:
        return override
    host = os.environ.get("KUBERNETES_SERVICE_HOST")
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        raise ValueError(
            "no Kubernetes API: set LOG_WATCHER_API_URL or run inside a pod"
        )
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"https://{host}:{port}"


def _default_opener(
    url: str,
    headers: dict[str, str],
    *,
    ca_file: str | None = None,
    timeout: int = LOG_COMMAND_TIMEOUT,
) -> tuple[int, bytes]:
    """GET `url` and return (status, body). The token is sent as a header only."""
    scheme = urllib.parse.urlsplit(url).scheme
    if scheme not in ("http", "https"):
        raise ValueError(f"refusing non-HTTP(S) API URL scheme {scheme!r}")
    context = None
    if scheme == "https":
        context = ssl.create_default_context(cafile=ca_file)
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        # The scheme is constrained to http/https just above.
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=timeout, context=context
        ) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _check_status(status: int, url: str) -> None:
    # Name the status and the path only: never the headers or the token.
    if status != 200:
        path = urllib.parse.urlsplit(url).path
        raise RuntimeError(f"kubernetes API returned {status} for {path}")


def _pick_running_pod(listing: dict) -> str:
    items = listing.get("items") or []
    for item in items:
        if (item.get("status") or {}).get("phase") == "Running":
            return str(item["metadata"]["name"])
    raise RuntimeError("no running worldserver pod in the namespace")


def read_log_lines_in_cluster(
    *,
    namespace: str,
    pod: str | None = None,
    selector: str = DEFAULT_SELECTOR,
    container: str = DEFAULT_CONTAINER,
    since: str = DEFAULT_SINCE,
    api_base: str | None = None,
    token: str | None = None,
    ca_file: str | None = None,
    opener: Callable[[str, dict[str, str]], tuple[int, bytes]] | None = None,
) -> list[str]:
    """Read container log lines through the Kubernetes API with the standard library.

    `opener(url, headers) -> (status, body)` is injectable so tests never open a
    network connection. The bearer token, when given, is sent only as a header.
    """
    base = (api_base or _default_api_base()).rstrip("/")
    if opener is None:
        opener = functools.partial(_default_opener, ca_file=ca_file)
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    if not pod:
        query = urllib.parse.urlencode({"labelSelector": selector})
        list_url = f"{base}/api/v1/namespaces/{namespace}/pods?{query}"
        status, body = opener(list_url, headers)
        _check_status(status, list_url)
        pod = _pick_running_pod(json.loads(body or b"{}"))

    query = urllib.parse.urlencode(
        {"container": container, "sinceSeconds": parse_since(since)}
    )
    log_url = (
        f"{base}/api/v1/namespaces/{namespace}/pods/"
        f"{urllib.parse.quote(pod, safe='')}/log?{query}"
    )
    status, body = opener(log_url, headers)
    _check_status(status, log_url)
    return body.decode("utf-8", errors="replace").splitlines()


def _service_account_file(name: str) -> str | None:
    path = SERVICE_ACCOUNT_DIR / name
    if not path.is_file():
        return None
    return str(path)


def _service_account_text(name: str) -> str | None:
    path = _service_account_file(name)
    return Path(path).read_text(encoding="utf-8").strip() if path else None


def _parse_ticket_ref(ticket: str) -> tuple[str, int]:
    match = _TICKET_RE.match(ticket.strip())
    if not match:
        raise ValueError(f"invalid ticket reference {ticket!r}; expected owner/repo#N")
    return match.group(1), int(match.group(2))


def _living_comment_body(alert: Alert) -> str:
    marker = f"<!-- log-watcher:{alert.state_key} -->"
    return (
        f"{marker}\n"
        f"Log watcher alert: `{alert.character}` hit `{alert.signature}` "
        f"({alert.detail}) between {_iso(alert.first_at)} and {_iso(alert.last_at)}.\n\n"
        f"Latest line:\n"
        f"```text\n{alert.sample_line}\n```\n"
    )


def upsert_living_comment(
    ticket: str,
    alert: Alert,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = _run_command,
) -> str:
    """Create or edit in place the watcher's living comment on `ticket`.

    Returns 'updated' when an existing marked comment was edited, else 'created'.
    """
    repo, number = _parse_ticket_ref(ticket)
    marker = f"<!-- log-watcher:{alert.state_key} -->"
    body = _living_comment_body(alert)

    listed = runner(
        ["gh", "api", "--paginate", f"repos/{repo}/issues/{number}/comments"],
        timeout=GH_TIMEOUT,
    )
    if listed.returncode != 0:
        raise RuntimeError(
            f"gh api list comments failed ({listed.returncode}): {listed.stderr.strip()}"
        )
    comments = json.loads(listed.stdout or "[]")
    existing_id = None
    for comment in comments:
        if marker in str(comment.get("body") or ""):
            existing_id = comment.get("id")
            break

    if existing_id is not None:
        patched = runner(
            [
                "gh",
                "api",
                "-X",
                "PATCH",
                f"repos/{repo}/issues/comments/{existing_id}",
                "-f",
                f"body={body}",
            ],
            timeout=GH_TIMEOUT,
        )
        if patched.returncode != 0:
            raise RuntimeError(
                f"gh api patch comment failed ({patched.returncode}): {patched.stderr.strip()}"
            )
        return "updated"

    created = runner(
        ["gh", "issue", "comment", str(number), "-R", repo, "--body", body],
        timeout=GH_TIMEOUT,
    )
    if created.returncode != 0:
        raise RuntimeError(
            f"gh issue comment failed ({created.returncode}): {created.stderr.strip()}"
        )
    return "created"


def post_fleet_board_line(
    board_ref: str,
    alert: Alert,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = _run_command,
) -> None:
    """Post one alert summary line to the configured fleet board issue."""
    repo, number = _parse_ticket_ref(board_ref)
    res = runner(
        [
            "gh",
            "issue",
            "comment",
            str(number),
            "-R",
            repo,
            "--body",
            alert.format_line(),
        ],
        timeout=GH_TIMEOUT,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"fleet board post failed ({res.returncode}): {res.stderr.strip()}"
        )


def run_once(
    lines: Iterable[str],
    *,
    state_path: Path | None = None,
    output_path: Path | None = None,
    github_comment: bool = False,
    fleet_board: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = _run_command,
) -> list[Alert]:
    """Parse `lines`, deduplicate against persisted state, and report new alerts."""
    state = load_state(state_path) if state_path else {}
    raw_alerts = parse_log_lines(lines)
    emitted, next_state = filter_alerts(raw_alerts, state)

    if output_path and emitted:
        append_jsonl(output_path, emitted)

    for alert in emitted:
        if github_comment and alert.owning_ticket:
            upsert_living_comment(alert.owning_ticket, alert, runner=runner)
        if fleet_board:
            post_fleet_board_line(fleet_board, alert, runner=runner)

    if state_path and next_state != state:
        save_state(state_path, next_state)

    return emitted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log-file",
        default=os.environ.get("LOG_WATCHER_LOG_FILE"),
        help="Path to worldserver log file, or '-' for stdin (or LOG_WATCHER_LOG_FILE)",
    )
    parser.add_argument(
        "--log-helper",
        default=os.environ.get("OVERSEER_REALM_LOGS"),
        help="Read-only log archive helper command (or OVERSEER_REALM_LOGS)",
    )
    parser.add_argument(
        "--namespace",
        default=os.environ.get("LOG_WATCHER_NAMESPACE"),
        help="Kubernetes namespace for kubectl logs (or LOG_WATCHER_NAMESPACE)",
    )
    parser.add_argument(
        "--pod",
        default=os.environ.get("LOG_WATCHER_POD"),
        help="Explicit worldserver pod name for kubectl logs (optional)",
    )
    parser.add_argument(
        "--selector",
        default=os.environ.get("LOG_WATCHER_SELECTOR", DEFAULT_SELECTOR),
        help="Pod label selector for kubectl logs (default: app=worldserver)",
    )
    parser.add_argument(
        "--container",
        default=os.environ.get("LOG_WATCHER_CONTAINER", DEFAULT_CONTAINER),
        help="Container name for kubectl logs (default: worldserver)",
    )
    parser.add_argument(
        "--context",
        default=os.environ.get("LOG_WATCHER_KUBE_CONTEXT"),
        help="Optional kubectl context (or LOG_WATCHER_KUBE_CONTEXT)",
    )
    parser.add_argument(
        "--since",
        default=os.environ.get("LOG_WATCHER_SINCE", DEFAULT_SINCE),
        help="Log lookback duration for kubectl/helper (default: 65m)",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=Path(os.environ["LOG_WATCHER_STATE"])
        if os.environ.get("LOG_WATCHER_STATE")
        else None,
        help="JSON state file for per-window deduplication (or LOG_WATCHER_STATE)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(os.environ["LOG_WATCHER_OUTPUT"])
        if os.environ.get("LOG_WATCHER_OUTPUT")
        else None,
        help="Optional JSONL path for emitted alerts (or LOG_WATCHER_OUTPUT)",
    )
    parser.add_argument(
        "--github-comment",
        action="store_true",
        default=os.environ.get("LOG_WATCHER_GITHUB_COMMENT") == "1",
        help="Update one living comment on the owning GitHub ticket via gh",
    )
    parser.add_argument(
        "--in-cluster",
        action="store_true",
        default=os.environ.get("LOG_WATCHER_IN_CLUSTER") == "1",
        help="Read logs through the Kubernetes API with the pod's service account "
        "(no kubectl needed; or LOG_WATCHER_IN_CLUSTER=1)",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("LOG_WATCHER_API_URL"),
        help="API server base for --in-cluster, e.g. a local kubectl proxy (or LOG_WATCHER_API_URL)",
    )
    parser.add_argument(
        "--fleet-board",
        default=os.environ.get("LOG_WATCHER_FLEET_BOARD"),
        help="Optional owner/repo#N issue for one-line fleet board alerts",
    )
    args = parser.parse_args(argv)

    try:
        if args.in_cluster:
            namespace = args.namespace or _service_account_text("namespace")
            if not namespace:
                raise ValueError("--in-cluster needs --namespace or a service account")
            direct = not args.api_url
            lines = read_log_lines_in_cluster(
                namespace=namespace,
                pod=args.pod,
                selector=args.selector,
                container=args.container,
                since=args.since,
                api_base=args.api_url,
                token=_service_account_text("token") if direct else None,
                ca_file=_service_account_file("ca.crt") if direct else None,
            )
        else:
            lines = read_log_lines(
                log_file=args.log_file,
                log_helper=args.log_helper,
                namespace=args.namespace,
                pod=args.pod,
                selector=args.selector,
                container=args.container,
                since=args.since,
                context=args.context,
            )
        emitted = run_once(
            lines,
            state_path=args.state,
            output_path=args.output,
            github_comment=args.github_comment,
            fleet_board=args.fleet_board,
        )
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: error: {exc}\n")

    for alert in emitted:
        print(alert.format_line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
