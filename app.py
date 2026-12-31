from backup.backup_engine import create_backup, calculate_checksum
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
from werkzeug.security import check_password_hash, generate_password_hash
from pathlib import Path
from datetime import datetime
import sqlite3

from database import init_db, get_db
from config import Config
from backup.backup_engine import create_backup
from backup.restore_engine import restore_backup
from backup.s3_engine import (
    get_s3_client, ensure_bucket, upload_backup,
    download_backup, get_bucket_stats
)
from scheduler import (
    start_scheduler, register_job, unregister_job
)

# --- Security imports ---
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# --- App initialization ---
app = Flask(__name__)
app.config.from_object(Config)

# --- CSRF ---
csrf = CSRFProtect(app)

# --- Rate Limiting ---
limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=["200 per minute"],
)


def login_required():
    return "user_id" in session


def add_log(level, message):
    conn = get_db()
    conn.execute(
        "INSERT INTO system_logs (log_level, message) VALUES (?, ?)",
        (level, message)
    )
    conn.commit()
    conn.close()


@app.route("/")
def home():
    if login_required():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(
            user["password_hash"], password
        ):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

        flash("Invalid username or password!", "error")

    return render_template("login.html")


@app.route("/dashboard")
def dashboard():
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()

    total = conn.execute(
        "SELECT COUNT(*) FROM backup_history"
    ).fetchone()[0]

    successful = conn.execute(
        "SELECT COUNT(*) FROM backup_history WHERE status='Success'"
    ).fetchone()[0]

    failed = conn.execute(
        "SELECT COUNT(*) FROM backup_history WHERE status='Failed'"
    ).fetchone()[0]

    jobs = conn.execute(
        "SELECT COUNT(*) FROM backup_jobs WHERE status='Active'"
    ).fetchone()[0]

    scheduled_jobs = conn.execute(
        "SELECT COUNT(*) FROM backup_jobs WHERE status='Active' "
        "AND schedule IN ('Daily','Weekly')"
    ).fetchone()[0]

    history = conn.execute("""
        SELECT backup_history.*, backup_jobs.job_name
        FROM backup_history
        LEFT JOIN backup_jobs
        ON backup_history.job_id = backup_jobs.id
        ORDER BY backup_history.id DESC LIMIT 10
    """).fetchall()

    restore_history = conn.execute("""
        SELECT restore_history.*, backup_history.backup_file
        FROM restore_history
        LEFT JOIN backup_history
        ON restore_history.backup_id = backup_history.id
        ORDER BY restore_history.id DESC LIMIT 5
    """).fetchall()

    # Chart data — last 7 days success/failed
    chart_rows = conn.execute("""
        SELECT DATE(started_at) AS day,
               SUM(CASE WHEN status='Success' THEN 1 ELSE 0 END) AS success,
               SUM(CASE WHEN status='Failed' THEN 1 ELSE 0 END) AS failed
        FROM backup_history
        WHERE DATE(started_at) >= DATE('now', '-6 days')
        GROUP BY DATE(started_at)
        ORDER BY day
    """).fetchall()

    conn.close()

    # Local storage
    backup_folder = Path(app.config["BACKUP_FOLDER"])
    backup_folder.mkdir(parents=True, exist_ok=True)
    storage_used = sum(
        f.stat().st_size for f in backup_folder.iterdir()
        if f.is_file()
    )

    # S3 stats
    try:
        s3 = get_s3_client(
            app.config["RUSTFS_ENDPOINT"],
            app.config["RUSTFS_ACCESS_KEY"],
            app.config["RUSTFS_SECRET_KEY"],
        )
        s3_count, s3_size = get_bucket_stats(
            s3,
            app.config["RUSTFS_BUCKET"],
            app.config.get("RUSTFS_PREFIX", "backups/"),
        )
    except Exception:
        s3_count, s3_size = 0, 0

    # Chart labels/data (last 7 days, gaps fill)
    from datetime import datetime, timedelta
    labels = []
    success_data = []
    failed_data = []
    chart_map = {str(row["day"]): (row["success"], row["failed"]) for row in chart_rows}
    for i in range(6, -1, -1):
        day = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        labels.append(day[5:])  # MM-DD
        s, f = chart_map.get(day, (0, 0))
        success_data.append(s)
        failed_data.append(f)

    return render_template(
        "dashboard.html",
        total=total,
        successful=successful,
        failed=failed,
        jobs=jobs,
        scheduled_jobs=scheduled_jobs,
        history=history,
        restore_history=restore_history,
        storage_used=round(storage_used / (1024 * 1024), 2),
        s3_count=s3_count,
        s3_size_mb=round(s3_size / (1024 * 1024), 2),
        chart_labels=labels,
        chart_success=success_data,
        chart_failed=failed_data,
    )


