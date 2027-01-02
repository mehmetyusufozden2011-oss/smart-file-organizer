import argparse
import codecs
import errno
import json
import os
import shutil
import sys
import time
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

try:
    __version__ = version("smart-file-organizer")
except PackageNotFoundError:
    __version__ = "0.2.0"

DEFAULT_CATEGORIES: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico"},
    "Documents": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx", ".md", ".csv"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"},
    "Audio_Video": {".mp3", ".wav", ".flac", ".mp4", ".mkv", ".mov", ".avi"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".sh"},
    "Executables": {".exe", ".msi", ".dmg", ".deb", ".apk"},
}

HISTORY_FILENAME = ".organizer_history.json"

# ASCII stand-ins for decorative symbols that legacy consoles (e.g. cp1254) cannot encode.
_ASCII_FALLBACKS: dict[str, str] = {
    "─": "-",
    "█": "#",
    "░": ".",
    "→": "->",
    "↳": ">",
    "↩": "<",
    "·": "-",
    "µ": "u",
    "—": "-",
    "✓": "+",
    "✖": "x",
    **dict.fromkeys("✦◎▣▤▧▶⌘◆○▪", "*"),
}


def _ascii_fallback(exc: UnicodeError) -> tuple[str, int]:
    if not isinstance(exc, UnicodeEncodeError):
        raise exc
    chars = exc.object[exc.start : exc.end]
    return "".join(_ASCII_FALLBACKS.get(char, "?") for char in chars), exc.end


codecs.register_error("organizer_ascii", _ascii_fallback)


def _make_stream_encodable(stream: object) -> None:
    """Keep the stream's own encoding, but never crash on characters it cannot represent."""
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="organizer_ascii")


