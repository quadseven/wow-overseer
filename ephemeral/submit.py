"""`eph submit`: turn a decree into suspended Jobs, one per run.

Nothing here starts a world. A Job is created with `suspend: true`; only
`eph dispatch` unsuspends one. Each run also gets ConfigMap `eph-run-<id>`
holding the decree and the merged config files the pod mounts, owned by its
Job so the Job's TTL removes both.

Refusals (an error, never a quiet downgrade): a decree that does not lint, an
image other than `follow-dev`, a bridge-on decree whose template has no
bridge sidecar (or whose sidecar could reach a secret or the API), a fix that is wrongly present or absent in an arm's image, a
template whose tokens this code does not know.
"""

import base64
import binascii
import hashlib
import json
import pathlib
import re
import time
from urllib.parse import quote

from . import anchors as anchors_mod
from . import (
    batchstore,
    candidate,
    confmerge,
    controlauto,
    dbschema,
    imagecommit,
    lint,
    podpaths,
)
from .dispatch import finished as job_finished
from .dispatch import read_node_memory
from .ghx import GhError
from .kube import KubeError
from .miniyaml import YamlError, loads

REALM_RANGE = range(100, 200)
# Boot (15 min) plus the judge's bounded wait for the family to log in (10 min).
BASE_DEADLINE_PAD = 25 * 60
_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_.]*$")
_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
BRIDGE = "bridge"  # the sidecar's container name in the template
BRIDGE_PULL_NAME = "ghcr"  # the bridge image is a private package
BRIDGE_DEPLOYMENT = (
    "wow-overseer"  # the base realm's bridge, where the live digest is read
)
BRIDGE_CONTAINER = "overseer"
# What fills {{BRIDGE_IMAGE}} on a bridge-off run, where the container is then removed.
BRIDGE_OFF_IMAGE = "bridge-off.invalid/not-run@sha256:" + "0" * 64
# How the refusals start that only a changed file mends; `submit --due` ends as
# failed on them.
LINT_REFUSAL = "decree does not lint: "
UNREADABLE_REFUSAL = "decree or anchors unreadable: "
CM_LIMIT_BYTES = 900 * 1024
_TOKEN = re.compile(r"\{\{([A-Z_]+)\}\}")
_DURATION = re.compile(r"^(\d+)([smh])$")
_DIGEST_REF = re.compile(r"^[^\s@]+@sha256:[a-f0-9]{64}$")
_SHA = re.compile(r"^[a-f0-9]{40}$")
_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
# The module repository and the path of its dist, read at the control build's pin.
MODULE_REPO = "quadseven/mod-overseer"
MODULE_DIST = "conf/mod_overseer.conf.dist"
BASELINE = {
    "Overseer.RequireClient": 0,
    "Overseer.Raid.RequireHeadClient": 0,
    "OllamaChat.Enable": 0,
    # The log the judge's log assertions read (podpaths.LOG_NAME). The base realm
    # sends the module's and the bots' lines to the console only, and the stock
    # Server.log appender keeps errors alone, so a log check would count zero. A
    # dedicated file appender at trace level, named by the module's own loggers;
    # the existing appenders stay, so `kubectl logs` is unchanged.
    "Appender.EphModule": f"2,6,7,{podpaths.LOG_NAME},w",
    "Logger.module.overseer": "6,Overseer EphModule",
    "Logger.playerbots": "4,Console EphModule",
    "Logger.playerbots.dungeonclear": "4,Overseer EphModule",
}


class SubmitError(Exception):
    """The decree cannot be submitted as written."""


class NoControlError(SubmitError):
    """`--control auto` found the fix in every past image set: no control can exist."""


def parse_duration(text):
    m = _DURATION.match(str(text))
    if not m:
        raise SubmitError(f"duration {text!r} is not like 20m")
    return int(m[1]) * {"s": 1, "m": 60, "h": 3600}[m[2]]


# -- reads -------------------------------------------------------------------------


def read_template(kube):
    cm = kube.get("configmaps", batchstore.TEMPLATE_CM, missing_ok=True)
    if cm is None:
        raise SubmitError(f"ConfigMap {batchstore.TEMPLATE_CM} is not in the namespace")
    data = cm.get("data") or {}
    for key in ("job.yaml", "classes.json", "tokens.txt"):
        if key not in data:
            raise SubmitError(f"{batchstore.TEMPLATE_CM} has no {key}")
    try:
        classes = json.loads(data["classes.json"])
    except ValueError as exc:
        raise SubmitError(f"{batchstore.TEMPLATE_CM} classes.json is not JSON") from exc
    listed = set()
    for line in data["tokens.txt"].splitlines():
        if line.strip() and not line.lstrip().startswith("#") and ":" in line:
            listed.add(line.split(":", 1)[0].strip())
    used = set(_TOKEN.findall(data["job.yaml"]))
    if used != listed:
        raise SubmitError(
            "template tokens and tokens.txt differ: " + ", ".join(sorted(used ^ listed))
        )
    return data["job.yaml"], classes, used


