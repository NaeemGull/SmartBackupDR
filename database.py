import os
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("DATABASE_PATH", BASE_DIR / "backup_dr.db"))
# DATABASE = BASE_DIR / "backup_dr.db"


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # --- users ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            security_question TEXT,
            security_answer_hash TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --- backup_jobs ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS backup_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_name TEXT NOT NULL,
            source_path TEXT NOT NULL,
            schedule TEXT NOT NULL,
            storage_type TEXT NOT NULL DEFAULT 'local',
            status TEXT NOT NULL DEFAULT 'Active',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --- backup_history ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS backup_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            backup_file TEXT,
            backup_size INTEGER DEFAULT 0,
            checksum TEXT,
            status TEXT NOT NULL,
            started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            completed_at DATETIME,
            error_message TEXT,
            FOREIGN KEY (job_id) REFERENCES backup_jobs(id)
        )
    """)

    # --- restore_history ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS restore_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            backup_id INTEGER NOT NULL,
            restore_path TEXT NOT NULL,
            status TEXT NOT NULL,
            verified INTEGER DEFAULT 0,
            restored_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (backup_id) REFERENCES backup_history(id)
        )
    """)

    # --- system_logs ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS system_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_level TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --- Migration: users security columns ---
    cursor.execute("PRAGMA table_info(users)")
    user_cols = [row[1] for row in cursor.fetchall()]
    if "security_question" not in user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN security_question TEXT")
    if "security_answer_hash" not in user_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN security_answer_hash TEXT")

    # --- Migration: backup_history checksum ---
    cursor.execute("PRAGMA table_info(backup_history)")
    bh_cols = [row[1] for row in cursor.fetchall()]
    if "checksum" not in bh_cols:
        cursor.execute("ALTER TABLE backup_history ADD COLUMN checksum TEXT")

    # --- Migration: restore_history verified ---
    cursor.execute("PRAGMA table_info(restore_history)")
    rh_cols = [row[1] for row in cursor.fetchall()]
    if "verified" not in rh_cols:
        cursor.execute("ALTER TABLE restore_history ADD COLUMN verified INTEGER DEFAULT 0")

    # --- Default admin ---
    cursor.execute("SELECT id FROM users WHERE username = ?", ("admin",))
    existing = cursor.fetchone()

    if existing is None:
        password_hash = generate_password_hash("Admin@123")
        security_question = "What is your pet's name?"
        security_answer_hash = generate_password_hash("tommy")
        cursor.execute("""
            INSERT INTO users
            (username, password_hash, security_question, security_answer_hash)
            VALUES (?, ?, ?, ?)
        """, ("admin", password_hash, security_question, security_answer_hash))
        print("Default admin created (username: admin, password: Admin@123)")
    else:
        row = cursor.execute(
            "SELECT security_question, security_answer_hash FROM users WHERE username=?",
            ("admin",)
        ).fetchone()
        if not row["security_question"] or not row["security_answer_hash"]:
            cursor.execute("""
                UPDATE users
                SET security_question = ?, security_answer_hash = ?
                WHERE username = ?
            """, ("What is your pet's name?", generate_password_hash("tommy"), "admin"))
            print("Admin security question initialized (answer: tommy)")

    conn.commit()
    conn.close()
    print("Database initialized successfully!")


if __name__ == "__main__":
    init_db()