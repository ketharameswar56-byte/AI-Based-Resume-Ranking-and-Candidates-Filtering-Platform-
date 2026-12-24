# TalentRank AI — AI-Based Resume Ranking and Candidate Filtering Platform

A full-stack, cloud-ready recruiting intelligence platform built with **Python (Flask)**, **Boto3**, **HTML5/CSS3/JavaScript**, **Amazon DynamoDB**, **Amazon SNS**, **AWS IAM Roles (Instance Profiles)**, and **Amazon EC2**.

---

## 1. Project Overview

Recruiters receive thousands of resumes, making manual screening slow, repetitive, and error-prone. **TalentRank AI** automates resume ingestion, entity/skill extraction, explainable weighted ranking, candidate filtering, centralized audit history, recruiter collaboration, AI chatbot querying, and automated Amazon SNS alerting.

---

## 2. Problem Statement

Recruiters receive thousands of resumes, and screening them by hand is slow, repetitive, and prone to human error. Many hiring systems also lack real-time processing, secure document storage, centralized candidate history, and intelligent assistance. This platform delivers a scalable, secure AWS-integrated system that automatically uploads, parses, and analyzes resumes, stores candidate data safely, and gives recruiters fast insights through a dashboard and AI chatbot.

---

## 3. Key Features

- **Recruiting Intelligence Dashboard (`/`)** — Live KPIs, AI match score distribution chart, hiring pipeline funnel, top ranked candidates, top skills supply-vs-demand breakdown, recent audit history, and recent SNS alerts.
- **Automated Resume Upload & Parsing (`/upload`)** — Batch drag-and-drop upload for `.pdf`, `.docx`, `.txt`, and `.md` files (or raw resume paste) with contact/title/experience/education extraction and 70+ normalized tech skills.
- **Explainable Multi-Factor AI Ranking** — Scores every candidate across **Skills Fit**, **Experience**, **Education**, and **Job Description Relevance** using customizable per-job weights.
- **Ranked Candidates Directory (`/candidates`)** — Live search, filter by job/stage/skill/minimum score, sort options, multi-select bulk stage updates, SNS shortlist digests, side-by-side comparison (2–3 candidates), and CSV export.
- **Candidate Intelligence Profile (`/candidates/<id>`)** — Score breakdown bars, matched/preferred/missing skills, strengths, gaps, AI-suggested interview questions, pipeline stage stepper, star rating, recruiter notes, cross-job re-scoring, resume download, and audit timeline.
- **Job Requisitions Console (`/jobs`)** — Full CRUD for open roles, required/preferred skills, custom scoring weights, SNS high-match alert thresholds, and one-click bulk re-ranking.
- **AI Recruiter Assistant (`/chatbot`)** — Context-aware chatbot querying live candidate/job data for top matches, skill gaps, pipeline summaries, comparisons, and interview questions.
- **Amazon SNS Alert Center (`/notifications`)** — Event log, event-type filters, manual test notification trigger, and live AWS integration health diagnostics.
- **Dual Runtime Mode (`demo` / `aws` / `auto`)** — Works immediately offline via persistent local JSON (`instance/demo_data.json`) and simulated SNS, or seamlessly connects to Amazon DynamoDB and Amazon SNS using an EC2 IAM Role.

---

## 4. Technology Stack

- **Backend:** Python 3.10+, Flask 3, Boto3, Werkzeug, pypdf, python-docx, Gunicorn
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (responsive desktop/tablet/mobile)
- **Database:** Amazon DynamoDB (AWS mode) / Local persistent JSON (`instance/demo_data.json` in Demo mode)
- **Notifications:** Amazon SNS (AWS mode) / Local simulated notification log (Demo mode)
- **Cloud Hosting:** Amazon EC2
- **Security & Access Management:** AWS IAM Roles & EC2 Instance Profiles (least privilege, zero hardcoded keys)

---

## 5. Project Folder Structure

```text
ai-resume-platform/
├── app.py                   # Single-file Flask backend (routes, AI parser, ranking engine, DynamoDB/SNS)
├── requirements.txt         # Python dependencies
├── .env.example             # Non-secret environment configuration template
├── .gitignore               # Git ignore rules
├── README.md                # Project & AWS deployment documentation
├── templates/
│   ├── base.html            # Shared responsive layout shell
│   ├── index.html           # Dashboard
│   ├── candidates.html      # Ranked candidates directory & filters
│   ├── candidate_detail.html# Detailed candidate profile & history
│   ├── upload.html          # Batch resume upload & text parser
│   ├── jobs.html            # Job requisitions & scoring weights
│   ├── chatbot.html         # AI recruiter chatbot
│   └── notifications.html   # SNS alert center & AWS status
├── static/
│   ├── css/style.css        # UI styling
│   ├── js/script.js         # Shared API client & UI helpers
│   └── images/logo.svg      # Brand logo
└── instance/
    ├── demo_data.json       # Auto-generated persistent local demo dataset
    └── uploads/             # Uploaded resume files (git-ignored)
```

---

## 6. Application Architecture

```text
Recruiter Browser (HTML5 / CSS3 / JS)
            │
            ▼
   Amazon EC2 (Gunicorn + Flask app.py)
            │  (IAM Instance Profile — Boto3 default credential chain)
            ├──► Amazon DynamoDB (Jobs, Candidates, Events, Notifications)
            └──► Amazon SNS Topic (High-Match Alerts, Stage Updates, Digests)
```

---

## 7. DynamoDB Table Design

