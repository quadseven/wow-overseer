"""A new clip's poster frame (#2382 box 3): written beside the video by the
server's frame decoder, named on the shelf only when the file is there, and
removed with the clip when the row expires. The extraction test cuts a real
frame from a real MP4 the test encodes, so it needs the same decoder the
image ships; where that decoder is absent it skips, as the upload itself
still lands without a poster."""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import clipcutter
import clipledger

FFMPEG = shutil.which("ffmpeg")


def row(file_name="clip-1-loot.mp4"):
    return {
        "id": 1,
        "kind": "loot",
        "character": "Testchar",
        "event_key": "loot:1",
        "event_at": "2026-11-09T10:00:00",
        "state": "ready",
        "file_name": file_name,
        "detail": "Test Blade",
    }


class PosterName(unittest.TestCase):
    def test_the_poster_sits_beside_the_video_under_the_same_stem(self):
        self.assertEqual(clipcutter.poster_name("clip-1-loot.mp4"), "clip-1-loot.jpg")

    def test_a_name_that_is_not_a_plain_mp4_has_no_poster(self):
        for name in ("", "clip-1-loot.jpg", "../clip-1-loot.mp4", ".hidden.mp4", None):
            self.assertIsNone(clipcutter.poster_name(name), name)


@unittest.skipUnless(FFMPEG, "the frame decoder the image ships is not here")
class WritePoster(unittest.TestCase):
    def _video(self, root):
        video = os.path.join(root, "clip-1-loot.mp4")
        subprocess.run(
            [
                FFMPEG,
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=64x36:d=1:r=5",
                "-c:v",
                "mpeg4",
                video,
            ],
            check=True,
            timeout=30,
        )
        return video

    def test_a_real_clip_gets_a_jpeg_frame_beside_it(self):
        with tempfile.TemporaryDirectory() as root:
            video = self._video(root)
            self.assertTrue(clipcutter.write_poster(video))
            with open(os.path.join(root, "clip-1-loot.jpg"), "rb") as f:
                self.assertEqual(f.read(3), b"\xff\xd8\xff")

    def test_a_body_that_is_not_a_video_leaves_no_poster_and_no_part(self):
        with tempfile.TemporaryDirectory() as root:
            video = os.path.join(root, "clip-1-loot.mp4")
            with open(video, "wb") as f:
                f.write(b"\x00\x00\x00\x18ftyp" + b"not a video" * 8)
            self.assertFalse(clipcutter.write_poster(video))
            self.assertEqual(os.listdir(root), ["clip-1-loot.mp4"])


class PosterFailures(unittest.TestCase):
    """The failure branches, with the decoder stubbed so they run anywhere."""

    def _video(self, root):
        video = os.path.join(root, "clip-1-loot.mp4")
        with open(video, "wb") as f:
            f.write(b"video")
        return video

    def test_a_slow_decode_leaves_no_poster_and_no_part(self):
        def slow(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

        with tempfile.TemporaryDirectory() as root:
            video = self._video(root)
            with (
                mock.patch.object(
                    clipcutter.shutil, "which", return_value="/bin/ffmpeg"
                ),
                mock.patch.object(
                    clipcutter.subprocess, "run", side_effect=slow
                ) as run,
            ):
                self.assertFalse(clipcutter.write_poster(video))
            self.assertEqual(run.call_args.kwargs["timeout"], clipcutter.POSTER_SECONDS)
            self.assertEqual(os.listdir(root), ["clip-1-loot.mp4"])

    def test_a_folder_that_refuses_the_write_logs_one_warning(self):
        with tempfile.TemporaryDirectory() as root:
            video = self._video(root)
            refused = PermissionError(13, "Permission denied")
            with (
                mock.patch.object(
                    clipcutter.shutil, "which", return_value="/bin/ffmpeg"
                ),
                mock.patch.object(clipcutter.tempfile, "mkstemp", side_effect=refused),
                self.assertLogs(clipcutter.log, "WARNING") as logs,
            ):
                self.assertFalse(clipcutter.write_poster(video))
            self.assertEqual(len(logs.output), 1)
            self.assertIn("clip-1-loot.jpg", logs.output[0])
            self.assertEqual(os.listdir(root), ["clip-1-loot.mp4"])


class ShelfPoster(unittest.TestCase):
    def test_the_shelf_names_a_poster_only_for_a_clip_that_has_one(self):
        got = clipledger.shelf([row()], posters={"clip-1-loot.mp4"})
        self.assertEqual(got["clips"][0]["poster"], "/clips/clip-1-loot.jpg")
        got = clipledger.shelf([row()])
        self.assertNotIn("poster", got["clips"][0])


class _Cursor:
    rowcount = 1

    def __init__(self, rows):
        self._rows = rows
        self.updates = []

    def execute(self, statement, params=None):
        if params is not None:
            self.updates.append(params)

    def fetchall(self):
        return self._rows


class ExpiredPoster(unittest.TestCase):
    def test_an_expired_clip_loses_its_poster_with_its_video(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("clip-1-loot.mp4", "clip-1-loot.jpg"):
                with open(os.path.join(root, name), "wb") as f:
                    f.write(b"x")
            cur = _Cursor([{"id": 1, "file_name": "clip-1-loot.mp4"}])
            self.assertEqual(clipledger.delete_expired(cur, root), 1)
            self.assertEqual(os.listdir(root), [])

    def test_a_clip_with_no_poster_expires_without_a_warning(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "clip-1-loot.mp4"), "wb") as f:
                f.write(b"x")
            cur = _Cursor([{"id": 1, "file_name": "clip-1-loot.mp4"}])
            with self.assertNoLogs(clipledger.log, "WARNING"):
                self.assertEqual(clipledger.delete_expired(cur, root), 1)
            self.assertEqual(os.listdir(root), [])

    def test_a_poster_that_cannot_be_removed_logs_a_warning(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "clip-1-loot.mp4"), "wb") as f:
                f.write(b"x")
            os.mkdir(
                os.path.join(root, "clip-1-loot.jpg")
            )  # unlink refuses a directory
            cur = _Cursor([{"id": 1, "file_name": "clip-1-loot.mp4"}])
            with self.assertLogs(clipledger.log, "WARNING") as logs:
                self.assertEqual(clipledger.delete_expired(cur, root), 1)
            self.assertEqual(len(logs.output), 1)
            self.assertIn("poster clip-1-loot.jpg not removed", logs.output[0])
            self.assertEqual(os.listdir(root), ["clip-1-loot.jpg"])


if __name__ == "__main__":
    unittest.main()