def read_live(cfg, kube):
    """Image refs, module pins and base override files, from the running base realm."""
    dep = kube.get("deployments", cfg.source_deployment, namespace=cfg.source_namespace)
    spec = dep["spec"]["template"]["spec"]
    ws = next(
        (c for c in spec.get("containers", []) if c["name"] == "worldserver"), None
    )
    db = next(
        (c for c in spec.get("initContainers", []) if c["name"] == "db-upgrade"), None
    )
    if not ws or not db:
        raise SubmitError(
            "the base worldserver Deployment has no worldserver or db-upgrade container"
        )
    images = {"worldserver": ws["image"], "dbimport": db["image"]}
    for k, ref in images.items():
        if not _DIGEST_REF.match(ref):
            raise SubmitError(f"the base realm's {k} image is not pinned by digest")
    pins = {
        e["name"]: e.get("value", "")
        for e in ws.get("env", [])
        if e["name"].startswith("OVERSEER_PIN_")
    }
    files = {}
    for vol in spec.get("volumes", []):
        name = vol.get("name", "")
        group = name.removesuffix("-overrides")
        if (
            name.endswith("-overrides")
            and group in confmerge.FILES
            and "configMap" in vol
        ):
            cm = kube.get(
                "configmaps", vol["configMap"]["name"], namespace=cfg.source_namespace
            )
            files[group] = (cm.get("data") or {}).get(confmerge.FILES[group], "")
    return images, pins, files


def read_bridge_image(cfg, kube):
    """The base realm's running bridge image, by digest (the treatment arm's default)."""
    dep = kube.get(
        "deployments",
        BRIDGE_DEPLOYMENT,
        namespace=cfg.source_namespace,
        missing_ok=True,
    )
    if dep is None:
        raise SubmitError(
            "the base realm has no bridge Deployment to read the image from"
        )
    spec = dep["spec"]["template"]["spec"]
    c = next(
        (c for c in spec.get("containers", []) if c["name"] == BRIDGE_CONTAINER), None
    )
    if not c or not _DIGEST_REF.match(c.get("image", "")):
        raise SubmitError("the base realm's bridge image is not pinned by digest")
    return c["image"]


# -- fix presence ------------------------------------------------------------------


def fix_presence(gh, fix, pin):
    """present | absent | unchecked: is the fix an ancestor of the commit the image was built from."""
    commit = str((fix or {}).get("commit", ""))
    if not _SHA.match(commit) or not _SHA.match(str(pin or "")):
        return "unchecked"
    status = gh.compare(fix["repo"], commit, pin)
    if status in ("ahead", "identical"):
        return "present"
    if status == "diverged":
        repo = fix["repo"]
        branch = (gh.api(f"repos/{repo}") or {}).get("default_branch")
        reachable = gh.compare(repo, commit, quote(branch, safe="")) if branch else ""
        if reachable in ("behind", "diverged"):
            message = (
                f"fix.commit {commit} is not on {repo}'s default branch {branch}; "
                "replace the branch commit with a commit on the default branch"
            )
            pulls = (
                gh.api(
                    f"repos/{repo}/commits/{commit}/pulls?per_page=100",
                    missing_ok=True,
                    paginate=True,
                )
                or []
            )
            merges = sorted(
                {
                    pull["merge_commit_sha"]
                    for pull in pulls
                    if pull.get("merged_at")
                    and _SHA.fullmatch(str(pull.get("merge_commit_sha", "")))
                }
            )
            if merges:
                message += "; pull merge commit: " + ", ".join(merges)
            raise SubmitError(message)
        if reachable not in ("ahead", "identical"):
            raise SubmitError(
                f"cannot verify fix.commit {commit} on {repo}'s default branch"
            )
    if status in ("behind", "diverged"):
        return "absent"
    return "unchecked"


# -- rendering ---------------------------------------------------------------------


def _images_for(arm, live_images, args, live_bridge=None):
    """Each arm's images. A bridge image is present only when the decree turns the bridge on."""
    if arm == "treatment":
        img = dict(live_images)
        if live_bridge is not None:
            img["bridge"] = args.get("treatment_bridge") or live_bridge
    else:
        if not (args.get("control_worldserver") and args.get("control_dbimport")):
            raise SubmitError(
                "a control arm needs --control-worldserver and --control-dbimport (by digest)"
            )
        img = {
            "worldserver": args["control_worldserver"],
            "dbimport": args["control_dbimport"],
        }
        if live_bridge is not None:
            if not args.get("control_bridge"):
                raise SubmitError(
                    "a control arm with bridge: on needs --control-bridge (the image before the fix, by digest)"
                )
            img["bridge"] = args["control_bridge"]
    for k, ref in img.items():
        if not _DIGEST_REF.match(ref):
            raise SubmitError(f"{arm} {k} image must be name@sha256:<64 hex>")
    return img


