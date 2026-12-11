"""The Quests preview beside production, drawn under node."""

import json
import unittest

from test_app_flagship import app_file, needs_node, run_node

FILES = {
    "views/nextquests.js": None,
    "router.js": None,
    "ui.js": None,
    "families.js": (
        "export const isFamily=()=>false; export const isGuild=()=>false;\n"
        "export const firstFamily=()=>''; export const firstGuild=()=>'';\n"
    ),
}
PAYLOAD = {
    "partial": True,
    "data": {
        "quests": [
            {
                "id": 7,
                "title": "<script>x</script>",
                "level": 20,
                "zone_name": "Zone",
                "faction": "both",
                "status": "broken",
                "attempts": 2,
                "reason": "recorded <b>reason</b>",
                "verdict": {"tone": "bad", "label": "Broken"},
            },
            {
                "id": 8,
                "title": "Odd",
                "level": None,
                "status": None,
                "attempts": 0,
                "reason": None,
                "verdict": {"tone": "unknown", "label": "State not measured"},
            },
        ],
        "page": {"next_cursor": "abc_-1"},
    },
}


def run(body):
    files = {k: (v if v is not None else app_file(k)) for k, v in FILES.items()}
    return run_node(files, body)


@needs_node
class QuestsPreview(unittest.TestCase):
    def test_the_route_is_separate_and_filters_live_in_the_url(self):
        out = run(
            'const R=await import("./router.js");'
            'const V=(await import("./views/nextquests.js")).default;'
            'const ctx={params:{},query:{status:"broken",faction:"horde",zone:"10"}};'
            "console.log(JSON.stringify({route:R.resolve(R.parse('#/next/quests/7')),"
            "prod:R.resolve(R.parse('#/quests')),reads:V.reads(ctx)}));"
        )
        self.assertEqual(out["route"]["view"], "nextquests")
        self.assertEqual(out["route"]["params"], {"id": "7"})
        self.assertEqual(out["prod"]["view"], "quests")
        self.assertEqual(
            out["reads"], ["/api/v3/quests?status=broken&faction=horde&zone=10"]
        )

    def test_text_is_escaped_unknown_is_not_healthy_and_pages_link(self):
        out = run(
            'const V=(await import("./views/nextquests.js")).default;'
            "const payload=" + json.dumps(PAYLOAD) + ";"
            "const ctx={params:{},query:{},get:()=>({data:payload})};"
            "console.log(JSON.stringify({html:String(V.render(ctx))}));"
        )
        self.assertNotIn("<script>", out["html"])
        self.assertIn("&lt;script&gt;", out["html"])
        self.assertIn("State not measured", out["html"])
        self.assertIn("cursor=abc_-1", out["html"])
        self.assertIn("Some data is missing", out["html"])

    def test_detail_reads_only_the_quest_and_bad_links_read_nothing(self):
        out = run(
            'const V=(await import("./views/nextquests.js")).default;'
            "console.log(JSON.stringify({detail:V.reads({params:{id:'7'},query:{}}),"
            "bad:V.reads({params:{id:'x'},query:{}}),"
            "cursor:V.reads({params:{},query:{cursor:'a b'}})}));"
        )
        self.assertEqual(out, {"detail": ["/api/v3/quests/7"], "bad": [], "cursor": []})

    def test_controls_are_at_least_44px_and_phone_first(self):
        css = app_file("views/nextquests.css")
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 44px", css)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", css)


if __name__ == "__main__":
    unittest.main()
