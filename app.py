"""
TalentRank AI — AI-Based Resume Ranking and Candidate Filtering Platform
Single-file Flask backend supporting both Local Demo Mode (persistent JSON)
and AWS Mode (Amazon DynamoDB + Amazon SNS via Boto3 IAM Instance Profile).

Security note:
- No AWS access keys or secret keys are hardcoded or accepted from users.
- In AWS mode, Boto3 uses its default credential provider chain (EC2 IAM Role).
- Environment variables are used strictly for non-secret configuration.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
)
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.utils import secure_filename

try:
    import boto3
    from botocore.config import Config as BotoConfig
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

    BOTO3_AVAILABLE = True
except ImportError:  # pragma: no cover
    boto3 = None
    BotoConfig = None
    BotoCoreError = ClientError = NoCredentialsError = Exception
    BOTO3_AVAILABLE = False

try:
    from pypdf import PdfReader

    PYPDF_AVAILABLE = True
except ImportError:  # pragma: no cover
    PdfReader = None
    PYPDF_AVAILABLE = False

try:
    from docx import Document as DocxDocument

    DOCX_AVAILABLE = True
except ImportError:  # pragma: no cover
    DocxDocument = None
    DOCX_AVAILABLE = False

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
UPLOAD_DIR = INSTANCE_DIR / "uploads"
DEMO_DATA_FILE = INSTANCE_DIR / "demo_data.json"

INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {"pdf", "docx", "txt", "md"}
VALID_STATUSES = ("new", "screening", "shortlisted", "interview", "offered", "rejected")
STATUS_LABELS = {
    "new": "New",
    "screening": "Screening",
    "shortlisted": "Shortlisted",
    "interview": "Interview",
    "offered": "Offered",
    "rejected": "Rejected",
}

EDUCATION_RANKS = {
    "high school": 1,
    "associate": 2,
    "bachelor": 3,
    "master": 4,
    "phd": 5,
}
EDUCATION_LABELS = {
    "high school": "High School",
    "associate": "Associate's Degree",
    "bachelor": "Bachelor's Degree",
    "master": "Master's Degree",
    "phd": "Ph.D. / Doctorate",
}

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "with", "will",
    "we", "you", "your", "our", "their", "they", "who", "role", "team", "work",
    "using", "build", "strong", "experience", "years", "year", "ability", "skills",
    "knowledge", "plus", "including", "across", "well", "such", "other", "more",
    "good", "high", "new", "end", "must", "can", "into", "also", "all", "etc",
}

# Curated skill taxonomy: canonical display name -> list of lowercase aliases
SKILL_TAXONOMY: dict[str, list[str]] = {
    # Cloud & AWS
    "AWS": ["aws", "amazon web services"],
    "Amazon EC2": ["ec2", "amazon ec2"],
    "Amazon DynamoDB": ["dynamodb", "amazon dynamodb"],
    "Amazon SNS": ["sns", "amazon sns"],
    "Amazon S3": ["s3", "amazon s3"],
    "AWS Lambda": ["aws lambda", "lambda", "serverless"],
    "AWS IAM": ["iam", "aws iam", "instance profile"],
    "Amazon RDS": ["rds", "amazon rds", "aurora"],
    "AWS CloudFormation": ["cloudformation", "cdk"],
    "Amazon SQS": ["sqs", "amazon sqs"],
    "AWS ECS/EKS": ["ecs", "eks", "fargate"],
    "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud", "google cloud platform"],
    # Languages & Frameworks
    "Python": ["python"],
    "Flask": ["flask"],
    "Django": ["django"],
    "FastAPI": ["fastapi"],
    "JavaScript": ["javascript", "es6", "ecmascript"],
    "TypeScript": ["typescript"],
    "Node.js": ["node.js", "nodejs", "node js"],
    "React": ["react", "reactjs", "react.js"],
    "Next.js": ["next.js", "nextjs"],
    "Vue.js": ["vue.js", "vuejs", "vue"],
    "Angular": ["angular"],
    "HTML5": ["html5", "html"],
    "CSS3": ["css3", "css", "sass", "tailwind", "tailwindcss"],
    "Java": ["java"],
    "Spring Boot": ["spring boot", "spring"],
    "Go": ["golang", "go language"],
    "C#": ["c#", ".net", "dotnet", "asp.net"],
    "C++": ["c++"],
    "PHP": ["php", "laravel"],
    "Ruby": ["ruby", "rails", "ruby on rails"],
    "REST API": ["rest api", "restful", "rest apis", "api design"],
    "GraphQL": ["graphql"],
    "Microservices": ["microservices", "microservice"],
    "WebSockets": ["websocket", "websockets"],
    # Data, AI & ML
    "Machine Learning": ["machine learning", "ml"],
    "Deep Learning": ["deep learning", "neural networks"],
    "NLP": ["nlp", "natural language processing", "text mining"],
    "LLMs": ["llm", "llms", "large language model", "generative ai", "genai", "openai", "bedrock"],
    "RAG": ["rag", "retrieval augmented generation"],
    "PyTorch": ["pytorch"],
    "TensorFlow": ["tensorflow", "keras"],
    "Scikit-Learn": ["scikit-learn", "sklearn"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"],
    "MySQL": ["mysql"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch", "opensearch"],
    "Apache Spark": ["spark", "pyspark", "apache spark"],
    "Airflow": ["airflow", "apache airflow"],
    "Kafka": ["kafka", "apache kafka"],
    "ETL": ["etl", "elt", "data pipeline", "data pipelines"],
    "Snowflake": ["snowflake"],
    "dbt": ["dbt"],
    "Tableau": ["tableau"],
    "Power BI": ["power bi", "powerbi"],
    "Data Visualization": ["data visualization", "matplotlib", "plotly", "d3.js"],
    "Statistics": ["statistics", "statistical modeling", "a/b testing", "hypothesis testing"],
    "Computer Vision": ["computer vision", "opencv"],
    "MLOps": ["mlops", "mlflow", "sagemaker", "model deployment"],
    "Boto3": ["boto3"],
    # DevOps & Security
    "Docker": ["docker", "containerization", "containers"],
    "Kubernetes": ["kubernetes", "k8s", "helm"],
    "Terraform": ["terraform", "iac", "infrastructure as code"],
    "CI/CD": ["ci/cd", "cicd", "github actions", "jenkins", "gitlab ci", "codepipeline"],
    "Linux": ["linux", "ubuntu", "bash", "shell scripting"],
    "Git": ["git", "github", "gitlab", "bitbucket"],
    "Prometheus": ["prometheus"],
    "Grafana": ["grafana"],
    "Datadog": ["datadog"],
    "CloudWatch": ["cloudwatch"],
    "Security": ["cybersecurity", "owasp", "rbac", "oauth", "oauth2", "jwt", "sso", "zero trust", "soc 2"],
    "Networking": ["vpc", "dns", "load balancing", "nginx", "tcp/ip", "http/https"],
    # Product, Design & Delivery
    "System Design": ["system design", "distributed systems", "scalability", "high availability"],
    "Testing": ["pytest", "unit testing", "integration testing", "selenium", "cypress", "playwright", "qa"],
    "Agile": ["agile", "scrum", "kanban", "jira"],
    "UI/UX": ["ui/ux", "figma", "wireframing", "user research", "accessibility", "wcag"],
    "Technical Writing": ["technical writing", "documentation", "confluence"],
    "Leadership": ["mentoring", "leadership", "team lead", "stakeholder management", "cross-functional"],
}

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("talentrank")

# Read non-secret environment configuration
APP_MODE_REQUESTED = os.environ.get("APP_MODE", "demo").strip().lower()
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()
DDB_TABLE_JOBS = os.environ.get("DDB_TABLE_JOBS", "ai_resume_jobs").strip()
DDB_TABLE_CANDIDATES = os.environ.get("DDB_TABLE_CANDIDATES", "ai_resume_candidates").strip()
DDB_TABLE_EVENTS = os.environ.get("DDB_TABLE_EVENTS", "ai_resume_events").strip()
DDB_TABLE_NOTIFICATIONS = os.environ.get("DDB_TABLE_NOTIFICATIONS", "ai_resume_notifications").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "10"))


# ---------------------------------------------------------------------------
# Utility Helpers
# ---------------------------------------------------------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def make_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def sanitize_for_dynamodb(value: Any) -> Any:
    """Convert floats to Decimal recursively for DynamoDB compatibility."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return Decimal("0")
        return Decimal(str(round(value, 2)))
    if isinstance(value, int):
        return value
    if isinstance(value, dict):
        return {str(k): sanitize_for_dynamodb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize_for_dynamodb(v) for v in value]
    return value


