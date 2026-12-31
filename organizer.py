import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, Set

DEFAULT_CATEGORIES: Dict[str, Set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico"},
    "Documents": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx", ".md", ".csv"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"},
    "Audio_Video": {".mp3", ".wav", ".flac", ".mp4", ".mkv", ".mov", ".avi"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".sh"},
    "Executables": {".exe", ".msi", ".dmg", ".deb", ".apk"},
}

HISTORY_FILENAME = ".organizer_history.json"


def load_categories(config_path: Path | None = None) -> Dict[str, Set[str]]:
    if not config_path:
        return DEFAULT_CATEGORIES

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as f:
        raw_data = json.load(f)

    return {
        category: {ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in exts}
        for category, exts in raw_data.items()
    }


def get_category(extension: str, categories: Dict[str, Set[str]]) -> str:
    ext = extension.lower()
    for category, extensions in categories.items():
        if ext in extensions:
            return category
    return "Others"


def organize_directory(
    target_dir: Path,
    dry_run: bool = False,
    categories: Dict[str, Set[str]] | None = None,
) -> int:
    if not target_dir.exists() or not target_dir.is_dir():
        raise ValueError(f"Invalid directory path: {target_dir}")

    active_categories = categories or DEFAULT_CATEGORIES
    transactions = []
    moved_count = 0

    for item in sorted(target_dir.iterdir()):
        if item.is_file() and not item.name.startswith("."):
            category = get_category(item.suffix, active_categories)
            dest_folder = target_dir / category
            dest_path = dest_folder / item.name

            if dry_run:
                print(f"[DRY-RUN] {item.name} -> {category}/")
            else:
                dest_folder.mkdir(exist_ok=True)
                counter = 1
                while dest_path.exists():
                    dest_path = dest_folder / f"{item.stem}_{counter}{item.suffix}"
                    counter += 1

                shutil.move(str(item), str(dest_path))
                transactions.append(
                    {
                        "original": str(item.relative_to(target_dir)),
                        "moved_to": str(dest_path.relative_to(target_dir)),
                    }
                )
                print(f"Moved: {item.name} -> {dest_path.relative_to(target_dir)}")
            moved_count += 1

    if transactions and not dry_run:
        history_file = target_dir / HISTORY_FILENAME
        history_data = []
        if history_file.exists():
            try:
                history_data = json.loads(history_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                history_data = []

        history_data.append(
            {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "moves": transactions,
            }
        )
        history_file.write_text(json.dumps(history_data, indent=2), encoding="utf-8")

    return moved_count


def undo_last_operation(target_dir: Path) -> int:
    history_file = target_dir / HISTORY_FILENAME
    if not history_file.exists():
        print("No history log found to undo.")
        return 0

    history_data = json.loads(history_file.read_text(encoding="utf-8"))
    if not history_data:
        print("History log is empty.")
        return 0

    last_batch = history_data.pop()
    restored_count = 0

    for record in reversed(last_batch.get("moves", [])):
        current_path = target_dir / record["moved_to"]
        original_path = target_dir / record["original"]

        if current_path.exists():
            shutil.move(str(current_path), str(original_path))
            print(f"Restored: {record['moved_to']} -> {record['original']}")
            restored_count += 1

            parent_dir = current_path.parent
            if parent_dir != target_dir and not any(parent_dir.iterdir()):
                parent_dir.rmdir()

    if history_data:
        history_file.write_text(json.dumps(history_data, indent=2), encoding="utf-8")
    else:
        history_file.unlink()

    return restored_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Organize cluttered directories by file type with rollback support."
    )
    parser.add_argument("path", help="Target directory path to organize")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview file movements without modifying disk",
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
    args = parser.parse_args()
    target = Path(args.path)

    if args.undo:
        restored = undo_last_operation(target)
        print(f"\nUndo complete. Restored files: {restored}")
    else:
        categories = load_categories(args.config)
        count = organize_directory(target, dry_run=args.dry_run, categories=categories)
        print(f"\nDone. Total files processed: {count}")


if __name__ == "__main__":
    main()