"""`python3 -m ephemeral <lint|acts|seed|judge|submit|dispatch|collect|report|withdraw|due|rehearsal-report|grants-scope|questdecree> ...`: the `eph` command line."""

import argparse
import json
import os
import pathlib
import signal
import sys

from . import acts, anchors as anchors_mod, dbschema, due as due_mod, lint
from .miniyaml import YamlError, loads


def _lint(args):
    try:
        anchors_doc = loads(
            pathlib.Path(args.anchors or anchors_mod.DEFAULT_PATH).read_text(
                encoding="utf-8"
            )
        )
    except (OSError, YamlError) as exc:
        print(f"error: anchors: {exc}")
        return 2
    bad = anchors_mod.validate(anchors_doc)
    for problem in bad:
        print(f"error: anchors: {problem}")
    anchors = anchors_mod.Anchors((anchors_doc or {}).get("anchors") or {})
    schema = dbschema.Schema.load(args.schema)
    failed = bool(bad)
    for path in args.decrees:
        if pathlib.Path(path).name == "anchors.yaml":
            continue  # checked above, not a decree
        findings = lint.lint_path(path, anchors, schema)
        for f in findings:
            print(f"{path}: {f}")
        if lint.has_errors(findings) or (args.strict and findings):
            failed = True
        elif not findings:
            print(f"{path}: ok")
    return 1 if failed else 0


def _acts(args):
    try:
        decree = loads(pathlib.Path(args.decree).read_text(encoding="utf-8"))
        rows = acts.act_commands(decree)
    except (OSError, YamlError, KeyError, TypeError) as exc:
        print(f"error: {args.decree}: {exc}")
        return 2
    print(json.dumps(rows, indent=2))
    return 0


def _seed(args):
    from . import podpaths, seedrun

    return seedrun.run(
        args.decree,
        podpaths.with_vars_file(os.environ),
        dry_run=args.dry_run,
        anchors_path=args.anchors,
    )


def _judge(args):
    from . import judge, podpaths

    return judge.run(
        args.decree,
        podpaths.with_vars_file(os.environ),
        log_path=podpaths.log_path(args.log, os.environ),
        bridge_log_path=podpaths.bridge_log_path(os.environ),
        anchors_path=args.anchors,
    )


def _runner(args):
    """(config, kubectl, gh) for the PC-side commands."""
    from . import ghx, kube, runcfg

    cfg = runcfg.load(args.config)
    k = kube.Kubectl(cfg.namespace, kubeconfig=cfg.kubeconfig or None)
    gh = ghx.Gh(
        env=os.environ,
        author=cfg.author_login,
        write=not getattr(args, "dry_run", False),
    )
    return cfg, k, gh


def _guarded(fn):
    from . import collect, dispatch, ghx, kube, report, runcfg, submit, withdraw

    def run(args):
        try:
            return fn(args)
        except dispatch.LeaseHeld as exc:
            print(f"error: {exc}")
            return 3
        except (
            runcfg.ConfigError, submit.SubmitError, dispatch.DispatchError,
            collect.CollectError, kube.KubeError, withdraw.WithdrawError, ghx.GhError, report.ReportError, OSError,
        ) as exc:  # fmt: skip
            print(f"error: {exc}")
            return 2

    return run


def _submit(args):
    from . import ghx, kube, runcfg, submit

    cfg, k, gh = _runner(args)
    opts = {
        "arm": args.arm, "node": args.node, "anchors": args.anchors,
        "control": args.control, "control_history": args.control_history,
        "control_worldserver": args.control_worldserver, "control_dbimport": args.control_dbimport,
        "control_playerbots_prefix": args.control_playerbots_prefix,
        "control_drop_keys": args.control_drop_keys,
        "control_pin": args.control_pin, "treatment_pin": args.treatment_pin,
        "control_bridge": args.control_bridge, "treatment_bridge": args.treatment_bridge,
        "decree_pr": args.decree_pr, "dry_run": args.dry_run,
    }  # fmt: skip
    if args.due is None:
        if not args.decree:
            raise submit.SubmitError("give a decree file or --due N")
        submit.submit(cfg, k, gh, args.decree, opts)
        return 0
    if args.decree or args.due < 1 or args.control not in (None, "auto"):
        raise submit.SubmitError(
            "--due N takes a count of 1 or more, no decree file, and only --control auto"
        )
    if not args.control_history:
        raise submit.SubmitError("--due needs --control-history (control auto)")
    errors = (
        submit.SubmitError, runcfg.ConfigError, kube.KubeError, ghx.GhError, OSError,
    )  # fmt: skip
    done, skipped = due_mod.submit_due(
        cfg,
        gh,
        args.due,
        opts,
        lambda path, o: submit.submit(cfg, k, gh, path, o),
        errors,
    )
    print(f"{len(done)} of {args.due} due decrees processed")
    # Whatever could be sent is sent by now. A file that does not lint or parse
    # is skipped again every run, so the run fails until somebody mends it.
    broken = (submit.LINT_REFUSAL, submit.UNREADABLE_REFUSAL)
    return 1 if any(s[3].startswith(broken) for s in skipped) else 0


