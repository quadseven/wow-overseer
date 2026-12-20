"""Guild broadcast realism, patches 0026 to 0029 (#1642).

The defects live in the playerbots fork's broadcast path at the deployment
pin (AC_MODULE_SHA in UPSTREAM-PINS.env): suggest_faction named a faction
and a standing taken at random, suggest rows fired without any check that
the premise fits the speaker (guilded bots asked for a guild), the spec role
fragmented into raw colour spans in channels that cannot render a spec link,
and no per-speaker cooldown held a speaker back from rotating guild lines.

The fork's tracker is disabled and its open pull requests cannot carry this
work from this lane, so the fixes ship here as module patches, the vehicle
patches 0017 to 0023 shipped through. docs/HISTORY.md names them.

These tests pin each patch against the ticket's acceptance boxes and prove
each applies: the pre-image of every file a patch touches is rebuilt from
the patch's own context and removed lines, the patch is applied with git
apply, and the applied file must contain hand-worked windows written from
the ticket - not read back out of the patch. Blanking a hunk's context must
make the apply fail, so the context binds to the pinned fork rather than
matching anywhere. The whole-series check against the pinned fork stays
opt-in: PLAYERBOTS_SRC must be a git checkout of the pin, or a history-less
tree of it with PLAYERBOTS_SRC_SNAPSHOT naming the pin (an archive extract
has no HEAD to read). Nothing here is compiled.
"""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERIES_DIR = ROOT / "patches/mod-playerbots"
REP_PATCH = SERIES_DIR / "0026-suggest-faction-names-a-real-standing.patch"
PREMISE_PATCH = SERIES_DIR / "0027-guilded-bots-do-not-say-guild-seeking-rows.patch"
SPEC_PATCH = SERIES_DIR / "0028-plain-spec-words-in-chat.patch"
COOLDOWN_PATCH = SERIES_DIR / "0029-per-speaker-guild-broadcast-cooldown.patch"
SERIES = (
    REP_PATCH,
    PREMISE_PATCH,
    SPEC_PATCH,
    COOLDOWN_PATCH,
)
FIRST_NUMBER_AFTER = "0025"

BROADCAST_HELPER = "src/Util/BroadcastHelper.cpp"
BROADCAST_HELPER_H = "src/Util/BroadcastHelper.h"
CHAT_HELPER = "src/Bot/Cmd/ChatHelper.cpp"
CONFIG_CPP = "src/PlayerbotAIConfig.cpp"
CONFIG_H = "src/PlayerbotAIConfig.h"

# From the ticket: a bot with no reputation below the grind threshold never
# broadcasts; one that does names its real standing. The grind stops at
# exalted, and the standings the suggest rows speak are the words the fork's
# reputation tell action prints.
GRIND_CEILING = "REP_EXALTED"
REAL_STANDINGS = ("friendly", "honored", "revered", "exalted")

# From the ticket: never say a looking-for-guild line while guilded. These
# are the guild-seeking premises of the suggest rows the live audit on #1640
# found (rows 741, 743, 801, 816), matched against the resolved text, so the
# check covers any row carrying the premise rather than a delete-list of ids.
GUILD_SEEKING_PREMISES = (
    "is looking for guild",
    "wants to join a good guild",
    "any guilds willing to carry",
    "any leveling guilds out there",
)

# From the ticket: the fallback reads as plain words - the example is `holy`
# - never as colour-span fragments.
SPEC_MARKUP_FRAGMENTS = ("|cff00ff00", "|h|cffffffff", '")|r "')

# From the ticket: a per-speaker cooldown for guild-channel broadcasts,
# configurable in the module's option style, its default recorded on the
# ticket. 300 seconds: one speaker cannot land two guild lines inside five
# minutes; 0 turns the hold off.
COOLDOWN_CONFIG_KEY = "Playerbots.BroadcastGuildCooldownSeconds"
COOLDOWN_CONFIG_DEFAULT = "300"

# The three suggest broadcasters the premise gate must cover, named by the
# text namespace each one resolves.
SUGGEST_NAMESPACES = (
    "suggest_something",
    "suggest_something_toxic",
    "suggest_toxic_links",
)


def blocks(text):
    return {
        match.group(1): match.group(0)
        for match in re.finditer(
            r"^diff --git a/(\S+) b/.*?(?=^diff --git |\Z)", text, re.M | re.S
        )
    }


