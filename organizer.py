import argparse
import shutil
from pathlib import Path

FILE_CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"},
    "Documents": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx", ".md"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Audio_Video": {".mp3", ".wav", ".mp4", ".mkv", ".mov"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml"},
}


def get_category(extension: str) -> str:
    ext = extension.lower()
    for category, extensions in FILE_CATEGORIES.items():
        if ext in extensions:
            return category
    return "Others"


def organize_directory(target_dir: Path, dry_run: bool = False) -> int:
    if not target_dir.exists() or not target_dir.is_dir():
        raise ValueError(f"Geçersiz klasör yolu: {target_dir}")

    moved_count = 0
    for item in target_dir.iterdir():
        if item.is_file() and not item.name.startswith("."):
            category = get_category(item.suffix)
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