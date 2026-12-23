# Resume Sorting — AI-Based Resume Ranking & Candidate Filtering Platform

A full-stack, cloud-ready web application built with **Python (Flask)**, **Boto3**, **HTML5/CSS3/JavaScript**, **Amazon DynamoDB**, **Amazon SNS**, **Amazon EC2**, and **AWS IAM Roles / Instance Profiles**.

---

## 1. Project Overview

**Resume Sorting** automates resume screening, candidate ranking, skill-gap detection, and pipeline filtering for recruiting teams and hiring managers. It runs out of the box in persistent **Local Demo Mode** (JSON storage + simulated SNS alerts) and seamlessly switches to **AWS Cloud Mode** (DynamoDB + SNS via IAM Instance Profile) when deployed on EC2 with zero code changes and zero hardcoded credentials.

## 2. Problem Statement

Recruiting teams receive hundreds of resumes per role in inconsistent formats (PDF, DOCX, TXT, Markdown). Manual screening is slow, inconsistent, and obscures why candidates match or miss requirements. **Resume Sorting** solves this with a transparent, configurable AI-inspired scoring engine that ranks applicants from 0–100, highlights matched/missing skills, supports side-by-side comparison, and fires real-time hiring alerts via Amazon SNS.

## 3. Key Features

- **Executive Recruiting Dashboard (`/`)**: Live KPIs, AI score distribution, hiring pipeline breakdown, top ranked candidates, recurring skill gaps, per-role metrics, and recent SNS alerts.
- **Job Roles & AI Criteria Manager (`/jobs`)**: Full CRUD for job openings with required/preferred skills, minimum experience, education level, auto-shortlist alert threshold, customizable ranking weights (auto-normalized to 100%), and one-click candidate re-ranking.
- **Ranked Candidates & Filtering Console (`/candidates`)**: Filter by keyword search, job role, pipeline stage, minimum AI score, minimum experience, education level, and required skills. Supports sorting, inline stage transitions, bulk shortlist/interview/reject actions, side-by-side comparison launcher, and CSV export.
- **Resume Upload & AI Evaluation (`/upload`)**: Drag-and-drop single upload (`.pdf`, `.docx`, `.txt`, `.md`, `.csv`) or pasted text with live dry-run AI score preview and contact metadata auto-detection, plus **Bulk Resume Upload** for batch ranking.
- **Candidate AI Profile (`/candidates/<id>`)**: Circular score gauge, weighted component breakdown, matched/missing/bonus skills, keyword-highlighted resume viewer, star rating, pipeline stage transitions, reviewer notes, re-score button, and delete option.
- **Side-by-Side Comparison (`/compare`)**: Compare 2–4 candidates simultaneously across score breakdown, experience, education, rating, missing skills, and a complete skill coverage matrix.
- **SNS Notifications & AWS Status (`/notifications`)**: Event delivery log filterable by event type, manual test notification publisher, and non-secret AWS health/configuration monitor.
- **Public Candidate Application Portal (`/apply`)**: Self-service application form displaying open role criteria and returning immediate screening confirmation.

## 4. Technology Stack

| Layer | Technology |
| --- | --- |
| Backend | Python 3.10+, Flask 3.x (single-file `app.py`) |
| AWS SDK | Boto3 / Botocore (default credential provider chain) |
| Frontend | HTML5, CSS3, Vanilla JavaScript (zero heavy framework deps) |
| Database | Amazon DynamoDB (AWS Mode) / `instance/demo_data.json` (Local Demo Mode) |
| Notifications | Amazon SNS (AWS Mode) / Local SNS Simulator (Local Demo Mode) |
| Cloud Hosting | Amazon EC2 (with Gunicorn WSGI server) |
| Access Management | AWS IAM Role & EC2 Instance Profile (least privilege) |
| Document Parsing | `pypdf` (PDF), `python-docx` (DOCX), native UTF-8/Latin-1 (TXT/MD/CSV) |

## 5. Project Folder Structure

```text
resume-sorting/
├── app.py                     # Complete single-file Flask backend, AI scorer, DynamoDB & SNS
├── requirements.txt           # Python dependencies
├── .env.example               # Non-secret environment variable template
├── .gitignore
├── README.md
├── aws/
│   ├── iam-policy.json        # Least-privilege IAM policy for EC2 instance profile
│   └── create_tables_cli.sh   # Reference AWS CLI commands for DynamoDB & SNS setup
├── templates/
│   ├── base.html              # Shared responsive layout & navigation
│   ├── index.html             # Executive Dashboard
│   ├── jobs.html              # Job Roles & AI Ranking Criteria
│   ├── candidates.html        # Ranked Candidates & Filtering Workbench
│   ├── upload.html            # Single + Bulk Resume Upload & AI Analyzer
│   ├── candidate_detail.html  # Candidate Profile & Score Breakdown
│   ├── compare.html           # Side-by-Side Candidate Comparison
│   ├── notifications.html     # SNS Notification Log & AWS Health
│   └── apply.html             # Public Candidate Application Portal
├── static/
│   ├── css/style.css          # Responsive design system
│   ├── js/script.js           # Frontend API integration & interactivity
│   └── images/logo.svg        # Brand SVG icon
└── instance/
    └── demo_data.json         # Persistent local demo dataset (auto-created/seeded)
```