def _apply_bridge(job, image):
    """Keep the template's bridge sidecar and its pull secret (image set) or remove both (None)."""
    spec = job.get("spec", {}).get("template", {}).get("spec", {})
    inits = spec.get("initContainers", [])
    mine = [c for c in inits if c.get("name") == BRIDGE]
    if image is None:
        spec["initContainers"] = [c for c in inits if c.get("name") != BRIDGE]
        if "imagePullSecrets" in spec:
            spec["imagePullSecrets"] = [
                p for p in spec["imagePullSecrets"] if p.get("name") != BRIDGE_PULL_NAME
            ]
        if BRIDGE_OFF_IMAGE in json.dumps(job):
            raise SubmitError(
                "the bridge placeholder image is outside the bridge sidecar"
            )
        return
    if len(mine) != 1:
        raise SubmitError("the world template has no bridge sidecar")
    c = mine[0]
    text = json.dumps(c)
    volumes = {v.get("name"): v for v in spec.get("volumes", [])}
    secret_data = any(
        "secretRef" in (src or {}) for src in c.get("envFrom", [])
    ) or any(
        {"secret", "projected"} & set(volumes.get(m.get("name"), {}))
        for m in c.get("volumeMounts", [])
    )
    if (
        c.get("image") != image
        or c.get("restartPolicy") != "Always"
        or "secretKeyRef" in text
        or secret_data
        or "serviceaccount" in text
        or "api-token" in text
        or c.get("ports")
    ):
        raise SubmitError(
            "the bridge sidecar must be a native sidecar at the arm's image with no secret, API token or port"
        )


def _render(template, values, used):
    text = template
    for tok in used:
        if tok not in values:
            raise SubmitError(f"no value for template token {tok}")
        text = text.replace("{{" + tok + "}}", str(values[tok]))
    if _TOKEN.search(text):
        raise SubmitError("a template token was left unfilled")
    return text


def _load_decree(decree_path, args):
    raw = pathlib.Path(decree_path).read_bytes()
    try:
        decree = loads(raw.decode("utf-8"))
        anchors_text = pathlib.Path(
            args.get("anchors") or anchors_mod.path_for(decree_path)
        ).read_text(encoding="utf-8")
        anchors_doc = loads(anchors_text)
    except (OSError, YamlError, UnicodeDecodeError) as exc:
        raise SubmitError(f"{UNREADABLE_REFUSAL}{exc}") from exc
    anchors = anchors_mod.Anchors((anchors_doc or {}).get("anchors") or {})
    found = lint.lint_document(decree, anchors, dbschema.Schema.load())
    errors = [f for f in found if f.level == "error"]
    if errors:
        raise SubmitError(LINT_REFUSAL + "; ".join(map(str, errors)))
    return raw, decree, anchors_text


def default_image_env(cfg, kube):
    """image_env(ref, name): one variable of an image's baked Env, or None when it cannot be read."""

    def image_env(ref, name):
        try:
            host = imagecommit.parse_ref(ref)[0]
            secret = kube.get("secrets", BRIDGE_PULL_NAME, missing_ok=True)
            env = imagecommit.image_env(ref, imagecommit.credentials(secret, host))
        except (imagecommit.RegistryError, KubeError, KeyError, TypeError, ValueError):
            return None
        return env.get(name)

    return image_env


def default_image_labels(cfg, kube):
    """image_labels(ref): the labels of an image, or a RegistryError."""

    def image_labels(ref):
        host = imagecommit.parse_ref(ref)[0]
        secret = kube.get("secrets", BRIDGE_PULL_NAME, missing_ok=True)
        return imagecommit.image_labels(ref, imagecommit.credentials(secret, host))

    return image_labels


def default_resolves(cfg, kube):
    """resolves(ref): True when the registry still serves the image by its digest."""

    def resolves(ref):
        try:
            host = imagecommit.parse_ref(ref)[0]
            secret = kube.get("secrets", BRIDGE_PULL_NAME, missing_ok=True)
            imagecommit.image_env(ref, imagecommit.credentials(secret, host))
        except imagecommit.RegistryError:
            return False
        return True

    return resolves


_CONTROL_FLAGS = (
    "control_worldserver",
    "control_dbimport",
    "control_pin",
    "control_bridge",
)


