#!/usr/bin/env python3
"""Crop encode keeps a folder around the source name."""

import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ffmpeg_tools.video_crop import video_crop_encode


class VideoCropPathTests(unittest.TestCase):
    def test_nested_source_uses_cropped_and_original_parents(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "folder").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"raw")
            with (
                chdir(root),
                patch("ffmpeg_tools.video_crop.probe_media", return_value={}),
                patch("ffmpeg_tools.video_crop.stream_types", return_value=[]),
                patch("ffmpeg_tools.video_crop.detect_crop", return_value="1:1:0:0"),
                patch("ffmpeg_tools.video_crop.run_process") as run,
            ):
                result = video_crop_encode("folder/file1.mkv", "folder/file1.mkv")
            self.assertEqual(result, "folder/file1.mkv")
            self.assertEqual(run.call_args[0][0][-2], "cropped/folder/file1.mkv")
            self.assertTrue((root / "cropped" / "folder").is_dir())
            self.assertEqual(
                (root / "original" / "folder" / "file1.mkv").read_bytes(), b"raw"
            )
            self.assertFalse((root / "folder" / "file1.mkv").exists())


if __name__ == "__main__":
    unittest.main()