def added_lines(block):
    return [
        line[1:]
        for line in block.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def removed_lines(block):
    return [
        line[1:]
        for line in block.splitlines()
        if line.startswith("-") and not line.startswith("---")
    ]


def folded(text):
    return " ".join(text.split())


def git_apply(tree, patch, check=False):
    command = ["git", "apply"] + (["--check"] if check else []) + [str(patch)]
    return subprocess.run(command, cwd=tree, capture_output=True, text=True)


def preimage_tree(patch):
    """A tree carrying, for every file the patch touches, exactly the lines
    the patch's hunks show (context and removed lines, at their offsets,
    filler between hunks). git apply reads no other line of it. The caller
    owns the returned handle and must clean it up."""
    handle = tempfile.TemporaryDirectory()
    tree = pathlib.Path(handle.name)
    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    for name, block in blocks(patch.read_text(encoding="utf-8")).items():
        out = []
        for hunk in re.split(r"(?m)^(?=@@ )", block)[1:]:
            head, *rest = hunk.splitlines()
            start = int(re.match(r"@@ -(\d+)", head).group(1))
            while len(out) < start - 1:
                out.append("// filler")
            for line in rest:
                if line.startswith((" ", "-")):
                    out.append(line[1:])
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return handle, tree


def first_hunk_lines(block):
    """The first hunk's context and removed lines - exactly what the
    pre-image builder writes for it."""
    hunk = re.split(r"(?m)^(?=@@ )", block)[1]
    return [line[1:] for line in hunk.splitlines()[1:] if line.startswith((" ", "-"))]


def applied_windows(test, patch, filename, windows):
    """Apply the patch to its own pre-image and require each hand-worked
    window to appear, contiguously, in the applied file."""
    handle, tree = preimage_tree(patch)
    with handle:
        result = git_apply(tree, patch)
        test.assertEqual(
            0, result.returncode, patch.name + " must apply: " + result.stderr
        )
        applied = (tree / filename).read_text(encoding="utf-8").splitlines()
    for window in windows:
        test.assertTrue(
            any(
                applied[start : start + len(window)] == window
                for start in range(len(applied))
            ),
            "applied " + filename + " lacks the window:\n" + "\n".join(window),
        )


def first_hunk_context_refuses(patch, filename):
    """Apply against the pre-image with the first hunk's context replaced by
    filler: the hunk must then fail to match anywhere."""
    handle, tree = preimage_tree(patch)
    try:
        path = tree / filename
        lines = path.read_text(encoding="utf-8").split("\n")
        blanked = first_hunk_lines(blocks(patch.read_text(encoding="utf-8"))[filename])
        span = None
        for start in range(len(lines) - len(blanked) + 1):
            if lines[start : start + len(blanked)] == blanked:
                span = start
                break
        assert span is not None, "the pre-image carries no first-hunk block"
        for index in range(span, span + len(blanked)):
            lines[index] = "// the tree carries no fork line here"
        path.write_text("\n".join(lines), encoding="utf-8")
        return git_apply(tree, patch, check=True).returncode
    finally:
        handle.cleanup()


def pinned_module_sha():
    for line in (ROOT / "UPSTREAM-PINS.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("AC_MODULE_SHA="):
            return line.split("=", 1)[1].strip()
    raise AssertionError("UPSTREAM-PINS.env carries no AC_MODULE_SHA")


class TheSeriesIsPresentAndOrdered(unittest.TestCase):
    def test_every_patch_exists_numbered_after_0025_in_ticket_order(self):
        for patch in SERIES:
            with self.subTest(patch=patch.name):
                self.assertTrue(patch.is_file(), patch.name + " is missing")
                number = patch.name.split("-", 1)[0]
                self.assertGreater(number, FIRST_NUMBER_AFTER)
        numbers = [int(patch.name[:4]) for patch in SERIES]
        self.assertEqual(sorted(numbers), numbers)

    def test_every_patch_is_ascii(self):
        for patch in SERIES:
            with self.subTest(patch=patch.name):
                patch.read_text(encoding="utf-8").encode("ascii")


class GroundedReputationPatchTest(unittest.TestCase):
    """Item 1: the faction and the standing come from the speaker."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = blocks(REP_PATCH.read_text(encoding="utf-8"))

    def setUp(self):
        self.assertTrue(REP_PATCH.is_file(), "grounded reputation patch is missing")

    def test_patch_touches_only_the_broadcast_helper(self):
        self.assertEqual([BROADCAST_HELPER], list(self.cpp))

    def test_the_random_faction_and_standing_picks_are_removed(self):
        removed = folded("\n".join(removed_lines(self.cpp[BROADCAST_HELPER])))
        self.assertIn('placeholders["%rep_level"] = levels[urand(0, 2)];', removed)
        self.assertIn(
            "itemout << allowedFactions[urand(0, allowedFactions.size() - 1)];",
            removed,
        )

    def test_the_pick_reads_the_speakers_own_standing(self):
        added = "\n".join(added_lines(self.cpp[BROADCAST_HELPER]))
        self.assertIn("repMgr.GetStateList()", added)
        self.assertIn("repMgr.GetRank(entry)", added)
        self.assertIn("sFactionStore.LookupEntry(state.ID)", added)

    def test_a_speaker_with_nothing_left_to_grind_is_not_broadcast(self):
        added = "\n".join(added_lines(self.cpp[BROADCAST_HELPER]))
        self.assertIn("if (rank >= " + GRIND_CEILING + ")", added)
        self.assertLess(
            added.index("if (rank >= " + GRIND_CEILING + ")"),
            added.index("if (grounded.empty())"),
            "the ceiling must filter the candidates before the empty guard",
        )
        self.assertIn("if (grounded.empty())\n            return false;", added)

    def test_the_named_standing_is_a_real_rank_word(self):
        added = "\n".join(added_lines(self.cpp[BROADCAST_HELPER]))
        self.assertIn("RepRankName(ReputationRank(rank + 1))", added)
        for word in REAL_STANDINGS:
            self.assertIn('return "' + word + '";', added)

    def test_the_broadcast_call_is_not_touched(self):
        # The GetBotText call and its channel list sit beyond the hunk's
        # context, so the patch cannot have changed them; the opt-in pinned
        # fork run checks the applied file still holds them.
        removed = folded("\n".join(removed_lines(self.cpp[BROADCAST_HELPER])))
        self.assertNotIn("BroadcastToChannelWithGlobalChance", removed)
        self.assertNotIn("GetBotText", removed)

    def test_applies_and_yields_the_grounded_pick(self):
        windows = [
            [
                "namespace",
                "{",
                "    // The words the reputation tell action prints for each standing, so a",
                "    // suggest names the rank the speaker is actually climbing toward (#1642).",
                "    char const* RepRankName(ReputationRank rank)",
                "    {",
                "        switch (rank)",
                "        {",
                "            case REP_HATED:",
                '                return "hated";',
            ],
            [
                "            case REP_EXALTED:",
                '                return "exalted";',
                "            default:",
                '                return "unknown";',
                "        }",
                "    }",
                "}",
            ],
            [
                "        ReputationMgr& repMgr = bot->GetReputationMgr();",
                "        std::vector<std::pair<std::string, std::string>> grounded;",
                "        for (auto const& itr : repMgr.GetStateList())",
                "        {",
                "            FactionState const& state = itr.second;",
                "            if (!(state.Flags & FACTION_FLAG_VISIBLE))",
                "                continue;",
                "",
                "            FactionEntry const* entry = sFactionStore.LookupEntry(state.ID);",
                "            if (!entry)",
                "                continue;",
                "",
                "            std::string const name = entry->name[0];",
                "            if (std::find(allowedFactions.begin(), allowedFactions.end(), name) == allowedFactions.end())",
                "                continue;",
                "",
                "            ReputationRank rank = repMgr.GetRank(entry);",
                "            if (rank >= REP_EXALTED)",
                "                continue;",
                "",
                "            grounded.emplace_back(name, RepRankName(ReputationRank(rank + 1)));",
                "        }",
                "",
                "        if (grounded.empty())",
                "            return false;",
                "",
                "        size_t pick = urand(0, grounded.size() - 1);",
                '        placeholders["%rep_level"] = grounded[pick].second;',
            ],
            [
                "        std::ostringstream itemout;",
                "        itemout << grounded[pick].first;",
                '        placeholders["%faction"] = itemout.str();',
            ],
        ]
        applied_windows(self, REP_PATCH, BROADCAST_HELPER, windows)

    def test_refuses_a_tree_without_the_random_pick_lines(self):
        self.assertNotEqual(
            0,
            first_hunk_context_refuses(REP_PATCH, BROADCAST_HELPER),
            "the hunk must bind to the pinned fork's include block",
        )


class SpeakerCheckedSuggestPatchTest(unittest.TestCase):
    """Item 2: a row whose premise the speaker does not meet is skipped."""

    @classmethod
    def setUpClass(cls):
        cls.blocks_by_file = blocks(PREMISE_PATCH.read_text(encoding="utf-8"))

    def setUp(self):
        self.assertTrue(PREMISE_PATCH.is_file(), "premise gate patch is missing")

    def test_patch_touches_the_helper_and_its_header(self):
        self.assertEqual(
            sorted([BROADCAST_HELPER, BROADCAST_HELPER_H]),
            sorted(self.blocks_by_file),
        )

    def test_the_gate_checks_guild_membership(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER]))
        self.assertIn("SuggestRowFitsSpeaker", added)
        self.assertIn("bot->GetGuildId()", added)

    def test_the_guild_seeking_premises_are_the_audited_rows_ones(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER]))
        for premise in GUILD_SEEKING_PREMISES:
            self.assertIn('"' + premise + '"', added)

    def test_all_three_suggest_broadcasters_run_the_gate(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER]))
        for namespace in SUGGEST_NAMESPACES:
            with self.subTest(namespace=namespace):
                self.assertIn('GetBotText("' + namespace + '", placeholders);', added)
        self.assertEqual(
            3,
            added.count("if (!SuggestRowFitsSpeaker(text, bot))"),
            "each suggest broadcaster must hold the gate once",
        )

    def test_the_header_declares_the_gate(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER_H]))
        self.assertIn("static bool SuggestRowFitsSpeaker(", added)

    def test_applies_and_the_gate_reads_before_it_broadcasts(self):
        window = [
            '        std::string const text = PlayerbotTextMgr::instance().GetBotText("suggest_something", placeholders);',
            "        if (!SuggestRowFitsSpeaker(text, bot))",
            "            return false;",
            "",
            "        return BroadcastToChannelWithGlobalChance(",
            "            botAI,",
            "            text,",
            "            { {TO_GUILD, 10}, {TO_WORLD, 70}, {TO_GENERAL, 100} }",
            "        );",
        ]
        applied_windows(self, PREMISE_PATCH, BROADCAST_HELPER, [window])

    def test_refuses_a_tree_without_the_gate_declaration_context(self):
        self.assertNotEqual(
            0,
            first_hunk_context_refuses(PREMISE_PATCH, BROADCAST_HELPER_H),
            "the header hunk must bind to the pinned fork's declarations",
        )


class PlainSpecWordsPatchTest(unittest.TestCase):
    """Item 3: the spec role reads as plain words, never colour fragments."""

    @classmethod
    def setUpClass(cls):
        cls.cpp = blocks(SPEC_PATCH.read_text(encoding="utf-8"))

    def setUp(self):
        self.assertTrue(SPEC_PATCH.is_file(), "plain spec words patch is missing")

    def test_patch_touches_only_the_chat_helper(self):
        self.assertEqual([CHAT_HELPER], list(self.cpp))

    def test_the_colour_span_markup_is_removed(self):
        removed = folded("\n".join(removed_lines(self.cpp[CHAT_HELPER])))
        for fragment in SPEC_MARKUP_FRAGMENTS:
            self.assertIn(fragment, removed)
        self.assertIn("AiFactory::GetPlayerSpecTabs(player)", removed)

    def test_the_markup_only_include_is_removed_with_it(self):
        removed = folded("\n".join(removed_lines(self.cpp[CHAT_HELPER])))
        self.assertIn('#include "AiFactory.h"', removed)
        added = folded("\n".join(added_lines(self.cpp[CHAT_HELPER])))
        self.assertNotIn("AiFactory", added)

    def test_the_added_lines_carry_no_markup_at_all(self):
        added = "\n".join(added_lines(self.cpp[CHAT_HELPER]))
        for fragment in ("|cff", "|h", "|r"):
            self.assertNotIn(fragment, added)

    def test_the_fallback_is_the_plain_spec_name_and_class(self):
        added = "\n".join(added_lines(self.cpp[CHAT_HELPER]))
        self.assertIn('return specs[cls][spec] + " " + classes[cls];', added)

    def test_applies_and_reads_as_plain_words(self):
        # The window starts at the hunk's own context: the signature line
        # sits beyond it and stays untouched.
        window = [
            "{",
            "    uint8 cls = player->getClass();",
            "",
            "    // Plain words: the markup here was link fragments with no link head,",
            "    // and channels that cannot render a spec link showed raw colour spans",
            "    // instead of the role (#1642).",
            '    return specs[cls][spec] + " " + classes[cls];',
            "}",
        ]
        applied_windows(self, SPEC_PATCH, CHAT_HELPER, [window])

    def test_refuses_a_tree_without_the_marked_up_body(self):
        self.assertNotEqual(
            0,
            first_hunk_context_refuses(SPEC_PATCH, CHAT_HELPER),
            "the include hunk must bind to the pinned fork's include block",
        )


class GuildCooldownPatchTest(unittest.TestCase):
    """Item 4: two guild broadcasts from one speaker cannot share a window."""

    @classmethod
    def setUpClass(cls):
        cls.blocks_by_file = blocks(COOLDOWN_PATCH.read_text(encoding="utf-8"))

    def setUp(self):
        self.assertTrue(COOLDOWN_PATCH.is_file(), "guild cooldown patch is missing")

    def test_patch_touches_the_helper_and_both_config_files(self):
        self.assertEqual(
            sorted([BROADCAST_HELPER, CONFIG_CPP, CONFIG_H]),
            sorted(self.blocks_by_file),
        )

    def test_the_option_is_configurable_and_names_its_default(self):
        added = folded("\n".join(added_lines(self.blocks_by_file[CONFIG_CPP])))
        self.assertIn(
            'GetOption<uint32>("'
            + COOLDOWN_CONFIG_KEY
            + '", '
            + COOLDOWN_CONFIG_DEFAULT
            + ")",
            added,
        )
        header = folded("\n".join(added_lines(self.blocks_by_file[CONFIG_H])))
        self.assertIn("uint32 BroadcastGuildCooldownSeconds;", header)

    def test_the_stamp_is_per_speaker_behind_a_mutex(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER]))
        self.assertIn("std::mutex guildBroadcastMutex;", added)
        self.assertIn(
            "std::unordered_map<ObjectGuid, time_t> lastGuildBroadcast;", added
        )
        self.assertIn("std::lock_guard<std::mutex> guard(guildBroadcastMutex);", added)
        self.assertIn("bot->GetGUID()", added)

    def test_a_zero_window_disables_the_hold(self):
        added = folded("\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER])))
        self.assertIn(
            "if (!sPlayerbotAIConfig.BroadcastGuildCooldownSeconds) return true;",
            added,
        )

    def test_the_guild_channel_checks_the_window_before_it_speaks(self):
        # The guard, the send and the stamp keep their order inside the hunk:
        # the send line is context, the guard and the stamp are additions.
        block = self.blocks_by_file[BROADCAST_HELPER]
        check = block.index("GuildBroadcastOffCooldown(botAI->GetBot())")
        guild_line = block.index("botAI->SayToGuild(message)", check)
        note = block.index("NoteGuildBroadcast(botAI->GetBot());", guild_line)
        self.assertLess(check, guild_line, "the window must hold before the send")
        self.assertLess(guild_line, note, "only a sent line may stamp the speaker")

    def test_the_hunk_lands_in_the_global_chance_broadcaster(self):
        # git names the enclosing function in the hunk header.
        headers = re.findall(
            r"(?m)^@@ [^@]*@@ (.*)$", self.blocks_by_file[BROADCAST_HELPER]
        )
        self.assertTrue(
            any(
                "bool BroadcastHelper::BroadcastToChannelWithGlobalChance(PlayerbotAI* botAI, std"
                in header
                for header in headers
            ),
            "the TO_GUILD hunk must sit in BroadcastToChannelWithGlobalChance",
        )

    def test_only_the_guild_case_changes(self):
        added = "\n".join(added_lines(self.blocks_by_file[BROADCAST_HELPER]))
        removed = "\n".join(removed_lines(self.blocks_by_file[BROADCAST_HELPER]))
        # No channel case line is removed, and the stamp is added once.
        self.assertNotIn("case TO_GUILD", removed)
        self.assertNotIn("case TO_WORLD", added)
        self.assertNotIn("case TO_WORLD", removed)
        self.assertNotIn("case TO_GENERAL", added)
        self.assertEqual(1, added.count("NoteGuildBroadcast(botAI->GetBot());"))

    def test_applies_and_the_guild_case_holds_the_window(self):
        # The window starts at the hunk's own context: the case line sits one
        # line beyond it. The guild channel is pinned by the SayToGuild call
        # inside the window.
        window = [
            "            {",
            "                if (roll <= chance",
            "                    && broadcastRoll <= sPlayerbotAIConfig.BroadcastToGuildGlobalChance",
            "                    && GuildBroadcastOffCooldown(botAI->GetBot())",
            "                    && botAI->SayToGuild(message))",
            "                {",
            "                    NoteGuildBroadcast(botAI->GetBot());",
            "                    return true;",
            "                }",
            "                break;",
        ]
        applied_windows(self, COOLDOWN_PATCH, BROADCAST_HELPER, [window])
        config_window = [
            "    BroadcastGuildCooldownSeconds =",
            '        sConfigMgr->GetOption<uint32>("Playerbots.BroadcastGuildCooldownSeconds", 300);',
        ]
        applied_windows(self, COOLDOWN_PATCH, CONFIG_CPP, [config_window])

    def test_refuses_a_tree_without_the_unchanged_guild_case(self):
        self.assertNotEqual(
            0,
            first_hunk_context_refuses(COOLDOWN_PATCH, BROADCAST_HELPER),
            "the include hunk must bind to the pinned fork's include block",
        )


class OptInPinnedForkSeriesTest(unittest.TestCase):
    """This ticket's four patches, in order, on the pinned fork itself.

    The directory as a whole is not a runnable series - several of its
    patches build on realm-tree patches this repo only copies - so the
    opt-in check applies these four, whose files no other patch here
    touches, and reads the four behaviors out of the applied tree."""

    def test_series_applies_in_order_to_the_pinned_fork(self):
        source = os.environ.get("PLAYERBOTS_SRC")
        snapshot_sha = os.environ.get("PLAYERBOTS_SRC_SNAPSHOT")
        if not source and not snapshot_sha:
            self.skipTest(
                "set PLAYERBOTS_SRC to the pinned fork tree (a git checkout, "
                "or a history-less tree plus PLAYERBOTS_SRC_SNAPSHOT naming "
                "the pin) to run the apply check"
            )
        if snapshot_sha:
            self.assertEqual(
                pinned_module_sha(),
                snapshot_sha,
                "PLAYERBOTS_SRC_SNAPSHOT must name the pin "
                + pinned_module_sha()
                + " (UPSTREAM-PINS.env AC_MODULE_SHA)",
            )
        elif source:
            pinned = subprocess.run(
                ["git", "-C", source, "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertEqual(
                pinned_module_sha(),
                pinned,
                "PLAYERBOTS_SRC must be the pinned fork checkout "
                + pinned_module_sha()
                + " (UPSTREAM-PINS.env AC_MODULE_SHA), got "
                + pinned,
            )
        else:
            self.fail("PLAYERBOTS_SRC_SNAPSHOT needs PLAYERBOTS_SRC to name the tree")

        # The directory as a whole is not a runnable series on the bare pin
        # (older patches build on realm-tree patches this repo only copies),
        # so the check applies these four, whose files no other patch here
        # touches.
        patches = tuple(path.name for path in SERIES)
        self.assertTrue(patches, "this ticket's patch series is empty")
        numbers = [int(name[:4]) for name in patches]
        self.assertEqual(
            sorted(numbers),
            numbers,
            "the series must apply in ascending patch order",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp) / "fork"
            shutil.copytree(source, tree)
            for name in patches:
                result = git_apply(tree, SERIES_DIR / name)
                self.assertEqual(0, result.returncode, name + ": " + result.stderr)

            helper = (tree / BROADCAST_HELPER).read_text(encoding="utf-8")
            self.assertIn("RepRankName(ReputationRank(rank + 1))", helper)
            self.assertIn("SuggestRowFitsSpeaker", helper)
            self.assertIn("GuildBroadcastOffCooldown(botAI->GetBot())", helper)
            self.assertIn('GetBotText("suggest_faction", placeholders)', helper)
            self.assertIn("{TO_LOOKING_FOR_GROUP, 50}, {TO_GUILD, 50}", helper)
            self.assertIn(
                COOLDOWN_CONFIG_KEY, (tree / CONFIG_CPP).read_text(encoding="utf-8")
            )
            self.assertIn(
                "uint32 BroadcastGuildCooldownSeconds;",
                (tree / CONFIG_H).read_text(encoding="utf-8"),
            )
            chat = (tree / CHAT_HELPER).read_text(encoding="utf-8")
            # FormatBoolean and the item link formatters legitimately still
            # carry colour spans; the ticket only de-markups the spec
            # formatter, so scope the check to its body.
            body = chat.split(
                "std::string const ChatHelper::FormatClass(Player* player, int8 spec)",
                1,
            )[1]
            body = body.split(
                "std::string const ChatHelper::FormatClass(uint8 cls)", 1
            )[0]
            for fragment in SPEC_MARKUP_FRAGMENTS:
                self.assertNotIn(fragment, body)
            self.assertIn('return specs[cls][spec] + " " + classes[cls];', body)


if __name__ == "__main__":
    unittest.main()