## 6. Application Architecture

```text
  [ Recruiter Browser / Applicant Portal ]
                    │  HTTP / JSON / Multipart Uploads
                    ▼
        [ Amazon EC2 (Gunicorn + Flask app.py) ]
          │  • Resume Parser (PDF/DOCX/TXT/MD)
          │  • AI Scoring Engine (Skills + Exp + Edu + TF-IDF Cosine)
          │  • REST API + Jinja2 HTML Views
          │
          ├──► (Boto3 via EC2 IAM Instance Profile — NO hardcoded keys)
          │        ├──► Amazon DynamoDB (3 tables + JobIdScoreIndex GSI)
          │        └──► Amazon SNS (Real-time recruiting alerts)
          │
          └──► (Local Demo Mode fallback when AWS is absent / APP_MODE=local)
                   ├──► instance/demo_data.json (atomic persistent JSON)
                   └──► Local SNS Simulator (logged in notifications list)
```

## 7. DynamoDB Table Design

| Table Name (Env Var) | Partition Key | Sort Key / GSI | Key Attributes |
| --- | --- | --- | --- |
| `ResumeSortingJobs` (`DYNAMODB_JOBS_TABLE`) | `job_id` (S) | — | `title`, `department`, `location`, `employment_type`, `status`, `min_experience`, `education_level`, `auto_shortlist_threshold`, `required_skills` (L), `preferred_skills` (L), `weights` (M), `description`, `created_at`, `updated_at` |
| `ResumeSortingCandidates` (`DYNAMODB_CANDIDATES_TABLE`) | `candidate_id` (S) | GSI `JobIdScoreIndex`: PK `job_id` (S), SK `score_total` (N) | `job_id`, `full_name`, `email`, `phone`, `location`, `current_title`, `resume_filename`, `resume_text`, `score_total`, `fit_label`, `score_breakdown` (M), `parsed_skills`, `matched_required_skills`, `missing_required_skills`, `matched_preferred_skills`, `experience_years`, `education_level`, `ai_summary`, `status`, `rating`, `notes` (L), `source`, `created_at`, `updated_at` |
| `ResumeSortingNotifications` (`DYNAMODB_NOTIFICATIONS_TABLE`) | `notification_id` (S) | — | `event_type`, `subject`, `message`, `recipient`, `related_id`, `job_id`, `channel`, `status`, `sns_message_id`, `created_at` |

### Creating DynamoDB Tables & SNS Topic (AWS CLI)

Run the reference script `aws/create_tables_cli.sh` (or execute the commands individually):

```bash
chmod +x aws/create_tables_cli.sh
AWS_REGION=us-east-1 ./aws/create_tables_cli.sh
```

Or create manually via AWS Console → **DynamoDB → Create table** using `PAY_PER_REQUEST` billing mode and the keys above.

## 8. IAM Role and Permission Requirements

Follow strict **least-privilege** access. Never create static IAM access keys or put credentials in code or `.env`.

1. Open **IAM → Policies → Create Policy → JSON**.
2. Paste `aws/iam-policy.json`, replacing `REGION` and `ACCOUNT_ID` with your actual AWS region and account ID.
3. Name the policy `ResumeSortingEC2LeastPrivilegePolicy`.
4. Create an **IAM Role** for **AWS Service → EC2**.
5. Attach `ResumeSortingEC2LeastPrivilegePolicy` and name the role `ResumeSortingEC2Role`.
6. Attach `ResumeSortingEC2Role` to your EC2 instance as its **Instance Profile** (Actions → Security → Modify IAM role).

## 9. SNS Topic Configuration

1. Open **Amazon SNS → Topics → Create topic → Standard**.
2. Name: `resume-sorting-alerts`.
3. Copy the Topic ARN (e.g., `arn:aws:sns:us-east-1:123456789012:resume-sorting-alerts`).
4. Add an **Email** (or SMS/Slack/SQS) subscription and confirm it via the verification email.
5. Set `SNS_TOPIC_ARN` in your EC2 environment.

