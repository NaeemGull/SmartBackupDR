import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATABASE = Path(os.environ.get("DATABASE_PATH", BASE_DIR / "backup_dr.db"))

class Config:
    SECRET_KEY = os.environ.get(
        "SECRET_KEY",
        "development-only-change-before-deployment"
    )

    BASE_DIR = BASE_DIR
    DATABASE = BASE_DIR / "backup_dr.db"
    BACKUP_FOLDER = BASE_DIR / "storage" / "backups"
    LOG_FOLDER = BASE_DIR / "logs"
    RESTORE_FOLDER = BASE_DIR / "storage" / "restored"

    # RustFS / S3
    RUSTFS_ENDPOINT = os.environ.get("RUSTFS_ENDPOINT", "http://localhost:9000")
    RUSTFS_ACCESS_KEY = os.environ.get("RUSTFS_ACCESS_KEY", "backupadmin")
    RUSTFS_SECRET_KEY = os.environ.get("RUSTFS_SECRET_KEY", "")
    RUSTFS_BUCKET = os.environ.get("RUSTFS_BUCKET", "smartbackup-storage")
    RUSTFS_PREFIX = os.environ.get("RUSTFS_PREFIX", "backups/")

    DEBUG = os.environ.get("FLASK_DEBUG", "False").lower() == "true"