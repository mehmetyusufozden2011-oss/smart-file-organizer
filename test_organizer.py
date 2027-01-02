import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import organizer


def lock_files(monkeypatch: pytest.MonkeyPatch, *locked: str) -> None:
    """Make os.rename fail for the given file names, like a file open in another program."""
    real_rename = os.rename

    def rename(src: str, dst: str) -> None:
        if os.path.basename(src) in locked:
            raise PermissionError(errno.EACCES, "File is in use")
        real_rename(src, dst)

    monkeypatch.setattr(organizer.os, "rename", rename)


class TestGetCategoryAndIndex:
    def test_known_extensions_case_insensitive(self) -> None:
        assert organizer.get_category(".jpg", organizer.DEFAULT_CATEGORIES) == "Images"
        assert organizer.get_category(".PNG", organizer.DEFAULT_CATEGORIES) == "Images"
        assert organizer.get_category(".PDF", organizer.DEFAULT_CATEGORIES) == "Documents"
        assert organizer.get_category(".Py", organizer.DEFAULT_CATEGORIES) == "Code"
        assert organizer.get_category(".gz", organizer.DEFAULT_CATEGORIES) == "Archives"
        assert organizer.get_category(".mp4", organizer.DEFAULT_CATEGORIES) == "Audio_Video"
        assert organizer.get_category(".deb", organizer.DEFAULT_CATEGORIES) == "Executables"

    def test_unknown_and_empty_extension_defaults_to_others(self) -> None:
        assert organizer.get_category(".xyz", organizer.DEFAULT_CATEGORIES) == "Others"
        assert organizer.get_category("", organizer.DEFAULT_CATEGORIES) == "Others"

    def test_build_extension_index_preserves_first_category(self) -> None:
        index = organizer.build_extension_index(
            {
                "First": {".TXT", ".md"},
                "Second": {".txt", ".rst"},
            }
        )
        assert index == {".txt": "First", ".md": "First", ".rst": "Second"}


class TestLoadCategories:
    def test_default_categories_returns_copy(self) -> None:
        loaded = organizer.load_categories(None)
        assert loaded == organizer.DEFAULT_CATEGORIES
        loaded["Images"].add(".avif")
        assert ".avif" not in organizer.DEFAULT_CATEGORIES["Images"]

    def test_custom_config_normalizes_extensions(self, tmp_path: Path) -> None:
        config_file = tmp_path / "categories.json"
        config_file.write_text(
            json.dumps(
                {
                    "Design": ["PSD", ".AI", " .figma ", ""],
                    "Data": ["parquet", ".SQL"],
                }
            ),
            encoding="utf-8",
        )

        loaded = organizer.load_categories(config_file)
        assert loaded == {
            "Design": {".psd", ".ai", ".figma"},
            "Data": {".parquet", ".sql"},
        }

    def test_missing_config_raises_file_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            organizer.load_categories(tmp_path / "missing.json")

    def test_invalid_json_raises_value_error(self, tmp_path: Path) -> None:
        config_file = tmp_path / "broken.json"
        config_file.write_text("{not valid json", encoding="utf-8")

        with pytest.raises(ValueError, match="Invalid JSON"):
            organizer.load_categories(config_file)

    @pytest.mark.parametrize(
        "payload",
        [
            ["not", "a", "dict"],
            {"": [".txt"]},
            {"../escape": [".txt"]},
            {"nested/dir": [".txt"]},
            {"Docs": ".txt"},
            {"Docs": [123]},
        ],
    )
    def test_invalid_config_schema_raises_value_error(
        self, tmp_path: Path, payload: object
    ) -> None:
        config_file = tmp_path / "invalid.json"
        config_file.write_text(json.dumps(payload), encoding="utf-8")

        with pytest.raises(ValueError):
            organizer.load_categories(config_file)


