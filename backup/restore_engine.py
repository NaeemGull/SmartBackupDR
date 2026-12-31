
import zipfile
from pathlib import Path
from datetime import datetime


def restore_backup(backup_file, restore_base):

    archive = Path(backup_file).resolve()
    base = Path(restore_base).resolve()

    if not archive.is_file():
        raise FileNotFoundError("Backup file not found.")

    if not zipfile.is_zipfile(archive):
        raise ValueError("Invalid backup archive.")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    destination = base / f"restore_{timestamp}"

    destination.mkdir(parents=True, exist_ok=False)

    try:
        with zipfile.ZipFile(archive, "r") as zipf:

            for member in zipf.infolist():
                target = (destination / member.filename).resolve()

                if not target.is_relative_to(destination):
                    raise ValueError(
                        "Unsafe file path detected in backup."
                    )

                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(
                        parents=True, exist_ok=True
                    )

                    with zipf.open(member) as source:
                        with open(target, "xb") as output:
                            while True:
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                output.write(chunk)

        return destination

    except Exception:
        import shutil
        shutil.rmtree(destination, ignore_errors=True)
        raise