def _refuse_control_by_needs(gh, decree):
    """Raise NoControlError when the scene needs a commit that already holds the fix.

    An image that holds `needs.commit` holds every ancestor of it. With the fix among
    them, no image can both play the scene and lack the fix, however long the history.
    An image without `needs.commit` would fail for want of the scene, not of the fix.
    """
    needs, fix = decree["needs"], decree["fix"]
    state = fix_presence(gh, fix, needs["commit"])
    if state == "absent":
        raise SubmitError(
            f"needs.commit {needs['commit']} does not hold the fix, so a control may "
            "exist; drop `needs`"
        )
    if state != "present":
        raise SubmitError("whether needs.commit holds the fix could not be checked")
    raise NoControlError(
        f"the scene needs {needs['commit'][:12]} ({needs['why'].strip()}), which is newer "
        f"than the fix {fix['commit'][:12]}, so every image that can play it holds the fix"
    )


def _check_treatment_needs(gh, decree, presence):
    """The treatment image must hold `needs.commit`, or it cannot play the scene either."""
    needs, arm = decree.get("needs"), presence.get("treatment")
    if not needs or arm is None:
        return
    state = fix_presence(gh, needs, arm["pin"])
    if state != "present":
        raise SubmitError(
            f"the treatment image is not known to hold needs.commit {needs['commit']}: {state}"
        )


def _live_entry(images, pins):
    """The build the realm runs, as an entry of the control history."""
    return {
        **images,
        "pin": pins.get("OVERSEER_PIN_OVERSEER", ""),
        "dungeon_clear_commit": pins.get("OVERSEER_PIN_DUNGEON_CLEAR", ""),
    }


def _control_auto(gh, decree, args, resolves, deltas, live=None):
    """args with the control images filled from the history file (`--control auto`).

    live: the realm's own build, for a candidate's trial. The file is written by hand
    after a roll, so the build that runs now may not be in it yet; it is the newest one,
    and comes first where it can be judged by the fix's commit and has every image."""
    if args.get("control") != "auto":
        raise SubmitError("--control takes only auto")
    given = [f for f in _CONTROL_FLAGS if args.get(f)]
    if given:
        raise SubmitError(
            "--control auto picks the control images itself; drop "
            + ", ".join("--" + f.replace("_", "-") for f in given)
        )
    fix = decree["fix"]
    if not _SHA.match(str(fix.get("commit", ""))):
        raise SubmitError("--control auto needs fix.commit as a full commit sha")
    if decree.get("needs"):
        _refuse_control_by_needs(gh, decree)
    path = args.get("control_history")
    if not path:
        raise SubmitError(
            "--control auto needs --control-history (the deploy side's list of past image sets)"
        )
    try:
        history = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SubmitError(f"control history {path} is unreadable: {exc}") from exc
    if not isinstance(history, list) or not all(isinstance(e, dict) for e in history):
        raise SubmitError("control history must be a JSON list of image sets")
    bridge_fix = fix["repo"].endswith("/wow-overseer")
    key = controlauto.commit_key(fix["repo"])
    if live and _SHA.match(live.get(key, "")) and decree["world"]["bridge"] != "on":
        history = [live, *history]
    try:
        entry = controlauto.pick_control(
            history, lambda sha: fix_presence(gh, fix, sha), resolves, bridge_fix, key
        )
    except controlauto.NoControlError as exc:
        raise NoControlError(
            f"--control auto: {exc}; fix {fix['commit']} predates every image set in "
            "the control history"
        ) from exc
    except controlauto.AutoError as exc:
        raise SubmitError(f"--control auto: {exc}") from exc
    # control_pin: the bridge commit for a bridge fix, else the overseer pin that
    # sets the config baseline. control_fix_pin: the commit the fix was judged by.
    pin = entry["bridge_commit" if bridge_fix else "pin"]
    fix_pin = entry[key]
    filled = {
        "control_worldserver": entry["worldserver"],
        "control_dbimport": entry["dbimport"],
        "control_pin": pin,
        "control_fix_pin": fix_pin,
    }
    if bridge_fix:
        filled["control_bridge"] = entry["bridge"]  # pick_control checked it resolves
    elif decree["world"]["bridge"] == "on":
        bridge = entry.get("bridge")
        if not (bridge and resolves(bridge)):
            raise SubmitError(
                f"--control auto: the chosen set (pin {pin}) has no bridge image that still resolves"
            )
        filled["control_bridge"] = bridge
    where = f", fix commit {fix_pin}" if fix_pin != pin else ""
    source = "as the build the realm runs" if entry is live else "from the history"
    deltas.append(
        f"control arm: chosen by --control auto {source}: pin {pin}{where}, "
        f"worldserver {entry['worldserver']}"
    )
    return {**args, **filled}, entry


