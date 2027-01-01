"""Guild chat realism, patches 0027 to 0030 (#1642).

Each behavior test compiles the pinned fork's own broadcast, spec formatter and
toxic link reply code (tests/fixtures/playerbots-pin) with the four patches
applied, runs a scenario against the stand-ins in
tests/playerbots_cpp/broadcast.cpp, and reads what reached each channel. The
pin-alone class runs the same scenarios without the patches, to show the gap
each one closes. See tests/playerbots_pin.py.

This proves the logic of the changed functions. It does not prove they build
against the real game core, nor what the live guild feed shows.

A C++ compiler is needed (CXX, else c++). Without one the compiled tests skip
locally and fail in CI. PLAYERBOTS_SRC, a checkout of the pin, adds the apply
check on the whole files.
"""

import os
import pathlib
import re
import subprocess
import tempfile
import unittest

import playerbots_pin as pin

HELPER = "src/Util/BroadcastHelper.cpp"
SAY_ACTION = "src/Ai/Base/Actions/SayAction.cpp"
CHAT_HELPER = "src/Bot/Cmd/ChatHelper.cpp"
CONFIG_CPP = "src/PlayerbotAIConfig.cpp"
CONF = "conf/playerbots.conf.dist"

# The series, in apply order.
NUMBERS = ("0027", "0028", "0029", "0030")
FILES = [
    HELPER,
    "src/Util/BroadcastHelper.h",
    SAY_ACTION,
    CHAT_HELPER,
    CONFIG_CPP,
    "src/PlayerbotAIConfig.h",
    CONF,
]
SERIES = [(number, FILES) for number in NUMBERS]

# The definitions compiled from BroadcastHelper.cpp. The last two are the
# series' own, so the pin does not have them.
BROADCASTERS = (
    "bool BroadcastHelper::BroadcastToChannelWithGlobalChance(",
    "bool BroadcastHelper::BroadcastGuildMemberPromotion(",
    "bool BroadcastHelper::BroadcastGuildMemberDemotion(",
    "bool BroadcastHelper::BroadcastGuildGroupOrRaidInvite(",
    "bool BroadcastHelper::BroadcastSuggestGrindReputation(",
    "bool BroadcastHelper::BroadcastSuggestSomething(",
    "bool BroadcastHelper::BroadcastSuggestSomethingToxic(",
    "bool BroadcastHelper::BroadcastSuggestToxicLinks(",
)
ADDED_BY_THE_SERIES = (
    "bool BroadcastHelper::SayGuildBroadcast(",
    "bool BroadcastHelper::SuggestRowFitsSpeaker(",
)


def read(tree, path):
    return (tree / path).read_text(encoding="utf-8")


def guild_reply(say_action):
    """The guild channel branch of the toxic link reply, as a function."""
    reply = pin.function(say_action, "bool ChatReplyAction::HandleToxicLinksReply(")
    body = re.search(
        r"case ChatChannelSource::SRC_GUILD:\s*\{(.*?)break;", reply, re.S
    ).group(1)
    return (
        "#define GET_PLAYERBOT_AI(bot) ai\n"
        "static void toxic_links_guild_reply(PlayerbotAI* ai, Player* bot)\n{\n"
        "    std::map<std::string, std::string> placeholders;\n" + body + "}\n"
    )


def units(tree):
    helper = read(tree, HELPER)
    # The series keeps its state and tables in anonymous namespaces.
    code = pin.functions(helper, "namespace\n{") if "namespace\n{" in helper else ""
    for signature in ADDED_BY_THE_SERIES:
        if signature in helper:
            code += pin.function(helper, signature)
    code += "".join(pin.function(helper, signature) for signature in BROADCASTERS)
    code += pin.function(
        read(tree, CHAT_HELPER),
        "std::string const ChatHelper::FormatClass(Player* player, int8 spec)",
    )
    code += guild_reply(read(tree, SAY_ACTION))
    # How many speakers the cooldown holds; the pin has no cooldown.
    kept = "lastGuildBroadcast.size()" if "lastGuildBroadcast" in helper else "0"
    code += "static size_t kept_speakers() { return " + kept + "; }\n"
    return {
        "under_test.inc": code,
        # The fork's own class declaration; Define.h's types are the harness's.
        "BroadcastHelper.h": read(tree, "src/Util/BroadcastHelper.h"),
        "Define.h": "",
    }


