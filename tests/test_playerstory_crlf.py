"""Tests for playerstory with Windows (CRLF) line endings."""

import unittest

import playerstory

CRLF_BODY = (
    "## Summary\r\nx\r\n\r\n## Player story\r\n"
    "A tank no longer wipes the party.\r\n\r\n## Test plan\r\nran\r\n"
)
LF_BODY = (
    "## Summary\nx\n\n## Player story\n"
    "A tank no longer wipes the party.\n\n## Test plan\nran\n"
)


class StoryCRLFTest(unittest.TestCase):

    def test_a_body_with_windows_line_ends_has_its_story(self):
        self.assertEqual(
            playerstory.story(CRLF_BODY), "A tank no longer wipes the party."
        )

    def test_the_ship_note_lists_a_windows_line_end_body_by_its_story(self):
        self.assertEqual(
            playerstory.line(12, "Fix tank", CRLF_BODY),
            "- #12 A tank no longer wipes the party.",
        )

    def test_a_unix_line_end_body_and_a_body_with_no_heading_keep_their_reading(self):
        self.assertEqual(
            playerstory.story(LF_BODY), "A tank no longer wipes the party."
        )
        self.assertEqual(playerstory.story("## Summary\r\nx\r\n"), "")


if __name__ == "__main__":
    unittest.main()
