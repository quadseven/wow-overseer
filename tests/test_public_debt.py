"""Committed scripts and docs carry no deployment names (#1847).

This repo is public and reusable (AGENTS.md). The regeneration recipes in
`tools/` and the ship procedure in `docs/ROLLS.md` used to spell out one
deployment's namespace, database pod and agent ServiceAccount in every
`kubectl` line, two docstrings pointed into a private manifests tree by
relative path, `overhear.py` quoted the operator, a bridge method and six
test names carried the operator's first name, and the live-evidence SQL
adapter held its namespace, pod and database user as literals. These tests
keep each of those from coming back without naming the old values
themselves: every
`kubectl` namespace, exec target, copy source and token subject must be a
shell placeholder, and the docs must say what each placeholder means.

They also pin the output directories: AGENTS.md names the producer and
consumer of `logs/review-ledger.jsonl`, no report under `reports/` is
tracked, and `.gitignore` keeps new output in both directories local.
"""

import ast
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The operator's first name, spelled backwards so this file does not carry it.
OPERATOR_NAME = "nave"[::-1]
LIVE_EVIDENCE_SQL = ".loom/live-evidence/sql"

KUBECTL_FILES = (
    "docs/ROLLS.md",
    "tools/craftbook_from_dbc.py",
    "tools/race_spells_from_dbc.py",
    "tools/raid_consumables_from_dbc.py",
    "tools/spell_bands_from_dbc.py",
    "tools/spell_focus_from_dbc.py",
    "tools/seed_roster.py",
    "tools/gather_bands_from_dbc.py",
    "tools/item_extended_cost_from_dbc.py",
    "tools/taxi_nodes_from_dbc.py",
)

# A value a reader supplies: `$NAME`, `"$NAME"`, `"${NAME#pod/}"` or `<name>`.
PLACEHOLDER = r"""(?:"?\$\{?[A-Z_]+(?![A-Za-z0-9_])|<[^>]+>)"""
# The whole value is one placeholder: `$NAME`, `"$NAME"`, `"${NAME}"` or `<name>`.
# A brace or a quote opens only with its pair.
WHOLE_PLACEHOLDER = (
    r"""(?:(?P<quote>")?\$(?P<brace>\{)?(?P<name>[A-Z_]+)(?(brace)\})(?(quote)")"""
    r"""|<[^>]+>)"""
)
# The names docs/ROLLS.md explains before its steps.
ROLLS_PLACEHOLDERS = ("NAMESPACE", "DB_POD", "READER_SA", "MANIFESTS_DIR")


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _kubectl_commands(text):
    """Each kubectl command, with backslash continuations joined."""
    joined = re.sub(r"\\\\?\s*\n\s*", " ", text)
    return re.findall(r"kubectl\s+[^`\n]*", joined)