| Table Name (env var) | Partition Key | Sort Key | Purpose |
| --- | --- | --- | --- |
| `ai_resume_jobs` (`DDB_TABLE_JOBS`) | `job_id` (S) | — | Job requisitions, skills, scoring weights, alert thresholds |
| `ai_resume_candidates` (`DDB_TABLE_CANDIDATES`) | `job_id` (S) | `candidate_id` (S) | Parsed candidate profiles, AI score breakdowns, notes, status |
| `ai_resume_events` (`DDB_TABLE_EVENTS`) | `entity_id` (S) | `event_timestamp` (S) | Centralized audit history per candidate/job |
| `ai_resume_notifications` (`DDB_TABLE_NOTIFICATIONS`) | `notification_id` (S) | — | Log of published/simulated SNS alerts |

### AWS CLI Table Creation Commands

```bash
REGION="us-east-1"

aws dynamodb create-table --region $REGION \
  --table-name ai_resume_jobs \
  --attribute-definitions AttributeName=job_id,AttributeType=S \
  --key-schema AttributeName=job_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name ai_resume_candidates \
  --attribute-definitions AttributeName=job_id,AttributeType=S AttributeName=candidate_id,AttributeType=S \
  --key-schema AttributeName=job_id,KeyType=HASH AttributeName=candidate_id,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name ai_resume_events \
  --attribute-definitions AttributeName=entity_id,AttributeType=S AttributeName=event_timestamp,AttributeType=S \
  --key-schema AttributeName=entity_id,KeyType=HASH AttributeName=event_timestamp,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table --region $REGION \
  --table-name ai_resume_notifications \
  --attribute-definitions AttributeName=notification_id,AttributeType=S \
  --key-schema AttributeName=notification_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST
```

---

## 8. IAM Role & Least-Privilege Policy

Create an IAM Role for **EC2** (e.g., `TalentRankAI-EC2-Role`), attach it via an **Instance Profile**, and assign the following least-privilege policy (replace `<REGION>` and `<ACCOUNT_ID>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "TalentRankDynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:DescribeTable",
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:Query",
        "dynamodb:Scan"
      ],
      "Resource": [
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/ai_resume_jobs",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/ai_resume_candidates",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/ai_resume_events",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/ai_resume_notifications"
      ]
    },
    {
      "Sid": "TalentRankSNSPublish",
      "Effect": "Allow",
      "Action": ["sns:Publish"],
      "Resource": "arn:aws:sns:<REGION>:<ACCOUNT_ID>:talentrank-ai-alerts"
    }
  ]
}
```

> **Security Guarantee:** Never hardcode `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` anywhere in the codebase or frontend. Boto3 automatically uses the attached EC2 IAM Instance Profile.

---

## 9. Amazon SNS Topic Configuration

```bash
aws sns create-topic --region us-east-1 --name talentrank-ai-alerts
aws sns subscribe --region us-east-1 \
  --topic-arn arn:aws:sns:us-east-1:<ACCOUNT_ID>:talentrank-ai-alerts \
  --protocol email \
  --notification-endpoint recruiter@example.com
```

Confirm the subscription email from AWS, then set `SNS_TOPIC_ARN` in your EC2 environment.

---

## 10. Environment Variables (Non-Secret)

See `.env.example` for all supported variables:

| Variable | Default | Description |
| --- | --- | --- |
| `APP_MODE` | `demo` | `demo` (local JSON), `aws` (DynamoDB + SNS), or `auto` |
| `AWS_REGION` | `us-east-1` | AWS region for DynamoDB & SNS |
| `DDB_TABLE_JOBS` | `ai_resume_jobs` | Jobs DynamoDB table |
| `DDB_TABLE_CANDIDATES` | `ai_resume_candidates` | Candidates DynamoDB table |
| `DDB_TABLE_EVENTS` | `ai_resume_events` | Events DynamoDB table |
| `DDB_TABLE_NOTIFICATIONS` | `ai_resume_notifications` | Notifications DynamoDB table |
| `SNS_TOPIC_ARN` | `""` | SNS Topic ARN for alerts |
| `FLASK_HOST` | `127.0.0.1` | Bind host (`0.0.0.0` behind Nginx on EC2) |
| `FLASK_PORT` | `5000` | Server port |
| `SECRET_KEY` | dev default | Strong random secret in production |
| `MAX_UPLOAD_MB` | `10` | Max upload size per request |

---

## 11. Local Installation & Execution

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

---

## 12. AWS EC2 Deployment Steps

1. Launch an **Ubuntu 22.04/24.04** or **Amazon Linux 2023** EC2 instance with Security Group allowing inbound TCP `22` (your IP) and `80`/`443` (or `5000` for testing).
2. Attach the `TalentRankAI-EC2-Role` IAM Instance Profile to the instance.
3. Clone this repository onto the instance and create `.venv`:
   ```bash
   git clone https://github.com/ketharameswar56-byte/AI-Based-Resume-Ranking-and-Candidates-Filtering-Platform-.git
   cd AI-Based-Resume-Ranking-and-Candidates-Filtering-Platform-
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. Export non-secret environment variables and start with Gunicorn:
   ```bash
   export APP_MODE=aws
   export AWS_REGION=us-east-1
   export SNS_TOPIC_ARN="arn:aws:sns:us-east-1:<ACCOUNT_ID>:talentrank-ai-alerts"
   export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
   gunicorn -w 2 -b 0.0.0.0:5000 app:app
   ```
5. *(Recommended)* Run Gunicorn as a `systemd` service behind Nginx with HTTPS (Let's Encrypt).

---

## 13. Testing

- Visit `/` (Dashboard), `/candidates`, `/upload`, `/jobs`, `/chatbot`, and `/notifications`.
- Check health endpoint: `GET /api/health` and diagnostics: `GET /api/status`.
- Upload a `.txt`, `.pdf`, or `.docx` resume (or paste sample resume text on `/upload`) and verify AI scoring, persistence across restarts, and simulated SNS logging.