def deserialize_from_dynamodb(value: Any) -> Any:
    """Convert DynamoDB Decimals back to native int/float for JSON responses."""
    if isinstance(value, Decimal):
        if value % 1 == 0:
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {k: deserialize_from_dynamodb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [deserialize_from_dynamodb(v) for v in value]
    return value


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def csv_safe(val: Any) -> str:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    text = str(val if val is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def get_actor() -> str:
    actor = request.headers.get("X-Actor-Name", "").strip()
    if not actor:
        actor = "Sarah Chen (Lead Recruiter)"
    return actor[:80]


def normalize_weights(weights: dict[str, Any] | None) -> dict[str, float]:
    defaults = {"skills": 45.0, "experience": 25.0, "education": 10.0, "relevance": 20.0}
    if not isinstance(weights, dict):
        return defaults
    cleaned: dict[str, float] = {}
    for key, fallback in defaults.items():
        try:
            cleaned[key] = max(0.0, float(weights.get(key, fallback)))
        except (TypeError, ValueError):
            cleaned[key] = fallback
    total = sum(cleaned.values())
    if total <= 0:
        return defaults
    scaled = {k: round((v / total) * 100.0, 1) for k, v in cleaned.items()}
    diff = round(100.0 - sum(scaled.values()), 1)
    scaled["skills"] = round(scaled["skills"] + diff, 1)
    return scaled


def parse_skill_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    elif isinstance(raw, str):
        items = [x.strip() for x in re.split(r"[,;\n]+", raw) if x.strip()]
    else:
        items = []
    seen = set()
    result = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result[:40]


def canonicalize_skill(skill_name: str) -> str:
    low = skill_name.strip().lower()
    for canonical, aliases in SKILL_TAXONOMY.items():
        if low == canonical.lower() or low in aliases:
            return canonical
    return skill_name.strip()


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


# ---------------------------------------------------------------------------
# AI Resume Parsing & Multi-Factor Ranking Engine
# ---------------------------------------------------------------------------

def extract_text_from_bytes(file_bytes: bytes, ext: str) -> str:
    """Extract readable text from PDF, DOCX, TXT, or MD bytes."""
    ext = ext.lower()
    if ext in ("txt", "md"):
        for encoding in ("utf-8", "utf-16", "latin-1"):
            try:
                return file_bytes.decode(encoding)
            except UnicodeDecodeError:
                continue
        return file_bytes.decode("utf-8", errors="ignore")

    if ext == "pdf":
        if not PYPDF_AVAILABLE:
            raise ValueError("PDF parser (pypdf) is not installed.")
        reader = PdfReader(io.BytesIO(file_bytes))
        pages = []
        for page in reader.pages:
            try:
                txt = page.extract_text() or ""
                if txt.strip():
                    pages.append(txt)
            except Exception:
                continue
        text = "\n".join(pages).strip()
        if not text:
            raise ValueError("Could not extract text from PDF (file may be scanned image-only).")
        return text

    if ext == "docx":
        if not DOCX_AVAILABLE:
            raise ValueError("DOCX parser (python-docx) is not installed.")
        doc = DocxDocument(io.BytesIO(file_bytes))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        text = "\n".join(parts).strip()
        if not text:
            raise ValueError("No readable text found inside DOCX document.")
        return text

    raise ValueError(f"Unsupported file format: .{ext}")


def _extract_skills(text: str) -> list[str]:
    low = f" {text.lower()} "
    found: list[str] = []
    for canonical, aliases in SKILL_TAXONOMY.items():
        for alias in aliases:
            escaped = re.escape(alias)
            # Handle special chars like C++, C#, .NET, Node.js
            pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9+#])"
            if re.search(pattern, low):
                found.append(canonical)
                break
    return found


def _extract_email(text: str) -> str:
    match = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
    return match.group(0).lower() if match else ""


def _extract_phone(text: str) -> str:
    match = re.search(
        r"(?:\+?\d{1,3}[\s\-.]?)?\(?\d{3}\)?[\s\-.]\d{3}[\s\-.]\d{4}",
        text,
    )
    return match.group(0).strip() if match else ""


def _extract_name(text: str, filename: str = "") -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    skip_words = {
        "resume", "curriculum", "vitae", "cv", "profile", "summary", "contact",
        "experience", "education", "skills", "objective", "professional", "page",
    }
    for line in lines[:8]:
        cleaned = re.sub(r"[|•·,\-].*$", "", line).strip()
        if "@" in cleaned or any(ch.isdigit() for ch in cleaned):
            continue
        words = cleaned.split()
        if 2 <= len(words) <= 4 and all(w.replace(".", "").replace("-", "").isalpha() for w in words):
            if not any(w.lower() in skip_words for w in words):
                return " ".join(w.capitalize() if w.isupper() else w for w in words)

    if filename:
        stem = Path(filename).stem
        stem = re.sub(r"(?i)(resume|cv|final|updated|v\d+)", " ", stem)
        stem = re.sub(r"[_\-.]+", " ", stem).strip()
        if stem:
            return " ".join(w.capitalize() for w in stem.split()[:4])
    return "Unnamed Candidate"


def _extract_location(text: str) -> str:
    header = "\n".join(text.splitlines()[:12])
    match = re.search(
        r"\b([A-Z][a-zA-Z]+(?:\s[A-Z][a-zA-Z]+)?,\s?(?:[A-Z]{2}|USA|UK|India|Canada|Germany|Singapore|Remote))\b",
        header,
    )
    if match:
        return match.group(1)
    if re.search(r"\bremote\b", header, re.IGNORECASE):
        return "Remote"
    return "Not Specified"


def _extract_title(text: str) -> str:
    title_keywords = (
        "engineer", "developer", "architect", "scientist", "analyst", "manager",
        "designer", "lead", "specialist", "administrator", "consultant", "director",
        "devops", "sre", "programmer", "researcher",
    )
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for line in lines[1:10]:
        if "@" in line or "http" in line.lower() or len(line) > 72:
            continue
        cleaned = re.split(r"[|•·]", line)[0].strip()
        if 2 <= len(cleaned.split()) <= 7 and any(kw in cleaned.lower() for kw in title_keywords):
            return cleaned
    return "Software Professional"


def _extract_years_experience(text: str) -> float:
    low = text.lower()
    explicit = [
        float(m.group(1))
        for m in re.finditer(
            r"\b(\d{1,2}(?:\.\d)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:hands[\-\s]?on\s+|professional\s+|industry\s+)?experience\b",
            low,
        )
    ]
    current_year = datetime.now(timezone.utc).year
    date_ranges = re.findall(
        r"\b(19\d{2}|20\d{2})\s*(?:[\-–—]|to)\s*(present|current|now|19\d{2}|20\d{2})\b",
        low,
    )
    years_seen: set[int] = set()
    for start_s, end_s in date_ranges:
        start_y = int(start_s)
        end_y = current_year if end_s in ("present", "current", "now") else int(end_s)
        if 1990 <= start_y <= end_y <= current_year + 1 and (end_y - start_y) <= 35:
            for y in range(start_y, end_y):
                years_seen.add(y)

    ranged_total = float(len(years_seen))
    best_explicit = max(explicit) if explicit else 0.0
    if best_explicit and ranged_total:
        return round(min(30.0, max(best_explicit, ranged_total)), 1)
    if best_explicit:
        return round(min(30.0, best_explicit), 1)
    if ranged_total:
        return round(min(30.0, ranged_total), 1)
    return 1.0


def _extract_education(text: str) -> tuple[str, str]:
    low = text.lower()
    if re.search(r"\b(ph\.?d|doctorate|doctor of philosophy)\b", low):
        return "phd", "Ph.D. / Doctorate"
    if re.search(r"\b(master(?:'s)?|m\.?s\.?|m\.?tech|m\.?eng|mba|m\.?sc)\b", low):
        m = re.search(
            r"((?:Master(?:'s)?|M\.?S\.?|M\.?Tech|M\.?Sc|MBA)[^\n,;|]{0,50})",
            text,
            re.IGNORECASE,
        )
        return "master", (m.group(1).strip() if m else "Master's Degree")
    if re.search(r"\b(bachelor(?:'s)?|b\.?s\.?|b\.?tech|b\.?e\.?|b\.?sc|undergraduate)\b", low):
        m = re.search(
            r"((?:Bachelor(?:'s)?|B\.?S\.?|B\.?Tech|B\.?Sc|B\.?E\.?)[^\n,;|]{0,55})",
            text,
            re.IGNORECASE,
        )
        return "bachelor", (m.group(1).strip() if m else "Bachelor's Degree")
    if re.search(r"\b(associate(?:'s)?|a\.?s\.?|diploma)\b", low):
        return "associate", "Associate's Degree / Diploma"
    return "high school", "Not Specified"


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.\-]{1,}", text.lower())
    return [w.strip(".-") for w in words if len(w) > 2 and w not in STOP_WORDS]


def _keyword_relevance(resume_text: str, job: dict[str, Any]) -> float:
    job_corpus = " ".join(
        [
            job.get("title", ""),
            job.get("title", ""),  # boost title alignment
            job.get("description", ""),
            " ".join(job.get("required_skills", [])),
            " ".join(job.get("preferred_skills", [])),
        ]
    )
    job_tokens = Counter(_tokenize(job_corpus))
    res_tokens = Counter(_tokenize(resume_text))
    if not job_tokens or not res_tokens:
        return 50.0

    common = set(job_tokens) & set(res_tokens)
    dot = sum(job_tokens[t] * min(res_tokens[t], job_tokens[t] * 2) for t in common)
    mag_j = math.sqrt(sum(v * v for v in job_tokens.values()))
    mag_r = math.sqrt(sum(min(v, 5) ** 2 for v in res_tokens.values()))
    cosine = dot / (mag_j * mag_r) if (mag_j and mag_r) else 0.0

    coverage = len(common) / max(1, len(job_tokens))
    # Smoothly scale cosine + token coverage into 0-100
    raw = (cosine * 0.65 + coverage * 0.35) * 180.0
    return round(max(15.0, min(99.0, raw)), 1)


def score_candidate_against_job(candidate_data: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """Compute explainable weighted score breakdown, strengths, gaps, and interview prompts."""
    weights = normalize_weights(job.get("weights"))
    req_skills = [canonicalize_skill(s) for s in job.get("required_skills", [])]
    pref_skills = [canonicalize_skill(s) for s in job.get("preferred_skills", [])]

    cand_skills_raw = candidate_data.get("skills", [])
    cand_skills = [canonicalize_skill(s) for s in cand_skills_raw]
    cand_skills_lower = {s.lower(): s for s in cand_skills}

    resume_text = candidate_data.get("full_text") or candidate_data.get("raw_text_excerpt", "")
    resume_low = resume_text.lower()

    def has_skill(skill: str) -> bool:
        sl = skill.lower()
        if sl in cand_skills_lower:
            return True
        if sl in resume_low:
            return True
        for canonical, aliases in SKILL_TAXONOMY.items():
            if sl == canonical.lower():
                if any(re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9+#])", resume_low) for a in aliases):
                    return True
        return False

    matched_req = [s for s in req_skills if has_skill(s)]
    missing_req = [s for s in req_skills if s not in matched_req]
    matched_pref = [s for s in pref_skills if has_skill(s)]

    # 1. Skills Score
    if req_skills:
        req_ratio = len(matched_req) / len(req_skills)
    else:
        req_ratio = 0.8
    if pref_skills:
        pref_ratio = len(matched_pref) / len(pref_skills)
        skills_score = (req_ratio * 82.0) + (pref_ratio * 18.0)
    else:
        skills_score = req_ratio * 100.0
    skills_score = round(min(100.0, max(5.0, skills_score)), 1)

    # 2. Experience Score
    min_exp = float(job.get("min_experience", 0) or 0)
    cand_exp = float(candidate_data.get("years_experience", 0) or 0)
    if min_exp <= 0:
        exp_score = 92.0 if cand_exp >= 1 else 75.0
    elif cand_exp >= min_exp:
        bonus = min(15.0, (cand_exp - min_exp) * 3.5)
        exp_score = min(100.0, 85.0 + bonus)
    else:
        exp_score = max(20.0, (cand_exp / min_exp) * 84.0)
    exp_score = round(exp_score, 1)

    # 3. Education Score
    req_edu_key = (job.get("education_level") or "bachelor").strip().lower()
    req_rank = EDUCATION_RANKS.get(req_edu_key, 3)
    cand_edu_key = (candidate_data.get("education_level") or "").strip().lower()
    if not cand_edu_key:
        cand_edu_key, _ = _extract_education(candidate_data.get("education", ""))
    cand_rank = EDUCATION_RANKS.get(cand_edu_key, 2)
    if cand_rank >= req_rank:
        edu_score = min(100.0, 90.0 + (cand_rank - req_rank) * 5.0)
    elif req_rank - cand_rank == 1:
        edu_score = 72.0
    else:
        edu_score = 50.0
    edu_score = round(edu_score, 1)

    # 4. Keyword & Context Relevance
    relevance_score = _keyword_relevance(resume_text, job)

    overall_score = round(
        (skills_score * weights["skills"]
         + exp_score * weights["experience"]
         + edu_score * weights["education"]
         + relevance_score * weights["relevance"])
        / 100.0,
        1,
    )

    # Build explainable strengths & gaps
    strengths: list[str] = []
    gaps: list[str] = []

    if matched_req:
        top_m = ", ".join(matched_req[:5])
        strengths.append(f"Matched {len(matched_req)}/{len(req_skills)} required skills ({top_m}).")
    if matched_pref:
        strengths.append(f"Bonus preferred skills: {', '.join(matched_pref[:4])}.")
    if cand_exp >= min_exp and min_exp > 0:
        strengths.append(f"Exceeds or meets experience requirement ({cand_exp:g} yrs vs. {min_exp:g} yrs min).")
    if cand_rank >= req_rank:
        strengths.append(f"Meets education benchmark ({candidate_data.get('education', EDUCATION_LABELS.get(cand_edu_key, 'Degree'))}).")
    if relevance_score >= 70:
        strengths.append(f"Strong semantic alignment with job description ({relevance_score:.0f}% relevance).")

    if missing_req:
        gaps.append(f"Missing required skill(s): {', '.join(missing_req[:5])}.")
    if cand_exp < min_exp:
        gaps.append(f"Experience below target by {round(min_exp - cand_exp, 1):g} year(s) ({cand_exp:g} vs. {min_exp:g} yrs).")
    if cand_rank < req_rank:
        gaps.append(f"Education level below preferred ({EDUCATION_LABELS.get(req_edu_key, req_edu_key)}).")
    if relevance_score < 45:
        gaps.append("Low domain keyword overlap with the job description — verify practical background.")

    if not strengths:
        strengths.append("Resume parsed cleanly; recommend manual review for transferable experience.")
    if not gaps:
        gaps.append("No major gaps detected against core job requirements.")

    # Tailored interview questions
    interview_questions: list[str] = []
    if matched_req:
        interview_questions.append(
            f"Walk us through a production project where you used {matched_req[0]}"
            + (f" and {matched_req[1]}" if len(matched_req) > 1 else "")
            + " at scale."
        )
    if missing_req:
        interview_questions.append(
            f"This role relies on {missing_req[0]}. What adjacent technologies have you used, and how quickly could you ramp up?"
        )
    interview_questions.append(
        f"Describe the most challenging architectural or delivery tradeoff you made as a {candidate_data.get('current_title', 'team member')}."
    )

    if overall_score >= 85:
        fit_label = "Strong Match"
    elif overall_score >= 70:
        fit_label = "Good Match"
    elif overall_score >= 55:
        fit_label = "Moderate Match"
    else:
        fit_label = "Low Match"

    summary = (
        f"{fit_label} ({overall_score:.1f}%) for {job.get('title', 'the role')}. "
        f"Satisfies {len(matched_req)} of {len(req_skills)} required skills with "
        f"{cand_exp:g} years of experience."
    )

    return {
        "overall_score": overall_score,
        "fit_label": fit_label,
        "score_breakdown": {
            "skills": skills_score,
            "experience": exp_score,
            "education": edu_score,
            "relevance": relevance_score,
        },
        "matched_skills": matched_req,
        "missing_skills": missing_req,
        "preferred_matched": matched_pref,
        "strengths": strengths,
        "gaps": gaps,
        "interview_questions": interview_questions,
        "summary": summary,
    }


def parse_resume_to_candidate(
    text: str,
    job: dict[str, Any],
    file_name: str = "pasted_resume.txt",
    file_type: str = "txt",
    file_size: int = 0,
    stored_filename: str = "",
    source: str = "Portal Upload",
) -> dict[str, Any]:
    """Parse raw resume text and score it against the target job requisition."""
    now = utc_now_iso()
    full_name = _extract_name(text, file_name)
    email = _extract_email(text)
    phone = _extract_phone(text)
    location = _extract_location(text)
    current_title = _extract_title(text)
    years_exp = _extract_years_experience(text)
    edu_level, edu_label = _extract_education(text)
    skills = _extract_skills(text)

    candidate: dict[str, Any] = {
        "candidate_id": make_id("cand"),
        "job_id": job["job_id"],
        "job_title": job["title"],
        "full_name": full_name,
        "email": email or f"{re.sub(r'[^a-z0-9]+', '.', full_name.lower()).strip('.')}@applicant.example",
        "phone": phone or "Not provided",
        "location": location,
        "current_title": current_title,
        "years_experience": years_exp,
        "education": edu_label,
        "education_level": edu_level,
        "skills": skills,
        "raw_text_excerpt": text[:3500],
        "full_text": text[:12000],
        "file_name": file_name,
        "stored_filename": stored_filename,
        "file_type": file_type.lower(),
        "file_size": file_size,
        "status": "new",
        "rating": 0,
        "source": source,
        "recruiter_notes": [],
        "uploaded_at": now,
        "updated_at": now,
    }
    scored = score_candidate_against_job(candidate, job)
    candidate.update(scored)
    # Trim full_text from storage payload (keep concise excerpt for DynamoDB 400KB safety)
    candidate.pop("full_text", None)
    return candidate


# ---------------------------------------------------------------------------
# Realistic Seed Data for Local Demo Mode
# ---------------------------------------------------------------------------

def build_seed_data() -> dict[str, Any]:
    """Generate realistic HR / resume-ranking sample dataset in instance/demo_data.json."""
    jobs = [
        {
            "job_id": "job-cloud-001",
            "title": "Senior AWS Cloud Engineer",
            "department": "Cloud Platform",
            "location": "Remote (US)",
            "employment_type": "Full-time",
            "status": "open",
            "min_experience": 5,
            "education_level": "bachelor",
            "alert_threshold": 80,
            "required_skills": ["AWS", "Python", "Amazon DynamoDB", "Docker", "Terraform", "AWS IAM"],
            "preferred_skills": ["Amazon EC2", "Amazon SNS", "Kubernetes", "CI/CD", "CloudWatch"],
            "weights": {"skills": 45, "experience": 25, "education": 10, "relevance": 20},
            "description": (
                "Lead the design and operation of highly available AWS serverless and EC2-based "
                "platforms. Build Python automation using Boto3, manage least-privilege IAM policies, "
                "model scalable DynamoDB tables, configure SNS event pipelines, and standardize "
                "deployments with Terraform and Docker."
            ),
            "created_at": "2026-12-01T09:00:00Z",
            "updated_at": "2026-12-18T14:30:00Z",
        },
        {
            "job_id": "job-ai-002",
            "title": "Applied AI / NLP Engineer",
            "department": "AI Intelligence",
            "location": "Austin, TX (Hybrid)",
            "employment_type": "Full-time",
            "status": "open",
            "min_experience": 3,
            "education_level": "master",
            "alert_threshold": 78,
            "required_skills": ["Python", "Machine Learning", "NLP", "LLMs", "PyTorch", "REST API"],
            "preferred_skills": ["RAG", "AWS", "Docker", "Scikit-Learn", "FastAPI"],
            "weights": {"skills": 50, "experience": 20, "education": 15, "relevance": 15},
            "description": (
                "Build production resume parsing, semantic ranking, and conversational recruiter "
                "assistant pipelines using Python, NLP, PyTorch, and modern LLMs. Deploy resilient "
                "REST APIs and RAG evaluation workflows on cloud infrastructure."
            ),
            "created_at": "2026-12-03T11:15:00Z",
            "updated_at": "2026-12-19T10:00:00Z",
        },
        {
            "job_id": "job-fs-003",
            "title": "Full-Stack Python Developer",
            "department": "Product Engineering",
            "location": "New York, NY",
            "employment_type": "Full-time",
            "status": "open",
            "min_experience": 3,
            "education_level": "bachelor",
            "alert_threshold": 78,
            "required_skills": ["Python", "Flask", "JavaScript", "HTML5", "CSS3", "SQL"],
            "preferred_skills": ["React", "AWS", "Boto3", "Git", "Testing"],
            "weights": {"skills": 45, "experience": 20, "education": 10, "relevance": 25},
            "description": (
                "Develop intuitive recruiting dashboards and high-reliability REST APIs using Flask, "
                "JavaScript, HTML5, CSS3, and SQL/DynamoDB. Collaborate closely with UX designers and "
                "cloud architects to deliver fast, accessible hiring tools."
            ),
            "created_at": "2026-12-05T13:45:00Z",
            "updated_at": "2026-12-20T16:20:00Z",
        },
        {
            "job_id": "job-de-004",
            "title": "Data Platform Engineer",
            "department": "Data & Analytics",
            "location": "Seattle, WA",
            "employment_type": "Full-time",
            "status": "paused",
            "min_experience": 4,
            "education_level": "bachelor",
            "alert_threshold": 80,
            "required_skills": ["Python", "SQL", "ETL", "Apache Spark", "PostgreSQL", "AWS"],
            "preferred_skills": ["Airflow", "Snowflake", "Kafka", "Docker", "Terraform"],
            "weights": {"skills": 45, "experience": 25, "education": 10, "relevance": 20},
            "description": (
                "Architect reliable batch and streaming ETL pipelines powering analytics dashboards "
                "and ML feature stores. Maintain PostgreSQL, Spark, and AWS data services."
            ),
            "created_at": "2026-11-28T08:00:00Z",
            "updated_at": "2026-12-16T12:00:00Z",
        },
    ]

    job_map = {j["job_id"]: j for j in jobs}

    seed_profiles = [
        (
            "job-cloud-001", "cand-1001", "Elena Rostova", "elena.rostova@proton.example",
            "(415) 555-0142", "San Francisco, CA", "Staff Cloud Infrastructure Engineer", 8.0,
            "master", "M.S. in Computer Science, Stanford University",
            ["AWS", "Amazon EC2", "Amazon DynamoDB", "Amazon SNS", "AWS IAM", "Python", "Boto3",
             "Docker", "Kubernetes", "Terraform", "CI/CD", "CloudWatch", "Linux", "Security"],
            "shortlisted", 5, "LinkedIn Sourcing", "2026-12-18T10:15:00Z",
            "Elena Rostova | San Francisco, CA | elena.rostova@proton.example\n"
            "Staff Cloud Infrastructure Engineer with 8+ years of experience designing multi-region AWS platforms.\n"
            "Led migration of 40 microservices onto Amazon EC2, DynamoDB, and serverless Lambda using Terraform and Docker.\n"
            "Implemented least-privilege AWS IAM instance profiles, Amazon SNS event alerts, CloudWatch dashboards, and CI/CD pipelines in Python/Boto3.\n"
            "Reduced cloud deployment times by 68% and improved SLA availability to 99.98%.",
            [{"id": "note-1", "author": "Sarah Chen (Lead Recruiter)", "text": "Exceptional IAM + DynamoDB architecture background. Hiring manager excited to fast-track.", "created_at": "2026-12-19T09:10:00Z"}],
        ),
        (
            "job-cloud-001", "cand-1002", "Marcus Vance", "marcus.vance@cloudmail.example",
            "(206) 555-0198", "Seattle, WA", "Senior DevOps & AWS Engineer", 6.5,
            "bachelor", "B.S. in Software Engineering, University of Washington",
            ["AWS", "Amazon EC2", "Amazon DynamoDB", "AWS IAM", "Python", "Docker",
             "Terraform", "CI/CD", "Git", "Linux", "Prometheus", "Grafana"],
            "interview", 4, "Employee Referral", "2026-12-17T15:40:00Z",
            "Marcus Vance | Seattle, WA | marcus.vance@cloudmail.example\n"
            "Senior DevOps Engineer with 6.5 years of experience automating AWS environments.\n"
            "Built Terraform modules for VPC, EC2 autoscaling groups, DynamoDB tables, and IAM roles.\n"
            "Automated CI/CD deployment workflows with GitHub Actions, Docker, and Python scripting.\n"
            "Strong observability expertise using Prometheus, Grafana, and Linux systems.",
            [{"id": "note-2", "author": "Marcus Vance (Hiring Manager)", "text": "Technical screen scheduled for Thursday at 2 PM EST.", "created_at": "2026-12-20T11:20:00Z"}],
        ),
        (
            "job-cloud-001", "cand-1003", "Priya Nair", "priya.nair@techmail.example",
            "(512) 555-0174", "Austin, TX", "Cloud Systems Engineer", 5.0,
            "bachelor", "B.Tech in Information Technology, Anna University",
            ["AWS", "Amazon S3", "Amazon EC2", "Amazon SNS", "Python", "Boto3",
             "Docker", "Linux", "REST API", "Flask", "Git"],
            "screening", 4, "Career Portal", "2026-12-19T08:05:00Z",
            "Priya Nair | Austin, TX | priya.nair@techmail.example\n"
            "Cloud Systems Engineer with 5 years of experience deploying Flask APIs on Amazon EC2.\n"
            "Integrated Boto3 with Amazon S3, Amazon SNS notification topics, and CloudWatch alarms.\n"
            "Containerized internal tooling with Docker and Linux shell scripts. Exploring Terraform certification.",
            [],
        ),
        (
            "job-cloud-001", "cand-1004", "David Kim", "david.kim@webdev.example",
            "(312) 555-0133", "Chicago, IL", "Backend Developer", 3.5,
            "bachelor", "B.S. in Computer Science, UIUC",
            ["Python", "AWS", "Docker", "PostgreSQL", "SQL", "REST API", "Git"],
            "new", 3, "Indeed", "2026-12-21T07:50:00Z",
            "David Kim | Chicago, IL | david.kim@webdev.example\n"
            "Backend Developer with 3.5 years of experience building REST APIs in Python and PostgreSQL.\n"
            "Managed containerized deployments using Docker and introductory AWS EC2 services.",
            [],
        ),
        (
            "job-ai-002", "cand-2001", "Dr. Aisha Patel", "aisha.patel@ailabs.example",
            "(650) 555-0166", "Austin, TX", "Senior NLP Research Engineer", 7.0,
            "phd", "Ph.D. in Machine Learning & NLP, UT Austin",
            ["Python", "Machine Learning", "Deep Learning", "NLP", "LLMs", "RAG",
             "PyTorch", "Scikit-Learn", "FastAPI", "REST API", "AWS", "Docker", "MLOps"],
            "offered", 5, "Direct Outreach", "2026-12-14T13:00:00Z",
            "Dr. Aisha Patel | Austin, TX | aisha.patel@ailabs.example\n"
            "Senior NLP Research Engineer with 7 years of experience deploying production LLMs and RAG pipelines.\n"
            "Architected semantic resume ranking and document extraction systems in PyTorch, FastAPI, and AWS.\n"
            "Published 6 peer-reviewed papers on transformer fine-tuning and information retrieval.",
            [{"id": "note-3", "author": "Sarah Chen (Lead Recruiter)", "text": "Final panel unanimously recommended offer. Verbal offer sent!", "created_at": "2026-12-21T16:45:00Z"}],
        ),
        (
            "job-ai-002", "cand-2002", "Lucas Meyer", "lucas.meyer@datahub.example",
            "(617) 555-0129", "Boston, MA", "Machine Learning Engineer", 4.5,
            "master", "M.S. in Data Science, Northeastern University",
            ["Python", "Machine Learning", "NLP", "LLMs", "PyTorch", "TensorFlow",
             "Scikit-Learn", "Pandas", "NumPy", "REST API", "Docker"],
            "shortlisted", 4, "LinkedIn Sourcing", "2026-12-18T12:25:00Z",
            "Lucas Meyer | Boston, MA | lucas.meyer@datahub.example\n"
            "Machine Learning Engineer with 4.5 years of experience in NLP classification and ranking.\n"
            "Built custom entity extractors with PyTorch and Scikit-Learn exposed via REST APIs.\n"
            "Hands-on with LLM prompt evaluation and Docker deployment pipelines.",
            [],
        ),
        (
            "job-ai-002", "cand-2003", "Hannah Brooks", "hannah.brooks@analytics.example",
            "(303) 555-0118", "Denver, CO", "Data Scientist", 3.0,
            "bachelor", "B.S. in Applied Mathematics, CU Boulder",
            ["Python", "Machine Learning", "Scikit-Learn", "Pandas", "NumPy", "SQL", "Tableau", "Statistics"],
            "screening", 3, "Career Portal", "2026-12-20T09:30:00Z",
            "Hannah Brooks | Denver, CO | hannah.brooks@analytics.example\n"
            "Data Scientist with 3 years of experience building churn prediction models and A/B testing frameworks.\n"
            "Proficient in Python, Pandas, Scikit-Learn, SQL, and Tableau dashboards. Looking to pivot deeper into NLP and LLMs.",
            [],
        ),
        (
            "job-fs-003", "cand-3001", "Sofia Alvarez", "sofia.alvarez@fullstack.example",
            "(212) 555-0181", "New York, NY", "Senior Full-Stack Engineer", 6.0,
            "bachelor", "B.S. in Computer Science, Columbia University",
            ["Python", "Flask", "JavaScript", "TypeScript", "React", "HTML5", "CSS3",
             "SQL", "PostgreSQL", "AWS", "Boto3", "Git", "Testing", "REST API"],
            "interview", 5, "Career Portal", "2026-12-16T14:10:00Z",
            "Sofia Alvarez | New York, NY | sofia.alvarez@fullstack.example\n"
            "Senior Full-Stack Engineer with 6 years of experience delivering high-throughput web apps with Flask, React, JavaScript, HTML5, CSS3, and SQL.\n"
            "Integrated AWS DynamoDB and SNS notifications using Boto3 for real-time enterprise dashboards.\n"
            "Advocate for automated pytest coverage, accessible UI/UX, and clean REST API design.",
            [{"id": "note-4", "author": "Marcus Vance (Hiring Manager)", "text": "Strong live coding round. Final system design review next Tuesday.", "created_at": "2026-12-21T10:00:00Z"}],
        ),
        (
            "job-fs-003", "cand-3002", "Noah Takahashi", "noah.takahashi@devmail.example",
            "(646) 555-0155", "New York, NY", "Python Web Developer", 4.0,
            "bachelor", "B.S. in Information Systems, NYU",
            ["Python", "Flask", "Django", "JavaScript", "HTML5", "CSS3", "SQL", "MySQL", "Git", "REST API"],
            "shortlisted", 4, "LinkedIn Sourcing", "2026-12-19T16:15:00Z",
            "Noah Takahashi | New York, NY | noah.takahashi@devmail.example\n"
            "Python Web Developer with 4 years of experience creating customer portals in Flask, Django, HTML5, CSS3, and JavaScript.\n"
            "Experienced with relational SQL schemas, REST API optimization, and collaborative Git workflows.",
            [],
        ),
        (
            "job-fs-003", "cand-3003", "Liam O'Connor", "liam.oconnor@mail.example",
            "(917) 555-0149", "Brooklyn, NY", "Junior Frontend Developer", 1.5,
            "associate", "Associate's Degree in Web Development",
            ["JavaScript", "HTML5", "CSS3", "React", "Git", "UI/UX"],
            "rejected", 2, "Indeed", "2026-12-12T11:40:00Z",
            "Liam O'Connor | Brooklyn, NY | liam.oconnor@mail.example\n"
            "Junior Frontend Developer with 1.5 years of experience crafting responsive UIs with HTML5, CSS3, JavaScript, and React.\n"
            "Learning backend Python fundamentals.",
            [{"id": "note-5", "author": "Sarah Chen (Lead Recruiter)", "text": "Great frontend potential, but role requires production Flask/SQL experience.", "created_at": "2026-12-15T14:20:00Z"}],
        ),
        (
            "job-de-004", "cand-4001", "Omar Hassan", "omar.hassan@dataeng.example",
            "(206) 555-0188", "Seattle, WA", "Lead Data Engineer", 6.0,
            "master", "M.S. in Computer Engineering, Georgia Tech",
            ["Python", "SQL", "ETL", "Apache Spark", "PostgreSQL", "AWS", "Airflow",
             "Snowflake", "Kafka", "Docker", "Terraform"],
            "shortlisted", 5, "Employee Referral", "2026-12-15T09:05:00Z",
            "Omar Hassan | Seattle, WA | omar.hassan@dataeng.example\n"
            "Lead Data Engineer with 6 years of experience running Apache Spark, Airflow, and Kafka ETL pipelines on AWS.\n"
            "Optimized PostgreSQL and Snowflake data warehouses serving 120+ internal analysts.",
            [],
        ),
        (
            "job-de-004", "cand-4002", "Grace Chen", "grace.chen@clouddata.example",
            "(425) 555-0162", "Bellevue, WA", "Analytics Engineer", 4.0,
            "bachelor", "B.S. in Statistics, University of Michigan",
            ["Python", "SQL", "PostgreSQL", "ETL", "dbt", "Snowflake", "Tableau", "AWS"],
            "screening", 4, "Career Portal", "2026-12-18T17:10:00Z",
            "Grace Chen | Bellevue, WA | grace.chen@clouddata.example\n"
            "Analytics Engineer with 4 years of experience transforming datasets with Python, SQL, dbt, and Snowflake.\n"
            "Maintained AWS ETL workflows and executive Tableau dashboards.",
            [],
        ),
    ]

    candidates = []
    events = []
    for (
        job_id, cid, name, email, phone, location, title, exp,
        edu_lvl, edu_lbl, skills, status, rating, source, uploaded_at, raw_text, notes
    ) in seed_profiles:
        job = job_map[job_id]
        cand = {
            "candidate_id": cid,
            "job_id": job_id,
            "job_title": job["title"],
            "full_name": name,
            "email": email,
            "phone": phone,
            "location": location,
            "current_title": title,
            "years_experience": exp,
            "education": edu_lbl,
            "education_level": edu_lvl,
            "skills": skills,
            "raw_text_excerpt": raw_text,
            "file_name": f"{name.lower().replace(' ', '_').replace('.', '')}_resume.pdf",
            "stored_filename": "",
            "file_type": "pdf",
            "file_size": 148000 + (hash(cid) % 95000),
            "status": status,
            "rating": rating,
            "source": source,
            "recruiter_notes": notes,
            "uploaded_at": uploaded_at,
            "updated_at": uploaded_at,
        }
        cand.update(score_candidate_against_job(cand, job))
        candidates.append(cand)

        events.append({
            "entity_id": cid,
            "event_timestamp": uploaded_at,
            "event_id": make_id("evt"),
            "entity_type": "candidate",
            "action": "resume_uploaded",
            "actor": "AI Parser Pipeline",
            "details": f"Parsed {cand['file_name']} and scored {cand['overall_score']:.1f}% against {job['title']}.",
            "metadata": {"job_id": job_id, "score": cand["overall_score"]},
            "created_at": uploaded_at,
        })
        if status != "new":
            events.append({
                "entity_id": cid,
                "event_timestamp": uploaded_at[:11] + "18:00:00Z",
                "event_id": make_id("evt"),
                "entity_type": "candidate",
                "action": "status_changed",
                "actor": "Sarah Chen (Lead Recruiter)",
                "details": f"Status updated to {STATUS_LABELS.get(status, status)}.",
                "metadata": {"status": status, "job_id": job_id},
                "created_at": uploaded_at[:11] + "18:00:00Z",
            })

    events.append({
        "entity_id": "job-cloud-001",
        "event_timestamp": "2026-12-01T09:00:00Z",
        "event_id": make_id("evt"),
        "entity_type": "job",
        "action": "job_created",
        "actor": "Marcus Vance (Hiring Manager)",
        "details": "Created requisition 'Senior AWS Cloud Engineer' with 6 required skills.",
        "metadata": {"job_id": "job-cloud-001"},
        "created_at": "2026-12-01T09:00:00Z",
    })

    notifications = [
        {
            "notification_id": "notif-9001",
            "event_type": "high_match_alert",
            "subject": "[TalentRank AI] High-Match Candidate: Elena Rostova (Senior AWS Cloud Engineer)",
            "message": "Elena Rostova scored strongly against Senior AWS Cloud Engineer. Review profile and consider fast-tracking to technical interview.",
            "channel": "Amazon SNS (Simulated)",
            "topic_arn": SNS_TOPIC_ARN or "local://simulated-talentrank-alerts",
            "mode": "simulated",
            "status": "delivered",
            "aws_message_id": "",
            "related_candidate_id": "cand-1001",
            "related_job_id": "job-cloud-001",
            "created_at": "2026-12-18T10:15:30Z",
        },
        {
            "notification_id": "notif-9002",
            "event_type": "status_changed",
            "subject": "[TalentRank AI] Offer Extended: Dr. Aisha Patel",
            "message": "Candidate Dr. Aisha Patel moved to Offered for Applied AI / NLP Engineer by Sarah Chen (Lead Recruiter).",
            "channel": "Amazon SNS (Simulated)",
            "topic_arn": SNS_TOPIC_ARN or "local://simulated-talentrank-alerts",
            "mode": "simulated",
            "status": "delivered",
            "aws_message_id": "",
            "related_candidate_id": "cand-2001",
            "related_job_id": "job-ai-002",
            "created_at": "2026-12-21T16:46:00Z",
        },
        {
            "notification_id": "notif-9003",
            "event_type": "status_changed",
            "subject": "[TalentRank AI] Interview Scheduled: Sofia Alvarez",
            "message": "Candidate Sofia Alvarez moved to Interview stage for Full-Stack Python Developer.",
            "channel": "Amazon SNS (Simulated)",
            "topic_arn": SNS_TOPIC_ARN or "local://simulated-talentrank-alerts",
            "mode": "simulated",
            "status": "delivered",
            "aws_message_id": "",
            "related_candidate_id": "cand-3001",
            "related_job_id": "job-fs-003",
            "created_at": "2026-12-20T13:12:00Z",
        },
    ]

    return {
        "jobs": jobs,
        "candidates": candidates,
        "events": events,
        "notifications": notifications,
    }


# ---------------------------------------------------------------------------
# Storage Abstraction: Local Demo JSON vs. Amazon DynamoDB
# ---------------------------------------------------------------------------

class DemoJSONStorage:
    """Thread-safe persistent local JSON storage stored in instance/demo_data.json."""

    mode = "demo"

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        with self._lock:
            if not self.path.exists() or self.path.stat().st_size == 0:
                self._write(build_seed_data())

    def _read(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                for key in ("jobs", "candidates", "events", "notifications"):
                    data.setdefault(key, [])
                return data
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Failed reading %s (%s); regenerating seed data.", self.path, exc)
                data = build_seed_data()
                self._write(data)
                return data

    def _write(self, data: dict[str, Any]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp_path, self.path)

    # Jobs
    def list_jobs(self) -> list[dict[str, Any]]:
        return sorted(self._read()["jobs"], key=lambda j: j.get("created_at", ""), reverse=True)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return next((j for j in self._read()["jobs"] if j["job_id"] == job_id), None)

    def save_job(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            jobs = data["jobs"]
            idx = next((i for i, j in enumerate(jobs) if j["job_id"] == job["job_id"]), None)
            if idx is None:
                jobs.append(job)
            else:
                jobs[idx] = job
            self._write(data)
            return job

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            data = self._read()
            before = len(data["jobs"])
            data["jobs"] = [j for j in data["jobs"] if j["job_id"] != job_id]
            data["candidates"] = [c for c in data["candidates"] if c["job_id"] != job_id]
            self._write(data)
            return len(data["jobs"]) < before

    # Candidates
    def list_candidates(self, job_id: str | None = None) -> list[dict[str, Any]]:
        cands = self._read()["candidates"]
        if job_id:
            cands = [c for c in cands if c.get("job_id") == job_id]
        return cands

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        return next((c for c in self._read()["candidates"] if c["candidate_id"] == candidate_id), None)

    def save_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            cands = data["candidates"]
            idx = next((i for i, c in enumerate(cands) if c["candidate_id"] == candidate["candidate_id"]), None)
            if idx is None:
                cands.append(candidate)
            else:
                cands[idx] = candidate
            self._write(data)
            return candidate

    def delete_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        with self._lock:
            data = self._read()
            removed = next((c for c in data["candidates"] if c["candidate_id"] == candidate_id), None)
            if removed:
                data["candidates"] = [c for c in data["candidates"] if c["candidate_id"] != candidate_id]
                data["events"] = [e for e in data["events"] if e.get("entity_id") != candidate_id]
                self._write(data)
            return removed

    # Events
    def add_event(self, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            data["events"].append(event)
            if len(data["events"]) > 1500:
                data["events"] = data["events"][-1500:]
            self._write(data)
            return event

    def list_events(self, entity_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        evts = self._read()["events"]
        if entity_id:
            evts = [e for e in evts if e.get("entity_id") == entity_id]
        return sorted(evts, key=lambda e: e.get("event_timestamp", ""), reverse=True)[:limit]

    # Notifications
    def add_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            data["notifications"].append(notification)
            if len(data["notifications"]) > 500:
                data["notifications"] = data["notifications"][-500:]
            self._write(data)
            return notification

    def list_notifications(self, limit: int = 100) -> list[dict[str, Any]]:
        notifs = self._read()["notifications"]
        return sorted(notifs, key=lambda n: n.get("created_at", ""), reverse=True)[:limit]

    def health_check(self) -> dict[str, Any]:
        return {
            "backend": "Local Demo JSON",
            "path": str(self.path.relative_to(BASE_DIR)),
            "reachable": self.path.exists(),
            "writable": os.access(self.path.parent, os.W_OK),
        }


class DynamoDBStorage:
    """Amazon DynamoDB backend using Boto3 default credential provider chain (IAM Role on EC2)."""

    mode = "aws"

    def __init__(self, region: str) -> None:
        if not BOTO3_AVAILABLE:
            raise RuntimeError("Boto3 is not installed.")
        cfg = BotoConfig(region_name=region, connect_timeout=4, read_timeout=6, retries={"max_attempts": 2})
        self.region = region
        self.resource = boto3.resource("dynamodb", config=cfg)
        self.client = boto3.client("dynamodb", config=cfg)
        self.jobs_table = self.resource.Table(DDB_TABLE_JOBS)
        self.candidates_table = self.resource.Table(DDB_TABLE_CANDIDATES)
        self.events_table = self.resource.Table(DDB_TABLE_EVENTS)
        self.notifications_table = self.resource.Table(DDB_TABLE_NOTIFICATIONS)

    def verify_tables(self) -> dict[str, str]:
        statuses = {}
        for name in (DDB_TABLE_JOBS, DDB_TABLE_CANDIDATES, DDB_TABLE_EVENTS, DDB_TABLE_NOTIFICATIONS):
            resp = self.client.describe_table(TableName=name)
            statuses[name] = resp["Table"]["TableStatus"]
        return statuses

    def _scan_all(self, table: Any, **kwargs: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        while "LastEvaluatedKey" in resp:
            resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"], **kwargs)
            items.extend(resp.get("Items", []))
        return [deserialize_from_dynamodb(i) for i in items]

    # Jobs
    def list_jobs(self) -> list[dict[str, Any]]:
        return sorted(self._scan_all(self.jobs_table), key=lambda j: j.get("created_at", ""), reverse=True)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        resp = self.jobs_table.get_item(Key={"job_id": job_id})
        item = resp.get("Item")
        return deserialize_from_dynamodb(item) if item else None

    def save_job(self, job: dict[str, Any]) -> dict[str, Any]:
        self.jobs_table.put_item(Item=sanitize_for_dynamodb(job))
        return job

    def delete_job(self, job_id: str) -> bool:
        existing = self.get_job(job_id)
        if not existing:
            return False
        for cand in self.list_candidates(job_id=job_id):
            self.candidates_table.delete_item(Key={"job_id": job_id, "candidate_id": cand["candidate_id"]})
        self.jobs_table.delete_item(Key={"job_id": job_id})
        return True

    # Candidates
    def list_candidates(self, job_id: str | None = None) -> list[dict[str, Any]]:
        if job_id:
            resp = self.candidates_table.query(
                KeyConditionExpression=boto3.dynamodb.conditions.Key("job_id").eq(job_id)
            )
            items = resp.get("Items", [])
            while "LastEvaluatedKey" in resp:
                resp = self.candidates_table.query(
                    KeyConditionExpression=boto3.dynamodb.conditions.Key("job_id").eq(job_id),
                    ExclusiveStartKey=resp["LastEvaluatedKey"],
                )
                items.extend(resp.get("Items", []))
            return [deserialize_from_dynamodb(i) for i in items]
        return self._scan_all(self.candidates_table)

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        # Fallback scan by candidate_id when job_id partition key isn't provided in URL
        items = self._scan_all(
            self.candidates_table,
            FilterExpression=boto3.dynamodb.conditions.Attr("candidate_id").eq(candidate_id),
        )
        return items[0] if items else None

    def save_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        self.candidates_table.put_item(Item=sanitize_for_dynamodb(candidate))
        return candidate

    def delete_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        cand = self.get_candidate(candidate_id)
        if not cand:
            return None
        self.candidates_table.delete_item(Key={"job_id": cand["job_id"], "candidate_id": candidate_id})
        return cand

    # Events
    def add_event(self, event: dict[str, Any]) -> dict[str, Any]:
        self.events_table.put_item(Item=sanitize_for_dynamodb(event))
        return event

    def list_events(self, entity_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if entity_id:
            resp = self.events_table.query(
                KeyConditionExpression=boto3.dynamodb.conditions.Key("entity_id").eq(entity_id),
                ScanIndexForward=False,
                Limit=limit,
            )
            return [deserialize_from_dynamodb(i) for i in resp.get("Items", [])]
        items = self._scan_all(self.events_table)
        return sorted(items, key=lambda e: e.get("event_timestamp", ""), reverse=True)[:limit]

    # Notifications
    def add_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        self.notifications_table.put_item(Item=sanitize_for_dynamodb(notification))
        return notification

    def list_notifications(self, limit: int = 100) -> list[dict[str, Any]]:
        items = self._scan_all(self.notifications_table)
        return sorted(items, key=lambda n: n.get("created_at", ""), reverse=True)[:limit]

    def health_check(self) -> dict[str, Any]:
        try:
            tables = self.verify_tables()
            return {"backend": "Amazon DynamoDB", "region": self.region, "reachable": True, "tables": tables}
        except (ClientError, NoCredentialsError, BotoCoreError) as exc:
            return {"backend": "Amazon DynamoDB", "region": self.region, "reachable": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Notification Service: Amazon SNS (AWS Mode) / Simulated Logger (Demo Mode)
# ---------------------------------------------------------------------------

class NotificationService:
    def __init__(self, store: DemoJSONStorage | DynamoDBStorage, mode: str) -> None:
        self.store = store
        self.mode = mode
        self.sns_client = None
        if mode == "aws" and BOTO3_AVAILABLE and SNS_TOPIC_ARN:
            cfg = BotoConfig(region_name=AWS_REGION, connect_timeout=4, read_timeout=6, retries={"max_attempts": 2})
            self.sns_client = boto3.client("sns", config=cfg)

    def publish(
        self,
        event_type: str,
        subject: str,
        message: str,
        related_candidate_id: str = "",
        related_job_id: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        record: dict[str, Any] = {
            "notification_id": make_id("notif"),
            "event_type": event_type,
            "subject": subject[:100],
            "message": message[:1000],
            "channel": "Amazon SNS" if (self.mode == "aws" and self.sns_client) else "Amazon SNS (Simulated)",
            "topic_arn": SNS_TOPIC_ARN or "local://simulated-talentrank-alerts",
            "mode": "aws" if (self.mode == "aws" and self.sns_client) else "simulated",
            "status": "delivered",
            "aws_message_id": "",
            "related_candidate_id": related_candidate_id,
            "related_job_id": related_job_id,
            "created_at": now,
        }

        if self.mode == "aws" and self.sns_client and SNS_TOPIC_ARN:
            try:
                resp = self.sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Subject=record["subject"],
                    Message=record["message"],
                )
                record["aws_message_id"] = resp.get("MessageId", "")
                record["status"] = "published"
                logger.info("SNS published %s (MessageId=%s)", event_type, record["aws_message_id"])
            except (ClientError, NoCredentialsError, BotoCoreError) as exc:
                record["status"] = "failed"
                record["error"] = str(exc)
                logger.error("SNS publish failed: %s", exc)
        else:
            if self.mode == "aws" and not SNS_TOPIC_ARN:
                record["status"] = "skipped_no_topic"
                record["channel"] = "Amazon SNS (Topic ARN Missing)"
            logger.info("[SNS SIMULATED] %s | %s", record["subject"], record["message"])

        self.store.add_notification(record)
        return record


# ---------------------------------------------------------------------------
# Initialize Application, Storage Mode, and Notifier
# ---------------------------------------------------------------------------

def init_storage_and_mode() -> tuple[DemoJSONStorage | DynamoDBStorage, str, str]:
    """Resolve runtime mode without exposing credentials or stalling on metadata checks."""
    if APP_MODE_REQUESTED == "demo":
        return DemoJSONStorage(DEMO_DATA_FILE), "demo", "Explicit APP_MODE=demo (persistent local JSON storage)."

    if APP_MODE_REQUESTED == "aws":
        if not BOTO3_AVAILABLE:
            logger.error("APP_MODE=aws requested, but boto3 is missing. Falling back to demo mode.")
            return DemoJSONStorage(DEMO_DATA_FILE), "demo", "Fallback: boto3 package is not installed."
        try:
            ddb = DynamoDBStorage(AWS_REGION)
            ddb.verify_tables()
            return ddb, "aws", f"Connected to Amazon DynamoDB in {AWS_REGION} via Boto3 default credential chain."
        except (ClientError, NoCredentialsError, BotoCoreError) as exc:
            logger.warning("AWS mode initialization failed (%s). Falling back to demo mode for availability.", exc)
            return DemoJSONStorage(DEMO_DATA_FILE), "demo", f"Fallback to Demo Mode: {exc.__class__.__name__}"

    # APP_MODE=auto
    if BOTO3_AVAILABLE:
        try:
            ddb = DynamoDBStorage(AWS_REGION)
            ddb.verify_tables()
            return ddb, "aws", f"Auto-detected AWS DynamoDB tables in {AWS_REGION}."
        except Exception as exc:
            return DemoJSONStorage(DEMO_DATA_FILE), "demo", f"Auto mode using Local Demo Mode ({exc.__class__.__name__})."
    return DemoJSONStorage(DEMO_DATA_FILE), "demo", "Auto mode using Local Demo Mode (boto3 unavailable)."


storage, ACTIVE_MODE, MODE_REASON = init_storage_and_mode()
notifier = NotificationService(storage, ACTIVE_MODE)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "talentrank-ai-dev-secret-change-on-ec2")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024


def log_event(entity_id: str, entity_type: str, action: str, actor: str, details: str, metadata: dict[str, Any] | None = None) -> None:
    now = utc_now_iso()
    event = {
        "entity_id": entity_id,
        "event_timestamp": f"{now}#{uuid.uuid4().hex[:6]}",
        "event_id": make_id("evt"),
        "entity_type": entity_type,
        "action": action,
        "actor": actor,
        "details": details,
        "metadata": metadata or {},
        "created_at": now,
    }
    try:
        storage.add_event(event)
    except Exception as exc:
        logger.warning("Could not write audit event: %s", exc)


@app.context_processor
def inject_globals() -> dict[str, Any]:
    return {
        "active_mode": ACTIVE_MODE,
        "aws_region": AWS_REGION,
        "status_labels": STATUS_LABELS,
    }


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_err: RequestEntityTooLarge):
    return jsonify({"error": f"Uploaded file exceeds the {MAX_UPLOAD_MB} MB limit."}), 413


@app.errorhandler(HTTPException)
def handle_http_exception(err: HTTPException):
    if request.path.startswith("/api/"):
        return jsonify({"error": err.description or err.name}), err.code
    return render_template("index.html", error_message=err.description), err.code


@app.errorhandler(Exception)
def handle_unexpected_error(err: Exception):
    logger.exception("Unhandled error on %s", request.path)
    if request.path.startswith("/api/"):
        return jsonify({"error": "An unexpected server error occurred. Please try again."}), 500
    return jsonify({"error": "Internal server error"}), 500


# ---------------------------------------------------------------------------
# Query & Filtering Helper
# ---------------------------------------------------------------------------

def filter_candidates(params: dict[str, Any]) -> list[dict[str, Any]]:
    job_id = (params.get("job_id") or "").strip() or None
    status = (params.get("status") or "").strip().lower()
    query = (params.get("q") or "").strip().lower()
    skill_filter = (params.get("skill") or "").strip().lower()
    sort_by = (params.get("sort") or "score_desc").strip().lower()

    try:
        min_score = float(params.get("min_score", 0) or 0)
    except ValueError:
        min_score = 0.0
    try:
        min_exp = float(params.get("min_exp", 0) or 0)
    except ValueError:
        min_exp = 0.0

    jobs = {j["job_id"]: j for j in storage.list_jobs()}
    results = []
    for c in storage.list_candidates(job_id=job_id):
        if status and status != "all" and c.get("status") != status:
            continue
        if float(c.get("overall_score", 0)) < min_score:
            continue
        if float(c.get("years_experience", 0)) < min_exp:
            continue
        if skill_filter:
            req_tokens = [s.strip() for s in skill_filter.split(",") if s.strip()]
            cand_skills_low = {s.lower() for s in c.get("skills", [])}
            if not all(any(rt in cs for cs in cand_skills_low) for rt in req_tokens):
                continue
        if query:
            haystack = " ".join([
                c.get("full_name", ""),
                c.get("email", ""),
                c.get("current_title", ""),
                c.get("location", ""),
                c.get("job_title", ""),
                c.get("summary", ""),
                " ".join(c.get("skills", [])),
            ]).lower()
            if query not in haystack:
                continue
        item = dict(c)
        if not item.get("job_title") and item.get("job_id") in jobs:
            item["job_title"] = jobs[item["job_id"]]["title"]
        item.pop("raw_text_excerpt", None)
        results.append(item)

    if sort_by == "score_asc":
        results.sort(key=lambda x: float(x.get("overall_score", 0)))
    elif sort_by == "exp_desc":
        results.sort(key=lambda x: float(x.get("years_experience", 0)), reverse=True)
    elif sort_by == "newest":
        results.sort(key=lambda x: x.get("uploaded_at", ""), reverse=True)
    elif sort_by == "name_asc":
        results.sort(key=lambda x: x.get("full_name", "").lower())
    else:
        results.sort(key=lambda x: float(x.get("overall_score", 0)), reverse=True)

    return results


# ---------------------------------------------------------------------------
# AI Recruiter Assistant (Context-Aware Chatbot over Live Database)
# ---------------------------------------------------------------------------

def answer_chatbot_query(message: str) -> dict[str, Any]:
    raw = (message or "").strip()
    low = raw.lower()
    if not raw:
        return {
            "reply": "Ask me about your top candidates, skill gaps, pipeline stats, comparisons, or interview questions.",
            "cards": [],
            "suggestions": [
                "Top 3 candidates for Senior AWS Cloud Engineer",
                "Show hiring pipeline summary",
                "Which candidates know AWS and Python with 5+ years?",
                "Who is missing Terraform?",
            ],
        }

    jobs = storage.list_jobs()
    candidates = storage.list_candidates()
    job_by_id = {j["job_id"]: j for j in jobs}

    # Detect referenced job
    target_job = None
    for job in jobs:
        title_words = [w for w in re.findall(r"[a-z0-9]+", job["title"].lower()) if len(w) > 2]
        if job["title"].lower() in low or sum(1 for w in title_words if w in low) >= 2:
            target_job = job
            break

    # Detect skills mentioned in query
    mentioned_skills = _extract_skills(raw)
    # Detect minimum experience mentioned (e.g., "5+ years" or "at least 4 yrs")
    exp_match = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)", low)
    min_exp = float(exp_match.group(1)) if exp_match else 0.0

    # Detect top N count
    top_n_match = re.search(r"\btop\s+(\d+)\b", low)
    top_n = min(10, int(top_n_match.group(1))) if top_n_match else 3

    def to_card(c: dict[str, Any]) -> dict[str, Any]:
        return {
            "candidate_id": c["candidate_id"],
            "full_name": c["full_name"],
            "current_title": c.get("current_title", ""),
            "job_title": c.get("job_title", job_by_id.get(c["job_id"], {}).get("title", "")),
            "overall_score": c.get("overall_score", 0),
            "years_experience": c.get("years_experience", 0),
            "status": c.get("status", "new"),
            "matched_skills": c.get("matched_skills", [])[:5],
            "missing_skills": c.get("missing_skills", [])[:3],
        }

    # 1. Pipeline summary / KPI overview
    if any(k in low for k in ("summary", "overview", "pipeline", "stats", "metrics", "how many", "report")):
        by_status = Counter(c.get("status", "new") for c in candidates)
        avg_score = round(sum(float(c.get("overall_score", 0)) for c in candidates) / max(1, len(candidates)), 1)
        high_match = [c for c in candidates if float(c.get("overall_score", 0)) >= 80]
        open_jobs = [j for j in jobs if j.get("status") == "open"]
        lines = [
            f"Here is your live hiring pipeline snapshot across **{len(open_jobs)} open role(s)** and **{len(candidates)} total candidates**:",
            f"- **Average AI Match Score:** {avg_score}% ({len(high_match)} high-match candidates scoring 80%+)",
            "- **Stage Breakdown:** " + ", ".join(
                f"{STATUS_LABELS.get(s, s)}: {by_status.get(s, 0)}" for s in VALID_STATUSES
            ),
        ]
        top_cands = sorted(candidates, key=lambda x: float(x.get("overall_score", 0)), reverse=True)[:3]
        return {
            "reply": "\n".join(lines),
            "cards": [to_card(c) for c in top_cands],
            "table": None,
            "suggestions": [
                "Top 3 candidates for Senior AWS Cloud Engineer",
                "Compare top 2 candidates",
                "Who is ready for interview?",
            ],
        }

    # 2. Interview questions request for a named candidate
    if "interview question" in low or ("questions" in low and "for" in low):
        matched_cand = next((c for c in candidates if c["full_name"].lower().split()[0] in low or c["full_name"].lower() in low), None)
        if not matched_cand:
            matched_cand = max(candidates, key=lambda x: float(x.get("overall_score", 0)), default=None)
        if matched_cand:
            qs = matched_cand.get("interview_questions", [])
            reply = f"Tailored interview questions for **{matched_cand['full_name']}** ({matched_cand.get('job_title', '')}, {matched_cand.get('overall_score', 0)}% match):\n"
            reply += "\n".join(f"{i + 1}. {q}" for i, q in enumerate(qs))
            return {
                "reply": reply,
                "cards": [to_card(matched_cand)],
                "suggestions": [
                    f"Show skill gaps for {matched_cand['full_name']}",
                    "Compare top 2 candidates",
                ],
            }

    # 3. Missing skill / gap analysis
    if "missing" in low or "gap" in low or "lack" in low:
        pool = [c for c in candidates if (not target_job or c["job_id"] == target_job["job_id"])]
        if mentioned_skills:
            target_skill = mentioned_skills[0]
            lacking = [
                c for c in pool
                if target_skill.lower() not in {s.lower() for s in c.get("skills", [])}
            ]
            if lacking:
                return {
                    "reply": f"**{len(lacking)} candidate(s)** do not currently list **{target_skill}** on their parsed resume:",
                    "cards": [to_card(c) for c in sorted(lacking, key=lambda x: float(x.get("overall_score", 0)), reverse=True)[:5]],
                    "suggestions": [f"Which candidates know {target_skill}?", "Show hiring pipeline summary"],
                }
            return {
                "reply": f"Every candidate in the filtered scope already has **{target_skill}**!",
                "cards": [],
                "suggestions": ["Show hiring pipeline summary"],
            }
        gap_counts = Counter(g for c in pool for g in c.get("missing_skills", []))
        if gap_counts:
            top_gaps = ", ".join(f"**{k}** ({v})" for k, v in gap_counts.most_common(5))
            scope = f" for **{target_job['title']}**" if target_job else ""
            return {
                "reply": f"The most common missing required skills{scope} are: {top_gaps}.",
                "cards": [],
                "suggestions": ["Top 3 candidates for Senior AWS Cloud Engineer", "Show hiring pipeline summary"],
            }

    # 4. Compare candidates
    if "compare" in low:
        named = [c for c in candidates if c["full_name"].lower() in low]
        if len(named) < 2:
            pool = [c for c in candidates if (not target_job or c["job_id"] == target_job["job_id"])]
            named = sorted(pool, key=lambda x: float(x.get("overall_score", 0)), reverse=True)[: min(3, max(2, top_n))]
        if len(named) >= 2:
            rows = [
                {
                    "Candidate": c["full_name"],
                    "Role": c.get("job_title", ""),
                    "Match": f"{c.get('overall_score', 0):.1f}%",
                    "Exp": f"{c.get('years_experience', 0):g} yrs",
                    "Matched Skills": len(c.get("matched_skills", [])),
                    "Missing": ", ".join(c.get("missing_skills", [])[:3]) or "None",
                    "Status": STATUS_LABELS.get(c.get("status", "new"), c.get("status")),
                }
                for c in named
            ]
            return {
                "reply": f"Here is a side-by-side comparison of **{len(named)} candidates**:",
                "table": rows,
                "cards": [to_card(c) for c in named],
                "suggestions": [
                    f"Draft interview questions for {named[0]['full_name']}",
                    "Show hiring pipeline summary",
                ],
            }

    # 5. Status-specific query (shortlisted, interview, offered, screening)
    for st_key in VALID_STATUSES:
        if st_key in low or (st_key == "interview" and "interviewing" in low):
            matched = [c for c in candidates if c.get("status") == st_key]
            if target_job:
                matched = [c for c in matched if c["job_id"] == target_job["job_id"]]
            matched.sort(key=lambda x: float(x.get("overall_score", 0)), reverse=True)
            return {
                "reply": f"Found **{len(matched)} candidate(s)** currently in **{STATUS_LABELS[st_key]}** stage.",
                "cards": [to_card(c) for c in matched[:6]],
                "suggestions": ["Compare top 2 candidates", "Show hiring pipeline summary"],
            }

    # 6. Skill / experience / top-N search
    pool = [c for c in candidates if (not target_job or c["job_id"] == target_job["job_id"])]
    if min_exp > 0:
        pool = [c for c in pool if float(c.get("years_experience", 0)) >= min_exp]
    if mentioned_skills:
        skill_set = {s.lower() for s in mentioned_skills}
        pool = [
            c for c in pool
            if skill_set.issubset({s.lower() for s in c.get("skills", [])})
        ]

    pool.sort(key=lambda x: float(x.get("overall_score", 0)), reverse=True)
    if pool:
        criteria = []
        if target_job:
            criteria.append(f"for **{target_job['title']}**")
        if mentioned_skills:
            criteria.append(f"with skills **{', '.join(mentioned_skills)}**")
        if min_exp > 0:
            criteria.append(f"and **{min_exp:g}+ years** experience")
        crit_text = " ".join(criteria) or "across all active requisitions"
        chosen = pool[:top_n]
        return {
            "reply": f"I found **{len(pool)} matching candidate(s)** {crit_text}. Showing the top {len(chosen)} ranked by AI match score:",
            "cards": [to_card(c) for c in chosen],
            "suggestions": [
                f"Draft interview questions for {chosen[0]['full_name']}",
                "Compare top 2 candidates",
                "Show most common missing skills",
            ],
        }

    return {
        "reply": (
            f"I couldn't find candidates matching all of those filters (`{raw}`). "
            "Try loosening the skill or experience requirement, or ask for a pipeline overview."
        ),
        "cards": [],
        "suggestions": [
            "Show hiring pipeline summary",
            "Top 3 candidates for Senior AWS Cloud Engineer",
            "Compare top 2 candidates",
        ],
    }


# ---------------------------------------------------------------------------
# Frontend Page Routes
# ---------------------------------------------------------------------------

@app.route("/")
def page_dashboard():
    return render_template("index.html", active_page="dashboard")


@app.route("/candidates")
def page_candidates():
    return render_template("candidates.html", active_page="candidates")


@app.route("/candidates/<candidate_id>")
def page_candidate_detail(candidate_id: str):
    return render_template("candidate_detail.html", active_page="candidates", candidate_id=candidate_id)


@app.route("/upload")
def page_upload():
    return render_template("upload.html", active_page="upload")


@app.route("/jobs")
def page_jobs():
    return render_template("jobs.html", active_page="jobs")


@app.route("/chatbot")
def page_chatbot():
    return render_template("chatbot.html", active_page="chatbot")


@app.route("/notifications")
def page_notifications():
    return render_template("notifications.html", active_page="notifications")


# ---------------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({"status": "ok", "mode": ACTIVE_MODE, "timestamp": utc_now_iso()})


@app.route("/api/status", methods=["GET"])
def api_status():
    jobs = storage.list_jobs()
    cands = storage.list_candidates()
    notifs = storage.list_notifications(limit=500)
    return jsonify({
        "app_name": "TalentRank AI",
        "active_mode": ACTIVE_MODE,
        "requested_mode": APP_MODE_REQUESTED,
        "mode_reason": MODE_REASON,
        "aws_config": {
            "region": AWS_REGION,
            "dynamodb_tables": {
                "jobs": DDB_TABLE_JOBS,
                "candidates": DDB_TABLE_CANDIDATES,
                "events": DDB_TABLE_EVENTS,
                "notifications": DDB_TABLE_NOTIFICATIONS,
            },
            "sns_topic_arn": SNS_TOPIC_ARN or "(not configured — simulated locally)",
            "sns_configured": bool(SNS_TOPIC_ARN),
            "boto3_installed": BOTO3_AVAILABLE,
            "auth_method": "Boto3 default credential chain (IAM Role / Instance Profile on EC2)",
        },
        "storage_health": storage.health_check(),
        "counts": {
            "jobs": len(jobs),
            "candidates": len(cands),
            "notifications": len(notifs),
        },
        "parsers": {
            "pdf": PYPDF_AVAILABLE,
            "docx": DOCX_AVAILABLE,
            "txt_md": True,
        },
    })


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    jobs = storage.list_jobs()
    candidates = storage.list_candidates()
    events = storage.list_events(limit=12)
    notifs = storage.list_notifications(limit=5)

    total_cands = len(candidates)
    open_jobs = sum(1 for j in jobs if j.get("status") == "open")
    avg_score = round(sum(float(c.get("overall_score", 0)) for c in candidates) / max(1, total_cands), 1)
    shortlisted = sum(1 for c in candidates if c.get("status") in ("shortlisted", "interview", "offered"))
    high_match_count = sum(1 for c in candidates if float(c.get("overall_score", 0)) >= 80)
    pending_review = sum(1 for c in candidates if c.get("status") in ("new", "screening"))

    # Score distribution buckets
    buckets = {"0-49": 0, "50-64": 0, "65-79": 0, "80-89": 0, "90-100": 0}
    for c in candidates:
        s = float(c.get("overall_score", 0))
        if s < 50:
            buckets["0-49"] += 1
        elif s < 65:
            buckets["50-64"] += 1
        elif s < 80:
            buckets["65-79"] += 1
        elif s < 90:
            buckets["80-89"] += 1
        else:
            buckets["90-100"] += 1

    # Pipeline funnel
    stage_counts = Counter(c.get("status", "new") for c in candidates)
    pipeline = [
        {"stage": s, "label": STATUS_LABELS[s], "count": stage_counts.get(s, 0)}
        for s in VALID_STATUSES
    ]

    # Top skills: supply (candidates) vs demand (open jobs)
    demand = Counter(s for j in jobs if j.get("status") == "open" for s in j.get("required_skills", []))
    supply = Counter(s for c in candidates for s in c.get("skills", []))
    top_skills_keys = [k for k, _ in supply.most_common(8)]
    skill_chart = [
        {"skill": k, "candidates": supply.get(k, 0), "demand": demand.get(k, 0)}
        for k in top_skills_keys
    ]

    top_candidates = sorted(candidates, key=lambda c: float(c.get("overall_score", 0)), reverse=True)[:5]
    for c in top_candidates:
        c.pop("raw_text_excerpt", None)

    return jsonify({
        "kpis": {
            "total_candidates": total_cands,
            "open_jobs": open_jobs,
            "total_jobs": len(jobs),
            "avg_match_score": avg_score,
            "shortlisted": shortlisted,
            "high_match_count": high_match_count,
            "pending_review": pending_review,
        },
        "score_distribution": buckets,
        "pipeline": pipeline,
        "skill_chart": skill_chart,
        "top_candidates": top_candidates,
        "recent_events": events,
        "recent_notifications": notifs,
        "mode": ACTIVE_MODE,
    })


# --- Jobs API ---

@app.route("/api/jobs", methods=["GET"])
def api_list_jobs():
    jobs = storage.list_jobs()
    cands = storage.list_candidates()
    enriched = []
    for j in jobs:
        jc = [c for c in cands if c.get("job_id") == j["job_id"]]
        avg_s = round(sum(float(c.get("overall_score", 0)) for c in jc) / max(1, len(jc)), 1) if jc else 0.0
        item = dict(j)
        item["candidate_count"] = len(jc)
        item["avg_score"] = avg_s
        item["high_match_count"] = sum(1 for c in jc if float(c.get("overall_score", 0)) >= float(j.get("alert_threshold", 80)))
        enriched.append(item)
    return jsonify({"jobs": enriched})


@app.route("/api/jobs/<job_id>", methods=["GET"])
def api_get_job(job_id: str):
    job = storage.get_job(job_id)
    if not job:
        return jsonify({"error": "Job requisition not found."}), 404
    return jsonify({"job": job})


@app.route("/api/jobs", methods=["POST"])
def api_create_job():
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    if len(title) < 3:
        return jsonify({"error": "Job title must be at least 3 characters."}), 400

    now = utc_now_iso()
    try:
        min_exp = max(0.0, float(payload.get("min_experience", 2) or 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Minimum experience must be a valid number."}), 400
    try:
        threshold = max(40, min(99, int(payload.get("alert_threshold", 80) or 80)))
    except (TypeError, ValueError):
        threshold = 80

    req_skills = parse_skill_list(payload.get("required_skills"))
    if not req_skills:
        return jsonify({"error": "Provide at least one required skill."}), 400

    edu = (payload.get("education_level") or "bachelor").strip().lower()
    if edu not in EDUCATION_RANKS:
        edu = "bachelor"

    job = {
        "job_id": make_id("job"),
        "title": title[:100],
        "department": (payload.get("department") or "Engineering").strip()[:60],
        "location": (payload.get("location") or "Remote").strip()[:80],
        "employment_type": (payload.get("employment_type") or "Full-time").strip()[:40],
        "status": "open",
        "min_experience": min_exp,
        "education_level": edu,
        "alert_threshold": threshold,
        "required_skills": req_skills,
        "preferred_skills": parse_skill_list(payload.get("preferred_skills")),
        "weights": normalize_weights(payload.get("weights")),
        "description": (payload.get("description") or "").strip()[:3000],
        "created_at": now,
        "updated_at": now,
    }
    storage.save_job(job)
    actor = get_actor()
    log_event(job["job_id"], "job", "job_created", actor, f"Published requisition '{job['title']}' with {len(req_skills)} required skills.")
    notifier.publish(
        event_type="job_published",
        subject=f"[TalentRank AI] New Role Published: {job['title']}",
        message=f"{actor} published '{job['title']}' ({job['department']} • {job['location']}). Required skills: {', '.join(req_skills[:8])}.",
        related_job_id=job["job_id"],
    )
    return jsonify({"job": job, "message": "Job requisition created."}), 201


@app.route("/api/jobs/<job_id>", methods=["PUT"])
def api_update_job(job_id: str):
    job = storage.get_job(job_id)
    if not job:
        return jsonify({"error": "Job requisition not found."}), 404
    payload = request.get_json(silent=True) or {}

    if "title" in payload and len(str(payload["title"]).strip()) >= 3:
        job["title"] = str(payload["title"]).strip()[:100]
    if "department" in payload:
        job["department"] = str(payload["department"]).strip()[:60]
    if "location" in payload:
        job["location"] = str(payload["location"]).strip()[:80]
    if "employment_type" in payload:
        job["employment_type"] = str(payload["employment_type"]).strip()[:40]
    if "status" in payload and payload["status"] in ("open", "paused", "closed"):
        job["status"] = payload["status"]
    if "description" in payload:
        job["description"] = str(payload["description"]).strip()[:3000]
    if "education_level" in payload and str(payload["education_level"]).lower() in EDUCATION_RANKS:
        job["education_level"] = str(payload["education_level"]).lower()
    if "min_experience" in payload:
        try:
            job["min_experience"] = max(0.0, float(payload["min_experience"]))
        except (TypeError, ValueError):
            pass
    if "alert_threshold" in payload:
        try:
            job["alert_threshold"] = max(40, min(99, int(payload["alert_threshold"])))
        except (TypeError, ValueError):
            pass
    if "required_skills" in payload:
        parsed_req = parse_skill_list(payload["required_skills"])
        if parsed_req:
            job["required_skills"] = parsed_req
    if "preferred_skills" in payload:
        job["preferred_skills"] = parse_skill_list(payload["preferred_skills"])
    if "weights" in payload:
        job["weights"] = normalize_weights(payload["weights"])

    job["updated_at"] = utc_now_iso()
    storage.save_job(job)

    reranked = 0
    if payload.get("rerank", True):
        for cand in storage.list_candidates(job_id=job_id):
            cand["job_title"] = job["title"]
            cand.update(score_candidate_against_job(cand, job))
            cand["updated_at"] = utc_now_iso()
            storage.save_candidate(cand)
            reranked += 1

    log_event(job_id, "job", "job_updated", get_actor(), f"Updated '{job['title']}' and re-ranked {reranked} candidate(s).")
    return jsonify({"job": job, "reranked": reranked, "message": "Job updated successfully."})


@app.route("/api/jobs/<job_id>", methods=["DELETE"])
def api_delete_job(job_id: str):
    deleted = storage.delete_job(job_id)
    if not deleted:
        return jsonify({"error": "Job requisition not found."}), 404
    log_event(job_id, "job", "job_deleted", get_actor(), f"Deleted job requisition {job_id} and associated candidate records.")
    return jsonify({"message": "Job requisition deleted."})


@app.route("/api/jobs/<job_id>/rerank", methods=["POST"])
def api_rerank_job(job_id: str):
    job = storage.get_job(job_id)
    if not job:
        return jsonify({"error": "Job requisition not found."}), 404
    cands = storage.list_candidates(job_id=job_id)
    for cand in cands:
        cand["job_title"] = job["title"]
        cand.update(score_candidate_against_job(cand, job))
        cand["updated_at"] = utc_now_iso()
        storage.save_candidate(cand)
    actor = get_actor()
    log_event(job_id, "job", "bulk_rerank", actor, f"Re-ranked {len(cands)} candidate(s) for '{job['title']}'.")
    notifier.publish(
        event_type="bulk_ranking_completed",
        subject=f"[TalentRank AI] Re-Ranking Complete: {job['title']}",
        message=f"{actor} re-ranked {len(cands)} candidates for {job['title']} using updated AI scoring weights.",
        related_job_id=job_id,
    )
    return jsonify({"reranked": len(cands), "message": f"Re-ranked {len(cands)} candidate(s)."})


# --- Candidates API ---

@app.route("/api/candidates", methods=["GET"])
def api_list_candidates():
    items = filter_candidates(request.args)
    return jsonify({"candidates": items, "total": len(items)})


@app.route("/api/candidates/<candidate_id>", methods=["GET"])
def api_get_candidate(candidate_id: str):
    cand = storage.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    job = storage.get_job(cand["job_id"])
    events = storage.list_events(entity_id=candidate_id, limit=50)
    return jsonify({"candidate": cand, "job": job, "events": events})


@app.route("/api/candidates/upload", methods=["POST"])
def api_upload_resumes():
    job_id = (request.form.get("job_id") or "").strip()
    source = (request.form.get("source") or "Portal Upload").strip()[:50]
    notify_high_match = request.form.get("notify_sns", "true").lower() != "false"

    job = storage.get_job(job_id)
    if not job:
        return jsonify({"error": "Please select a valid target job requisition."}), 400

    files = request.files.getlist("resumes")
    if not files or all(not f.filename for f in files):
        return jsonify({"error": "Please attach at least one resume file (.pdf, .docx, .txt, .md)."}), 400

    actor = get_actor()
    created: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for f in files:
        if not f or not f.filename:
            continue
        orig_name = f.filename
        if not allowed_file(orig_name):
            errors.append({"file": orig_name, "error": "Unsupported file type. Allowed: PDF, DOCX, TXT, MD."})
            continue

        ext = orig_name.rsplit(".", 1)[1].lower()
        raw_bytes = f.read()
        if not raw_bytes:
            errors.append({"file": orig_name, "error": "Uploaded file is empty."})
            continue

        try:
            text = extract_text_from_bytes(raw_bytes, ext)
        except Exception as exc:
            errors.append({"file": orig_name, "error": str(exc)})
            continue

        safe_name = secure_filename(orig_name) or f"resume.{ext}"
        stored_filename = f"{uuid.uuid4().hex[:12]}_{safe_name}"
        dest = (UPLOAD_DIR / stored_filename).resolve()
        if UPLOAD_DIR.resolve() not in dest.parents:
            errors.append({"file": orig_name, "error": "Invalid file path."})
            continue
        dest.write_bytes(raw_bytes)

        candidate = parse_resume_to_candidate(
            text=text,
            job=job,
            file_name=orig_name,
            file_type=ext,
            file_size=len(raw_bytes),
            stored_filename=stored_filename,
            source=source,
        )
        storage.save_candidate(candidate)

        log_event(
            candidate["candidate_id"],
            "candidate",
            "resume_uploaded",
            actor,
            f"Uploaded & parsed '{orig_name}' ({format_bytes(len(raw_bytes))}) — AI Score: {candidate['overall_score']:.1f}%.",
            {"job_id": job_id, "score": candidate["overall_score"]},
        )

        threshold = float(job.get("alert_threshold", 80))
        if notify_high_match and candidate["overall_score"] >= threshold:
            notifier.publish(
                event_type="high_match_alert",
                subject=f"[TalentRank AI] High-Match Candidate: {candidate['full_name']} ({candidate['overall_score']:.0f}%)",
                message=(
                    f"{candidate['full_name']} scored {candidate['overall_score']:.1f}% for {job['title']} "
                    f"(threshold: {threshold:.0f}%). Matched skills: {', '.join(candidate['matched_skills'][:6]) or 'N/A'}."
                ),
                related_candidate_id=candidate["candidate_id"],
                related_job_id=job_id,
            )
        elif notify_high_match:
            notifier.publish(
                event_type="resume_processed",
                subject=f"[TalentRank AI] Resume Parsed: {candidate['full_name']}",
                message=f"New resume for {job['title']} parsed automatically ({candidate['overall_score']:.1f}% match).",
                related_candidate_id=candidate["candidate_id"],
                related_job_id=job_id,
            )

        summary_cand = dict(candidate)
        summary_cand.pop("raw_text_excerpt", None)
        created.append(summary_cand)

    if not created and errors:
        return jsonify({"error": errors[0]["error"], "errors": errors, "candidates": []}), 400

    return jsonify({
        "candidates": created,
        "errors": errors,
        "message": f"Successfully parsed and ranked {len(created)} resume(s).",
    }), 201


@app.route("/api/candidates/parse-text", methods=["POST"])
def api_parse_text_resume():
    payload = request.get_json(silent=True) or {}
    job_id = (payload.get("job_id") or "").strip()
    text = (payload.get("resume_text") or "").strip()
    label = (payload.get("label") or "pasted_resume.txt").strip()[:80]
    source = (payload.get("source") or "Direct Paste").strip()[:50]
    notify_sns = bool(payload.get("notify_sns", True))

    job = storage.get_job(job_id)
    if not job:
        return jsonify({"error": "Please select a valid target job requisition."}), 400
    if len(text) < 40:
        return jsonify({"error": "Please paste at least 40 characters of resume text."}), 400

    raw_bytes = text.encode("utf-8")
    stored_filename = f"{uuid.uuid4().hex[:12]}_{secure_filename(label) or 'pasted_resume.txt'}"
    (UPLOAD_DIR / stored_filename).write_bytes(raw_bytes)

    candidate = parse_resume_to_candidate(
        text=text,
        job=job,
        file_name=label,
        file_type="txt",
        file_size=len(raw_bytes),
        stored_filename=stored_filename,
        source=source,
    )
    storage.save_candidate(candidate)

    actor = get_actor()
    log_event(
        candidate["candidate_id"],
        "candidate",
        "resume_parsed_text",
        actor,
        f"Parsed pasted resume text as '{candidate['full_name']}' — AI Score: {candidate['overall_score']:.1f}%.",
        {"job_id": job_id, "score": candidate["overall_score"]},
    )

    threshold = float(job.get("alert_threshold", 80))
    if notify_sns:
        evt_type = "high_match_alert" if candidate["overall_score"] >= threshold else "resume_processed"
        subj_prefix = "High-Match Candidate" if candidate["overall_score"] >= threshold else "Resume Parsed"
        notifier.publish(
            event_type=evt_type,
            subject=f"[TalentRank AI] {subj_prefix}: {candidate['full_name']} ({candidate['overall_score']:.0f}%)",
            message=f"{candidate['full_name']} analyzed for {job['title']} with {candidate['overall_score']:.1f}% overall match.",
            related_candidate_id=candidate["candidate_id"],
            related_job_id=job_id,
        )

    return jsonify({"candidate": candidate, "message": "Resume text parsed and ranked."}), 201


@app.route("/api/candidates/<candidate_id>", methods=["PUT"])
def api_update_candidate(candidate_id: str):
    cand = storage.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    payload = request.get_json(silent=True) or {}
    actor = get_actor()
    changes = []

    if "status" in payload:
        new_status = str(payload["status"]).strip().lower()
        if new_status not in VALID_STATUSES:
            return jsonify({"error": f"Invalid status. Choose one of: {', '.join(VALID_STATUSES)}"}), 400
        old_status = cand.get("status", "new")
        if new_status != old_status:
            cand["status"] = new_status
            changes.append(f"status {STATUS_LABELS[old_status]} → {STATUS_LABELS[new_status]}")
            if new_status in ("shortlisted", "interview", "offered", "rejected"):
                notifier.publish(
                    event_type="status_changed",
                    subject=f"[TalentRank AI] {cand['full_name']} → {STATUS_LABELS[new_status]}",
                    message=(
                        f"{actor} updated {cand['full_name']} ({cand.get('job_title', '')}) "
                        f"from {STATUS_LABELS[old_status]} to {STATUS_LABELS[new_status]}."
                    ),
                    related_candidate_id=candidate_id,
                    related_job_id=cand["job_id"],
                )

    if "rating" in payload:
        try:
            cand["rating"] = max(0, min(5, int(payload["rating"])))
            changes.append(f"rating {cand['rating']}/5")
        except (TypeError, ValueError):
            pass

    for field, limit in (("full_name", 100), ("email", 120), ("phone", 40), ("location", 80), ("current_title", 100)):
        if field in payload and str(payload[field]).strip():
            cand[field] = str(payload[field]).strip()[:limit]

    cand["updated_at"] = utc_now_iso()
    storage.save_candidate(cand)

    if changes:
        log_event(candidate_id, "candidate", "status_changed", actor, f"Updated {', '.join(changes)}.")
    return jsonify({"candidate": cand, "message": "Candidate updated."})


@app.route("/api/candidates/<candidate_id>/notes", methods=["POST"])
def api_add_candidate_note(candidate_id: str):
    cand = storage.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    if not text:
        return jsonify({"error": "Note text cannot be empty."}), 400

    actor = get_actor()
    note = {
        "id": make_id("note"),
        "author": actor,
        "text": text[:1000],
        "created_at": utc_now_iso(),
    }
    cand.setdefault("recruiter_notes", []).insert(0, note)
    cand["updated_at"] = utc_now_iso()
    storage.save_candidate(cand)

    log_event(candidate_id, "candidate", "note_added", actor, f"Added note: \"{text[:90]}{'...' if len(text) > 90 else ''}\"")
    return jsonify({"note": note, "candidate": cand, "message": "Note saved."}), 201


@app.route("/api/candidates/<candidate_id>/rescore", methods=["POST"])
def api_rescore_candidate(candidate_id: str):
    cand = storage.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    payload = request.get_json(silent=True) or {}
    target_job_id = (payload.get("job_id") or cand["job_id"]).strip()
    target_job = storage.get_job(target_job_id)
    if not target_job:
        return jsonify({"error": "Target job not found."}), 404

    old_job_id = cand["job_id"]
    cand_copy = dict(cand)
    scored = score_candidate_against_job(cand_copy, target_job)

    if payload.get("reassign", False) and target_job_id != old_job_id:
        storage.delete_candidate(candidate_id)
        cand_copy["job_id"] = target_job_id
        cand_copy["job_title"] = target_job["title"]
        cand_copy.update(scored)
        cand_copy["updated_at"] = utc_now_iso()
        storage.save_candidate(cand_copy)
        log_event(candidate_id, "candidate", "reassigned_and_rescored", get_actor(), f"Reassigned to '{target_job['title']}' — new score {scored['overall_score']:.1f}%.")
        return jsonify({"candidate": cand_copy, "job": target_job, "message": f"Candidate moved & re-scored for {target_job['title']}."})

    if target_job_id == old_job_id:
        cand.update(scored)
        cand["updated_at"] = utc_now_iso()
        storage.save_candidate(cand)
        log_event(candidate_id, "candidate", "rescored", get_actor(), f"Re-evaluated score: {scored['overall_score']:.1f}%.")
        return jsonify({"candidate": cand, "job": target_job, "message": "Candidate score refreshed."})

    return jsonify({"preview": scored, "job": target_job, "message": f"Simulated match for {target_job['title']}: {scored['overall_score']:.1f}%."})


@app.route("/api/candidates/<candidate_id>", methods=["DELETE"])
def api_delete_candidate(candidate_id: str):
    removed = storage.delete_candidate(candidate_id)
    if not removed:
        return jsonify({"error": "Candidate not found."}), 404
    stored = removed.get("stored_filename")
    if stored:
        fpath = (UPLOAD_DIR / stored).resolve()
        if UPLOAD_DIR.resolve() in fpath.parents and fpath.exists():
            try:
                fpath.unlink()
            except OSError:
                pass
    log_event(removed["job_id"], "job", "candidate_deleted", get_actor(), f"Removed candidate '{removed.get('full_name', candidate_id)}'.")
    return jsonify({"message": "Candidate removed."})


@app.route("/api/candidates/<candidate_id>/download", methods=["GET"])
def api_download_resume(candidate_id: str):
    cand = storage.get_candidate(candidate_id)
    if not cand:
        abort(404)
    stored = cand.get("stored_filename", "")
    if stored:
        fpath = (UPLOAD_DIR / stored).resolve()
        if UPLOAD_DIR.resolve() in fpath.parents and fpath.exists():
            return send_file(fpath, as_attachment=True, download_name=cand.get("file_name", stored))

    # For seeded demo profiles without a binary file, return the parsed text resume cleanly
    fallback_text = (
        f"{cand.get('full_name', '')}\n"
        f"{cand.get('current_title', '')} | {cand.get('location', '')}\n"
        f"Email: {cand.get('email', '')} | Phone: {cand.get('phone', '')}\n"
        f"Experience: {cand.get('years_experience', 0)} years | Education: {cand.get('education', '')}\n"
        f"Skills: {', '.join(cand.get('skills', []))}\n\n"
        f"--- Extracted Summary ---\n{cand.get('raw_text_excerpt', '')}\n"
    )
    return Response(
        fallback_text,
        mimetype="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{secure_filename(cand.get("full_name", "candidate"))}_parsed_resume.txt"'
        },
    )


@app.route("/api/candidates/bulk", methods=["POST"])
def api_bulk_candidates():
    payload = request.get_json(silent=True) or {}
    ids = payload.get("candidate_ids") or []
    action = (payload.get("action") or "").strip().lower()
    if not ids or not isinstance(ids, list):
        return jsonify({"error": "Select at least one candidate."}), 400

    actor = get_actor()
    updated = 0
    if action == "status":
        new_status = (payload.get("status") or "").strip().lower()
        if new_status not in VALID_STATUSES:
            return jsonify({"error": "Invalid target status."}), 400
        for cid in ids:
            cand = storage.get_candidate(cid)
            if cand and cand.get("status") != new_status:
                cand["status"] = new_status
                cand["updated_at"] = utc_now_iso()
                storage.save_candidate(cand)
                log_event(cid, "candidate", "status_changed", actor, f"Bulk updated status to {STATUS_LABELS[new_status]}.")
                updated += 1
        notifier.publish(
            event_type="bulk_status_update",
            subject=f"[TalentRank AI] Bulk Update: {updated} Candidate(s) → {STATUS_LABELS[new_status]}",
            message=f"{actor} moved {updated} candidate(s) to {STATUS_LABELS[new_status]}.",
        )
        return jsonify({"updated": updated, "message": f"Updated {updated} candidate(s) to {STATUS_LABELS[new_status]}."})

    if action == "notify":
        names = []
        for cid in ids:
            cand = storage.get_candidate(cid)
            if cand:
                names.append(f"{cand['full_name']} ({cand['overall_score']:.0f}%)")
        if names:
            notifier.publish(
                event_type="recruiter_digest",
                subject=f"[TalentRank AI] Candidate Shortlist Digest ({len(names)} profiles)",
                message=f"Shared by {actor}: {', '.join(names[:10])}.",
            )
        return jsonify({"notified": len(names), "message": f"Dispatched SNS digest for {len(names)} candidate(s)."})

    return jsonify({"error": "Unsupported bulk action."}), 400


@app.route("/api/candidates/compare", methods=["POST"])
def api_compare_candidates():
    payload = request.get_json(silent=True) or {}
    ids = payload.get("candidate_ids") or []
    if not (2 <= len(ids) <= 3):
        return jsonify({"error": "Select 2 or 3 candidates to compare side by side."}), 400
    found = []
    for cid in ids:
        cand = storage.get_candidate(cid)
        if cand:
            item = dict(cand)
            item.pop("raw_text_excerpt", None)
            found.append(item)
    if len(found) < 2:
        return jsonify({"error": "Could not load enough candidates for comparison."}), 404
    return jsonify({"candidates": found})


@app.route("/api/candidates/export", methods=["GET"])
def api_export_candidates_csv():
    items = filter_candidates(request.args)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Candidate ID", "Full Name", "Email", "Phone", "Location", "Current Title",
        "Target Job", "AI Match Score (%)", "Fit Label", "Years Experience",
        "Education", "Status", "Matched Skills", "Missing Skills", "Source", "Uploaded At",
    ])
    for c in items:
        writer.writerow([
            csv_safe(c.get("candidate_id")),
            csv_safe(c.get("full_name")),
            csv_safe(c.get("email")),
            csv_safe(c.get("phone")),
            csv_safe(c.get("location")),
            csv_safe(c.get("current_title")),
            csv_safe(c.get("job_title")),
            csv_safe(c.get("overall_score")),
            csv_safe(c.get("fit_label")),
            csv_safe(c.get("years_experience")),
            csv_safe(c.get("education")),
            csv_safe(STATUS_LABELS.get(c.get("status", "new"), c.get("status"))),
            csv_safe(", ".join(c.get("matched_skills", []))),
            csv_safe(", ".join(c.get("missing_skills", []))),
            csv_safe(c.get("source")),
            csv_safe(c.get("uploaded_at")),
        ])
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="talentrank_candidates_export.csv"'},
    )


# --- Chatbot, Notifications & Events API ---

@app.route("/api/chatbot", methods=["POST"])
def api_chatbot():
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()
    result = answer_chatbot_query(message)
    return jsonify(result)


@app.route("/api/notifications", methods=["GET"])
def api_list_notifications():
    event_type = (request.args.get("event_type") or "").strip().lower()
    items = storage.list_notifications(limit=150)
    if event_type and event_type != "all":
        items = [n for n in items if n.get("event_type", "").lower() == event_type]
    return jsonify({"notifications": items, "total": len(items), "mode": ACTIVE_MODE})


@app.route("/api/notifications/test", methods=["POST"])
def api_test_notification():
    payload = request.get_json(silent=True) or {}
    subject = (payload.get("subject") or "[TalentRank AI] Test Recruiter Alert").strip()
    message = (
        payload.get("message")
        or f"Test notification triggered by {get_actor()} from the TalentRank AI console ({ACTIVE_MODE.upper()} mode)."
    ).strip()
    rec = notifier.publish(
        event_type="manual_test",
        subject=subject,
        message=message,
    )
    return jsonify({"notification": rec, "message": "Notification dispatched."}), 201


@app.route("/api/events", methods=["GET"])
def api_list_events():
    entity_id = (request.args.get("entity_id") or "").strip() or None
    try:
        limit = max(1, min(200, int(request.args.get("limit", 40))))
    except ValueError:
        limit = 40
    return jsonify({"events": storage.list_events(entity_id=entity_id, limit=limit)})


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    logger.info("Starting TalentRank AI in %s mode at http://%s:%s (%s)", ACTIVE_MODE.upper(), host, port, MODE_REASON)
    app.run(host=host, port=port, debug=debug)