def run(patches):
    try:
        pin.compiler()
    except pin.NoCompiler as missing:
        if os.environ.get("CI"):
            raise AssertionError(f"CI needs a C++ compiler: {missing}") from missing
        raise unittest.SkipTest(str(missing)) from missing
    with tempfile.TemporaryDirectory() as tmp:
        built = units(pin.pinned_tree(tmp, patches))
    return pin.compile_and_run("broadcast.cpp", built)


class Compiled(unittest.TestCase):
    """The patched series, compiled once per class."""

    patches = SERIES

    @classmethod
    def setUpClass(cls):
        cls.seen = run(cls.patches)

    def assert_seen(self, expected):
        self.assertEqual(expected, {key: self.seen[key] for key in expected})


class GroundedReputationTest(Compiled):
    """Box 1: the faction and standing come from the speaker's reputation."""

    def test_nothing_left_to_grind_is_never_broadcast(self):
        # Box 1: "a bot with no reputation below the grind threshold never
        # broadcasts". Exalted is the last standing. A faction the speaker has
        # not met, one outside the level's list and one the client data does
        # not know are not the speaker's grind either.
        self.assert_seen(
            {
                "rep_no_rows": "none",
                "rep_all_exalted": "none",
                "rep_unseen": "none",
                "rep_not_allowed": "none",
                "rep_unknown_id": "none",
            }
        )

    def test_the_line_names_the_speakers_faction_and_next_standing(self):
        # The suggest_faction rows speak of a standing still to be reached
        # ("Need just a bit to be %rep_level with %faction."), so the word is
        # the one after the speaker's own: honored climbs to revered, hostile
        # to unfriendly.
        self.assert_seen(
            {
                "rep_honored": "suggest_faction Cenarion Circle revered",
                "rep_hostile": "suggest_faction Argent Dawn unfriendly",
            }
        )


class GuildSeekingRowTest(Compiled):
    """Box 2: a guilded speaker never says a looking-for-guild line."""

    def test_each_audited_row_is_silent_in_every_channel(self):
        # Rows 741, 743, 801 and 816, from the live table read on #1640.
        self.assert_seen(
            {
                "guilded_741": "none",
                "guilded_743": "none",
                "guilded_801": "none",
                "guilded_816": "none",
                "guilded_capitals": "none",
            }
        )

    def test_all_three_suggest_broadcasters_hold_it(self):
        self.assert_seen({"guilded_toxic": "none", "guilded_links": "none"})

    def test_the_line_stays_for_the_unguilded_and_other_rows_for_the_guilded(self):
        # The harness rolls every chance through, so the first channel of the
        # list that accepts the line takes it: an unguilded speaker has no
        # guild channel and reaches the world.
        self.assert_seen({"unguilded_741": "world", "guilded_other_row": "guild"})


class PlainSpecWordsTest(Compiled):
    """Box 3: plain words, never colour fragments."""

    def test_the_role_is_the_spec_and_class_name(self):
        # Box 3 and the ticket's example fallback, `holy`, then the class.
        self.assert_seen({"spec": "holy paladin"})


class GuildCooldownTest(Compiled):
    """Box 4: one guild broadcast per speaker per window, default 300 s."""

    def test_the_window_is_per_speaker_and_ends_at_its_last_second(self):
        # The ticket's default: 300 seconds. 299 is inside, 300 is over.
        self.assert_seen(
            {
                "first": "1",
                "inside_window": "0",
                "other_speaker": "1",
                "window_over": "1",
            }
        )

    def test_a_held_guild_line_still_reaches_the_next_channel(self):
        self.assert_seen({"held_line_goes_on": "world"})

    def test_a_refused_send_does_not_start_a_window(self):
        self.assert_seen({"refused_send": "0", "after_refused_send": "1"})

    def test_a_refusal_is_logged_once_until_a_line_goes_out(self):
        self.assert_seen(
            {"refusals_logged": "1", "refusals_logged_after_a_sent_line": "2"}
        )

    def test_a_second_caller_during_the_send_is_held(self):
        # The review's blocking race: check and stamp were two steps.
        self.assert_seen({"second_caller_mid_send": "1"})

    def test_zero_turns_the_hold_off(self):
        self.assert_seen({"window_zero": "2"})

    def test_every_other_guild_broadcast_shares_the_window(self):
        # Box 4: "two guild broadcasts from the same speaker cannot land
        # within the cooldown window", whichever code sends them.
        self.assert_seen(
            {
                "promotion_then_demotion": "1",
                "line_then_group_invite": "1",
                "line_then_raid_invite": "1",
                "line_then_toxic_reply": "1",
            }
        )


