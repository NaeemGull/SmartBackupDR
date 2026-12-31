import hashlib
import zipfile
from pathlib import Path
from datetime import datetime


def create_backup(source_path, backup_folder):

    source = Path(source_path).resolve()
    destination = Path(backup_folder).resolve()

    if not source.exists() or not source.is_dir():
        raise ValueError("Source folder does not exist.")

    if source == destination or source in destination.parents:
        raise ValueError(
            "Backup storage cannot be inside the source folder."
        )

    destination.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_name = f"backup_{timestamp}.zip"
    backup_file = destination / backup_name

    try:
        with zipfile.ZipFile(
            backup_file, "w", zipfile.ZIP_DEFLATED
        ) as zipf:

            for file in source.rglob("*"):
                if file.is_symlink():
                    continue

                if file.is_file():
                    zipf.write(
                        file,
                        file.relative_to(source)
                    )

        if backup_file.stat().st_size == 0:
            raise ValueError("Backup archive is empty.")

        return backup_file

    except Exception:
        if backup_file.exists():
            backup_file.unlink()
        raise



def calculate_checksum(file_path):
    """Return SHA256 hex digest of a file."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()