class _Theme:
    """Zero-dependency ANSI styling with automatic TTY and NO_COLOR support."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    BRIGHT_CYAN = "\033[96m"
    GREEN = "\033[32m"
    BRIGHT_GREEN = "\033[92m"
    YELLOW = "\033[33m"
    BRIGHT_YELLOW = "\033[93m"
    BLUE = "\033[34m"
    BRIGHT_BLUE = "\033[94m"
    MAGENTA = "\033[35m"
    BRIGHT_MAGENTA = "\033[95m"
    RED = "\033[31m"
    BRIGHT_RED = "\033[91m"
    WHITE = "\033[97m"

    CATEGORY_COLORS: dict[str, str] = {
        "Images": BRIGHT_MAGENTA,
        "Documents": BRIGHT_BLUE,
        "Archives": BRIGHT_YELLOW,
        "Audio_Video": BRIGHT_CYAN,
        "Code": BRIGHT_GREEN,
        "Executables": BRIGHT_RED,
        "Others": DIM,
    }

    CATEGORY_ICONS: dict[str, str] = {
        "Images": "▣",
        "Documents": "▤",
        "Archives": "▧",
        "Audio_Video": "▶",
        "Code": "⌘",
        "Executables": "◆",
        "Others": "○",
    }

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def paint(self, text: str, *codes: str) -> str:
        if not self.enabled or not codes:
            return text
        return f"{''.join(codes)}{text}{self.RESET}"

    def badge(self, label: str, color: str) -> str:
        return self.paint(f"[{label}]", self.BOLD, color)

    def category(self, name: str) -> str:
        color = self.CATEGORY_COLORS.get(name, self.BRIGHT_CYAN)
        icon = self.CATEGORY_ICONS.get(name, "▪")
        return self.paint(f"{icon} {name}", self.BOLD, color)


def _should_use_color(use_color: bool | None = None, stream: object = None) -> bool:
    if use_color is not None:
        return use_color
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    target_stream = sys.stdout if stream is None else stream
    isatty = getattr(target_stream, "isatty", None)
    return bool(isatty and isatty())


def _format_duration(seconds: float) -> str:
    if seconds < 0.001:
        return f"{seconds * 1_000_000:.0f} µs"
    if seconds < 1.0:
        return f"{seconds * 1000:.1f} ms"
    return f"{seconds:.2f} s"


def _render_banner(theme: _Theme, mode: str, target_dir: Path, dry_run: bool) -> str:
    if dry_run:
        mode_tag = theme.badge(f"{mode} · DRY-RUN", theme.BRIGHT_YELLOW)
    elif mode == "UNDO":
        mode_tag = theme.badge("UNDO", theme.BRIGHT_MAGENTA)
    else:
        mode_tag = theme.badge("ORGANIZE", theme.BRIGHT_GREEN)

    title = theme.paint(f"✦ Smart File Organizer v{__version__}", theme.BOLD, theme.BRIGHT_CYAN)
    rule = theme.paint("─" * 58, theme.DIM)
    path_line = f"{theme.paint('Target:', theme.DIM)} {theme.paint(str(target_dir), theme.BOLD)}"
    return f"{title}  {mode_tag}\n{path_line}\n{rule}"


def _render_summary(
    theme: _Theme,
    counts_by_category: Counter[str],
    total: int,
    elapsed: float,
    action_label: str,
    dry_run: bool,
    *,
    include_top_rule: bool = True,
    skipped: int = 0,
) -> str:
    rule = theme.paint("─" * 58, theme.DIM)
    duration_str = theme.paint(_format_duration(elapsed), theme.BOLD, theme.BRIGHT_CYAN)

    if total == 0 and skipped:
        label = theme.paint(f"{action_label}: 0", theme.BOLD)
        return f"{rule}\n{label} · {_render_skipped_count(theme, skipped)} · {duration_str}"

    if total == 0:
        empty_msg = theme.paint("✓ Nothing to process — directory is already tidy.", theme.DIM)
        zero_label = theme.paint(f"{action_label}: 0", theme.BOLD)
        return f"{empty_msg}\n{rule}\n{zero_label} · {duration_str}"

    lines = [rule] if include_top_rule else []
    max_name = max(len(cat) for cat in counts_by_category)
    max_count = max(counts_by_category.values())
    bar_width = 18

    for category, count in sorted(
        counts_by_category.items(), key=lambda pair: (-pair[1], pair[0])
    ):
        filled = max(1, round((count / max_count) * bar_width))
        bar_filled = theme.paint(
            "█" * filled,
            theme.CATEGORY_COLORS.get(category, theme.BRIGHT_CYAN),
        )
        bar_empty = theme.paint("░" * (bar_width - filled), theme.DIM)
        pct = (count / total) * 100
        padded_cat = theme.category(category) + " " * (max_name - len(category))
        count_str = theme.paint(f"{count:>4}", theme.BOLD)
        pct_str = theme.paint(f"({pct:5.1f}%)", theme.DIM)
        lines.append(f"  {padded_cat}  {bar_filled}{bar_empty}  {count_str} {pct_str}")

    lines.append(rule)
    status_color = theme.BRIGHT_YELLOW if dry_run else theme.BRIGHT_GREEN
    status_icon = "◎" if dry_run else "✓"
    summary_text = theme.paint(f"{status_icon} {action_label}: {total}", theme.BOLD, status_color)
    skipped_text = f" · {_render_skipped_count(theme, skipped)}" if skipped else ""
    lines.append(
        f"{summary_text}{skipped_text}  {theme.paint('in', theme.DIM)} {duration_str}"
    )
    return "\n".join(lines)


def _render_skipped_count(theme: _Theme, skipped: int) -> str:
    return theme.paint(f"Skipped: {skipped}", theme.BOLD, theme.BRIGHT_RED)


def _render_skipped_files(theme: _Theme, skipped: list[tuple[str, str]]) -> str:
    mark = theme.paint("✖", theme.BRIGHT_RED)
    return "\n".join(f"  {mark} Skipped: {name} ({reason})" for name, reason in skipped)


def _validate_directory(target_dir: Path) -> None:
    if not target_dir.exists() or not target_dir.is_dir():
        raise ValueError(f"Invalid directory path: {target_dir}")


def _fast_move(src: str | Path, dst: str | Path) -> None:
    """Move a file via os.rename fast-path, falling back to shutil.move across devices."""
    try:
        os.rename(src, dst)
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            shutil.move(str(src), str(dst))
        else:
            raise


def _remove_empty_dirs(folders: set[str]) -> None:
    for folder in folders:
        try:
            os.rmdir(folder)
        except OSError:
            pass


def _scan_dir_names(folder: Path) -> set[str]:
    if not folder.exists():
        return set()
    try:
        with os.scandir(folder) as it:
            return {os.path.normcase(entry.name) for entry in it}
    except OSError:
        return set()


def _resolve_unique_name(filename: str, existing_names: set[str], folder: str) -> str:
    """Reserve a name that is free both in the cache and on disk.

    The disk check also catches names that differ only by case on case-insensitive
    filesystems, where os.rename would fail (Windows) or overwrite the file (macOS).
    """
    stem, suffix = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.normcase(candidate) in existing_names or os.path.lexists(
        os.path.join(folder, candidate)
    ):
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    existing_names.add(os.path.normcase(candidate))
    return candidate


def _append_history(target_dir: Path, transactions: list[dict[str, str]]) -> None:
    history_file = target_dir / HISTORY_FILENAME
    history_data: list[dict[str, object]] = []
    if history_file.exists():
        try:
            loaded = json.loads(history_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history_data = loaded
        except json.JSONDecodeError:
            history_data = []

    history_data.append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "moves": transactions,
        }
    )
    history_file.write_text(json.dumps(history_data, indent=2), encoding="utf-8")


def build_extension_index(categories: dict[str, set[str]]) -> dict[str, str]:
    """Build a flat O(1) extension -> category lookup map."""
    index: dict[str, str] = {}
    for category, extensions in categories.items():
        for ext in extensions:
            normalized = ext.lower()
            if normalized not in index:
                index[normalized] = category
    return index


def load_categories(config_path: Path | None = None) -> dict[str, set[str]]:
    if not config_path:
        return {category: set(exts) for category, exts in DEFAULT_CATEGORIES.items()}

    if not config_path.exists() or not config_path.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    try:
        with config_path.open("r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in config file {config_path}: {exc}") from exc

    if not isinstance(raw_data, dict):
        raise ValueError("Config file must contain a JSON object mapping categories to extensions.")

    categories: dict[str, set[str]] = {}
    for category, exts in raw_data.items():
        if not isinstance(category, str) or not category.strip():
            raise ValueError("Category names must be non-empty strings.")
        clean_category = category.strip()
        if (
            clean_category in {".", ".."}
            or "/" in clean_category
            or "\\" in clean_category
            or Path(clean_category).name != clean_category
        ):
            raise ValueError(f"Invalid category folder name: {category!r}")
        if not isinstance(exts, list) or not all(isinstance(ext, str) for ext in exts):
            raise ValueError(
                f"Extensions for category {clean_category!r} must be a list of strings."
            )

        normalized: set[str] = set()
        for ext in exts:
            cleaned = ext.strip().lower()
            if not cleaned:
                continue
            normalized.add(cleaned if cleaned.startswith(".") else f".{cleaned}")
        categories[clean_category] = normalized

    return categories


def get_category(extension: str, categories: dict[str, set[str]]) -> str:
    ext = extension.lower()
    for category, extensions in categories.items():
        if ext in extensions:
            return category
    return "Others"


def organize_directory(
    target_dir: Path,
    dry_run: bool = False,
    categories: dict[str, set[str]] | None = None,
    include_hidden: bool = False,
    *,
    quiet: bool = False,
    use_color: bool | None = None,
    skipped: list[tuple[str, str]] | None = None,
) -> int:
    """Move files into category folders and return how many were moved.

    Files that cannot be moved (e.g. open in another program) are left in place and
    appended to ``skipped`` as ``(name, reason)`` pairs.
    """
    _validate_directory(target_dir)
    skipped = [] if skipped is None else skipped

    start = time.perf_counter()
    theme = _Theme(_should_use_color(use_color))
    active_categories = categories if categories is not None else DEFAULT_CATEGORIES
    ext_index = build_extension_index(active_categories)

    # Single os.scandir pass avoids redundant stat() calls per entry.
    file_entries: list[os.DirEntry[str]] = []
    with os.scandir(target_dir) as it:
        for entry in it:
            name = entry.name
            if name == HISTORY_FILENAME:
                continue
            if not include_hidden and name.startswith("."):
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            file_entries.append(entry)

    file_entries.sort(key=lambda e: e.name)

    dest_names_cache: dict[str, set[str]] = {}
    created_dirs: set[str] = set()
    transactions: list[dict[str, str]] = []
    counts_by_category: Counter[str] = Counter()
    log_lines: list[str] = []

    arrow = theme.paint("→", theme.DIM)
    dry_prefix = theme.badge("DRY-RUN", theme.BRIGHT_YELLOW)
    move_prefix = theme.paint("↳", theme.BRIGHT_GREEN)

    target_str = str(target_dir)

    try:
        for entry in file_entries:
            name = entry.name
            _, ext = os.path.splitext(name)
            category = ext_index.get(ext.lower(), "Others")

            dest_folder = os.path.join(target_str, category)
            existing_names = dest_names_cache.get(category)
            if existing_names is None:
                existing_names = _scan_dir_names(Path(dest_folder))
                dest_names_cache[category] = existing_names

            dest_name = _resolve_unique_name(name, existing_names, dest_folder)
            dest_rel = f"{category}/{dest_name}"
            renamed_note = (
                f" {theme.paint('(renamed)', theme.DIM)}" if dest_name != name else ""
            )

            if not dry_run:
                try:
                    if not os.path.isdir(dest_folder):
                        os.mkdir(dest_folder)
                        created_dirs.add(dest_folder)
                    _fast_move(entry.path, os.path.join(dest_folder, dest_name))
                except OSError as exc:
                    existing_names.discard(os.path.normcase(dest_name))
                    skipped.append((name, exc.strerror or str(exc)))
                    continue
                transactions.append({"original": name, "moved_to": dest_rel})

            counts_by_category[category] += 1
            if not quiet:
                styled_dest = f"{theme.category(category)}{theme.paint('/', theme.DIM)}{dest_name}"
                prefix = dry_prefix if dry_run else move_prefix
                log_lines.append(f"  {prefix} {name} {arrow} {styled_dest}{renamed_note}")
    finally:
        # Record completed moves even if the run is interrupted, so --undo can revert them.
        if transactions:
            _append_history(target_dir, transactions)

    if skipped:
        _remove_empty_dirs(created_dirs)
        log_lines.append(_render_skipped_files(theme, skipped))

    elapsed = time.perf_counter() - start
    moved_count = counts_by_category.total()

    output_parts = [_render_banner(theme, "ORGANIZE", target_dir, dry_run)]
    if log_lines:
        output_parts.append("\n".join(log_lines))
    action_label = "Would process" if dry_run else "Organized files"
    output_parts.append(
        _render_summary(
            theme,
            counts_by_category,
            moved_count,
            elapsed,
            action_label,
            dry_run,
            include_top_rule=bool(log_lines),
            skipped=len(skipped),
        )
    )
    print("\n".join(output_parts))

    return moved_count


def undo_last_operation(
    target_dir: Path,
    dry_run: bool = False,
    *,
    quiet: bool = False,
    use_color: bool | None = None,
    skipped: list[tuple[str, str]] | None = None,
) -> int:
    """Revert the latest batch and return how many files were restored.

    Files that cannot be moved (e.g. open in another program) are left in place and
    appended to ``skipped`` as ``(name, reason)`` pairs.
    """
    _validate_directory(target_dir)
    skipped = [] if skipped is None else skipped

    start = time.perf_counter()
    theme = _Theme(_should_use_color(use_color))
    history_file = target_dir / HISTORY_FILENAME

    if not history_file.exists():
        print(
            f"{_render_banner(theme, 'UNDO', target_dir, dry_run)}\n"
            f"{theme.paint('No history log found to undo.', theme.DIM)}"
        )
        return 0

    try:
        history_data = json.loads(history_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Corrupted history log at {history_file}: {exc}") from exc

    if not isinstance(history_data, list) or not history_data:
        print(
            f"{_render_banner(theme, 'UNDO', target_dir, dry_run)}\n"
            f"{theme.paint('History log is empty.', theme.DIM)}"
        )
        return 0

    last_batch = history_data[-1] if dry_run else history_data.pop()
    if not isinstance(last_batch, dict):
        raise ValueError(f"Invalid history entry in {history_file}.")

    moves = last_batch.get("moves", [])
    if not isinstance(moves, list):
        raise ValueError(f"Invalid moves list in {history_file}.")

    target_str = str(target_dir)
    dir_names_cache: dict[str, set[str]] = {}
    ensured_parents: set[str] = {target_str}
    touched_parents: set[str] = set()
    counts_by_category: Counter[str] = Counter()
    log_lines: list[str] = []
    restored_count = 0
    failed_moves: list[dict[str, str]] = []

    arrow = theme.paint("→", theme.DIM)
    dry_prefix = theme.badge("DRY-RUN", theme.BRIGHT_YELLOW)
    undo_prefix = theme.paint("↩", theme.BRIGHT_MAGENTA)

    for record in reversed(moves):
        if not isinstance(record, dict) or "moved_to" not in record or "original" not in record:
            continue

        moved_to = record["moved_to"]
        original = record["original"]
        current_path = os.path.join(target_str, moved_to)
        if dry_run and not os.path.exists(current_path):
            continue

        original_full = os.path.join(target_str, original)
        restore_parent, original_name = os.path.split(original_full)
        existing_names = dir_names_cache.get(restore_parent)
        if existing_names is None:
            existing_names = _scan_dir_names(Path(restore_parent))
            dir_names_cache[restore_parent] = existing_names

        restore_name = _resolve_unique_name(original_name, existing_names, restore_parent)
        restore_path = os.path.join(restore_parent, restore_name)

        if not dry_run:
            if not os.path.lexists(current_path):
                existing_names.discard(os.path.normcase(restore_name))
                continue
            try:
                if restore_parent not in ensured_parents:
                    os.makedirs(restore_parent, exist_ok=True)
                    ensured_parents.add(restore_parent)
                _fast_move(current_path, restore_path)
            except OSError as exc:
                existing_names.discard(os.path.normcase(restore_name))
                skipped.append((moved_to, exc.strerror or str(exc)))
                failed_moves.append(record)
                continue
            current_parent = os.path.dirname(current_path)
            if current_parent != target_str:
                touched_parents.add(current_parent)

        current_parent_name = os.path.basename(os.path.dirname(current_path))
        source_category = (
            current_parent_name if os.path.dirname(current_path) != target_str else "Root"
        )
        counts_by_category[source_category] += 1

        if not quiet:
            restore_rel = (
                restore_name
                if restore_parent == target_str
                else os.path.relpath(restore_path, target_str)
            )
            renamed_note = (
                f" {theme.paint('(renamed)', theme.DIM)}"
                if restore_name != original_name
                else ""
            )
            if dry_run:
                log_lines.append(
                    f"  {dry_prefix} Restore: {moved_to} {arrow} {restore_rel}{renamed_note}"
                )
            else:
                log_lines.append(
                    f"  {undo_prefix} Restored: {moved_to} {arrow} {restore_rel}{renamed_note}"
                )

        restored_count += 1

    if not dry_run:
        # Clean each touched category directory once in O(C) instead of scanning per file.
        _remove_empty_dirs(touched_parents)

        if failed_moves:
            # Keep what could not be restored so a later --undo can retry it.
            history_data.append({**last_batch, "moves": failed_moves[::-1]})

        if history_data:
            history_file.write_text(json.dumps(history_data, indent=2), encoding="utf-8")
        else:
            history_file.unlink()

    if skipped:
        log_lines.append(_render_skipped_files(theme, skipped))

    elapsed = time.perf_counter() - start
    output_parts = [_render_banner(theme, "UNDO", target_dir, dry_run)]
    if log_lines:
        output_parts.append("\n".join(log_lines))
    action_label = "Would restore" if dry_run else "Restored files"
    output_parts.append(
        _render_summary(
            theme,
            counts_by_category,
            restored_count,
            elapsed,
            action_label,
            dry_run,
            include_top_rule=bool(log_lines),
            skipped=len(skipped),
        )
    )
    print("\n".join(output_parts))

    return restored_count


def build_parser() -> argparse.ArgumentParser:
    examples = (
        "Examples:\n"
        "  smart-organize ~/Downloads --dry-run\n"
        "  smart-organize ~/Downloads\n"
        "  smart-organize ~/Downloads --undo\n"
        "  smart-organize ~/Downloads --config categories.json --quiet"
    )
    parser = argparse.ArgumentParser(
        prog="smart-organize",
        description="Organize cluttered directories by file type with rollback support.",
        epilog=examples,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", help="Target directory path to organize")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview file movements (or undo operations) without modifying disk",
    )
    parser.add_argument(
        "--undo",
        action="store_true",
        help="Revert the most recent organization batch in the target directory",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to a custom JSON category mapping file",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden dotfiles (the organizer history file is always skipped)",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help=(
            "Suppress per-file logs and display only the summary report "
            "(faster for large folders)"
        ),
    )
    color_group = parser.add_mutually_exclusive_group()
    color_group.add_argument(
        "--color",
        dest="use_color",
        action="store_const",
        const=True,
        default=None,
        help="Force ANSI colored output",
    )
    color_group.add_argument(
        "--no-color",
        dest="use_color",
        action="store_const",
        const=False,
        help="Disable ANSI colored output",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _make_stream_encodable(sys.stdout)
    _make_stream_encodable(sys.stderr)

    parser = build_parser()
    args = parser.parse_args(argv)
    target = Path(args.path)
    skipped: list[tuple[str, str]] = []

    try:
        if args.undo:
            undo_last_operation(
                target,
                dry_run=args.dry_run,
                quiet=args.quiet,
                use_color=args.use_color,
                skipped=skipped,
            )
        else:
            categories = load_categories(args.config)
            organize_directory(
                target,
                dry_run=args.dry_run,
                categories=categories,
                include_hidden=args.include_hidden,
                quiet=args.quiet,
                use_color=args.use_color,
                skipped=skipped,
            )
    except (ValueError, FileNotFoundError, OSError) as exc:
        theme = _Theme(_should_use_color(args.use_color, stream=sys.stderr))
        prefix = theme.paint("✖ Error:", theme.BOLD, theme.BRIGHT_RED)
        print(f"{prefix} {exc}", file=sys.stderr)
        return 1

    return 1 if skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())