def _docstrings(source):
    tree = ast.parse(source)
    nodes = [tree] + [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    return [doc for doc in (ast.get_docstring(n) for n in nodes) if doc]


class WholePlaceholderShape(unittest.TestCase):
    def test_accepts_each_complete_form(self):
        for value in ("$NAME", '"$NAME"', "${NAME}", '"${NAME}"', "<name>"):
            with self.subTest(value=value):
                self.assertIsNotNone(re.fullmatch(WHOLE_PLACEHOLDER, value))

    def test_refuses_an_unpaired_brace_or_quote(self):
        for value in ("${NAME", "$NAME}", '"$NAME', '$NAME"', "name"):
            with self.subTest(value=value):
                self.assertIsNone(re.fullmatch(WHOLE_PLACEHOLDER, value))


class KubectlLinesUsePlaceholders(unittest.TestCase):
    def test_every_namespace_is_a_placeholder(self):
        for rel in KUBECTL_FILES:
            for command in _kubectl_commands(_read(rel)):
                for value in re.findall(r"\s-n\s+(\S+)", command):
                    with self.subTest(file=rel, command=command):
                        found = re.fullmatch(WHOLE_PLACEHOLDER, value)
                        self.assertIsNotNone(found, value)
                        self.assertIn(found.group("name"), (None, "NAMESPACE"))

    def test_every_exec_target_and_copy_source_is_a_placeholder(self):
        for rel in KUBECTL_FILES:
            for command in _kubectl_commands(_read(rel)):
                verb = re.search(r"\s(exec|cp)\s", command)
                if not verb:
                    continue
                rest = command[verb.end() :]
                words = [w for w in rest.split() if not w.startswith("-")]
                # `-n X` and `-c X` take a value; drop those values too.
                for flag in re.findall(r"(?:^|\s)-[nc]\s+(\S+)", rest):
                    if flag in words:
                        words.remove(flag)
                target = words[0] if words else ""
                with self.subTest(file=rel, command=command):
                    # `deploy/<name>` names this product's own workload, and
                    # `...` is prose eliding a command shown in full above.
                    self.assertRegex(
                        target, r"^(?:deploy/\S+|\.\.\.|" + PLACEHOLDER + ")"
                    )

    def test_every_token_subject_and_render_path_is_a_placeholder(self):
        for rel in KUBECTL_FILES:
            for command in _kubectl_commands(_read(rel)):
                found = re.search(r"(?:create token|kustomize)\s+(\S+)", command)
                if found:
                    with self.subTest(file=rel, command=command):
                        whole = re.fullmatch(WHOLE_PLACEHOLDER, found.group(1))
                        self.assertIsNotNone(whole, found.group(1))
                        self.assertIn(whole.group("name"), (None,) + ROLLS_PLACEHOLDERS)

    def test_the_rolls_doc_explains_each_placeholder(self):
        text = _read("docs/ROLLS.md")
        for name in ROLLS_PLACEHOLDERS:
            with self.subTest(placeholder=name):
                self.assertIn(f"`${name}`", text.split("## 1. Steps", 1)[0])

    def test_the_rolls_doc_uses_only_explained_placeholders(self):
        used = set()
        for command in _kubectl_commands(_read("docs/ROLLS.md")):
            used |= set(re.findall(r"\$\{?([A-Z_]+)", command))
        self.assertEqual(sorted(used - set(ROLLS_PLACEHOLDERS)), [])

    def test_each_tool_explains_its_placeholders(self):
        # A name the recipe assigns itself (`POD=$(...)`) or reads inside the
        # pod (the database's own root password variable) is not the reader's.
        for rel in KUBECTL_FILES[1:]:
            text = _read(rel)
            supplied = set()
            for command in _kubectl_commands(text):
                supplied |= set(re.findall(r"\$\{?([A-Z_]+)", command))
            supplied -= set(re.findall(r"\b([A-Z_]+)=\$\(", text))
            supplied.discard("MYSQL_ROOT_PASSWORD")
            self.assertIn("NAMESPACE", supplied, rel)
            for name in sorted(supplied):
                with self.subTest(file=rel, placeholder=name):
                    self.assertIn(f"`${name}` is ", text)


class NoPrivatePathsOrQuotes(unittest.TestCase):
    def test_no_relative_path_into_a_manifests_tree(self):
        # Docstrings and comments alike: basepath.py held one in a comment.
        for rel in ("cast.py", "tools/seed_roster.py", "basepath.py"):
            with self.subTest(file=rel):
                self.assertIsNone(re.search(r"(\.\./)+\S*manifests", _read(rel)))

    def test_overhear_docstrings_quote_no_chat_line(self):
        for doc in _docstrings(_read("overhear.py")):
            quoted = re.findall(r'"([^"<]{20,})"', doc)
            self.assertEqual(quoted, [], "a docstring quotes a typed chat line")

    def test_overhear_docstrings_use_the_role_word(self):
        for doc in _docstrings(_read("overhear.py")):
            self.assertIsNone(
                re.search(r"\b(?:he|his|him)\b", doc, re.I),
                "say the operator, not a pronoun that guesses at a person",
            )


def _word_parts(text):
    """Each word part, lowercased: snake_case, camelCase and plain words
    split, so `obey_x_in_game`, `obeyX` and `X's` all yield `x`."""
    return {p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", text)}


def _tracked_files():
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [rel for rel in out.split("\0") if rel]


class NoOperatorName(unittest.TestCase):
    def test_word_parts_split_every_identifier_shape(self):
        self.assertIn("ab", _word_parts("x_ab_y"))
        self.assertIn("ab", _word_parts("xAbY"))
        self.assertIn("abs", _word_parts("test_abs_own"))
        self.assertNotIn("ab", _word_parts("Xaby"))

    def test_no_tracked_file_names_the_operator(self):
        # The submodule is another repo's tree and keeps its own rules.
        named = []
        for rel in _tracked_files():
            if rel == "mod-overseer" or rel.startswith("mod-overseer/"):
                continue
            path = ROOT / rel
            if not path.is_file():
                continue
            parts = _word_parts(path.read_bytes().decode("utf-8", "replace"))
            if OPERATOR_NAME in parts or OPERATOR_NAME + "s" in parts:
                named.append(rel)
        self.assertEqual(named, [], "say the operator, not their name")


class LiveEvidenceSqlHasNoTarget(unittest.TestCase):
    """The SQL adapter reads its namespace, pod and database user from the
    environment the station passes, never from a literal in the script."""

    def setUp(self):
        self.tree = ast.parse(_read(LIVE_EVIDENCE_SQL))

    def test_no_constant_holds_a_target(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in (
                    "NAMESPACE",
                    "POD",
                    "DB_USER",
                ):
                    with self.subTest(name=target.id):
                        self.assertNotIsInstance(node.value, ast.Constant)

    def test_the_kubectl_and_mysql_arguments_are_not_literals(self):
        argv = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.List)
            and any(
                isinstance(e, ast.Constant) and e.value == "port-forward"
                for e in node.elts
            )
        ]
        self.assertEqual(len(argv), 1, "one port-forward argv")
        elts = argv[0].elts
        index = next(
            i
            for i, e in enumerate(elts)
            if isinstance(e, ast.Constant) and e.value == "-n"
        )
        self.assertNotIsInstance(elts[index + 1], ast.Constant, "the namespace")
        joined = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.BinOp)
            and isinstance(node.left, ast.Constant)
            and node.left.value in ("pod/", "--user=")
        ]
        self.assertEqual(sorted(n.left.value for n in joined), ["--user=", "pod/"])
        for node in joined:
            with self.subTest(prefix=node.left.value):
                self.assertNotIsInstance(node.right, ast.Constant)