@app.route("/jobs", methods=["GET", "POST"])
def backup_jobs():
    if not login_required():
        return redirect(url_for("login"))

    storage_type = request.form.get("storage_type", "local")
    if storage_type not in ("local", "rustfs"):
        flash("Invalid storage type.", "error")
        return redirect(url_for("backup_jobs"))
    
    if request.method == "POST":
        job_name = request.form.get("job_name", "").strip()
        source_path = request.form.get("source_path", "").strip()
        schedule = request.form.get("schedule", "Manual")

        allowed_schedules = ["Manual", "Daily", "Weekly"]

        if not job_name or not source_path:
            flash("Please enter all required details.", "error")
            return redirect(url_for("backup_jobs"))

        if schedule not in allowed_schedules:
            flash("Invalid schedule selected.", "error")
            return redirect(url_for("backup_jobs"))

        source = Path(source_path).expanduser()

        if not source.exists() or not source.is_dir():
            flash("Source folder does not exist.", "error")
            return redirect(url_for("backup_jobs"))

        source = source.resolve()
        backup_folder = Path(app.config["BACKUP_FOLDER"]).resolve()

        if source == backup_folder or source in backup_folder.parents:
            flash("Backup storage cannot be inside source folder.", "error")
            return redirect(url_for("backup_jobs"))
        

        conn = get_db()
        cursor = conn.execute("""
        INSERT INTO backup_jobs
             (job_name, source_path, schedule, storage_type)
             VALUES (?, ?, ?, ?)
        """, (job_name, str(source), schedule, storage_type))
        new_job_id = cursor.lastrowid
        conn.commit()
        conn.close()

        # Scheduler mein register karein
        register_job(new_job_id, schedule)

        add_log("INFO", f"Backup job created: {job_name}")

        

        add_log("INFO", f"Backup job created: {job_name}")
        flash("Backup job created successfully!", "success")
        return redirect(url_for("backup_jobs"))

    conn = get_db()
    jobs = conn.execute(
        "SELECT * FROM backup_jobs ORDER BY id DESC"
    ).fetchall()
    conn.close()

    return render_template("jobs.html", jobs=jobs)

