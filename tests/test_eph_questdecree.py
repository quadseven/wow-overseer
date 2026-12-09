"""`eph questdecree`: the at-level quest decree for a quest ticket no live
quester can take (#3999, queued by infra#9880's live-close step)."""

import contextlib
import io
import pathlib
import tempfile
import unittest

from ephemeral import __main__ as cli
from ephemeral import lint, questdecree
from ephemeral.miniyaml import loads

FIX = "58a86caf88" + "0" * 30
BOX = "A current eligible live quester completes quest 826, or the exact route/progress failure is explained with current world and ledger evidence."


def render(**kw):
    args = dict(
        issue=3708,
        quest=826,
        title="Zalazane",
        level=10,
        who="Grakk",
        giver="Master Gadrin",
        fix=FIX,
        criterion=BOX,
    )
    args.update(kw)
    return questdecree.render(**args)


class Render(unittest.TestCase):
    def test_the_decree_lints_strict_and_carries_the_box_as_its_criterion(self):
        text = render()
        self.assertEqual(lint.lint_text(text), [])
        self.assertNotIn("<<", text)
        doc = loads(text)
        self.assertEqual(doc["id"], "quest-826-at-quest-level")
        self.assertEqual(
            doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 3708, "criterion": BOX}],
        )
        self.assertEqual(doc["fix"], {"repo": "quadseven/wow-overseer", "commit": FIX})
        self.assertEqual(doc["runs"], {"control": 3, "treatment": 3})
        cast = doc["cast"][0]
        self.assertEqual(cast["who"], "Grakk")
        self.assertEqual(cast["set"]["level"], 10)
        self.assertEqual(cast["set"]["quests"], {"826": "incomplete"})
        self.assertEqual(cast["set"]["at"], {"creature": "Master Gadrin"})
        self.assertIn("level 10 to 10", cast["ceiling"])
        names = [o["name"] for o in doc["observe"]]
        self.assertEqual(names[0], "cast-is-online")
        check = [o for o in doc["observe"] if o["role"] == "check"]
        self.assertEqual(len(check), 1)
        self.assertIn("state = 'completed'", check[0]["sql"])
        self.assertIn("quest = 826", check[0]["sql"])

    def test_a_box_with_quotes_or_line_breaks_is_refused_not_mangled(self):
        with self.assertRaises(questdecree.QuestDecreeError):
            render(criterion='A quester says "done"')
        self.assertEqual(
            loads(render(criterion=" A  quester\tfinishes "))["proves"][0]["criterion"],
            "A quester finishes",
        )

    def test_inputs_that_would_not_prove_the_merged_fix_are_refused(self):
        for kw in (
            {"fix": "58a86caf88"},
            {"fix": "TODO"},
            {"level": 0},
            {"who": "Grakk; DROP"},
            {"giver": ""},
            {"criterion": "  "},
            {"repo": "wow-overseer"},
            {"decree": "Bad_ID"},
        ):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                with self.assertRaises(questdecree.QuestDecreeError):
                    render(**kw)


class Command(unittest.TestCase):
    def run_cli(self, *extra, out=None):
        d = out or tempfile.mkdtemp()
        argv = [
            "questdecree", "--issue", "3708", "--quest", "826", "--title", "Zalazane",
            "--level", "10", "--who", "Grakk", "--giver", "Master Gadrin",
            "--fix", FIX, "--criterion", BOX, "--dir", d, *extra,
        ]  # fmt: skip
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(argv)
        return rc, buf.getvalue(), pathlib.Path(d)

    def test_it_writes_the_file_and_prints_the_proof_line(self):
        rc, out, d = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertTrue((d / "quest-826-at-quest-level.yaml").is_file())
        self.assertIn("Proof: decree quest-826-at-quest-level", out.splitlines())

    def test_it_never_overwrites_a_decree(self):
        rc, _, d = self.run_cli()
        self.assertEqual(rc, 0)
        rc, out, _ = self.run_cli(out=str(d))
        self.assertEqual(rc, 2)
        self.assertIn("exists", out)
        rc, _, _ = self.run_cli("--id", "quest-826-at-quest-level-again", out=str(d))
        self.assertEqual(rc, 0)

    def test_a_bad_input_writes_nothing(self):
        d = tempfile.mkdtemp()
        rc, out, _ = self.run_cli("--level", "0", out=d)
        self.assertEqual(rc, 2)
        self.assertEqual(list(pathlib.Path(d).iterdir()), [])


class Docs(unittest.TestCase):
    def test_the_decree_guide_names_the_command(self):
        doc = (
            pathlib.Path(__file__).resolve().parent.parent / "docs/EPHEMERAL.md"
        ).read_text()
        self.assertIn("python3 -m ephemeral questdecree", doc)
        self.assertIn("Proof queue: proving world", doc)


if __name__ == "__main__":
    unittest.main()