def _stop_signal(signum, frame):
    raise KeyboardInterrupt


def _dispatch(args):
    from . import dispatch, dispatchlock, kubelet

    owner = dispatchlock.owner_name(args.owner)
    path = dispatchlock.lock_path()
    if args.stop:
        return dispatchlock.stop(path, owner)
    cfg, k, _ = _runner(args)
    dispatchlock.acquire(path, owner, max_age=args.lock_max_hours * 3600)
    try:
        d = dispatch.Dispatcher(
            cfg, k, owner=owner, on_tick=lambda: dispatchlock.renew(path),
            kubelet=kubelet.in_cluster(cfg),
        )  # fmt: skip
        # A stop signal ends the loop cleanly so the lease is handed back at once.
        signal.signal(signal.SIGTERM, _stop_signal)
        return d.run(interval=args.interval, once=args.once, standby=args.standby)
    finally:
        dispatchlock.release(path)


def _collect(args):
    from . import collect

    cfg, k, gh = _runner(args)
    col = collect.Collector(cfg, k, gh, env=os.environ)
    col.run(post=not args.dry_run)
    return 0


def _report(args):
    from . import report

    cfg, k, gh = _runner(args)
    reporter = report.Reporter(cfg, k, gh, env=os.environ)
    reporter.run(args.batches, dry_run=args.dry_run)
    return 0


def _withdraw(args):
    from . import withdraw

    cfg, k, _gh = _runner(args)
    print(f"{args.batch}: {withdraw.request(cfg, k, args.batch)}")
    return 0


def _due(args):
    cfg, _k, gh = _runner(args)
    for repo, n, did in due_mod.due(gh, cfg):
        print(f"{repo}#{n} {did}")
    return 0


def _rehearsal_report(args):
    """One raid night's measures from the rows `rehearsal.READS` selected."""
    from . import rehearsal

    try:
        rows = json.loads(pathlib.Path(args.rows).read_text(encoding="utf-8"))
        m = rehearsal.measure(
            rows.get("events") or [],
            rows.get("loot") or [],
            rows.get("refusals") or [],
            seats=[s["name"] for s in rows.get("seats") or []],
            family=args.family,
            keyword=args.keyword,
            map_id=args.map,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"error: {args.rows}: {exc}")
        return 2
    for line in rehearsal.report_lines(m):
        print(line)
    return 0


def _questdecree(args):
    """Write and lint the at-level quest decree; print the ticket's Proof line."""
    from . import questdecree

    did = args.id or questdecree.decree_id(args.quest)
    try:
        text = questdecree.render(
            issue=args.issue,
            quest=args.quest,
            title=args.title,
            level=args.level,
            who=args.who,
            giver=args.giver,
            fix=args.fix,
            criterion=args.criterion,
            repo=args.repo,
            decree=did,
        )
        findings = questdecree.write(pathlib.Path(args.dir) / f"{did}.yaml", text)
    except questdecree.QuestDecreeError as exc:
        print(f"error: {exc}")
        return 2
    for f in findings:
        print(f"{did}: {f}")
    if findings:
        return 1
    print(f"wrote {args.dir}/{did}.yaml; put this line in #{args.issue}'s body:")
    print(f"Proof: decree {did}")
    return 0


