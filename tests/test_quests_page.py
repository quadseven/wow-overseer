"""The Quests page (app/views/_questpage.js): the quest log by what can be done
with it, what needs a look, and the member's run. Now's panel keeps the two
columns.
"""

import json
import shutil
import unittest

from test_member_detail_3372 import member, render

NOW = "/api/v3/now"
CLASSCHAIN = "/api/v2/classchain?name=Grug"
LOG = "/api/client/quests?name=Grug"


def quest(n, *objectives, **more):
    goals = [{"what": w, "have": h, "need": k} for w, h, k in objectives]
    base = {"id": n, "title": "Quest %d" % n, "level": 60, "ready": False}
    return {**base, "failed": False, "objectives": goals, "held_by": ["Grug"], **more}


def log(*quests, slots=25, free=None, **more):
    free = slots - len(quests) if free is None else free
    base = {"name": "Grug", "used": slots - free, "slots": slots, "free": free}
    return {"member": {**base, "full": free <= 3, "quests": list(quests), **more}}


def page(data, chains=(), panel=False):
    roster = {"members": [member()], "checked_at": 1_800_000_000, "basis": ""}
    reads = {
        "/api/v2/roster": roster,
        LOG: data,
        CLASSCHAIN: {"chains": list(chains), "line": "The chains."},
        NOW: {"data": {"runs": []}},
    }
    draw = "M.questsTab(c, {name: 'Grug'})" if panel else "M.default.render(c)"
    script = (
        "const reads = %s;\n" % json.dumps(reads)
        + "const c = ctx('member', {name: 'Grug', tab: 'quests'}, reads);\n"
        + "console.log(JSON.stringify({page: String(%s), reads: M.default.reads(c)}));"
        % draw
    )
    return render("views/member.js", script, hash_="#/m/Grug/quests")


def section(out, title):
    """The one card headed `title`."""
    return out.split('<h2 class="pf-h">%s</h2>' % title)[1].split("</section>")[0]


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheQuestsPage(unittest.TestCase):
    def test_the_log_is_in_four_parts_and_no_quest_is_in_two(self):
        out = page(
            log(
                quest(1, ("Key", 1, 1), ready=True),
                quest(2, ("Hide", 3, 8)),
                quest(3, ("Ore", 0, 5)),
                quest(4, ("Boss", 1, 2), failed=True),
            )
        )["page"]
        for n, title in enumerate(
            ("Ready to hand in", "Under way", "Taken, no progress yet", "Failed"), 1
        ):
            with self.subTest(title=title):
                self.assertIn('href="#/quests/%d"' % n, section(out, title))
                self.assertEqual(out.count('href="#/quests/%d"' % n), 1)

    def test_the_bar_is_the_whole_quests_count_and_never_past_its_end(self):
        out = page(log(quest(1, ("Hide", 9, 8), ("Horn", 0, 2))))["page"]
        self.assertIn("8 of 10", out)
        self.assertIn("width:80%", out)

    def test_a_quest_with_nothing_to_count_gets_no_bar(self):
        out = page(log(quest(1)))["page"]
        self.assertIn("no count", section(out, "Taken, no progress yet"))
        self.assertNotIn("qp-bar", out)

    def test_a_class_quest_shows_no_negative_level(self):
        out = page(log(quest(1, level=-1)))["page"]
        self.assertNotIn("L-1", out)

    def test_who_else_holds_a_quest_is_named(self):
        out = page(log(quest(1, held_by=["Grug", "Ugga"]), quest(2)))["page"]
        self.assertEqual(out.count("Also held by"), 1)
        self.assertIn("Also held by Ugga", out)

    def test_a_long_part_folds_the_rest(self):
        out = page(log(*(quest(n) for n in range(1, 11))))["page"]
        self.assertIn("<summary>2 more</summary>", out)

    def test_what_needs_a_look(self):
        step = {"title": "The Islander", "state": "blocked"}
        chain = {"title": "The Affray", "done": False, "steps": [step]}
        look = section(page(log(quest(1), free=0), [chain])["page"], "Needs a look")
        self.assertIn("The quest log is full.", look)
        self.assertIn("Class quest The Affray is blocked at The Islander.", look)
        near = section(page(log(quest(1), free=2))["page"], "Needs a look")
        self.assertIn("nearly full: 2 slots free", near)
        self.assertNotIn("Needs a look", page(log(quest(1), free=4))["page"])

    def test_an_empty_log_and_an_unread_one_read_apart(self):
        self.assertIn("The log is empty.", page(log())["page"])
        unread = page({"member": None})["page"]
        self.assertIn("The quest log was not read", unread)
        self.assertNotIn("The log is empty.", unread)

    def test_now_keeps_the_two_columns_and_the_page_reads_the_runs(self):
        data = log(quest(1))
        panel = page(data, panel=True)["page"]
        self.assertIn('class="pf-grid"', panel)
        self.assertNotIn("Current run", panel)
        got = page(data)
        self.assertIn("Current run", got["page"])
        self.assertIn(NOW, got["reads"])


if __name__ == "__main__":
    unittest.main()
