#!/usr/bin/env python3
"""Jellyfin job names and skipped episodes."""

import unittest
from contextlib import chdir
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from ffmpeg_tools.jellyfin import confirm_and_apply
from ffmpeg_tools.jellyfin import folder_tag
from ffmpeg_tools.jellyfin import list_videos
from ffmpeg_tools.jellyfin import parse_job
from ffmpeg_tools.jellyfin import pending_encodes
from ffmpeg_tools.jellyfin import planned_moves
from ffmpeg_tools.jellyfin import print_plan
from ffmpeg_tools.jellyfin import run_encodes
from ffmpeg_tools.jellyfin import write_template


class JellyfinJobTests(unittest.TestCase):
    def test_year_and_id_compose_the_episode_filename(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "root: /library/tv",
                    "title: The Future is Wild",
                    "year: 2002",
                    "id: tvdb-79010",
                    "season: 1",
                    "wild-disc-1-01 | Welcome to the Future",
                ]
            )
        )
        tag = "The Future is Wild (2002) {tvdb-79010}"
        self.assertEqual(folder_tag(job), tag)
        moves = planned_moves(job, search_dir="cropped")
        self.assertEqual(
            moves,
            [
                (
                    Path("cropped/wild-disc-1-01.mkv"),
                    Path(f"/library/tv/{tag}")
                    / "Season 01"
                    / f"{tag} - s01e01 - Welcome to the Future.mkv",
                )
            ],
        )

    def test_full_title_line_is_the_tag(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "title: ReBoot (1994) {tvdb-73025}",
                    "season: 1",
                    "REBOOT | The Tearing",
                ]
            )
        )
        self.assertEqual(folder_tag(job), "ReBoot (1994) {tvdb-73025}")

    def test_bare_title_is_rejected(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "title: The Future is Wild",
                    "season: 1",
                    "wild | Welcome",
                ]
            )
        )
        with self.assertRaises(ValueError):
            folder_tag(job)

    def test_two_episode_dvd_title_spans_both_numbers(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "root: /library/tv",
                    "title: Show (2002) {tvdb-1}",
                    "season: 1",
                    "episode: 5",
                    "disc-t00 | First Story & Second Story | 2",
                    "disc-t01 | The Next One",
                    " | Missing Pair | 2",
                    "disc-t02 | After The Gap",
                ]
            )
        )
        tag = "Show (2002) {tvdb-1}"
        moves = planned_moves(job, search_dir="rips")
        self.assertEqual(
            [dest.name for _source, dest in moves],
            [
                f"{tag} - s01e05-e06 - First Story & Second Story.mkv",
                f"{tag} - s01e07 - The Next One.mkv",
                f"{tag} - s01e08-e09 - Missing Pair.mkv",
                f"{tag} - s01e10 - After The Gap.mkv",
            ],
        )
        self.assertIsNone(moves[2][0])
        self.assertEqual(moves[0][0], Path("rips/disc-t00.mkv"))

    def test_episode_count_must_be_a_positive_integer(self):
        with self.assertRaises(ValueError):
            parse_job("kind: tv\nseason: 1\nfile | Title | 0\n")
        with self.assertRaises(ValueError):
            parse_job("kind: tv\nseason: 1\nfile | Title | two\n")

    def test_blank_source_skips_the_episode_and_keeps_the_number(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "root: /library/tv",
                    "title: The Future is Wild",
                    "year: 2002",
                    "id: {tvdb-79010}",
                    "season: 1",
                    "wild-disc-1-05 | The Vanished Sea",
                    " | Prairies of Amazonia",
                    "wild-disc-1-09 | Cold Kansas Desert",
                ]
            )
        )
        tag = "The Future is Wild (2002) {tvdb-79010}"
        show = Path(f"/library/tv/{tag}/Season 01")
        moves = planned_moves(job, search_dir="cropped")
        self.assertEqual(
            [dest.name for _source, dest in moves],
            [
                f"{tag} - s01e01 - The Vanished Sea.mkv",
                f"{tag} - s01e02 - Prairies of Amazonia.mkv",
                f"{tag} - s01e03 - Cold Kansas Desert.mkv",
            ],
        )
        self.assertIsNone(moves[1][0])
        self.assertEqual(moves[0][1].parent, show)
        self.assertEqual(moves[2][0], Path("cropped/wild-disc-1-09.mkv"))

    def test_plan_prints_a_skip_without_calling_it_missing(self):
        job = parse_job(
            "\n".join(
                [
                    "kind: tv",
                    "root: /library/tv",
                    "title: Show (2002) {tvdb-1}",
                    "season: 1",
                    " | Missing Episode",
                    "have | Present",
                ]
            )
        )
        moves = planned_moves(job, search_dir="rips")
        buffer = StringIO()
        with redirect_stdout(buffer):
            ok = print_plan(moves)
        text = buffer.getvalue()
        self.assertIn("skip", text)
        self.assertIn("s01e01", text)
        self.assertIn("MISSING SOURCE", text)
        self.assertFalse(ok)


