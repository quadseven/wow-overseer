"""The ephemeral-world forge: backup choice, the read-only guard and the build plan.

Nothing here starts MySQL or touches a network. The plan is a list of steps and
the tests drive it with a recording runner.
"""

from __future__ import annotations

import contextlib
import gzip
import io
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import sandbox_caps
from forge import build, classes, restore, scrub

PREFIX = "example-characters"
OLD = PREFIX + "-20261113T051002Z.sql.gz"
NEW = PREFIX + "-20261114T051003Z.sql.gz"


def write_dump(
    directory: pathlib.Path, name: str, complete: bool = True
) -> pathlib.Path:
    path = directory / name
    tail = (
        b"-- Dump completed on 2026-11-14\n"
        if complete
        else b"INSERT INTO t VALUES (1);\n"
    )
    with gzip.open(path, "wb") as handle:
        handle.write(b"CREATE DATABASE acore_characters;\n" + tail)
    return path


class NewestBackup(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_picks_the_newest_stamp(self) -> None:
        write_dump(self.dir, OLD)
        write_dump(self.dir, NEW)
        found = restore.newest_backup(self.dir)
        self.assertEqual((found.path.name, found.stamp), (NEW, "20261114T051003Z"))

    def test_ignores_partials_and_other_files(self) -> None:
        write_dump(self.dir, OLD)
        (self.dir / (NEW + ".partial")).write_bytes(b"x")
        (self.dir / "notes.txt").write_text("x")
        (self.dir / (PREFIX + "-latest.sql.gz")).write_bytes(b"x")
        self.assertEqual(restore.newest_backup(self.dir).path.name, OLD)

    def test_the_prefix_selects_which_dumps_are_considered(self) -> None:
        write_dump(self.dir, OLD)
        write_dump(self.dir, "other-characters-20261115T051003Z.sql.gz")
        self.assertEqual(restore.newest_backup(self.dir, PREFIX).path.name, OLD)
        self.assertEqual(
            restore.newest_backup(self.dir, "other-characters").stamp,
            "20261115T051003Z",
        )

    def test_a_prefix_must_be_a_plain_name(self) -> None:
        for prefix in ("", "a b", "a/b", "a*", "../x", "a;b", ".hidden"):
            with self.assertRaises(ValueError, msg=repr(prefix)):
                restore.newest_backup(self.dir, prefix)

    def test_the_config_carries_the_prefix_to_the_plan(self) -> None:
        write_dump(self.dir, NEW)
        write_dump(self.dir, "other-characters-20261115T051003Z.sql.gz")
        cfg = build.Config(
            template_class="full",
            backup_dir=self.dir,
            workdir=pathlib.PurePosixPath("/var/lib/forge/work"),
            registry="registry.example.invalid/eph",
            backup_prefix="other-characters",
        )
        steps = {s.name: s for s in build.plan(cfg, classes.load_classes())}
        self.assertIn(
            "other-characters-20261115T051003Z", " ".join(steps["marker"].sql)
        )

    def test_no_backup_is_an_error_not_an_empty_template(self) -> None:
        with self.assertRaises(restore.NoBackup):
            restore.newest_backup(self.dir)

    def test_a_truncated_dump_is_refused(self) -> None:
        path = write_dump(self.dir, NEW, complete=False)
        with self.assertRaises(restore.IncompleteDump):
            restore.verify_dump_complete(path)

    def test_a_complete_dump_passes(self) -> None:
        restore.verify_dump_complete(write_dump(self.dir, NEW))

    def test_a_file_that_is_not_gzip_is_refused(self) -> None:
        path = self.dir / NEW
        path.write_bytes(b"not gzip at all")
        with self.assertRaises(restore.IncompleteDump):
            restore.verify_dump_complete(path)

    def test_the_backup_is_never_opened_for_writing(self) -> None:
        path = write_dump(self.dir, NEW)
        before = path.stat().st_mtime_ns
        restore.verify_dump_complete(path)
        restore.newest_backup(self.dir)
        self.assertEqual(path.stat().st_mtime_ns, before)


class LocalOnly(unittest.TestCase):
    def test_loopback_hosts_are_allowed(self) -> None:
        for host in ("127.0.0.1", "localhost", "::1"):
            restore.assert_local_mysql(host)

    def test_any_other_host_is_refused(self) -> None:
        for host in (
            "mysql",
            "mysql.example.invalid",
            "192.0.2.5",
            "db.example.com",
            "",
        ):
            with self.assertRaises(restore.NotLocal, msg=host):
                restore.assert_local_mysql(host)

    def test_the_restore_command_pipes_the_dump_into_a_loopback_client(self) -> None:
        backup = restore.Backup(pathlib.Path("/backups") / OLD, "20261113T051002Z")
        argv = restore.restore_command(backup, port=3307)
        self.assertEqual(argv[:4], ["bash", "-o", "pipefail", "-c"])
        script = argv[4]
        self.assertIn("gunzip -c /backups/" + OLD, script)
        self.assertIn("-h127.0.0.1", script)
        self.assertIn("-P3307", script)
        self.assertNotIn("password", script.lower())
        self.assertNotRegex(script, r"\s-p")

    def test_a_dump_path_with_shell_metacharacters_is_quoted(self) -> None:
        backup = restore.Backup(
            pathlib.Path("/backups/a b;rm -rf x.sql.gz"), "20261113T051002Z"
        )
        script = restore.restore_command(backup, port=3306)[4]
        self.assertIn("'/backups/a b;rm -rf x.sql.gz'", script)


class Config(unittest.TestCase):
    def test_a_class_must_be_lean_or_full(self) -> None:
        with self.assertRaises(ValueError):
            build.Config(
                template_class="medium",
                backup_dir=pathlib.Path("/b"),
                workdir=pathlib.Path("/w"),
            )

    def test_a_non_loopback_mysql_host_is_refused_at_config_time(self) -> None:
        with self.assertRaises(restore.NotLocal):
            build.Config(
                template_class="full",
                backup_dir=pathlib.Path("/b"),
                workdir=pathlib.Path("/w"),
                mysql_host="mysql",
            )

    def test_a_workdir_must_be_a_plain_absolute_path(self) -> None:
        bad = (
            "relative/dir",
            "/with space/work",
            "/w;rm -rf /",
            "/w$(id)",
            "/w`id`",
            "/w'quote",
            '/w"quote',
            "/w|x",
            "/w&x",
            "/w\nnewline",
            "/w/../etc",
            "/",
            "",
        )
        for workdir in bad:
            with self.assertRaises(ValueError, msg=repr(workdir)):
                build.Config(
                    template_class="full",
                    backup_dir=pathlib.Path("/b"),
                    workdir=pathlib.PurePosixPath(workdir),
                )

    def test_ordinary_workdirs_are_accepted(self) -> None:
        for workdir in (
            "/w",
            "/var/lib/forge/work-1",
            "/var/lib/forge/work.d",
            "C:/work/forge",
        ):
            build.Config(
                template_class="full",
                backup_dir=pathlib.Path("/b"),
                workdir=pathlib.PurePosixPath(workdir),
            )

    def test_the_mysql_script_is_one_word_per_path_after_shell_splitting(self) -> None:
        import shlex

        cfg = build.Config(
            template_class="full",
            backup_dir=pathlib.Path("/b"),
            workdir=pathlib.PurePosixPath("/var/lib/forge/work-1"),
            registry="registry.example.invalid/eph",
        )
        with tempfile.TemporaryDirectory() as tmp:
            write_dump(pathlib.Path(tmp), NEW)
            cfg = build.Config(
                template_class="full",
                backup_dir=pathlib.Path(tmp),
                workdir=cfg.workdir,
                registry=cfg.registry,
            )
            step = next(
                s
                for s in build.plan(cfg, classes.load_classes())
                if s.name == "start-mysql"
            )
        words = shlex.split(step.argv[2])
        datadirs = [w for w in words if w.startswith("--datadir=")]
        self.assertEqual(datadirs, ["--datadir=/var/lib/forge/work-1/datadir"] * 2)

    def test_the_datadir_is_shell_quoted_in_the_script_text(self) -> None:
        import shlex

        with tempfile.TemporaryDirectory() as tmp:
            write_dump(pathlib.Path(tmp), NEW)
            cfg = build.Config(
                template_class="full",
                backup_dir=pathlib.Path(tmp),
                workdir=pathlib.PurePosixPath("/w"),
                registry="registry.example.invalid/eph",
            )
            step = next(
                s
                for s in build.plan(cfg, classes.load_classes())
                if s.name == "start-mysql"
            )
        self.assertIn(shlex.quote("--datadir=/w/datadir"), step.argv[2])

    def test_the_image_ref_uses_class_and_stamp(self) -> None:
        self.assertEqual(
            build.image_tag("lean", "20261114T051003Z"),
            "wow-eph-template:lean-20261114T051003Z",
        )

    def test_a_stamp_that_is_not_a_backup_stamp_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            build.image_tag("lean", "1; DROP TABLE x")


class Plan(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        write_dump(self.dir, NEW)
        self.classes = classes.load_classes(classes.DEFAULT_PATH)

    def plan(self, template_class: str, **kw) -> list[build.Step]:
        cfg = build.Config(
            template_class=template_class,
            backup_dir=self.dir,
            workdir=self.dir / "work",
            registry="registry.example.invalid/eph",
            **kw,
        )
        return build.plan(cfg, self.classes)

    def names(self, template_class: str, **kw) -> list[str]:
        return [s.name for s in self.plan(template_class, **kw)]

    def test_full_runs_every_stage_in_order_without_a_lean_trim(self) -> None:
        self.assertEqual(
            self.names("full"),
            [
                "verify-backup",
                "start-mysql",
                "restore",
                "create-databases",
                "dbimport-conf",
                "db-import",
                "auth",
                "playerbots-scrub",
                "state-scrub",
                "marker",
                "credential-audit",
                "shutdown",
                "server-exit",
                "package",
                "push",
                "prune",
            ],
        )

    def test_lean_adds_the_trim_after_the_state_scrub(self) -> None:
        names = self.names("lean")
        self.assertIn("lean-trim", names)
        self.assertEqual(names.index("lean-trim"), names.index("state-scrub") + 1)

    def test_the_credential_audit_runs_before_the_datadir_is_packaged(self) -> None:
        names = self.names("lean")
        self.assertLess(names.index("credential-audit"), names.index("shutdown"))
        self.assertLess(names.index("credential-audit"), names.index("package"))
        self.assertLess(names.index("auth"), names.index("credential-audit"))

    def test_mysql_starts_with_the_throwaway_settings(self) -> None:
        step = next(s for s in self.plan("full") if s.name == "start-mysql")
        joined = " ".join(step.argv)
        for flag in (
            "--innodb-flush-log-at-trx-commit=0",
            "--skip-log-bin",
            "--innodb-doublewrite=0",
        ):
            self.assertIn(flag, joined)
        self.assertIn("--bind-address=127.0.0.1", joined)

    def test_mysqld_paths_all_sit_inside_the_workdir(self) -> None:
        step = next(s for s in self.plan("full") if s.name == "start-mysql")
        script = step.argv[2]
        workdir = (self.dir / "work").as_posix()
        for flag in ("--socket=", "--pid-file="):
            value = next(
                part.strip("'")[len(flag) :]
                for part in script.split()
                if part.strip("'").startswith(flag)
            )
            self.assertTrue(value.startswith(workdir + "/"), value)
        self.assertIn("--mysqlx=OFF", script)
        self.assertIn("--secure-file-priv=NULL", script)
        self.assertEqual(script.count("--socket="), 2)

    def test_both_schemas_are_created_before_the_db_import(self) -> None:
        plan = self.plan("full")
        names = [s.name for s in plan]
        self.assertLess(names.index("restore"), names.index("create-databases"))
        self.assertLess(names.index("create-databases"), names.index("db-import"))
        text = " ".join(next(s for s in plan if s.name == "create-databases").sql)
        self.assertIn("acore_auth", text)
        self.assertIn("acore_world", text)

    def test_db_import_reads_a_config_the_forge_wrote_in_the_workdir(self) -> None:
        plan = self.plan("full")
        names = [s.name for s in plan]
        self.assertLess(names.index("dbimport-conf"), names.index("db-import"))
        argv = next(s for s in plan if s.name == "db-import").argv
        conf = (self.dir / "work" / "dbimport.conf").as_posix()
        self.assertEqual(argv[-2:], ("-c", conf))

    def test_db_import_writes_nothing_outside_the_workdir(self) -> None:
        # A pod has only its workdir and /tmp writable. dbimport's file appender
        # opens LogsDir + DBImport.log (the dist leaves LogsDir empty, so the
        # read-only working directory), and a missing schema would make it ask on
        # stdin and write create_table.sql into that working directory.
        env = dict(next(s for s in self.plan("full") if s.name == "db-import").env)
        workdir = (self.dir / "work").as_posix()
        self.assertTrue(env["AC_LOGS_DIR"].startswith(workdir + "/"), env)
        self.assertEqual(env["AC_DISABLE_INTERACTIVE"], "1")

    def test_the_server_must_exit_before_the_datadir_is_packaged(self) -> None:
        names = self.names("full")
        self.assertLess(names.index("shutdown"), names.index("server-exit"))
        self.assertLess(names.index("server-exit"), names.index("package"))
        step = next(s for s in self.plan("full") if s.name == "server-exit")
        self.assertTrue(step.await_exit)

    def test_shutdown_is_a_clean_slow_shutdown(self) -> None:
        step = next(s for s in self.plan("full") if s.name == "shutdown")
        self.assertIn("innodb_fast_shutdown=0", " ".join(step.sql))

    def test_the_marker_holds_class_stamp_and_source_backup(self) -> None:
        step = next(s for s in self.plan("lean") if s.name == "marker")
        text = "\n".join(step.sql)
        self.assertIn("ephemeral_world", text)
        self.assertIn("'lean'", text)
        self.assertIn("20261114T051003Z", text)
        self.assertIn(NEW, text)

    def test_without_an_auth_dump_accounts_are_synthesised(self) -> None:
        step = next(s for s in self.plan("full") if s.name == "auth")
        self.assertEqual(
            list(step.sql[: len(scrub.auth_synthesis_statements("mysql"))]),
            scrub.auth_synthesis_statements("mysql"),
        )

    def test_the_auth_step_always_scrubs_last(self) -> None:
        step = next(s for s in self.plan("full") if s.name == "auth")
        self.assertEqual(
            list(step.sql[-len(scrub.auth_scrub_statements("mysql")) :]),
            scrub.auth_scrub_statements("mysql"),
        )

    def test_an_auth_dump_is_restored_then_scrubbed_not_synthesised(self) -> None:
        auth = self.dir / "auth.sql.gz"
        with gzip.open(auth, "wb") as handle:
            handle.write(b"-- Dump completed\n")
        step = next(s for s in self.plan("full", auth_dump=auth) if s.name == "auth")
        self.assertEqual(
            list(step.sql[: len(scrub.auth_scrub_statements("mysql"))]),
            scrub.auth_scrub_statements("mysql"),
        )
        self.assertNotIn(
            "ACCT", "\n".join(step.sql[: len(scrub.auth_scrub_statements("mysql"))])
        )
        self.assertTrue(
            any(
                "gunzip" in " ".join(s.argv)
                for s in self.plan("full", auth_dump=auth)
                if s.name == "auth-restore"
            )
        )

    def test_every_restore_pipeline_fails_when_any_stage_fails(self) -> None:
        auth = self.dir / "auth.sql.gz"
        write_dump(self.dir, "auth.sql.gz")
        for step in self.plan("full", auth_dump=auth):
            if step.name in ("restore", "auth-restore"):
                self.assertEqual(step.argv[:3], ("bash", "-o", "pipefail"), step.name)

    def test_the_auth_dump_is_verified_before_any_database_work(self) -> None:
        auth = self.dir / "auth.sql.gz"
        write_dump(self.dir, "auth.sql.gz")
        names = [s.name for s in self.plan("full", auth_dump=auth)]
        self.assertIn("verify-auth-dump", names)
        self.assertLess(names.index("verify-auth-dump"), names.index("start-mysql"))

    def test_with_an_auth_dump_bot_accounts_are_not_renumbered(self) -> None:
        auth = self.dir / "auth.sql.gz"
        write_dump(self.dir, "auth.sql.gz")
        step = next(s for s in self.plan("full", auth_dump=auth) if s.name == "auth")
        self.assertNotIn("ROW_NUMBER", chr(10).join(step.sql))

    def test_a_lean_template_records_the_config_a_world_must_carry(self) -> None:
        lean = next(s for s in self.plan("lean") if s.name == "marker")
        text = chr(10).join(lean.sql)
        self.assertIn("required_conf", text)
        for key in scrub.LEAN_PLAYERBOTS_CONF:
            self.assertIn(key + "=0", text)
        full = next(s for s in self.plan("full") if s.name == "marker")
        self.assertNotIn("Playerbots.", chr(10).join(full.sql))

    def test_no_auth_dump_means_no_auth_verification_step(self) -> None:
        self.assertNotIn("verify-auth-dump", self.names("full"))

    def test_the_push_names_the_class_and_stamp_and_the_prune_keeps_three(self) -> None:
        plan = self.plan("lean")
        push = next(s for s in plan if s.name == "push")
        self.assertIn(
            "registry.example.invalid/eph/wow-eph-template:lean-20261114T051003Z",
            " ".join(push.argv),
        )
        self.assertEqual(next(s for s in plan if s.name == "prune").keep, 3)

    def test_every_sql_step_runs_against_the_loopback_server_only(self) -> None:
        for step in self.plan("lean"):
            self.assertNotIn("--host=mysql", " ".join(step.argv))


class Prune(unittest.TestCase):
    def test_keeps_the_newest_three_per_class(self) -> None:
        tags = [
            "lean-20261110T051000Z",
            "lean-20261111T051000Z",
            "lean-20261112T051000Z",
            "lean-20261113T051000Z",
            "full-20261113T051000Z",
            "full-20261114T051000Z",
        ]
        self.assertEqual(build.tags_to_prune(tags, keep=3), ["lean-20261110T051000Z"])

    def test_foreign_tags_are_never_pruned(self) -> None:
        self.assertEqual(
            build.tags_to_prune(["latest", "lean-oops", "keepme"], keep=1), []
        )


class Execution(unittest.TestCase):
    def setUp(self) -> None:
        patch = mock.patch.object(build, "write_dbimport_conf")
        patch.start()
        self.addCleanup(patch.stop)

    class Recorder:
        def __init__(self, audit_counts: list[int] | None = None) -> None:
            self.calls: list[str] = []
            self.audit_counts = audit_counts if audit_counts is not None else [0]

        def wait_for_exit(self) -> bool:
            self.calls.append("server-exit")
            return True

        def argv(self, step: build.Step) -> int:
            self.calls.append(step.name)
            return 0

        def sql(self, step: build.Step) -> list[list[int]]:
            self.calls.append(step.name)
            if step.name == "credential-audit":
                return [[c] for c in self.audit_counts]
            if step.name == "lean-trim":
                return [[150]]
            return []

    def steps(self, template_class: str = "lean") -> list[build.Step]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = pathlib.Path(tmp.name)
        write_dump(directory, NEW)
        cfg = build.Config(
            template_class=template_class,
            backup_dir=directory,
            workdir=directory / "w",
            registry="r.example.invalid/x",
        )
        return build.plan(cfg, classes.load_classes(classes.DEFAULT_PATH))

    def damaged_auth_steps(self, content: bytes, compress: bool) -> list[build.Step]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = pathlib.Path(tmp.name)
        write_dump(directory, NEW)
        auth = directory / "auth.sql.gz"
        if compress:
            with gzip.open(auth, "wb") as handle:
                handle.write(content)
        else:
            auth.write_bytes(content)
        cfg = build.Config(
            template_class="full",
            backup_dir=directory,
            workdir=directory / "w",
            registry="r.example.invalid/x",
            auth_dump=auth,
        )
        return build.plan(cfg, classes.load_classes(classes.DEFAULT_PATH))

    def test_a_truncated_auth_dump_stops_before_any_database_work_or_publish(
        self,
    ) -> None:
        steps = self.damaged_auth_steps(b"INSERT INTO account VALUES (1);\n", True)
        rec = self.Recorder()
        with self.assertRaises(build.StepFailed):
            build.execute(steps, rec)
        self.assertEqual(rec.calls, [], "nothing ran after the failed verification")

    def test_an_auth_dump_that_is_not_gzip_stops_the_build(self) -> None:
        steps = self.damaged_auth_steps(b"plain text, not gzip", False)
        rec = self.Recorder()
        with self.assertRaises(build.StepFailed):
            build.execute(steps, rec)
        self.assertEqual(rec.calls, [])

    def test_a_complete_auth_dump_lets_the_build_proceed(self) -> None:
        steps = self.damaged_auth_steps(b"-- Dump completed\n", True)
        rec = self.Recorder()
        build.execute(steps, rec)
        self.assertIn("auth-restore", rec.calls)
        self.assertEqual(rec.calls[-1], "prune")

    def test_a_clean_run_executes_every_step(self) -> None:
        rec = self.Recorder()
        build.execute(self.steps(), rec)
        self.assertEqual(rec.calls[-1], "prune")
        self.assertIn("push", rec.calls)

    def test_a_credential_in_the_audit_stops_the_build_before_packaging(self) -> None:
        rec = self.Recorder(audit_counts=[0, 2])
        with self.assertRaises(build.CredentialLeft):
            build.execute(self.steps(), rec)
        self.assertNotIn("package", rec.calls)
        self.assertNotIn("push", rec.calls)

    def test_a_failing_command_stops_the_build(self) -> None:
        class Failing(self.Recorder):
            def argv(self, step: build.Step) -> int:
                super().argv(step)
                return 1 if step.name == "restore" else 0

        rec = Failing()
        with self.assertRaises(build.StepFailed):
            build.execute(self.steps(), rec)
        self.assertNotIn("push", rec.calls)

    def test_the_runner_is_closed_even_when_a_step_fails(self) -> None:
        class Closing(self.Recorder):
            closed = 0

            def argv(self, step: build.Step) -> int:
                super().argv(step)
                return 1 if step.name == "restore" else 0

            def close(self) -> None:
                self.closed += 1

        rec = Closing()
        with self.assertRaises(build.StepFailed):
            build.execute(self.steps(), rec)
        self.assertEqual(rec.closed, 1)

    def test_the_build_stops_when_the_server_does_not_exit(self) -> None:
        class Stuck(self.Recorder):
            def wait_for_exit(self) -> bool:
                return False

        rec = Stuck()
        with self.assertRaises(build.StepFailed):
            build.execute(self.steps(), rec)
        self.assertNotIn("package", rec.calls)

    def test_package_runs_only_after_the_server_exit_wait(self) -> None:
        rec = self.Recorder()
        build.execute(self.steps(), rec)
        self.assertLess(rec.calls.index("server-exit"), rec.calls.index("package"))

    def test_close_terminates_a_running_server(self) -> None:
        class Server:
            terminated = False

            def poll(self):
                return None

            def terminate(self) -> None:
                self.terminated = True

            def wait(self, timeout=None) -> int:
                return 0

        cfg = build.Config(
            template_class="full",
            backup_dir=pathlib.Path("/b"),
            workdir=pathlib.Path("/w"),
        )
        runner = build.SubprocessRunner(cfg)
        server = Server()
        runner._server = server
        runner.close()
        runner.close()
        self.assertTrue(server.terminated)

    def test_a_lean_trim_that_leaves_nothing_stops_the_build(self) -> None:
        class Empty(self.Recorder):
            def sql(self, step: build.Step) -> list[list[int]]:
                super().sql(step)
                if step.name == "lean-trim":
                    raise scrub.EmptyKeepSet("keep set is empty")
                return []

        with self.assertRaises(build.StepFailed):
            build.execute(self.steps(), Empty())


class Done:
    def __init__(self, code: int = 0, out: str = "", err: str = "") -> None:
        self.returncode, self.stdout, self.stderr = code, out, err


class RunnerCommands(unittest.TestCase):
    def runner(self, outputs: dict[str, Done] | None = None):
        calls: list[list[str]] = []
        outputs = outputs or {}

        def fake_run(argv, **kw):
            calls.append(list(argv))
            for needle, done in outputs.items():
                if needle in " ".join(argv):
                    return done
            return Done()

        cfg = build.Config(
            template_class="lean",
            backup_dir=pathlib.Path("/b"),
            workdir=pathlib.Path("/w"),
        )
        runner = build.SubprocessRunner(cfg, run=fake_run)
        runner._server = FakeProcess()
        runner._identity = (77, DATADIR)
        outputs.setdefault("@@server_id", Done(out=OURS))
        return runner, calls

    def test_sql_goes_through_a_loopback_client_with_no_password_on_argv(self) -> None:
        runner, calls = self.runner({"SELECT COUNT": Done(out="3\n")})
        step = build.Step("credential-audit", sql=("SELECT COUNT(*) FROM t",))
        self.assertEqual(runner.sql(step), [[3]])
        argv = calls[0]
        self.assertIn("-h127.0.0.1", argv)
        self.assertFalse(
            [a for a in argv if a.startswith("-p") or "password" in a.lower()]
        )

    def test_a_failing_statement_raises(self) -> None:
        runner, _ = self.runner({"DELETE": Done(code=1, err="boom")})
        with self.assertRaises(build.StepFailed):
            runner.sql(build.Step("state-scrub", sql=("DELETE FROM t",)))

    def test_an_empty_keep_set_stops_before_any_delete(self) -> None:
        runner, calls = self.runner({"_forge_keep": Done(out="0\n")})
        step = build.Step(
            "lean-trim",
            sql=(scrub.KEEP_COUNT_SQL, "DELETE FROM acore_characters.characters"),
        )
        with self.assertRaises(scrub.EmptyKeepSet):
            runner.sql(step)
        self.assertFalse([c for c in calls if "DELETE" in " ".join(c)])

    def test_prune_deletes_only_the_old_template_tags(self) -> None:
        listing = (
            "\n".join(f"lean-2026111{d}T051000Z" for d in range(1, 6)) + "\nlatest\n"
        )
        runner, calls = self.runner({"crane ls": Done(out=listing)})
        step = build.Step(
            "prune",
            argv=("crane", "ls", "r.example.invalid/x/wow-eph-template"),
            keep=3,
        )
        self.assertEqual(runner.argv(step), 0)
        deleted = [c[-1] for c in calls if c[:2] == ["crane", "delete"]]
        self.assertEqual(
            deleted,
            [
                "r.example.invalid/x/wow-eph-template:lean-20261111T051000Z",
                "r.example.invalid/x/wow-eph-template:lean-20261112T051000Z",
            ],
        )


class WaitForExit(unittest.TestCase):
    def runner(self, server) -> build.SubprocessRunner:
        cfg = build.Config(
            template_class="full",
            backup_dir=pathlib.Path("/b"),
            workdir=pathlib.Path("/w"),
        )
        runner = build.SubprocessRunner(cfg, run=lambda *a, **k: Done())
        runner._server = server
        return runner

    def test_waits_on_the_spawned_process(self) -> None:
        waited: list[float] = []

        class Server:
            def wait(self, timeout=None) -> int:
                waited.append(timeout)
                return 0

        self.assertTrue(self.runner(Server()).wait_for_exit())
        self.assertEqual(len(waited), 1)

    def test_a_server_that_outlives_the_timeout_is_reported(self) -> None:
        class Server:
            def wait(self, timeout=None) -> int:
                raise build.subprocess.TimeoutExpired("mysqld", timeout)

        self.assertFalse(self.runner(Server()).wait_for_exit())

    def test_a_plain_command_step_gets_no_stdin(self) -> None:
        seen: list[dict] = []
        cfg = build.Config(
            template_class="full",
            backup_dir=pathlib.Path("/b"),
            workdir=pathlib.Path("/w"),
        )
        runner = build.SubprocessRunner(
            cfg, run=lambda argv, **kw: seen.append(kw) or Done()
        )
        runner.argv(build.Step("package", argv=("true",)))
        self.assertIs(seen[0]["stdin"], build.subprocess.DEVNULL)


class WriteDbimportConf(unittest.TestCase):
    def test_copies_the_dist_file_beside_the_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "bin").mkdir()
            (root / "etc").mkdir()
            exe = root / "bin" / "dbimport"
            exe.write_text("")
            (root / "etc" / "dbimport.conf.dist").write_text("LoginDatabaseInfo=x\n")
            target = root / "work" / "dbimport.conf"
            build.write_dbimport_conf((str(exe),), target)
            self.assertEqual(target.read_text(), "LoginDatabaseInfo=x\n")

    def test_finds_the_dist_file_the_image_keeps_in_ref_etc(self) -> None:
        # The core's image ships the defaults in env/ref/etc and leaves
        # env/dist/etc empty; only its entrypoint (not run here) copies them.
        with tempfile.TemporaryDirectory() as tmp:
            env = pathlib.Path(tmp) / "env"
            (env / "dist" / "bin").mkdir(parents=True)
            (env / "dist" / "etc").mkdir()
            (env / "ref" / "etc").mkdir(parents=True)
            exe = env / "dist" / "bin" / "dbimport"
            exe.write_text("")
            (env / "ref" / "etc" / "dbimport.conf.dist").write_text('LogsDir = ""\n')
            target = pathlib.Path(tmp) / "work" / "dbimport.conf"
            build.write_dbimport_conf((str(exe),), target)
            self.assertEqual(target.read_text(), 'LogsDir = ""\n')

    def test_the_logs_dir_is_made_with_the_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            exe = root / "dbimport"
            exe.write_text("")
            (root / "dbimport.conf.dist").write_text("x\n")
            logs = root / "work" / "logs"
            build.write_dbimport_conf(
                (str(exe),), root / "work" / "dbimport.conf", logs
            )
            self.assertTrue(logs.is_dir())

    def test_no_dist_file_is_a_failed_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            exe = root / "dbimport"
            exe.write_text("")
            with self.assertRaises(build.StepFailed):
                build.write_dbimport_conf((str(exe),), root / "w" / "dbimport.conf")


class FakeProcess:
    """Stands in for the mysqld the forge spawned."""

    def __init__(self, exit_code: int | None = None) -> None:
        self.exit_code = exit_code
        self.pid = 4242
        self.terminated = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        return 0


DATADIR = "/var/lib/forge/work/datadir"
OURS = "77\t" + DATADIR + "/\n"


class ServerIdentity(unittest.TestCase):
    """The forge only ever runs statements against the server it started."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workdir = pathlib.Path(tmp.name) / "work"
        self.cfg = build.Config(
            template_class="full",
            backup_dir=pathlib.Path("/b"),
            workdir=self.workdir,
            server_id=77,
        )
        self.start = build.Step(
            "start-mysql",
            argv=("sh", "-c", "true"),
            background=True,
            identity=(77, DATADIR),
        )
        self.calls: list[list[str]] = []
        self.spawned: list[FakeProcess] = []

    def runner(
        self, answer: str, process: FakeProcess | None = None, in_use: bool = False
    ):
        def fake_run(argv, **kw):
            self.calls.append(list(argv))
            if "@@server_id" in " ".join(argv):
                return Done(out=answer)
            return Done()

        def fake_popen(argv, **kw):
            proc = process or FakeProcess()
            self.spawned.append(proc)
            return proc

        return build.SubprocessRunner(
            self.cfg,
            run=fake_run,
            popen=fake_popen,
            port_in_use=lambda host, port: in_use,
        )

    def test_the_server_with_our_id_and_datadir_is_accepted(self) -> None:
        runner = self.runner(OURS)
        self.assertEqual(runner.argv(self.start), 0)
        runner.sql(build.Step("audit", sql=("SELECT 1",)))
        self.assertGreater(len(self.calls), 1)

    def test_a_foreign_server_with_another_id_is_refused_and_nothing_runs(self) -> None:
        runner = self.runner("1\t" + DATADIR + "/\n")
        with self.assertRaises(build.ForeignServer):
            runner.argv(self.start)
        self.assertEqual(len(self.calls), 1, "only the identity query ran")
        runner.close()
        self.assertTrue(self.spawned[0].terminated)

    def test_a_server_with_our_id_but_another_datadir_is_refused(self) -> None:
        runner = self.runner("77\t/var/lib/mysql/\n")
        with self.assertRaises(build.ForeignServer):
            runner.argv(self.start)

    def test_a_listener_already_on_the_port_stops_the_launch(self) -> None:
        runner = self.runner(OURS, in_use=True)
        with self.assertRaises(build.ForeignServer):
            runner.argv(self.start)
        self.assertEqual(self.spawned, [], "mysqld was never started")
        self.assertEqual(self.calls, [])

    @unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
    def test_a_real_listening_socket_is_seen_as_in_use(self) -> None:
        import socket

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            cfg = build.Config(
                template_class="full",
                backup_dir=pathlib.Path("/b"),
                workdir=self.workdir,
                mysql_port=port,
                server_id=77,
            )
            launched: list[int] = []
            runner = build.SubprocessRunner(
                cfg,
                run=lambda *a, **k: Done(),
                popen=lambda *a, **k: launched.append(1),
            )
            with self.assertRaises(build.ForeignServer):
                runner.argv(self.start)
            self.assertEqual(launched, [])

    def test_a_spawned_server_that_exits_is_a_failure_not_a_wait(self) -> None:
        runner = self.runner(OURS, process=FakeProcess(exit_code=1))
        with self.assertRaises(build.StepFailed):
            runner.argv(self.start)
        self.assertEqual(self.calls, [], "no query reaches whatever owns the port")

    def test_no_statement_runs_before_the_identity_is_verified(self) -> None:
        runner = self.runner(OURS)
        with self.assertRaises(build.ForeignServer):
            runner.sql(build.Step("state-scrub", sql=("DELETE FROM t",)))
        restore = build.Step("restore", argv=("sh", "-c", "true"), needs_server=True)
        with self.assertRaises(build.ForeignServer):
            runner.argv(restore)
        self.assertEqual(self.calls, [])

    def test_a_server_lost_after_start_blocks_the_next_database_step(self) -> None:
        process = FakeProcess()
        runner = self.runner(OURS, process=process)
        self.assertEqual(runner.argv(self.start), 0)
        seen = len(self.calls)
        process.exit_code = 1
        with self.assertRaises(build.ForeignServer):
            runner.sql(build.Step("state-scrub", sql=("DELETE FROM t",)))
        with self.assertRaises(build.ForeignServer):
            runner.argv(
                build.Step("restore", argv=("sh", "-c", "true"), needs_server=True)
            )
        self.assertEqual(len(self.calls), seen, "nothing reached the port")

    def test_a_server_swapped_after_start_is_caught_before_a_statement(self) -> None:
        answers = [OURS]

        def fake_run(argv, **kw):
            self.calls.append(list(argv))
            if "@@server_id" in " ".join(argv):
                return Done(out=answers[-1])
            return Done()

        runner = build.SubprocessRunner(
            self.cfg,
            run=fake_run,
            popen=lambda *a, **k: FakeProcess(),
            port_in_use=lambda host, port: False,
        )
        self.assertEqual(runner.argv(self.start), 0)
        answers.append("1\t/var/lib/mysql/\n")
        with self.assertRaises(build.ForeignServer):
            runner.sql(build.Step("state-scrub", sql=("DELETE FROM t",)))
        self.assertFalse([c for c in self.calls if "DELETE" in " ".join(c)])

    def test_the_identity_is_rechecked_before_every_statement(self) -> None:
        runner = self.runner(OURS)
        self.assertEqual(runner.argv(self.start), 0)
        before = len(self.calls)
        runner.sql(
            build.Step("x", sql=("DELETE FROM a", "DELETE FROM b", "DELETE FROM c"))
        )
        later = self.calls[before:]
        kinds = ["id" if "@@server_id" in " ".join(c) else "stmt" for c in later]
        self.assertEqual(kinds, ["id", "stmt"] * 3)

    def test_a_restore_pipe_rechecks_the_identity_first(self) -> None:
        runner = self.runner(OURS)
        self.assertEqual(runner.argv(self.start), 0)
        before = len(self.calls)
        step = build.Step("restore", argv=("sh", "-c", "true"), needs_server=True)
        runner.argv(step)
        later = self.calls[before:]
        self.assertIn("@@server_id", " ".join(later[0]))
        self.assertEqual(later[-1], ["sh", "-c", "true"])

    def test_a_refused_identity_stops_the_whole_build_before_the_restore(self) -> None:
        class Closing(build.SubprocessRunner):
            closed = 0

            def close(self) -> None:
                self.closed += 1
                super().close()

        def fake_run(argv, **kw):
            self.calls.append(list(argv))
            return Done(out="1\t" + DATADIR + "/\n")

        runner = Closing(
            self.cfg,
            run=fake_run,
            popen=lambda *a, **k: FakeProcess(),
            port_in_use=lambda host, port: False,
        )
        steps = [
            self.start,
            build.Step("restore", argv=("sh", "-c", "true"), needs_server=True),
        ]
        with self.assertRaises(build.ForeignServer):
            build.execute(steps, runner)
        self.assertEqual(runner.closed, 1)
        self.assertEqual(len(self.calls), 1)

    def test_each_run_gets_its_own_server_id_and_the_plan_checks_it(self) -> None:
        def config(**kw) -> build.Config:
            return build.Config(
                template_class="full",
                backup_dir=pathlib.Path(tmp),
                workdir=pathlib.PurePosixPath("/var/lib/forge/work"),
                registry="registry.example.invalid/eph",
                **kw,
            )

        with tempfile.TemporaryDirectory() as tmp:
            write_dump(pathlib.Path(tmp), NEW)
            ids = {config().server_id for _ in range(5)}
            self.assertTrue(all(1 <= i < 2**31 for i in ids))
            self.assertGreater(len(ids), 1)
            steps = {
                s.name: s
                for s in build.plan(config(server_id=77), classes.load_classes())
            }
        start = steps["start-mysql"]
        self.assertEqual(start.identity, (77, DATADIR))
        self.assertEqual(start.argv[2].count("--server-id=77"), 2)
        for name in ("restore", "db-import"):
            self.assertTrue(steps[name].needs_server, name)


@unittest.skipIf(os.name == "nt", "needs a POSIX shell with bash and gunzip")
class RestorePipelineExitStatus(unittest.TestCase):
    """The pipeline reports gunzip's failure even when the client exits 0."""

    def run_restore(self, content: bytes) -> int:
        import shutil
        import stat
        import subprocess

        if not (shutil.which("bash") and shutil.which("gunzip")):
            self.skipTest("bash and gunzip are required")
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            client = directory / "mysql"
            client.write_text("#!/bin/sh\ncat > /dev/null\nexit 0\n", encoding="utf-8")
            client.chmod(client.stat().st_mode | stat.S_IEXEC)
            dump = directory / "example-characters-20261114T051003Z.sql.gz"
            with gzip.open(dump, "wb") as handle:
                handle.write(content)
            raw = dump.read_bytes()
            dump.write_bytes(raw[: len(raw) // 2])
            backup = restore.Backup(dump, "20261114T051003Z")
            argv = restore.restore_command(backup, port=3307)
            env = {**os.environ, "PATH": f"{directory}{os.pathsep}{os.environ['PATH']}"}
            return subprocess.run(argv, env=env, capture_output=True).returncode

    def test_a_truncated_archive_fails_the_pipeline_even_if_the_client_succeeds(
        self,
    ) -> None:
        self.assertNotEqual(self.run_restore(b"INSERT INTO t VALUES (1);\n" * 20000), 0)


class Cli(unittest.TestCase):
    def test_check_classes_exits_nonzero_for_an_unclassified_table(self) -> None:
        from forge import __main__ as cli

        with tempfile.TemporaryDirectory() as tmp:
            tables = pathlib.Path(tmp) / "tables.txt"
            fixture = (
                pathlib.Path(__file__).parent
                / "fixtures"
                / "forge_acore_characters_tables.txt"
            )
            tables.write_text(
                fixture.read_text(encoding="utf-8") + "brand_new\n", encoding="utf-8"
            )
            self.assertEqual(cli.main(["check-classes", "--tables", str(tables)]), 1)
            tables.write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(cli.main(["check-classes", "--tables", str(tables)]), 0)

    def test_build_dry_run_lists_the_steps_and_rejects_a_bad_workdir(self) -> None:
        from forge import __main__ as cli

        with tempfile.TemporaryDirectory() as tmp:
            write_dump(pathlib.Path(tmp), NEW)
            base = ["build", "--class", "lean", "--backup-dir", tmp, "--dry-run"]
            env = {
                "FORGE_REGISTRY": "registry.example.invalid/eph",
                "FORGE_BACKUP_PREFIX": PREFIX,
            }
            with mock.patch.dict("os.environ", env):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    code = cli.main([*base, "--workdir", "/var/lib/forge/work"])
                self.assertEqual(code, 0)
                self.assertIn("start-mysql", printed.getvalue())
                with self.assertRaises(ValueError):
                    cli.main([*base, "--workdir", "/w; rm -rf /"])

    def test_lean_conf_prints_the_playerbots_keys_a_lean_world_needs(self) -> None:
        from forge import __main__ as cli

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(cli.main(["lean-conf"]), 0)
        lines = printed.getvalue().splitlines()
        self.assertIn("Playerbots.RandomBotAccountCount = 0", lines)
        self.assertIn("Playerbots.AddClassAccountPoolSize = 0", lines)

    def test_build_refuses_to_guess_the_backup_prefix(self) -> None:
        from forge import __main__ as cli

        with tempfile.TemporaryDirectory() as tmp:
            args = ["build", "--class", "lean", "--backup-dir", tmp, "--dry-run"]
            args += ["--workdir", "/var/lib/forge/work"]
            env = {"FORGE_REGISTRY": "registry.example.invalid/eph"}
            with mock.patch.dict("os.environ", env):
                os_environ = __import__("os").environ
                os_environ.pop("FORGE_BACKUP_PREFIX", None)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(cli.main(args), 2)
                self.assertIn("FORGE_BACKUP_PREFIX", err.getvalue())


class Documented(unittest.TestCase):
    """AGENTS.md: a file that reads real config ships an example for it."""

    root = pathlib.Path(__file__).resolve().parent.parent

    def test_every_environment_variable_the_forge_reads_is_in_the_example(self) -> None:
        import re

        names: set[str] = set()
        for path in (self.root / "forge").glob("*.py"):
            names |= set(
                re.findall(
                    r'environ(?:\.get)?\(\s*"([A-Z][A-Z0-9_]+)"',
                    path.read_text(encoding="utf-8"),
                )
            )
        self.assertIn("FORGE_REGISTRY", names)
        example = (self.root / "data" / "forge" / "config.example.env").read_text(
            encoding="utf-8"
        )
        for name in sorted(names):
            self.assertRegex(example, rf"(?m)^{name}=")

    def test_the_example_holds_only_placeholders(self) -> None:
        example = (self.root / "data" / "forge" / "config.example.env").read_text(
            encoding="utf-8"
        )
        self.assertIn("example.invalid", example)

    def test_the_readme_gives_the_build_command_and_prerequisites(self) -> None:
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        for needle in (
            "python -m forge build",
            "FORGE_REGISTRY",
            "FORGE_BACKUP_PREFIX",
            "data/forge/config.example.env",
            "crane",
            "mysqld",
        ):
            self.assertIn(needle, readme)


if __name__ == "__main__":
    unittest.main()
