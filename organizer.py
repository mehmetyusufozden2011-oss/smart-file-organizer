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
                # Aynı isimde dosya varsa üzerine yazmamak için numara ekle
                counter = 1
                while dest_path.exists():
                    dest_path = dest_folder / f"{item.stem}_{counter}{item.suffix}"
                    counter += 1
                shutil.move(str(item), str(dest_path))
                print(f"Taşındı: {item.name} -> {dest_path.relative_to(target_dir)}")
            moved_count += 1

    return moved_count


def main():
    parser = argparse.ArgumentParser(
        description="Dağınık klasörlerdeki dosyaları türlerine göre alt klasörlere ayırır."
    )
    parser.add_argument("path", help="Düzenlenecek klasörün yolu")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Dosyaları taşımadan önce ne yapılacağını simüle eder",
    )
    args = parser.parse_args()

    count = organize_directory(Path(args.path), dry_run=args.dry_run)
    print(f"\nİşlem tamamlandı. Toplam etkilenen dosya: {count}")


if __name__ == "__main__":
    main()