def _tv_job(body, encode=""):
    lines = [
        "kind: tv",
        "root: /library/tv",
        "title: Show (2002) {tvdb-1}",
        "season: 1",
    ]
    if encode:
        lines.insert(2, f"encode: {encode}")
    lines.extend(body)
    return parse_job("\n".join(lines))


class JellyfinSourceTests(unittest.TestCase):
    def test_init_lists_folders_raw_files_and_cropped_orphans(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "folder").mkdir()
            (root / "folder2").mkdir()
            (root / "original").mkdir()
            (root / ".hidden").mkdir()
            (root / "cropped").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"a")
            (root / "folder2" / "file1.mkv").write_bytes(b"b")
            (root / "file5.mkv").write_bytes(b"c")
            (root / "original" / "old.mkv").write_bytes(b"d")
            (root / ".hidden" / "secret.mkv").write_bytes(b"e")
            (root / "cropped" / "file5.mkv").write_bytes(b"f")
            (root / "cropped" / "only.mkv").write_bytes(b"g")
            (root / "notes.txt").write_text("x", encoding="utf-8")
            with chdir(root):
                listed = [path.as_posix() for path in list_videos(".")[1]]
                again = [path.as_posix() for path in list_videos(None)[1]]
                self.assertEqual(again, listed)
                write_template("tv", search_dir=".", job_path="jellyfin.job")
                text = Path("jellyfin.job").read_text(encoding="utf-8")
                job = parse_job(text)
        self.assertEqual(
            listed,
            [
                "cropped/only.mkv",
                "file5.mkv",
                "folder/file1.mkv",
                "folder2/file1.mkv",
            ],
        )
        self.assertEqual(job["encode"], "crop")
        season = job["seasons"][1]
        self.assertEqual(
            [source for _start, _count, source, _title in season],
            [
                "cropped/only.mkv",
                "file5.mkv",
                "folder/file1.mkv",
                "folder2/file1.mkv",
            ],
        )
        self.assertNotIn("old.mkv", text)
        self.assertNotIn("secret.mkv", text)

    def test_movie_template_keeps_the_folder_on_the_feature(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "folder").mkdir()
            (root / "folder2").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"a")
            (root / "folder2" / "file1.mp4").write_bytes(b"b")
            with chdir(root):
                write_template("movie", search_dir=".", job_path="jellyfin.job")
                job = parse_job(Path("jellyfin.job").read_text(encoding="utf-8"))
        self.assertEqual(job["feature"], "folder/file1.mkv")
        self.assertEqual(job["extras"], [("folder2/file1.mp4", "file1")])

    def test_encode_crop_points_the_move_at_the_cropped_copy(self):
        job = _tv_job(["folder/file1 | Episode", "file5 | Other"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "folder").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"a")
            (root / "file5.mkv").write_bytes(b"b")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
                buffer = StringIO()
                with redirect_stdout(buffer):
                    ok = print_plan(moves, pending)
        self.assertTrue(ok)
        self.assertEqual(moves[0][0], Path("cropped/folder/file1.mkv"))
        self.assertEqual(moves[1][0], Path("cropped/file5.mkv"))
        self.assertEqual(
            pending,
            [
                (Path("folder/file1.mkv"), Path("cropped/folder/file1.mkv")),
                (Path("file5.mkv"), Path("cropped/file5.mkv")),
            ],
        )
        text = buffer.getvalue()
        self.assertIn("encode folder/file1.mkv -> cropped/folder/file1.mkv", text)
        self.assertNotIn("MISSING SOURCE", text)

    def test_encode_crop_with_no_raw_file_is_a_missing_cropped_path(self):
        job = _tv_job(["folder/file1 | Episode"], encode="crop")
        with TemporaryDirectory() as tmp:
            with chdir(tmp):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
        self.assertEqual(moves[0][0], Path("cropped/folder/file1.mkv"))
        self.assertEqual(pending, [])

    def test_finished_crop_is_not_encoded_again(self):
        job = _tv_job(["folder/file1 | Episode"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped" / "folder").mkdir(parents=True)
            (root / "cropped" / "folder" / "file1.mkv").write_bytes(b"done")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
        self.assertEqual(moves[0][0], Path("cropped/folder/file1.mkv"))
        self.assertEqual(pending, [])

    def test_encode_none_uses_the_raw_file_when_it_is_still_there(self):
        job = _tv_job(["file5 | Other"], encode="none")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped").mkdir()
            (root / "file5.mkv").write_bytes(b"raw")
            (root / "cropped" / "file5.mkv").write_bytes(b"old")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
        self.assertEqual(moves[0][0], Path("file5.mkv"))
        self.assertEqual(pending, [])

    def test_bare_name_uses_cropped_when_the_raw_file_is_gone(self):
        job = _tv_job(["wild | Welcome"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped").mkdir()
            (root / "cropped" / "wild.mkv").write_bytes(b"done")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
        self.assertEqual(moves[0][0], Path("cropped/wild.mkv"))
        self.assertEqual(pending, [])

    def test_missing_bare_name_is_reported_under_cropped(self):
        job = _tv_job(["wild | Welcome"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped").mkdir()
            with chdir(root):
                moves = planned_moves(job, ".")
        self.assertEqual(moves[0][0], Path("cropped/wild.mkv"))

    def test_missing_folder_source_stays_in_that_folder(self):
        job = _tv_job(["folder/file1 | Episode"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped").mkdir()
            with chdir(root):
                moves = planned_moves(job, ".")
        self.assertEqual(moves[0][0], Path("folder/file1.mkv"))

    def test_missing_bare_name_stays_in_the_work_directory_without_cropped(self):
        job = _tv_job(["wild | Welcome"])
        with TemporaryDirectory() as tmp:
            with chdir(tmp):
                moves = planned_moves(job, ".")
        self.assertEqual(moves[0][0], Path("wild.mkv"))

    def test_another_search_dir_does_not_use_the_cropped_fallback(self):
        job = _tv_job(["wild | Welcome"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rips" / "cropped").mkdir(parents=True)
            with chdir(root):
                moves = planned_moves(job, "rips")
        self.assertEqual(moves[0][0], Path("rips/wild.mkv"))

    def test_a_cropped_job_path_is_not_encoded_again(self):
        job = _tv_job(["cropped/only | Extra"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cropped").mkdir()
            (root / "cropped" / "only.mkv").write_bytes(b"done")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
        self.assertEqual(moves[0][0], Path("cropped/only.mkv"))
        self.assertEqual(pending, [])

    def test_blank_source_is_not_an_encode(self):
        job = _tv_job([" | Missing Episode"], encode="crop")
        with TemporaryDirectory() as tmp:
            with chdir(tmp):
                self.assertEqual(pending_encodes(job, "."), [])

    def test_unknown_encode_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_job("encode: av1\nkind: tv\n")

    def test_example_job_leaves_encode_off(self):
        example = Path(__file__).parents[1] / "config" / "jellyfin.job.example"
        job = parse_job(example.read_text(encoding="utf-8"))
        self.assertEqual(job["encode"], "none")
        self.assertEqual(job["kind"], "tv")

    def test_run_encodes_calls_the_standard_crop(self):
        job = _tv_job(["folder/file1 | Episode"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "folder").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"raw")
            with chdir(root):
                pending = pending_encodes(job, ".")
                with patch(
                    "ffmpeg_tools.jellyfin.video_crop_encode", return_value="ok"
                ) as encode:
                    ok = run_encodes(pending, ".")
        encode.assert_called_once_with("folder/file1.mkv", "folder/file1.mkv")
        self.assertTrue(ok)

    def test_one_failed_crop_does_not_hide_the_other(self):
        job = _tv_job(["a | One", "b | Two"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.mkv").write_bytes(b"a")
            (root / "b.mkv").write_bytes(b"b")
            with chdir(root):
                pending = pending_encodes(job, ".")

                def fake_encode(raw_name, output):
                    if raw_name == "a.mkv":
                        return "Failed Processing a.mkv"
                    return output

                with patch(
                    "ffmpeg_tools.jellyfin.video_crop_encode", side_effect=fake_encode
                ) as encode:
                    ok = run_encodes(pending, ".")
        self.assertEqual(encode.call_count, 2)
        self.assertFalse(ok)

    def test_crop_encodes_overlap(self):
        job = _tv_job(["a | One", "b | Two"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.mkv").write_bytes(b"a")
            (root / "b.mkv").write_bytes(b"b")
            started = Barrier(2)
            with chdir(root):
                pending = pending_encodes(job, ".")

                def fake_encode(_raw_name, output):
                    started.wait(timeout=5)
                    return output

                with patch(
                    "ffmpeg_tools.jellyfin.video_crop_encode", side_effect=fake_encode
                ):
                    ok = run_encodes(pending, ".")
        self.assertTrue(ok)

    def test_confirm_stops_before_the_move_when_crop_fails(self):
        job = _tv_job(["file5 | Other"], encode="crop")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "file5.mkv").write_bytes(b"raw")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")
                with patch(
                    "ffmpeg_tools.jellyfin.video_crop_encode",
                    return_value="Failed Processing file5.mkv",
                ), patch("ffmpeg_tools.jellyfin.input", return_value="y"), patch(
                    "ffmpeg_tools.jellyfin.move"
                ) as move:
                    confirm_and_apply(moves, pending, ".")
        move.assert_not_called()

    def test_confirm_encodes_then_moves_the_cropped_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "library"
            job = parse_job(
                "\n".join(
                    [
                        "kind: tv",
                        f"root: {library}",
                        "encode: crop",
                        "title: Show (2002) {tvdb-1}",
                        "season: 1",
                        "folder/file1 | Episode",
                    ]
                )
            )
            (root / "folder").mkdir()
            (root / "folder" / "file1.mkv").write_bytes(b"raw")
            with chdir(root):
                moves = planned_moves(job, ".")
                pending = pending_encodes(job, ".")

                def fake_encode(_raw_name, output):
                    dest = Path("cropped") / output
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(b"out")
                    return output

                with patch(
                    "ffmpeg_tools.jellyfin.video_crop_encode", side_effect=fake_encode
                ), patch("ffmpeg_tools.jellyfin.input", return_value="y"), patch(
                    "ffmpeg_tools.jellyfin.move"
                ) as move:
                    confirm_and_apply(moves, pending, ".")
                move.assert_called_once_with(
                    "cropped/folder/file1.mkv",
                    str(moves[0][1]),
                )


if __name__ == "__main__":
    unittest.main()