@app.route("/jobs/edit/<int:job_id>", methods=["GET", "POST"])
def edit_job(job_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=?", (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        flash("Job not found.", "error")
        return redirect(url_for("backup_jobs"))

    if request.method == "POST":
        job_name = request.form.get("job_name", "").strip()
        source_path = request.form.get("source_path", "").strip()
        schedule = request.form.get("schedule", "Manual")
        storage_type = request.form.get("storage_type", "local")

        allowed_schedules = ["Manual", "Daily", "Weekly"]
        allowed_storage = ["local", "rustfs"]

        if not job_name or not source_path:
            flash("Please enter all required details.", "error")
            return redirect(url_for("edit_job", job_id=job_id))

        if schedule not in allowed_schedules:
            flash("Invalid schedule selected.", "error")
            return redirect(url_for("edit_job", job_id=job_id))

        if storage_type not in allowed_storage:
            flash("Invalid storage type.", "error")
            return redirect(url_for("edit_job", job_id=job_id))

        source = Path(source_path).expanduser()
        if not source.exists() or not source.is_dir():
            flash("Source folder does not exist.", "error")
            return redirect(url_for("edit_job", job_id=job_id))

        source = source.resolve()
        backup_folder = Path(app.config["BACKUP_FOLDER"]).resolve()
        if source == backup_folder or source in backup_folder.parents:
            flash("Backup storage cannot be inside source folder.", "error")
            return redirect(url_for("edit_job", job_id=job_id))

        conn.execute("""
            UPDATE backup_jobs
            SET job_name=?, source_path=?, schedule=?, storage_type=?
            WHERE id=?
        """, (job_name, str(source), schedule, storage_type, job_id))
        conn.commit()
        conn.close()

        register_job(job_id, schedule)

        add_log("INFO", f"Backup job updated: {job_name}")
        flash("Backup job updated successfully!", "success")
        return redirect(url_for("backup_jobs"))

    conn.close()
    return render_template("edit_job.html", job=job)


@app.route("/jobs/delete/<int:job_id>", methods=["POST"])
def delete_job(job_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=?", (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        flash("Job not found.", "error")
        return redirect(url_for("backup_jobs"))

    history_count = conn.execute(
        "SELECT COUNT(*) FROM backup_history WHERE job_id=?",
        (job_id,)
    ).fetchone()[0]

    if history_count > 0:
        conn.execute(
            "UPDATE backup_jobs SET status='Inactive' WHERE id=?",
            (job_id,)
        )
        conn.commit()
        conn.close()
        unregister_job(job_id)
        add_log("INFO", f"Backup job deactivated (has history): {job['job_name']}")
        flash(
            f"Job '{job['job_name']}' has {history_count} backup history record(s) "
            "— it was deactivated instead of deleted. Use 'Force Delete' to remove history too.",
            "success"
        )
    else:
        conn.execute("DELETE FROM backup_jobs WHERE id=?", (job_id,))
        conn.commit()
        conn.close()
        unregister_job(job_id)
        add_log("INFO", f"Backup job deleted: {job['job_name']}")
        flash(f"Job '{job['job_name']}' deleted successfully!", "success")

    return redirect(url_for("backup_jobs"))

@app.route("/jobs/force-delete/<int:job_id>", methods=["POST"])
def force_delete_job(job_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=?", (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        flash("Job not found.", "error")
        return redirect(url_for("backup_jobs"))

    # restore_history -> backup_history -> job
    conn.execute("""
        DELETE FROM restore_history
        WHERE backup_id IN (
            SELECT id FROM backup_history WHERE job_id=?
        )
    """, (job_id,))
    conn.execute("DELETE FROM backup_history WHERE job_id=?", (job_id,))
    conn.execute("DELETE FROM backup_jobs WHERE id=?", (job_id,))
    conn.commit()
    conn.close()

    unregister_job(job_id)
    add_log("INFO", f"Backup job force-deleted: {job['job_name']}")
    flash(f"Job '{job['job_name']}' and its history force-deleted!", "success")
    return redirect(url_for("backup_jobs"))


@app.route("/jobs/toggle/<int:job_id>", methods=["POST"])
def toggle_job(job_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=?", (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        flash("Job not found.", "error")
        return redirect(url_for("backup_jobs"))

    new_status = "Inactive" if job["status"] == "Active" else "Active"
    conn.execute(
        "UPDATE backup_jobs SET status=? WHERE id=?",
        (new_status, job_id)
    )
    conn.commit()
    conn.close()

    if new_status == "Active":
        register_job(job_id, job["schedule"])
    else:
        unregister_job(job_id)

    add_log("INFO", f"Backup job {new_status.lower()}: {job['job_name']}")
    flash(f"Job {new_status.lower()} successfully!", "success")
    return redirect(url_for("backup_jobs"))



@app.route("/run-backup/<int:job_id>", methods=["POST"])
def run_backup(job_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=? AND status='Active'",
        (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        flash("Backup job not found or inactive.", "error")
        return redirect(url_for("backup_jobs"))

    cursor = conn.execute("""
        INSERT INTO backup_history (job_id, status)
        VALUES (?, 'Running')
    """, (job_id,))
    history_id = cursor.lastrowid
    conn.commit()
    conn.close()  # ✅ yahan close theek hai

    try:
        # 1. Local ZIP backup
        backup_file = create_backup(
            job["source_path"],
            app.config["BACKUP_FOLDER"]
        )
        backup_size = backup_file.stat().st_size
        backup_checksum = calculate_checksum(backup_file)

        # 2. S3 upload (agar rustfs)
        storage_type = job["storage_type"] or "local"
        stored_name = backup_file.name

        if storage_type == "rustfs":
            s3 = get_s3_client(
                app.config["RUSTFS_ENDPOINT"],
                app.config["RUSTFS_ACCESS_KEY"],
                app.config["RUSTFS_SECRET_KEY"],
            )
            ensure_bucket(s3, app.config["RUSTFS_BUCKET"])
            key = upload_backup(
                s3,
                app.config["RUSTFS_BUCKET"],
                backup_file,
                app.config.get("RUSTFS_PREFIX", "backups/"),
            )
            stored_name = key

        # 3. Naya connection khol kar UPDATE karein
        conn = get_db()
        conn.execute("""
            UPDATE backup_history
            SET backup_file=?, backup_size=?, checksum=?, status='Success',
                completed_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (stored_name, backup_size, backup_checksum, history_id))
        conn.commit()
        conn.close()

        add_log("INFO", f"Backup successful ({storage_type}): {stored_name}")
        flash(f"Backup completed successfully! ({storage_type})", "success")

    except Exception as error:
        conn = get_db()
        conn.execute("""
            UPDATE backup_history
            SET status='Failed', error_message=?,
                completed_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (str(error)[:1000], history_id))
        conn.commit()
        conn.close()

        add_log("ERROR", f"Backup failed: {error}")
        flash(f"Backup failed: {error}", "error")

    return redirect(url_for("backup_jobs"))


@app.route("/history")
def backup_history():
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    history = conn.execute("""
        SELECT * FROM backup_history
        ORDER BY id DESC
    """).fetchall()
    conn.close()

    return render_template("history.html", history=history)

@app.route("/restore/<int:backup_id>", methods=["POST"])
def restore(backup_id):
    if not login_required():
        return redirect(url_for("login"))

    conn = get_db()
    backup = conn.execute("""
        SELECT * FROM backup_history
        WHERE id=? AND status='Success'
    """, (backup_id,)).fetchone()
    conn.close()

    if not backup:
        flash("Valid backup not found.", "error")
        return redirect(url_for("backup_history"))

    try:
        stored_name = backup["backup_file"]
        backup_folder = Path(app.config["BACKUP_FOLDER"]).resolve()
        restore_base = Path(app.config["RESTORE_FOLDER"])

        if "/" in stored_name:
            s3 = get_s3_client(
                app.config["RUSTFS_ENDPOINT"],
                app.config["RUSTFS_ACCESS_KEY"],
                app.config["RUSTFS_SECRET_KEY"],
            )
            local_copy = backup_folder / Path(stored_name).name
            download_backup(
                s3,
                app.config["RUSTFS_BUCKET"],
                stored_name,
                local_copy,
            )
            backup_file = local_copy.resolve()
        else:
            backup_file = (backup_folder / stored_name).resolve()

        if backup_file.parent != backup_folder:
            raise ValueError("Invalid backup file path.")

        restored_path = restore_backup(backup_file, restore_base)

        # --- Checksum verification ---
        verified = 0
        verification_note = "No checksum stored"
        if backup["checksum"]:
            restored_checksum = calculate_checksum(backup_file)
            if restored_checksum == backup["checksum"]:
                verified = 1
                verification_note = "Checksum matched"
            else:
                verified = 0
                verification_note = "Checksum mismatch"

        conn = get_db()
        conn.execute("""
            INSERT INTO restore_history
            (backup_id, restore_path, status, verified)
            VALUES (?, ?, 'Success', ?)
        """, (backup_id, str(restored_path), verified))
        conn.commit()
        conn.close()

        add_log("INFO", f"Restore successful: {restored_path}")
        if verified:
            flash(f"Restore successful! ✅ Checksum verified. Files saved at: {restored_path}", "success")
        else:
            flash(f"Restore successful! ⚠️ {verification_note}. Files saved at: {restored_path}", "success")

    except Exception as error:
        conn = get_db()
        conn.execute("""
            INSERT INTO restore_history
            (backup_id, restore_path, status, verified)
            VALUES (?, ?, 'Failed', 0)
        """, (backup_id, "N/A"))
        conn.commit()
        conn.close()

        add_log("ERROR", f"Restore failed: {error}")
        flash(f"Restore failed: {error}", "error")

    return redirect(url_for("backup_history"))


@app.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("3 per minute")
def forgot_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        answer = request.form.get("security_answer", "").strip().lower()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not answer or not new_password:
            flash("Please fill all fields.", "error")
            return render_template("forgot_password.html", step="form", username=username)

        if new_password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("forgot_password.html", step="form", username=username)

        if len(new_password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return render_template("forgot_password.html", step="form", username=username)

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if not user:
            conn.close()
            flash("Invalid username or security answer.", "error")
            return render_template("forgot_password.html", step="form", username=username)

        # Step 1: sirf username aaya — security question dikhayein
        if not answer:
            question = user["security_question"] or "No security question set."
            conn.close()
            return render_template(
                "forgot_password.html",
                step="question",
                username=username,
                question=question,
            )

        # Step 2: answer verify karein
        if not user["security_answer_hash"] or not check_password_hash(
            user["security_answer_hash"], answer
        ):
            conn.close()
            flash("Invalid username or security answer.", "error")
            return render_template("forgot_password.html", step="form", username=username)

        # Step 3: password update karein
        new_hash = generate_password_hash(new_password)
        conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (new_hash, user["id"])
            )

        conn.commit()
        conn.close()

        add_log("INFO", f"Password reset via security question: {username}")
        flash("Password reset successfully! Please login.", "success")
        return redirect(url_for("login"))

    # GET — form dikhayein
    return render_template("forgot_password.html", step="form", username="")

@app.route("/settings", methods=["GET", "POST"])
def settings():
    if not login_required():
        return redirect(url_for("login"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_password or not new_password:
            flash("Please fill all fields.", "error")
            return redirect(url_for("settings"))

        if new_password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("settings"))

        if len(new_password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return redirect(url_for("settings"))

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE id=?", (session["user_id"],)
        ).fetchone()

        if not user or not check_password_hash(
            user["password_hash"], current_password
        ):
            conn.close()
            flash("Current password is incorrect.", "error")
            return redirect(url_for("settings"))

        new_hash = generate_password_hash(new_password)
        conn.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (new_hash, session["user_id"])
        )
        conn.commit()
        conn.close()

        add_log("INFO", f"Password changed: {session['username']}")
        flash("Password changed successfully!", "success")
        return redirect(url_for("settings"))

    return render_template("settings.html")


@app.route("/settings/security", methods=["POST"])
def settings_security():
    if not login_required():
        return redirect(url_for("login"))

    question = request.form.get("security_question", "").strip()
    answer = request.form.get("security_answer", "").strip().lower()
    current_password = request.form.get("current_password", "")

    if not question or not answer or not current_password:
        flash("Please fill all fields.", "error")
        return redirect(url_for("settings"))

    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE id=?", (session["user_id"],)
    ).fetchone()

    if not user or not check_password_hash(
        user["password_hash"], current_password
    ):
        conn.close()
        flash("Current password is incorrect.", "error")
        return redirect(url_for("settings"))

    conn.execute(
        "UPDATE users SET security_question=?, security_answer_hash=? WHERE id=?",
        (question, generate_password_hash(answer), session["user_id"])
    )
    conn.commit()
    conn.close()

    add_log("INFO", f"Security question updated: {session['username']}")
    flash("Security question updated successfully!", "success")
    return redirect(url_for("settings"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/health")
def health():
    return {
        "status": "success",
        "application": "Smart Backup & DR System"
    }



    # For Local Window start krny ke liye 127.0.0.1
# if __name__ == "__main__":
#     init_db()
#     start_scheduler()
#     app.run(
#         debug=app.config.get("DEBUG", False),
#         use_reloader=False,
#         host="127.0.0.1",
#         port=5000,
#     )

if __name__ == "__main__":
    init_db()
    start_scheduler()
    app.run(
        debug=app.config.get("DEBUG", False),
        use_reloader=False,
        host="0.0.0.0",
        port=5000,
    )
