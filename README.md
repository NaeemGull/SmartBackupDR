# 🛡️ Smart Backup & DR System

A complete **Backup & Disaster Recovery** web application built with **Flask**, **SQLite**, and **RustFS (S3-compatible storage)**. Features automated scheduling, SHA256 restore verification, a real-time dashboard, and full Docker deployment.

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 🔐 **Authentication** | Login, logout, password reset (CLI + web), security questions |
| 💾 **Backup Jobs** | Create, edit, pause/resume, delete, force-delete |
| ☁️ **Dual Storage** | Local ZIP + RustFS (S3-compatible) upload |
| ⏰ **Scheduled Backups** | Daily / Weekly automated backups via APScheduler |
| 🔄 **Restore** | Restore from local or S3, with **SHA256 checksum verification** |
| 📊 **Dashboard** | 8 stat cards, 7-day trend chart, storage breakdown (Chart.js) |
| 📜 **History** | Backup history, restore history with verification badges |
| 🛡️ **Security** | CSRF protection, rate limiting, `.env` secrets, hashed passwords |
| ⚙️ **Settings** | Change password & security question from UI |
| 🐳 **Docker** | One-command deployment (app + RustFS) |

---

## 🏗️ Architecture

┌─────────────┐ ┌──────────────┐ ┌─────────────┐
│ Browser │────▶│ Flask App │────▶│ SQLite │
│ (User UI) │ │ (Port 5000) │ │ (Metadata) │
└─────────────┘ └──────┬───────┘ └─────────────┘
│
┌──────▼───────┐ ┌─────────────┐
│ Local ZIP │ │ RustFS │
│ (storage/) │ │ (S3 API) │
└──────────────┘ │ Port 9000 │
└─────────────┘


---

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Flask, Werkzeug |
| Database | SQLite |
| Storage | RustFS (S3-compatible) + Local filesystem |
| Scheduler | APScheduler |
| S3 Client | boto3 |
| Security | Flask-WTF (CSRF), Flask-Limiter, python-dotenv |
| Frontend | Jinja2, Chart.js |
| Deployment | Docker, Docker Compose |

---

## 📦 Prerequisites

- **Python 3.10+**
- **Docker Desktop** (for RustFS + containerized deployment)
- **Git**

---

## 🚀 Quick Start

### Option A — Docker (Recommended)

```bash
# 1. Clone the repository
git clone https://github.com/NaeemGull/SmartBackupDR.git
cd SmartBackupDR

# 2. Create .env file
cp .env.example .env
# Edit .env with your secrets (see Configuration section)

# 3. Start everything
docker-compose up -d --build

# 4. Open in browser
# App:    http://localhost:5000
# RustFS: http://localhost:9001 (console)

Default login: admin / Admin@123 (change immediately after first login)



# 1. Clone and enter
git clone https://github.com/NaeemGull/SmartBackupDR.git
cd SmartBackupDR

# 2. Create virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
source venv/bin/activate     # Linux/Mac

# 3. Install dependencies
pip install -r requirements.txt

# 4. Start RustFS (needs Docker)
docker-compose up -d rustfs

# 5. Configure environment
cp .env.example .env
# Edit .env

# 6. Run the app
python app.py


"
📖 Usage Guide
1. Login
Open http://localhost:5000 → login with admin / Admin@123.

2. Create a Backup Job
Go to Jobs → fill form:

Job Name: e.g. Daily_Documents_Backup

Source Path: folder to back up (must exist on the machine/container)

Schedule: Manual / Daily / Weekly

Storage Type: Local or RustFS (S3)

Click Create Job.

3. Run a Backup
Click Run next to any active job.

Watch the flash message: Backup completed successfully!

4. Restore a Backup
Go to History → click Restore next to a successful backup.

Restored files are saved to storage/restored/restore_<timestamp>/.

Checksum verification shows ✅ Verified or ❌ Mismatch.

5. Dashboard
View stats: total/successful/failed backups, active/scheduled jobs, local & S3 storage.

7-day trend chart and storage breakdown chart.

6. Settings
Change password and security question from the Settings page.

7. Forgot Password
Login page → Forgot Password? → answer security question → set new password.

CLI fallback (if security question forgotten):

python reset_password.py --username admin --password NewPass@123




🐳Docker Commands

# Start everything
docker-compose up -d --build

# Stop everything
docker-compose down

# View logs
docker logs backup_app
docker logs backup_rustfs

# Rebuild after code changes
docker-compose up -d --build

# Access container shell
docker exec -it backup_app bash

# Check S3 contents
docker exec -it backup_rustfs ls /data



📁 Project Structure

SmartBackupDR/
├── app.py                    # Flask routes & app logic
├── config.py                 # Configuration (.env loader)
├── database.py               # SQLite schema + migrations
├── scheduler.py              # APScheduler (Daily/Weekly jobs)
├── reset_password.py         # CLI password reset utility
├── Dockerfile                # App container image
├── docker-compose.yml        # App + RustFS services
├── .dockerignore
├── .env.example              # Environment template
├── .gitignore
├── requirements.txt
├── backup/
│   ├── __init__.py
│   ├── backup_engine.py      # ZIP creation + SHA256
│   ├── restore_engine.py     # ZIP extraction
│   └── s3_engine.py          # RustFS/S3 upload, download, stats
├── templates/
│   ├── login.html
│   ├── dashboard.html
│   ├── jobs.html
│   ├── edit_job.html
│   ├── history.html
│   ├── settings.html
│   └── forgot_password.html
└── static/
    └── css/style.css


📄 License
This project is for educational purposes. Use at your own risk in production


👨‍💻 Author
Naeem Gull
GitHub: git remote add origin https://github.com/NaeemGull/SmartBackupDR.git

🙏 Acknowledgments
Flask

RustFS

APScheduler

Chart.js

boto3