class TrackedOutputIsDocumented(unittest.TestCase):
    def test_agents_md_names_the_ledger_producer_and_consumer(self):
        own = _read("AGENTS.md").split("<!-- repo-specific below -->", 1)[1]
        line = next(
            (ln for ln in own.splitlines() if "`logs/review-ledger.jsonl`" in ln), ""
        )
        self.assertIn("Producer:", line)
        self.assertIn("Consumer:", line)
        self.assertIn("tools/realm_state_audit.py", own)

    def test_no_report_is_tracked(self):
        tracked = subprocess.run(
            ["git", "ls-files", "reports"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertEqual(tracked, [], "reports have no reader; keep them local")

    def test_gitignore_keeps_new_output_local(self):
        lines = _read(".gitignore").splitlines()
        for directory in ("logs/", "reports/"):
            with self.subTest(directory=directory):
                self.assertIn(directory, lines)

    def test_the_review_ledger_is_not_tracked(self):
        """#4031: the ledger stays on disk under logs/, which .gitignore
        already names, and git does not keep a copy of it on main."""
        tracked = subprocess.run(
            ["git", "ls-files", "logs/review-ledger.jsonl"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertEqual(tracked, [])
        ignored = subprocess.run(
            ["git", "check-ignore", "-v", "logs/review-ledger.jsonl"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.assertIn(".gitignore", ignored)
        self.assertIn("logs/", ignored)


if __name__ == "__main__":
    unittest.main()