Events published automatically:
- `NEW_APPLICATION` — Resume uploaded or submitted via `/apply`.
- `HIGH_MATCH_ALERT` — Candidate score meets/exceeds the job's `auto_shortlist_threshold`.
- `STATUS_CHANGED` — Candidate moved across pipeline stages (`New`, `Shortlisted`, `Interview`, `Hired`, `Rejected`).
- `BULK_SHORTLIST_SUMMARY` — Bulk status action performed.
- `JOB_CREATED` / `JOB_RERANKED` — Role added or applicants re-scored.
- `SYSTEM_TEST` — Manual test notification from `/notifications`.

## 10. Local Installation Instructions

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
python -m pip install --upgrade pip
pip install -r requirements.txt
```

On Linux / macOS:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 11. How to Run the Application Locally

```powershell
# Runs automatically in persistent Local Demo Mode when AWS isn't configured
python app.py
```

Open `http://127.0.0.1:5000` in your browser. Local demo records are persisted in `instance/demo_data.json` and survive server restarts.

## 12. AWS EC2 Deployment Steps

1. **Launch EC2 Instance**: Amazon Linux 2023 or Ubuntu 22.04 (`t3.small` or `t3.micro`).
2. **Security Group**: Allow inbound `TCP 22` (SSH from your IP), `TCP 80` (HTTP), and `TCP 443` (HTTPS if using TLS). Keep port `5000` internal behind Nginx if desired.
3. **Attach IAM Role**: Attach `ResumeSortingEC2Role` instance profile (no access keys!).
4. **Install System Packages & Deploy App**:
   ```bash
   sudo dnf update -y || sudo apt update -y
   sudo dnf install -y python3 python3-pip git || sudo apt install -y python3 python3-venv python3-pip git
   git clone <your-repo-url> /opt/resume-sorting
   cd /opt/resume-sorting
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
5. **Configure Non-Secret Environment Variables**:
   ```bash
   cp .env.example .env
   # Edit .env and set:
   # APP_MODE=aws
   # AWS_REGION=us-east-1
   # DYNAMODB_JOBS_TABLE=ResumeSortingJobs
   # DYNAMODB_CANDIDATES_TABLE=ResumeSortingCandidates
   # DYNAMODB_NOTIFICATIONS_TABLE=ResumeSortingNotifications
   # SNS_TOPIC_ARN=arn:aws:sns:us-east-1:<ACCOUNT_ID>:resume-sorting-alerts
   ```
6. **Start with Gunicorn**:
   ```bash
   gunicorn --workers 3 --bind 0.0.0.0:5000 app:app
   ```
   Optionally manage with a `systemd` service unit and place Nginx in front on port 80/443.

## 13. Environment Variable Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_MODE` | `auto` | `auto`, `aws`, or `local` |
| `HOST` | `127.0.0.1` | Bind host (`0.0.0.0` on EC2) |
| `PORT` | `5000` | Server port |
| `FLASK_DEBUG` | `0` | Enable Flask debug mode (`1` only in local dev) |
| `FLASK_SECRET_KEY` | Random ephemeral | Session/CSRF signing secret (set explicitly in prod) |
| `AWS_REGION` | `us-east-1` | AWS region for DynamoDB & SNS |
| `DYNAMODB_JOBS_TABLE` | `ResumeSortingJobs` | DynamoDB table name for job roles |
| `DYNAMODB_CANDIDATES_TABLE` | `ResumeSortingCandidates` | DynamoDB table name for candidates |
| `DYNAMODB_NOTIFICATIONS_TABLE` | `ResumeSortingNotifications` | DynamoDB table name for SNS logs |
| `SNS_TOPIC_ARN` | *(empty)* | Amazon SNS Topic ARN for live alerts |
| `LOCAL_DATA_PATH` | `instance/demo_data.json` | Persistent JSON store for Local Demo Mode |
| `MAX_UPLOAD_MB` | `10` | Maximum resume upload size in MB |

> **Security Note:** Do **not** set `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` in `.env` or source files. On EC2, Boto3 automatically retrieves temporary credentials from the attached IAM instance profile.

## 14. Testing Instructions

Verify health, CRUD, AI scoring, filtering, CSV export, and persistence locally:

```powershell
# Quick API smoke test while server is running
curl http://127.0.0.1:5000/api/health
curl http://127.0.0.1:5000/api/jobs
curl http://127.0.0.1:5000/api/candidates?sort=score_desc
curl http://127.0.0.1:5000/api/notifications
```

To verify AWS Cloud Mode on EC2 (after creating tables, topic, and attaching the IAM role):
1. Set `APP_MODE=aws` and `SNS_TOPIC_ARN`.
2. Visit `/notifications` and confirm **Active Mode** displays `AWS`, tables report `ACTIVE`, and clicking **Publish to Amazon SNS** returns status `Sent` with an AWS `MessageId`.
