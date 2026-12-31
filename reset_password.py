"""
Admin password reset utility.
Usage:
    python reset_password.py
    python reset_password.py --username admin --password NewPass@123
"""
import argparse
import getpass
import sqlite3
import sys
from pathlib import Path
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "backup_dr.db"


def reset_password(username, new_password):
    if len(new_password) < 8:
        print("❌ Password must be at least 8 characters.")
        return False

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    user = cursor.execute(
        "SELECT id FROM users WHERE username = ?", (username,)
    ).fetchone()

    if not user:
        print(f"❌ User '{username}' not found.")
        conn.close()
        return False

    password_hash = generate_password_hash(new_password)
    cursor.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (password_hash, user["id"])
    )
    conn.commit()
    conn.close()

    print(f"✅ Password reset successfully for user '{username}'.")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Reset a user's password in Smart Backup & DR System"
    )
    parser.add_argument("--username", default="admin", help="Username (default: admin)")
    parser.add_argument("--password", help="New password (if omitted, will prompt)")
    args = parser.parse_args()

    if args.password:
        new_password = args.password
    else:
        new_password = getpass.getpass("Enter new password: ")
        confirm = getpass.getpass("Confirm new password: ")
        if new_password != confirm:
            print("❌ Passwords do not match.")
            sys.exit(1)

    success = reset_password(args.username, new_password)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()