class GuildCooldownMapTest(Compiled):
    """The map behind the window does not grow with every speaker ever seen.

    Past 1024 speakers, taking a window first drops those whose window passed.
    """

    def test_passed_windows_leave_once_the_map_is_large(self):
        # 2000 speakers, then the whole window later only the next one is left.
        self.assert_seen({"kept_after_all_passed": "1"})

    def test_a_running_window_is_never_thrown_out(self):
        # 600 passed, 600 running and the new speaker: 601 stay. Then 1500
        # running windows, more than the limit, all stay.
        self.assert_seen(
            {
                "kept_with_some_running": "601",
                "oldest_running_still_held": "0",
                "newest_running_still_held": "0",
                "kept_all_running": "1500",
                "first_of_the_crowd_still_held": "0",
            }
        )

    def test_nothing_is_kept_with_the_option_at_zero(self):
        # Also what was stamped before the option changed to 0.
        self.assert_seen({"kept_with_window_zero": "0"})


class OnThePinAloneTest(Compiled):
    """The same scenarios without the series show each defect."""

    patches = []

    def test_a_speaker_with_nothing_to_grind_still_claims_a_faction(self):
        self.assertNotEqual("none", self.seen["rep_no_rows"])

    def test_a_guilded_speaker_asks_for_a_guild(self):
        self.assert_seen({"guilded_741": "guild", "guilded_links": "guild"})

    def test_the_role_is_colour_fragments(self):
        self.assertIn("|h|cff", self.seen["spec"])

    def test_one_speaker_lands_guild_lines_back_to_back(self):
        self.assert_seen({"inside_window": "1", "promotion_then_demotion": "2"})


class TheSeriesTest(unittest.TestCase):
    def test_no_other_patch_here_holds_one_of_its_numbers(self):
        for number in NUMBERS:
            with self.subTest(number=number):
                self.assertEqual(1, len(list(pin.SERIES.glob(number + "-*.patch"))))

    def test_no_broadcast_sends_to_guild_chat_around_the_window(self):
        # A source sweep of the patched files, not a run: a new direct send
        # would not be in any compiled scenario above.
        with tempfile.TemporaryDirectory() as tmp:
            tree = pin.pinned_tree(tmp, SERIES)
            helper = read(tree, HELPER)
            say_action = read(tree, SAY_ACTION)
        unreachable = pin.function(helper, "bool BroadcastHelper::BroadcastTest(")
        gate = pin.function(helper, "bool BroadcastHelper::SayGuildBroadcast(")
        rest = helper.replace(unreachable, "").replace(gate, "")
        self.assertNotIn("->SayToGuild(", rest)
        reply = pin.function(say_action, "bool ChatReplyAction::HandleToxicLinksReply(")
        self.assertNotIn("->SayToGuild(", reply)

    def test_the_option_and_the_shipped_conf_give_the_same_default(self):
        # The ticket names the default, 300 seconds, and the module documents
        # every option in its conf.
        with tempfile.TemporaryDirectory() as tmp:
            tree = pin.pinned_tree(tmp, SERIES)
            code = " ".join(read(tree, CONFIG_CPP).split())
            conf = read(tree, CONF)
        self.assertIn(
            'GetOption<uint32>("Playerbots.BroadcastGuildCooldownSeconds", 300)', code
        )
        self.assertIn("\nPlayerbots.BroadcastGuildCooldownSeconds = 300\n", conf)

    def test_it_applies_to_the_whole_files_of_the_pinned_fork(self):
        source = os.environ.get("PLAYERBOTS_SRC")
        if not source:
            self.skipTest("set PLAYERBOTS_SRC to a checkout of the pinned fork")
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            for path in FILES:
                target = tree / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(pin.pinned_text(source, path), encoding="utf-8")
            for number in NUMBERS:
                done = subprocess.run(
                    ["git", "apply", str(pin.patch_path(number))],
                    cwd=tree,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(0, done.returncode, f"{number}: {done.stderr}")


if __name__ == "__main__":
    unittest.main()
