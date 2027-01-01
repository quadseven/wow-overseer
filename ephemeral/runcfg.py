"""Runner settings: everything specific to one deployment, read from a JSON file.

The repository names no host, node, registry or path. An operator copies
`ephemeral/eph.config.example.json`, fills it in, and points `--config` or
`EPH_CONFIG` at it. A missing or malformed file is an error, never a guess.
"""

import json
import os
import pathlib
from dataclasses import dataclass, field

DEFAULT_FIX_PIN_ENV = {
    "quadseven/mod-overseer": "OVERSEER_PIN_OVERSEER",
    "quadseven/mod-dungeon-clear": "OVERSEER_PIN_DUNGEON_CLEAR",
    "quadseven/mod-playerbots": "OVERSEER_PIN_PLAYERBOTS",
    # The bridge's own repo: not a worldserver env var but the commit baked into
    # the bridge image (its Env), read per arm from the image itself.
    "quadseven/wow-overseer": "OVERSEER_COMMIT",
}


class ConfigError(Exception):
    """The runner settings are missing or unusable."""


@dataclass
class Node:
    name: str
    claim: str
    max_worlds: int
    classes: tuple
    reserved_deployments: tuple = ()


@dataclass
class Config:
    namespace: str = "wow-ephemeral"
    source_namespace: str = ""
    source_deployment: str = "worldserver"
    kubeconfig: str = ""
    results_dir: str = ""
    ledger_path: str = ""
    tools_image: str = ""
    template_images: dict = field(default_factory=dict)
    nodes: dict = field(default_factory=dict)
    never_nodes: tuple = ()
    min_free_percent: int = 20
    # A percentage floor reserves too much on a large disk (20% of 639 GB is
    # 128 GB). With min_free_gib set, the floor is the smaller of
    # the two, but never under min_free_hard_percent, which keeps a margin over
    # the kubelet's own eviction at 10% free. 0 keeps the percentage alone.
    min_free_gib: int = 0
    min_free_hard_percent: int = 12
    decree_repo: str = "quadseven/wow-overseer"
    author_login: str = "agent-anthropic-claude-code[bot]"
    fix_pin_env: dict = field(default_factory=lambda: dict(DEFAULT_FIX_PIN_ENV))
    lease_seconds: int = 60
    head_wait_seconds: int = 30 * 60
    settle_seconds: int = 180
    image_pull_grace_seconds: int = 10 * 60
    # A started world whose pod waits this long unscheduled for memory goes
    # back to the queue, so its slot and quota return (dispatch.py).
    unschedulable_grace_seconds: int = 10 * 60
    result_keep_days: int = 14
    # Kept logs of runs that did not pass, all of them together (worldlog.py).
    log_keep_days: int = 5
    log_keep_mib: int = 16
    queue_max_age_seconds: int = 24 * 3600
    # Move a waiting Job its node refuses to a node that admits it (dispatch.py).
    relocate_waiting: bool = True
    # submit --due pacing, off by default. due_one_at_a_time: a new decree waits
    # while any earlier batch has no decision yet. due_quiet_hours: nothing is
    # sent in this UTC hour window [start, end); start == end is no window.
    due_one_at_a_time: bool = False
    due_quiet_hours: tuple = (0, 0)
    # An optional second label submit --due requires beside awaiting-live-check.
    due_label: str = ""
    template_pull_secret: str = ""


def load(path=None, env=None):
    env = os.environ if env is None else env
    path = path or env.get("EPH_CONFIG")
    if not path:
        raise ConfigError("no runner config: pass --config or set EPH_CONFIG")
    try:
        raw = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"runner config unreadable: {exc}") from exc
    return from_dict(raw)