class TestOrganizeDirectory:
    def test_organizes_files_and_writes_history(self, tmp_path: Path) -> None:
        (tmp_path / "photo.JPG").write_text("img", encoding="utf-8")
        (tmp_path / "notes.md").write_text("doc", encoding="utf-8")
        (tmp_path / "app.py").write_text("code", encoding="utf-8")
        (tmp_path / "archive.tar.gz").write_text("zip", encoding="utf-8")
        (tmp_path / "mystery.unknown").write_text("other", encoding="utf-8")
        (tmp_path / ".hidden").write_text("secret", encoding="utf-8")
        existing_dir = tmp_path / "ExistingSubdir"
        existing_dir.mkdir()
        (existing_dir / "stay.txt").write_text("keep", encoding="utf-8")

        count = organizer.organize_directory(tmp_path)

        assert count == 5
        assert (tmp_path / "Images" / "photo.JPG").read_text(encoding="utf-8") == "img"
        assert (tmp_path / "Documents" / "notes.md").read_text(encoding="utf-8") == "doc"
        assert (tmp_path / "Code" / "app.py").read_text(encoding="utf-8") == "code"
        assert (tmp_path / "Archives" / "archive.tar.gz").read_text(encoding="utf-8") == "zip"
        assert (tmp_path / "Others" / "mystery.unknown").read_text(encoding="utf-8") == "other"
        assert (tmp_path / ".hidden").exists()
        assert (existing_dir / "stay.txt").exists()

        history_file = tmp_path / organizer.HISTORY_FILENAME
        assert history_file.exists()
        history = json.loads(history_file.read_text(encoding="utf-8"))
        assert len(history) == 1
        assert len(history[0]["moves"]) == 5

    def test_dry_run_does_not_modify_disk_and_previews_collisions(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        images_dir = tmp_path / "Images"
        images_dir.mkdir()
        (images_dir / "photo.jpg").write_text("existing", encoding="utf-8")
        (tmp_path / "photo.jpg").write_text("new", encoding="utf-8")

        count = organizer.organize_directory(tmp_path, dry_run=True, use_color=False)

        assert count == 1
        assert (tmp_path / "photo.jpg").exists()
        assert not (images_dir / "photo_1.jpg").exists()
        assert not (tmp_path / organizer.HISTORY_FILENAME).exists()
        output = capsys.readouterr().out
        assert "[DRY-RUN]" in output
        assert "photo.jpg → ▣ Images/photo_1.jpg (renamed)" in output
        assert "Would process: 1" in output

    def test_collision_handling_increments_suffix(self, tmp_path: Path) -> None:
        images_dir = tmp_path / "Images"
        images_dir.mkdir()
        (images_dir / "pic.png").write_text("v0", encoding="utf-8")
        (images_dir / "pic_1.png").write_text("v1", encoding="utf-8")
        (tmp_path / "pic.png").write_text("v2", encoding="utf-8")

        count = organizer.organize_directory(tmp_path)

        assert count == 1
        assert (images_dir / "pic.png").read_text(encoding="utf-8") == "v0"
        assert (images_dir / "pic_1.png").read_text(encoding="utf-8") == "v1"
        assert (images_dir / "pic_2.png").read_text(encoding="utf-8") == "v2"

    def test_include_hidden_moves_dotfiles_but_never_history(self, tmp_path: Path) -> None:
        (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
        (tmp_path / organizer.HISTORY_FILENAME).write_text("[]", encoding="utf-8")

        count = organizer.organize_directory(tmp_path, include_hidden=True)

        assert count == 1
        assert (tmp_path / "Others" / ".env").exists()
        assert (tmp_path / organizer.HISTORY_FILENAME).exists()

    def test_skips_symlinks(self, tmp_path: Path) -> None:
        target = tmp_path / "sub" / "real.txt"
        target.parent.mkdir()
        target.write_text("hello", encoding="utf-8")
        link = tmp_path / "link.txt"
        link.symlink_to(target)

        count = organizer.organize_directory(tmp_path)

        assert count == 0
        assert link.is_symlink()

    def test_empty_directory_prints_tidy_message(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        count = organizer.organize_directory(tmp_path, use_color=False)
        assert count == 0
        output = capsys.readouterr().out
        assert "directory is already tidy" in output
        assert "Organized files: 0" in output

    def test_empty_categories_dict_sends_all_to_others(self, tmp_path: Path) -> None:
        (tmp_path / "photo.jpg").write_text("img", encoding="utf-8")

        count = organizer.organize_directory(tmp_path, categories={})

        assert count == 1
        assert (tmp_path / "Others" / "photo.jpg").exists()

    def test_recovers_from_corrupted_history_when_organizing(self, tmp_path: Path) -> None:
        (tmp_path / organizer.HISTORY_FILENAME).write_text("{corrupt", encoding="utf-8")
        (tmp_path / "report.pdf").write_text("pdf", encoding="utf-8")

        count = organizer.organize_directory(tmp_path)

        assert count == 1
        history = json.loads(
            (tmp_path / organizer.HISTORY_FILENAME).read_text(encoding="utf-8")
        )
        assert len(history) == 1

    def test_invalid_directory_raises_value_error(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="Invalid directory path"):
            organizer.organize_directory(tmp_path / "does_not_exist")

        file_path = tmp_path / "not_a_dir.txt"
        file_path.write_text("hi", encoding="utf-8")
        with pytest.raises(ValueError, match="Invalid directory path"):
            organizer.organize_directory(file_path)

    def test_fast_move_falls_back_on_exdev(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        src = tmp_path / "src.txt"
        dst = tmp_path / "dst.txt"
        src.write_text("payload", encoding="utf-8")

        def raise_exdev(_src: object, _dst: object) -> None:
            raise OSError(errno.EXDEV, "Invalid cross-device link")

        monkeypatch.setattr(organizer.os, "rename", raise_exdev)
        organizer._fast_move(src, dst)

        assert not src.exists()
        assert dst.read_text(encoding="utf-8") == "payload"

    def test_bulk_organize_and_undo_roundtrip(self, tmp_path: Path) -> None:
        exts = [".jpg", ".pdf", ".py", ".zip", ".mp3"]
        total_files = 500
        for idx in range(total_files):
            ext = exts[idx % len(exts)]
            (tmp_path / f"file_{idx:04d}{ext}").write_bytes(b"x")

        assert organizer.organize_directory(tmp_path, quiet=True, use_color=False) == total_files
        assert organizer.undo_last_operation(tmp_path, quiet=True, use_color=False) == total_files
        assert len(list(tmp_path.iterdir())) == total_files

    def test_locked_file_is_skipped_and_the_rest_can_be_undone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        for name in ("a.txt", "b.pdf", "c.zip", "locked.mp3"):
            (tmp_path / name).write_text(name, encoding="utf-8")
        skipped: list[tuple[str, str]] = []

        with monkeypatch.context() as patch:
            lock_files(patch, "b.pdf", "locked.mp3")
            moved = organizer.organize_directory(tmp_path, quiet=True, skipped=skipped)

        assert moved == 2
        assert skipped == [("b.pdf", "File is in use"), ("locked.mp3", "File is in use")]
        assert "Skipped: b.pdf (File is in use)" in capsys.readouterr().out
        assert (tmp_path / "b.pdf").exists()
        assert (tmp_path / "Archives" / "c.zip").exists()
        assert not (tmp_path / "Audio_Video").exists()

        assert organizer.undo_last_operation(tmp_path) == 2
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "a.txt",
            "b.pdf",
            "c.zip",
            "locked.mp3",
        ]

    def test_interrupted_run_still_records_completed_moves(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "a.txt").write_text("a", encoding="utf-8")
        (tmp_path / "b.txt").write_text("b", encoding="utf-8")
        real_move = organizer._fast_move

        def interrupt_on_b(src: str, dst: str) -> None:
            if os.path.basename(src) == "b.txt":
                raise KeyboardInterrupt
            real_move(src, dst)

        with monkeypatch.context() as patch:
            patch.setattr(organizer, "_fast_move", interrupt_on_b)
            with pytest.raises(KeyboardInterrupt):
                organizer.organize_directory(tmp_path)

        assert organizer.undo_last_operation(tmp_path) == 1
        assert (tmp_path / "a.txt").exists()

    def test_names_differing_only_by_case_never_overwrite(self, tmp_path: Path) -> None:
        images_dir = tmp_path / "Images"
        images_dir.mkdir()
        (images_dir / "Photo.JPG").write_text("old", encoding="utf-8")
        (tmp_path / "photo.jpg").write_text("new", encoding="utf-8")
        skipped: list[tuple[str, str]] = []

        assert organizer.organize_directory(tmp_path, skipped=skipped) == 1

        assert skipped == []
        assert sorted(p.read_text(encoding="utf-8") for p in images_dir.iterdir()) == [
            "new",
            "old",
        ]


class TestUndoLastOperation:
    def test_undo_keeps_locked_files_in_history_for_retry(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "a.txt").write_text("a", encoding="utf-8")
        (tmp_path / "b.txt").write_text("b", encoding="utf-8")
        organizer.organize_directory(tmp_path)
        skipped: list[tuple[str, str]] = []

        with monkeypatch.context() as patch:
            lock_files(patch, "b.txt")
            assert organizer.undo_last_operation(tmp_path, skipped=skipped) == 1
        assert skipped == [("Documents/b.txt", "File is in use")]
        assert (tmp_path / "a.txt").exists()

        assert organizer.undo_last_operation(tmp_path) == 1
        assert (tmp_path / "b.txt").exists()
        assert not (tmp_path / organizer.HISTORY_FILENAME).exists()

    def test_undo_restores_files_and_cleans_empty_dirs(self, tmp_path: Path) -> None:
        (tmp_path / "a.jpg").write_text("img", encoding="utf-8")
        (tmp_path / "b.txt").write_text("doc", encoding="utf-8")
        organizer.organize_directory(tmp_path)

        restored = organizer.undo_last_operation(tmp_path)

        assert restored == 2
        assert (tmp_path / "a.jpg").read_text(encoding="utf-8") == "img"
        assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "doc"
        assert not (tmp_path / "Images").exists()
        assert not (tmp_path / "Documents").exists()
        assert not (tmp_path / organizer.HISTORY_FILENAME).exists()

    def test_undo_preserves_non_empty_category_dir(self, tmp_path: Path) -> None:
        images_dir = tmp_path / "Images"
        images_dir.mkdir()
        (images_dir / "keep.jpg").write_text("stay", encoding="utf-8")
        (tmp_path / "move.jpg").write_text("move", encoding="utf-8")

        organizer.organize_directory(tmp_path)
        restored = organizer.undo_last_operation(tmp_path)

        assert restored == 1
        assert (tmp_path / "move.jpg").exists()
        assert (images_dir / "keep.jpg").exists()

    def test_multi_batch_undo_is_lifo(self, tmp_path: Path) -> None:
        (tmp_path / "first.txt").write_text("1", encoding="utf-8")
        organizer.organize_directory(tmp_path)

        (tmp_path / "second.py").write_text("2", encoding="utf-8")
        organizer.organize_directory(tmp_path)

        assert organizer.undo_last_operation(tmp_path) == 1
        assert (tmp_path / "second.py").exists()
        assert (tmp_path / "Documents" / "first.txt").exists()
        assert (tmp_path / organizer.HISTORY_FILENAME).exists()

        assert organizer.undo_last_operation(tmp_path) == 1
        assert (tmp_path / "first.txt").exists()
        assert not (tmp_path / organizer.HISTORY_FILENAME).exists()

    def test_undo_dry_run_does_not_modify_files_or_history(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "song.mp3").write_text("audio", encoding="utf-8")
        organizer.organize_directory(tmp_path, quiet=True, use_color=False)
        capsys.readouterr()

        restored = organizer.undo_last_operation(tmp_path, dry_run=True, use_color=False)

        assert restored == 1
        assert (tmp_path / "Audio_Video" / "song.mp3").exists()
        assert not (tmp_path / "song.mp3").exists()
        assert (tmp_path / organizer.HISTORY_FILENAME).exists()
        output = capsys.readouterr().out
        assert "[DRY-RUN] Restore: Audio_Video/song.mp3 → song.mp3" in output
        assert "Would restore: 1" in output

    def test_undo_avoids_overwriting_existing_file_at_original_path(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "notes.txt").write_text("old", encoding="utf-8")
        organizer.organize_directory(tmp_path)
        (tmp_path / "notes.txt").write_text("new", encoding="utf-8")

        restored = organizer.undo_last_operation(tmp_path)

        assert restored == 1
        assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "new"
        assert (tmp_path / "notes_1.txt").read_text(encoding="utf-8") == "old"

    def test_undo_missing_empty_corrupted_and_invalid_dir(self, tmp_path: Path) -> None:
        assert organizer.undo_last_operation(tmp_path) == 0

        history_file = tmp_path / organizer.HISTORY_FILENAME
        history_file.write_text("[]", encoding="utf-8")
        assert organizer.undo_last_operation(tmp_path) == 0

        history_file.write_text("{corrupt", encoding="utf-8")
        with pytest.raises(ValueError, match="Corrupted history log"):
            organizer.undo_last_operation(tmp_path)

        with pytest.raises(ValueError, match="Invalid directory path"):
            organizer.undo_last_operation(tmp_path / "missing_dir")


class TestCLIAndStyling:
    def test_cli_organize_and_undo_flow(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "script.py").write_text("print(1)", encoding="utf-8")

        assert organizer.main([str(tmp_path), "--dry-run", "--no-color"]) == 0
        assert (tmp_path / "script.py").exists()

        assert organizer.main([str(tmp_path), "--no-color"]) == 0
        assert (tmp_path / "Code" / "script.py").exists()

        assert organizer.main([str(tmp_path), "--undo", "--dry-run", "--no-color"]) == 0
        assert (tmp_path / "Code" / "script.py").exists()

        capsys.readouterr()
        assert organizer.main([str(tmp_path), "--undo", "--no-color"]) == 0
        assert (tmp_path / "script.py").exists()
        assert "Restored files: 1" in capsys.readouterr().out

    def test_cli_quiet_mode_suppresses_per_file_lines(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "photo.png").write_text("img", encoding="utf-8")
        (tmp_path / "doc.pdf").write_text("pdf", encoding="utf-8")

        assert organizer.main([str(tmp_path), "--quiet", "--no-color"]) == 0
        output = capsys.readouterr().out
        assert "photo.png →" not in output
        assert "doc.pdf →" not in output
        assert "Organized files: 2" in output
        assert "Images" in output
        assert "Documents" in output

    def test_cli_color_and_no_color_flags_and_env(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (tmp_path / "sample.py").write_text("x = 1", encoding="utf-8")

        assert organizer.main([str(tmp_path), "--dry-run", "--color"]) == 0
        colored_out = capsys.readouterr().out
        assert "\033[" in colored_out

        assert organizer.main([str(tmp_path), "--dry-run", "--no-color"]) == 0
        plain_out = capsys.readouterr().out
        assert "\033[" not in plain_out

        monkeypatch.setenv("NO_COLOR", "1")
        monkeypatch.setenv("FORCE_COLOR", "1")
        assert organizer._should_use_color(None) is False

    def test_cli_with_custom_config_and_include_hidden(self, tmp_path: Path) -> None:
        config_file = tmp_path / "custom.json"
        config_file.write_text(json.dumps({"Logs": ["log"]}), encoding="utf-8")
        work_dir = tmp_path / "target"
        work_dir.mkdir()
        (work_dir / "app.log").write_text("ok", encoding="utf-8")
        (work_dir / ".secret.log").write_text("hidden", encoding="utf-8")

        assert (
            organizer.main(
                [str(work_dir), "--config", str(config_file), "--include-hidden"]
            )
            == 0
        )
        assert (work_dir / "Logs" / "app.log").exists()
        assert (work_dir / "Logs" / ".secret.log").exists()

    def test_cli_returns_nonzero_on_errors(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        exit_code = organizer.main([str(tmp_path / "nope"), "--no-color"])
        assert exit_code == 1
        assert "Error: Invalid directory path" in capsys.readouterr().err

        exit_code = organizer.main(
            [str(tmp_path), "--config", str(tmp_path / "missing.json"), "--no-color"]
        )
        assert exit_code == 1
        assert "Error: Config file not found" in capsys.readouterr().err

    def test_cli_returns_nonzero_when_files_are_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "a.txt").write_text("a", encoding="utf-8")
        lock_files(monkeypatch, "a.txt")
        assert organizer.main([str(tmp_path)]) == 1

    def test_cli_output_survives_legacy_console_encoding(self, tmp_path: Path) -> None:
        (tmp_path / "ışık 🎉.txt").write_text("a", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, organizer.__file__, str(tmp_path)],
            capture_output=True,
            env={**os.environ, "PYTHONIOENCODING": "cp1254"},
        )
        output = result.stdout.decode("cp1254")

        assert result.returncode == 0, result.stderr
        assert "> ışık ?.txt -> * Documents/ışık ?.txt" in output
        assert "+ Organized files: 1" in output

    def test_cli_version_flag(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            organizer.main(["--version"])
        assert exc_info.value.code == 0
        assert f"smart-organize {organizer.__version__}" in capsys.readouterr().out
