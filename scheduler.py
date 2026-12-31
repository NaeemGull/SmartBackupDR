"""
APScheduler setup for automated backups.
Daily  -> runs at 02:00 every day
Weekly -> runs at 02:00 every Sunday
"""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from database import get_db
from backup.backup_engine import create_backup, calculate_checksum
from backup.s3_engine import get_s3_client, ensure_bucket, upload_backup

scheduler = BackgroundScheduler(timezone="Asia/Karachi")


def _log(level, message):
    conn = get_db()
    conn.execute(
        "INSERT INTO system_logs (log_level, message) VALUES (?, ?)",
        (level, message)
    )
    conn.commit()
    conn.close()


def _run_scheduled_backup(job_id):
    """Run backup for a specific job_id (called by scheduler)."""
    from config import Config

    conn = get_db()
    job = conn.execute(
        "SELECT * FROM backup_jobs WHERE id=? AND status='Active'",
        (job_id,)
    ).fetchone()

    if not job:
        conn.close()
        return

    cursor = conn.execute(
        "INSERT INTO backup_history (job_id, status) VALUES (?, 'Running')",
        (job_id,)
    )
    history_id = cursor.lastrowid
    conn.commit()
    conn.close()

    try:
        backup_file = create_backup(
            job["source_path"],
            Config.BACKUP_FOLDER
        )
        backup_size = backup_file.stat().st_size
        backup_checksum = calculate_checksum(backup_file)

        storage_type = job["storage_type"] or "local"
        stored_name = backup_file.name

        if storage_type == "rustfs":
            s3 = get_s3_client(
                Config.RUSTFS_ENDPOINT,
                Config.RUSTFS_ACCESS_KEY,
                Config.RUSTFS_SECRET_KEY,
            )
            ensure_bucket(s3, Config.RUSTFS_BUCKET)
            key = upload_backup(
                s3,
                Config.RUSTFS_BUCKET,
                backup_file,
                Config.RUSTFS_PREFIX,
            )
            stored_name = key

        conn = get_db()
        conn.execute("""
            UPDATE backup_history
            SET backup_file=?, backup_size=?, checksum=?, status='Success',
                completed_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (stored_name, backup_size, backup_checksum, history_id))
        conn.commit()
        conn.close()

        _log("INFO", f"Scheduled backup successful ({storage_type}): {stored_name}")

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

        _log("ERROR", f"Scheduled backup failed: {error}")


def _trigger_for_schedule(schedule):
    if schedule == "Daily":
        return CronTrigger(hour=2, minute=0)
    if schedule == "Weekly":
        return CronTrigger(day_of_week="sun", hour=2, minute=0)
    return None


def register_job(job_id, schedule):
    """Register or update a job in scheduler."""
    job_key = f"backup_{job_id}"
    if scheduler.get_job(job_key):
        scheduler.remove_job(job_key)

    trigger = _trigger_for_schedule(schedule)
    if trigger is None:
        return

    scheduler.add_job(
        _run_scheduled_backup,
        trigger=trigger,
        args=[job_id],
        id=job_key,
        replace_existing=True,
    )


def unregister_job(job_id):
    job_key = f"backup_{job_id}"
    if scheduler.get_job(job_key):
        scheduler.remove_job(job_key)


def load_all_jobs():
    """Load all active Daily/Weekly jobs from DB into scheduler."""
    conn = get_db()
    jobs = conn.execute(
        "SELECT id, schedule FROM backup_jobs WHERE status='Active' "
        "AND schedule IN ('Daily', 'Weekly')"
    ).fetchall()
    conn.close()

    for job in jobs:
        register_job(job["id"], job["schedule"])
    return len(jobs)


def start_scheduler():
    if not scheduler.running:
        scheduler.start()
        count = load_all_jobs()
        print(f"Scheduler started. {count} scheduled jobs loaded.")