def _grants_scope(args):
    """Name each tracked deployment file that carries a grant flag; 1 if any."""
    import subprocess

    from . import rehearsal

    root = pathlib.Path(args.root)
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True, text=True
    ).stdout
    files = [p for p in out.split("\0") if p]

    def read(rel):
        path = root / rel
        if not path.is_file():  # a submodule entry
            return ""
        return path.read_text(encoding="utf-8", errors="replace")

    bad = rehearsal.grant_flag_carriers(files, read)
    for rel in bad:
        print(f"{rel}: carries a grant flag outside its two example configs")
    if not bad:
        print(f"ok: none of {len(files)} tracked files carries a grant flag")
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="eph")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lint", help="check decrees against schema v1 and its rules")
    p.add_argument("decrees", nargs="+")
    p.add_argument(
        "--anchors", help="anchors.yaml (default: data/decrees/anchors.yaml)"
    )
    p.add_argument("--schema", help="schema snapshot JSON (default: the bundled one)")
    p.add_argument("--strict", action="store_true", help="warnings fail too")
    p.set_defaults(func=_lint)
    a = sub.add_parser(
        "acts", help="print a decree's act timeline as the command rows it becomes"
    )
    a.add_argument("decree")
    a.set_defaults(func=_acts)
    q = sub.add_parser(
        "seed",
        help="in a world pod: guard, compile and apply a decree's cast and arrange",
    )
    q.add_argument("decree")
    q.add_argument(
        "--anchors", help="anchors.yaml (default: data/decrees/anchors.yaml)"
    )
    q.add_argument(
        "--dry-run", action="store_true", help="print the SQL, apply nothing"
    )
    q.set_defaults(func=_seed)
    j = sub.add_parser(
        "judge",
        help="in a world pod: run the act timeline, decide PASS/FAIL/INVALID, write the result",
    )
    j.add_argument("decree")
    j.add_argument("--anchors", help="anchors.yaml (default: decrees/anchors.yaml)")
    j.add_argument(
        "--log",
        help="the worldserver log file log assertions read (default: $EPH_LOG_FILE, else $EPH_LOGS_DIR/Module.log)",
    )
    j.set_defaults(func=_judge)
    cfg_help = "runner settings JSON (default: $EPH_CONFIG; see ephemeral/eph.config.example.json)"
    s = sub.add_parser(
        "submit", help="queue a decree as suspended Jobs; starts nothing"
    )
    s.add_argument("decree", nargs="?", help="decree file (omit with --due)")
    s.add_argument(
        "--due",
        type=int,
        metavar="N",
        help="instead of a file: submit the first N due decrees (see `due`) with "
        "--control auto, skipping any whose dry run fails; needs --control-history",
    )
    s.add_argument("--config", help=cfg_help)
    s.add_argument(
        "--anchors", help="anchors.yaml (default: data/decrees/anchors.yaml)"
    )
    s.add_argument("--arm", choices=("control", "treatment", "both"), default="both")
    s.add_argument(
        "--node",
        help="a node from the config (default: the first that takes the class)",
    )
    s.add_argument(
        "--control",
        choices=("auto",),
        help="auto: take the control images and pin from --control-history, the newest set "
        "whose pin lacks the fix and whose digests still resolve",
    )
    s.add_argument(
        "--control-history",
        help="JSON list of past image sets, newest first, written by the deploy side "
        '([{"worldserver", "dbimport", "pin", "bridge", "bridge_commit", "dungeon_clear_commit"}])',
    )
    s.add_argument(
        "--control-worldserver", help="control worldserver image, name@sha256:..."
    )
    s.add_argument(
        "--control-dbimport",
        help="refused: both arms run the live db-import (see docs/EPHEMERAL.md)",
    )
    s.add_argument(
        "--control-playerbots-prefix",
        help="key prefix of the control image's playerbots.conf.dist when it predates the "
        "rename to Playerbots.* (for example AiPlayerbot); the control arm's keys are written with it",
    )
    s.add_argument(
        "--control-drop-keys",
        help="comma-separated override keys the control image's dists predate (for example "
        "Overseer.Raid.QuorumSeats); they are removed from the control arm's override files",
    )
    s.add_argument(
        "--control-bridge",
        help="control bridge image, name@sha256:... (bridge: on decrees; the image before the fix)",
    )
    s.add_argument(
        "--treatment-bridge",
        help="treatment bridge image (default: the base realm's running bridge image)",
    )
    s.add_argument(
        "--control-pin", help="commit the control image was built from (fix presence)"
    )
    s.add_argument(
        "--treatment-pin",
        help="commit the treatment image was built from (default: the live pin)",
    )
    s.add_argument(
        "--decree-pr",
        type=int,
        help="the decree's own pull request, for results of an unmerged decree",
    )
    s.add_argument(
        "--dry-run",
        action="store_true",
        help="render and check everything, create nothing",
    )
    s.set_defaults(func=_guarded(_submit))
    dp = sub.add_parser(
        "dispatch", help="the one process that starts queued worlds, inside the budget"
    )
    dp.add_argument("--config", help=cfg_help)
    dp.add_argument("--once", action="store_true", help="one pass, then exit")
    dp.add_argument("--interval", type=int, default=15)
    dp.add_argument(
        "--standby",
        action="store_true",
        help="when another dispatcher holds the lease, wait and take over when it is "
        "released or expires instead of exiting 3 (ignored with --once)",
    )
    dp.add_argument(
        "--owner",
        help="who owns this dispatcher (default: $EPH_OWNER, else the parent pid)",
    )
    dp.add_argument(
        "--stop",
        action="store_true",
        help="stop the running dispatcher of --owner, by pid; refuses another owner's",
    )
    dp.add_argument(
        "--lock-max-hours",
        type=float,
        default=6,
        help="a lock not renewed for this long is stale and taken over",
    )
    dp.set_defaults(func=_guarded(_dispatch))
    cl = sub.add_parser(
        "collect", help="copy results, decide, post evidence, close only under the rule"
    )
    cl.add_argument("--config", help=cfg_help)
    cl.add_argument(
        "--dry-run", action="store_true", help="decide and print, post nothing"
    )
    cl.set_defaults(func=_guarded(_collect))
    rp = sub.add_parser(
        "report",
        help="post one batch's evidence to its named issue; tick one box, never close",
    )
    rp.add_argument(
        "batches",
        nargs="+",
        help="one or more six-character batch ids from eph submit",
    )
    rp.add_argument("--config", help=cfg_help)
    rp.add_argument(
        "--dry-run", action="store_true", help="print the comment and proposed box edit"
    )
    rp.set_defaults(func=_guarded(_report))
    wd = sub.add_parser(
        "withdraw",
        help="ask the dispatcher to drop a batch's suspended Jobs, each with an INVALID result",
    )
    wd.add_argument("batch", help="the six-character batch id from eph submit")
    wd.add_argument("--config", help=cfg_help)
    wd.set_defaults(func=_guarded(_withdraw))
    du = sub.add_parser(
        "due",
        help="list open awaiting-live-check issues whose Proof line names a runnable decree",
    )
    du.add_argument("--config", help=cfg_help)
    du.set_defaults(func=_guarded(_due))
    rr = sub.add_parser(
        "rehearsal-report",
        help="print one rehearsal raid night's measures from the rows rehearsal.READS selected",
    )
    rr.add_argument(
        "rows",
        help='JSON file {"events": [...], "loot": [...], "refusals": [...], "seats": [...]}, '
        "each list the rows of the READS statement of that name",
    )
    rr.add_argument("--family", required=True, help="the raiding family")
    rr.add_argument("--keyword", default="moltencore", help="the raid's portal keyword")
    rr.add_argument("--map", type=int, default=409, help="the raid's map id")
    rr.set_defaults(func=_rehearsal_report)
    gs = sub.add_parser(
        "grants-scope",
        help="fail if a tracked deployment file outside the two example configs "
        "carries a grant flag",
    )
    gs.add_argument("--root", default=".", help="the repository to scan (default: .)")
    gs.set_defaults(func=_grants_scope)
    qd = sub.add_parser(
        "questdecree",
        help="write the at-level quest decree for a quest ticket no live quester can take",
    )
    qd.add_argument("--issue", type=int, required=True, help="the quest ticket")
    qd.add_argument("--quest", type=int, required=True, help="the quest id")
    qd.add_argument("--title", required=True, help="the quest's title")
    qd.add_argument("--level", type=int, required=True, help="the quest's level")
    qd.add_argument("--who", required=True, help="a quester of the quest's faction")
    qd.add_argument(
        "--giver", required=True, help="the quest giver's exact creature name"
    )
    qd.add_argument("--fix", required=True, help="the fix's squash merge sha on main")
    qd.add_argument(
        "--criterion", required=True, help="the ticket's live box, as written"
    )
    qd.add_argument(
        "--repo", default="quadseven/wow-overseer", help="the ticket's repo"
    )
    qd.add_argument("--id", help="decree id (default quest-<id>-at-quest-level)")
    qd.add_argument("--dir", default="data/decrees", help="where to write it")
    qd.set_defaults(func=_questdecree)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