def _node(name, spec, never):
    if not isinstance(spec, dict) or not spec.get("claim"):
        raise ConfigError(f"node {name!r} needs a client-data claim")
    if name in never:
        raise ConfigError(f"node {name!r} is listed as never-use")
    mx = spec.get("max_worlds")
    # 0 drains the node: it takes no new world, and the dispatcher moves its
    # queued Jobs to a node that admits them ("node is at its cap of 0").
    if not isinstance(mx, int) or isinstance(mx, bool) or mx < 0:
        raise ConfigError(f"node {name!r} needs max_worlds of 0 or more")
    classes = tuple(spec.get("classes") or ("lean",))
    if not set(classes) <= {"lean", "full"}:
        raise ConfigError(f"node {name!r} classes must be lean and/or full")
    raw_deps = spec.get("reserved_deployments") or ()
    if not isinstance(raw_deps, (list, tuple)) or any(
        not isinstance(d, str) or d.count("/") != 1 or not all(d.split("/", 1))
        for d in raw_deps
    ):
        raise ConfigError(
            f"node {name!r} reserved_deployments must be 'namespace/name' strings"
        )
    return Node(name, spec["claim"], mx, classes, tuple(raw_deps))


def _check(cfg):
    claims = [n.claim for n in cfg.nodes.values()]
    if len(set(claims)) != len(claims):
        raise ConfigError("two nodes share one client-data claim")
    if "@sha256:" not in str(cfg.tools_image):
        raise ConfigError("tools_image must be pinned by digest (name@sha256:...)")
    if set(cfg.template_images) != {"lean", "full"}:
        raise ConfigError("template_images needs both lean and full")
    if not cfg.source_namespace:
        raise ConfigError("source_namespace (the base realm's namespace) is required")
    if not cfg.results_dir:
        raise ConfigError("results_dir is required")
    if not isinstance(cfg.relocate_waiting, bool):
        raise ConfigError("relocate_waiting must be true or false")
    if not isinstance(cfg.due_one_at_a_time, bool):
        raise ConfigError("due_one_at_a_time must be true or false")
    quiet = cfg.due_quiet_hours
    if (
        not isinstance(quiet, (list, tuple))
        or len(quiet) != 2
        or any(isinstance(v, bool) or not isinstance(v, int) for v in quiet)
        or not (0 <= quiet[0] < 24)
        or not (0 <= quiet[1] <= 24)
    ):
        raise ConfigError(
            "due_quiet_hours must be two UTC hours [start, end] within 0..24"
        )
    cfg.due_quiet_hours = (quiet[0], quiet[1])
    if not isinstance(cfg.due_label, str):
        raise ConfigError("due_label must be a string")
    if int(cfg.log_keep_days) < 1 or int(cfg.log_keep_mib) < 1:
        raise ConfigError("log_keep_days and log_keep_mib must be at least 1")
    if int(cfg.queue_max_age_seconds) < 1:
        raise ConfigError("queue_max_age_seconds must be at least 1")
    if not 1 <= int(cfg.min_free_percent) <= 90:
        raise ConfigError("min_free_percent must be between 1 and 90")
    if int(cfg.min_free_gib) < 0:
        raise ConfigError("min_free_gib must be 0 (off) or more")
    if not 1 <= int(cfg.min_free_hard_percent) <= int(cfg.min_free_percent):
        raise ConfigError(
            "min_free_hard_percent must be between 1 and min_free_percent"
        )


def from_dict(raw):
    if not isinstance(raw, dict):
        raise ConfigError("runner config must be a JSON object")
    extra = sorted(set(raw) - set(Config.__dataclass_fields__))
    if extra:
        raise ConfigError(f"unknown runner config keys: {', '.join(extra)}")
    skip = ("nodes", "never_nodes")
    cfg = Config(**{k: v for k, v in raw.items() if k not in skip})
    cfg.never_nodes = tuple(raw.get("never_nodes") or ())
    nodes = raw.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        raise ConfigError("runner config needs a non-empty nodes mapping")
    for name, spec in nodes.items():
        cfg.nodes[name] = _node(name, spec, cfg.never_nodes)
    _check(cfg)
    return cfg