def _module_dist(gh, pin):
    """The module's dist text at `pin`, or a refusal that names the pin."""
    if not _SHA.match(str(pin or "")):
        raise SubmitError(
            f"the control pin {pin!r} is not a full commit sha, so the module dist cannot be read"
        )
    try:
        doc = gh.api(
            f"repos/{MODULE_REPO}/contents/{MODULE_DIST}?ref={pin}", missing_ok=True
        )
        if not isinstance(doc, dict) or doc.get("encoding") != "base64":
            raise ValueError("no file content in the answer")
        return base64.b64decode(doc["content"]).decode("utf-8")
    except (GhError, ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise SubmitError(
            f"the module dist {MODULE_DIST} at control pin {pin} cannot be read: {exc}"
        ) from exc


def _baseline_drops(gh, args, module_pin, decree_keys):
    """Harness baseline keys the control build's module dist does not define, sorted.

    Only baseline keys count: a key the decree sets, or one the base realm's
    override files carry, still fails closed in seed-conf. Only the module's own
    group is checked, because its dist is the one this reads.
    """
    if not args.get("control_worldserver"):
        return []  # the control arm runs the live images, which know every baseline key
    pin = module_pin
    if not pin:
        return []  # nothing says which module build the control image holds
    baseline = {
        k
        for k in BASELINE
        if confmerge.group_of(k) == "overseer" and k not in decree_keys
    }
    if not baseline:
        return []
    return sorted(baseline - controlauto.dist_keys(_module_dist(gh, pin)))


def _control_config(
    args, entry, files, required, deltas, gh=None, decree_keys=(), module_pin=None
):
    prefix = args.get("control_playerbots_prefix")
    dropped = args.get("control_drop_keys")
    if "dist_inventory" in entry:
        if prefix is not None or dropped is not None:
            raise SubmitError(
                "a selected dist_inventory cannot be combined with "
                "--control-drop-keys or --control-playerbots-prefix"
            )
        try:
            control_files, changes = controlauto.inventory_overrides(
                entry, files, required
            )
        except controlauto.AutoError as exc:
            raise SubmitError(f"--control auto: {exc}") from exc
        deltas.extend(changes)
        return control_files

    control_files = files
    if dropped is not None:
        names = dropped.split(",")
        if not all(_KEY.match(n) for n in names):
            raise SubmitError(
                "--control-drop-keys must be a comma-separated list of config keys such as Overseer.Raid.QuorumSeats"
            )
    # A build whose module dist predates a harness baseline key would fail
    # seed-conf, so those keys leave the control arm automatically.
    auto = [
        k
        for k in _baseline_drops(gh, args, module_pin, set(decree_keys))
        if k not in (dropped or "").split(",")
    ]
    if auto:
        control_files = {
            g: confmerge.drop_keys(t, set(auto)) for g, t in control_files.items()
        }
        deltas.append(
            "control arm: harness baseline keys dropped (the control build's module dist at pin "
            f"{module_pin} predates them): " + ", ".join(auto)
        )
    if dropped is not None:
        control_files = {
            g: confmerge.drop_keys(t, set(names)) for g, t in control_files.items()
        }
        deltas.append(
            "control arm: override keys dropped (the control image's dist predates them): "
            + ", ".join(names)
        )
    if prefix is not None:
        if not _PREFIX.match(prefix):
            raise SubmitError(
                "--control-playerbots-prefix must be a bare name such as AiPlayerbot (no dot, no space)"
            )
        control_files = {
            g: confmerge.rename_prefix(t, "Playerbots.", prefix + ".")
            if g == "playerbots"
            else t
            for g, t in control_files.items()
        }
        deltas.append(
            f"control arm: playerbots keys written as {prefix}.* (the control image predates the rename to Playerbots.*)"
        )
    return control_files


def default_template_image(cfg, kube):
    """template(klass): the template image to run, a `:newest` ref resolved to a digest."""

    def template(klass):
        ref = cfg.template_images[klass]
        if not imagecommit.is_newest(ref):
            return ref
        try:
            host = ref.split("/", 1)[0]
            secret_name = cfg.template_pull_secret or BRIDGE_PULL_NAME
            secret = kube.get("secrets", secret_name, missing_ok=True)
            return imagecommit.newest_template(
                ref, klass, imagecommit.credentials(secret, host)
            )
        except (
            imagecommit.RegistryError,
            KubeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            raise SubmitError(
                f"could not resolve the newest {klass} template: {exc}"
            ) from exc

    return template


def submit(
    cfg, kube, gh, decree_path, args=None, clock=time.time, out=print, image_env=None,
    template_image=None, resolves=None, image_labels=None,
):  # fmt: skip
    """Create the suspended Jobs. Returns the submission record (also saved)."""
    args = dict(args or {})
    arm_arg = args.get("arm", "both")
    if arm_arg not in ("control", "treatment", "both"):
        raise SubmitError("--arm must be control, treatment or both")
    raw, decree, anchors_text = _load_decree(decree_path, args)
    sha = hashlib.sha256(raw).hexdigest()
    world = decree["world"]
    wanted = candidate.named(world)
    if world["image"] != "follow-dev" and wanted is None:
        raise SubmitError(
            "only image: follow-dev or a candidate can be submitted (PR images are not built)"
        )
    if wanted and args.get("treatment_pin"):
        raise SubmitError("a candidate says its own commits; drop --treatment-pin")
    bridge_on = world["bridge"] == "on"
    decree_id = decree["id"]
    if not _LABEL.match(decree_id):
        raise SubmitError("decree id is not a label-safe name")
    klass = world["class"]
    node = _pick_node(cfg, klass, args.get("node"), kube)
    template, classes, used = read_template(kube)
    if klass not in classes:
        raise SubmitError(f"the template has no numbers for class {klass}")
    live_images, pins, base_files = read_live(cfg, kube)
    build = realms = None
    if wanted:
        realms = _live_entry(live_images, pins)
        try:
            live_images, pins, build = candidate.resolve(
                wanted, live_images, image_labels or default_image_labels(cfg, kube)
            )
        except candidate.CandidateError as exc:
            raise SubmitError(str(exc)) from exc
    live_bridge = read_bridge_image(cfg, kube) if bridge_on else None
    files, deltas, required = _config_for(
        world, base_files, bridge_on, named_cast(decree)
    )
    if build:
        deltas.insert(
            0,
            f"{candidate.HEADLINE}: the treatment arm plays server build {build}, which "
            "the realm did not run at submission; its settings are the realm's of that time",
        )
    arms = ["control", "treatment"] if arm_arg == "both" else [arm_arg]
    entry = {}
    no_control = False
    if decree.get("needs") and "control" in arms and args.get("control") is None:
        raise SubmitError("a decree with `needs` takes its control from --control auto")
    if args.get("control") is not None and "control" in arms:
        resolves = resolves or default_resolves(cfg, kube)
        try:
            args, entry = _control_auto(gh, decree, args, resolves, deltas, realms)
        except NoControlError as exc:
            # THE NO-CONTROL RULE. The fix predates every image set the history
            # holds, or every image that can play the scene (`needs`), so a control
            # can never be found and asking again each tick changes nothing. The treatment arm runs alone: a FAIL is
            # `disproven`, three PASSes are `pass-uncontrolled` (evidence, the
            # issue stays open), and the decree stops coming due.
            if arm_arg != "both":
                raise
            arms, no_control = ["treatment"], True
            args = {k: v for k, v in args.items() if k != "control"}
            deltas.append(
                f"control arm: none, because {exc}. The treatment arm runs alone and "
                "the batch can at best be pass-uncontrolled"
            )
    # The module pin: the selected history entry's, else --control-pin. For a fix
    # in the bridge repository --control-pin is a bridge commit, not a module one.
    bridge_fix = decree["fix"]["repo"].endswith("/wow-overseer")
    module_pin = entry.get("pin") or (None if bridge_fix else args.get("control_pin"))
    control_files = _control_config(
        args, entry, files, required, deltas, gh, set(world.get("config") or {}),
        module_pin,
    )  # fmt: skip
    arm_bridge = {
        arm: _images_for(arm, live_images, args, live_bridge).get("bridge")
        for arm in arms
    }
    image_env = image_env or default_image_env(cfg, kube)
    template_ref = (template_image or default_template_image(cfg, kube))(klass)
    presence = _presence(cfg, gh, decree, arms, args, pins, arm_bridge, image_env)
    _check_treatment_needs(gh, decree, presence)

    batch = hashlib.sha256(f"{sha}:{clock()}".encode()).hexdigest()[:6]
    duration = parse_duration(decree["duration"])
    plan = [
        (arm, n)
        for n in range(1, max(decree["runs"][a] for a in arms) + 1)
        for arm in arms
        if n <= decree["runs"][arm]
    ]
    taken = _used_realms(kube)
    free = [r for r in REALM_RANGE if r not in taken]
    if len(free) < len(plan):
        raise SubmitError("no free realm ids")
    nodecfg = cfg.nodes[node]
    runs, pending = [], []
    for (arm, n), realm in zip(plan, free, strict=False):
        rid = batchstore.run_id(batch, arm, n)
        img = _images_for(arm, live_images, args, live_bridge)
        values = {
            "RUN_ID": rid, "DECREE_ID": decree_id, "ARM": arm, "CLASS": klass,
            "BATCH": batch, "REALM_ID": realm,
            "DEADLINE_SECONDS": duration + BASE_DEADLINE_PAD,
            "WORLDSERVER_IMAGE": img["worldserver"], "DBIMPORT_IMAGE": img["dbimport"],
            # A control arm rebuilds acore_world with its own db-import and updates only that
            # database (characters and auth keep the live schema); see docs/EPHEMERAL.md.
            "RESET_WORLD": "1" if arm == "control" else "0",
            "UPDATES_MASK": "4" if arm == "control" else "7",
            "TOOLS_IMAGE": cfg.tools_image, "TEMPLATE_IMAGE": template_ref,
            "CLIENT_DATA_CLAIM": nodecfg.claim, **classes[klass],
            "BRIDGE_IMAGE": img.get("bridge", BRIDGE_OFF_IMAGE),
        }  # fmt: skip
        job = kube.dry_run_json(_render(template, values, used))
        _apply_bridge(job, img.get("bridge"))
        if build:
            job["metadata"].setdefault("labels", {})[batchstore.JOB_LABEL_FIRST] = "1"
        _check_job(job, rid, nodecfg.claim, cfg.namespace)
        runs.append(
            {
                "run_id": rid,
                "arm": arm,
                "n": n,
                "realm_id": realm,
                "node": node,
                "images": img,
            }
        )
        pending.append((job, rid, arm, realm))
    record = {
        "batch": batch, "decree_id": decree_id, "decree_sha256": sha,
        "decree_path": str(decree_path), "decree_pr": args.get("decree_pr"),
        "submitted_at": int(clock()), "class": klass, "proves": decree["proves"],
        "box": decree.get("box"),
        "template_image": template_ref,
        "fix": decree["fix"], "runs_wanted": {a: decree["runs"][a] for a in arms},
        "presence": presence, "fidelity_deltas": deltas, "runs": runs,
        "no_control": no_control, "candidate": build,
    }  # fmt: skip
    if args.get("dry_run"):
        out(
            f"dry run: {len(runs)} runs for {decree_id} in batch {batch}; nothing created"
        )
        return record
    for job, rid, arm, realm in pending:
        _create_run(
            kube, job, rid, arm, realm, batch, decree_id, raw, anchors_text,
            control_files if arm == "control" else files, sha,
        )  # fmt: skip
        out(f"queued {rid} ({arm}) on {node}")
    save_record(cfg, record)
    return record


HEADLESS_KEY = "Overseer.HeadlessRoster"


def record_path(cfg, decree_id, batch):
    """Backward-compatible wrapper: delegate to batchstore.record_path."""
    return batchstore.record_path(cfg.results_dir, decree_id, batch)


def save_record(cfg, record):
    """Backward-compatible wrapper: delegate to batchstore.save_batch."""
    return batchstore.save_batch(
        cfg.results_dir, record["decree_id"], record["batch"], record
    )


def named_cast(decree):
    """The cast entries that name one character, in cast order (no selectors)."""
    out = []
    for entry in decree.get("cast") or []:
        who = str(entry.get("who", ""))
        if who and not who.startswith(("family:", "guild:")) and who not in out:
            out.append(who)
    return out


def _headless_with(current, names):
    """`current` (a HeadlessRoster value) with `names` appended, or None when all are listed."""
    listed = [n.strip() for n in str(current or "").strip('"').split(",") if n.strip()]
    added = [n for n in names if n not in listed]
    return (",".join(listed + added), added) if added else (None, [])


def _config_for(world, base_files, bridge_on=False, cast_names=()):
    changes = dict(BASELINE)
    bots = int(world.get("random_bots", 0))
    changes["Playerbots.MinRandomBots"] = bots
    changes["Playerbots.MaxRandomBots"] = bots
    changes.update(world.get("config") or {})
    # A proving world logs in only the module's headless roster (the template
    # leaves no random bot to log in), so each named cast member is listed there;
    # the seed gives one who is off the roster a family-of-one row.
    current = changes.get(HEADLESS_KEY)
    if current is None:
        current = confmerge.parse(base_files.get("overseer", "")).get(HEADLESS_KEY)
    headless, added = _headless_with(current, cast_names)
    if headless is not None:
        changes[HEADLESS_KEY] = headless
    try:
        files, deltas = confmerge.merge(base_files, changes)
    except confmerge.ConfError as exc:
        raise SubmitError(str(exc)) from exc
    deltas += [
        (
            "bridge: on (headless sidecar on the world's loopback, no Discord)"
            if bridge_on
            else "bridge: off (the base realm runs it)"
        ),
        f"random bots: {bots}",
        "clients: none (every character is headless)",
    ]
    if added:
        deltas.append(
            "cast logged in by the headless roster: " + ", ".join(added)
            + " (the live realm keeps them online as guild random bots; a proving"
            " world has none, so the seed adds any of them that is off the roster"
            " as a family of one with the job rest, held from the family passes)"
        )  # fmt: skip
    return files, deltas, set(changes)


def _presence(cfg, gh, decree, arms, args, pins, arm_bridge=None, image_env=None):
    repo = decree["fix"]["repo"]
    pin_var = cfg.fix_pin_env.get(repo, "")
    from_image = repo.endswith("/wow-overseer")  # the bridge repo: the arm's image says
    presence = {}
    for arm in arms:
        image = (arm_bridge or {}).get(arm)
        read = None
        if from_image and image and image_env and pin_var:
            read = imagecommit.valid_sha(image_env(image, pin_var))
        if arm == "control":
            pin = args.get("control_fix_pin") or args.get("control_pin") or read
        else:
            pin = (
                args.get("treatment_pin")
                or read
                or (None if from_image else pins.get(pin_var))
            )
        state = fix_presence(gh, decree["fix"], pin)
        presence[arm] = {"pin": pin or "", "state": state}
        want = "present" if arm == "treatment" else "absent"
        if state not in (want, "unchecked"):
            raise SubmitError(
                f"fix presence is wrong for the {arm} image: expected {want}, found {state}"
            )
    return presence


def _pick_node(cfg, klass, wanted, kube=None):
    if wanted:
        n = cfg.nodes.get(wanted)
        if n is None:
            raise SubmitError(f"node {wanted!r} is not in the runner config")
        if klass not in n.classes:
            raise SubmitError(f"node {wanted!r} does not take class {klass}")
        return wanted
    eligible = [
        name
        for name, n in cfg.nodes.items()
        if klass in n.classes and name not in cfg.never_nodes
    ]
    if not eligible:
        raise SubmitError(f"no configured node takes class {klass}")
    if kube is None:
        return eligible[0]
    # Spread runs by the free memory the dispatcher last published (a node out of
    # memory leaves its worlds Pending). A node at its cap of worlds is left for the
    # others. A missing or stale map, or unreadable counts, keep config order.
    free = read_node_memory(kube, time.time())
    if free is None:
        return eligible[0]
    try:
        counts = _worlds_per_node(cfg, kube)
    except (KubeError, KeyError, TypeError, ValueError):
        return eligible[0]
    room = [
        (free[name], name)
        for name in eligible
        if isinstance(free.get(name), int)
        and counts.get(name, 0) < cfg.nodes[name].max_worlds
    ]
    if not room:
        return eligible[0]
    # Most free memory wins; ties keep config order (max keeps the first).
    return max(room, key=lambda r: r[0])[1]


def _worlds_per_node(cfg, kube):
    claim_node = {n.claim: name for name, n in cfg.nodes.items()}
    counts = {}
    for job in kube.list("jobs"):
        if job_finished(job):
            continue
        for vol in job["spec"]["template"]["spec"].get("volumes", []):
            claim = (vol.get("persistentVolumeClaim") or {}).get("claimName")
            if claim in claim_node:
                counts[claim_node[claim]] = counts.get(claim_node[claim], 0) + 1
    return counts


def _used_realms(kube):
    used = set()
    for cm in kube.list("configmaps", selector=batchstore.JOB_LABEL_REALM):
        try:
            used.add(int(cm["metadata"]["labels"][batchstore.JOB_LABEL_REALM]))
        except (KeyError, ValueError):
            continue
    return used


def _check_job(job, rid, claim, namespace):
    meta, spec = job.get("metadata", {}), job.get("spec", {})
    if job.get("kind") != "Job" or meta.get("name") != batchstore.job_name(rid):
        raise SubmitError("the rendered template is not the expected Job")
    if meta.get("namespace") != namespace:
        raise SubmitError("the rendered Job is not in the ephemeral namespace")
    if spec.get("suspend") is not True:
        raise SubmitError("the rendered Job is not suspended: refusing to create it")
    claims = [
        v["persistentVolumeClaim"].get("claimName")
        for v in spec.get("template", {}).get("spec", {}).get("volumes", [])
        if "persistentVolumeClaim" in v
    ]
    if claims != [claim]:
        raise SubmitError(
            "the rendered Job does not use the chosen node's client-data claim"
        )


def _create_run(
    kube, job, rid, arm, realm, batch, decree_id, raw, anchors_text, files, sha
):  # fmt: skip
    data = {"decree.yaml": raw.decode("utf-8"), anchors_mod.FILE_NAME: anchors_text}
    data.update(
        {confmerge.FILES[g]: t for g, t in files.items() if g in confmerge.FILES}
    )
    if sum(len(v.encode("utf-8")) for v in data.values()) > CM_LIMIT_BYTES:
        raise SubmitError("run inputs are too large for a ConfigMap")
    made = kube.create(job)
    cm = {
        "apiVersion": "v1", "kind": "ConfigMap",
        "metadata": {
            "name": batchstore.run_cm_name(rid), "namespace": made["metadata"]["namespace"],
            "labels": {
                "eph/run": rid, batchstore.JOB_LABEL_BATCH: batch,
                batchstore.JOB_LABEL_ARM: arm, batchstore.JOB_LABEL_DECREE: decree_id,
                batchstore.JOB_LABEL_REALM: str(realm),
            },
            "annotations": {"eph/decree-sha256": sha},
            "ownerReferences": [{
                "apiVersion": "batch/v1", "kind": "Job", "name": made["metadata"]["name"],
                "uid": made["metadata"]["uid"], "blockOwnerDeletion": False,
            }],
        },
        "data": data,
    }  # fmt: skip
    try:
        kube.create(cm)
    except KubeError:
        kube.delete("jobs", batchstore.job_name(rid))
        raise
