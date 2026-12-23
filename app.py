"""
Resume Sorting — AI-Based Resume Ranking & Candidate Filtering Platform.

Single-file Flask backend supporting:
  - AWS Mode: Amazon DynamoDB + Amazon SNS authenticated via Boto3 default
    credential chain (EC2 IAM Role / Instance Profile).
  - Local Demo Mode: Persistent JSON storage under instance/demo_data.json
    with simulated Amazon SNS notifications.

Security note: No AWS access keys or secret keys are ever hardcoded or accepted.
Configure only non-secret environment variables (APP_MODE, AWS_REGION, table
names, SNS_TOPIC_ARN).
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import secrets
import tempfile
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    EndpointConnectionError,
    NoCredentialsError,
    PartialCredentialsError,
)
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    render_template,
    request,
)
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

# Optional document parsers
try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None

try:
    import docx as python_docx
except ImportError:  # pragma: no cover
    python_docx = None


# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

APP_NAME = "Resume Sorting"
APP_TAGLINE = "AI-Based Resume Ranking & Candidate Filtering Platform"

INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

LOCAL_DATA_PATH = Path(os.getenv("LOCAL_DATA_PATH", str(INSTANCE_DIR / "demo_data.json")))
if not LOCAL_DATA_PATH.is_absolute():
    LOCAL_DATA_PATH = BASE_DIR / LOCAL_DATA_PATH
LOCAL_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)

REQUESTED_MODE = os.getenv("APP_MODE", "auto").strip().lower()
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1")).strip()
DYNAMODB_JOBS_TABLE = os.getenv("DYNAMODB_JOBS_TABLE", "ResumeSortingJobs").strip()
DYNAMODB_CANDIDATES_TABLE = os.getenv("DYNAMODB_CANDIDATES_TABLE", "ResumeSortingCandidates").strip()
DYNAMODB_NOTIFICATIONS_TABLE = os.getenv("DYNAMODB_NOTIFICATIONS_TABLE", "ResumeSortingNotifications").strip()
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "").strip()
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))

ALLOWED_EXTENSIONS = {"txt", "md", "pdf", "docx", "csv"}
PIPELINE_STATUSES = ["New", "Shortlisted", "Interview", "Hired", "Rejected"]
JOB_STATUSES = ["Open", "Paused", "Closed"]
EMPLOYMENT_TYPES = ["Full-Time", "Part-Time", "Contract", "Internship", "Hybrid"]

EDUCATION_LEVELS = [
    ("Not Specified", 0),
    ("Bootcamp / Certificate", 1),
    ("Associate", 2),
    ("Bachelor's", 3),
    ("Master's", 4),
    ("PhD", 5),
]
EDUCATION_RANK = {label: rank for label, rank in EDUCATION_LEVELS}

DEFAULT_WEIGHTS = {
    "skills": 45,
    "experience": 25,
    "education": 10,
    "semantic": 20,
}

# Rich technical & domain skill taxonomy with aliases for robust matching
SKILL_TAXONOMY: dict[str, list[str]] = {
    "Python": ["python", "python3", "py"],
    "Flask": ["flask"],
    "Django": ["django", "drf", "django rest framework"],
    "FastAPI": ["fastapi", "fast api"],
    "Java": ["java", "spring boot", "springboot", "j2ee"],
    "JavaScript": ["javascript", "ecmascript", "es6", "vanilla js"],
    "TypeScript": ["typescript"],
    "React": ["react", "reactjs", "react.js"],
    "Next.js": ["next.js", "nextjs"],
    "Angular": ["angular", "angularjs"],
    "Vue.js": ["vue", "vuejs", "vue.js"],
    "Node.js": ["node.js", "nodejs", "express", "express.js"],
    "HTML5": ["html", "html5"],
    "CSS3": ["css", "css3", "sass", "scss", "tailwind", "tailwindcss"],
    "Go": ["golang", "go lang"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "dotnet", ".net", "asp.net"],
    "SQL": ["sql", "mysql", "postgresql", "postgres", "sqlite", "oracle", "mssql", "t-sql"],
    "NoSQL": ["nosql", "mongodb", "redis", "cassandra", "couchdb"],
    "Amazon DynamoDB": ["dynamodb", "amazon dynamodb", "dynamo db"],
    "Amazon S3": ["s3", "amazon s3", "aws s3"],
    "Amazon EC2": ["ec2", "amazon ec2", "aws ec2"],
    "Amazon SNS": ["sns", "amazon sns", "aws sns"],
    "Amazon SQS": ["sqs", "amazon sqs", "aws sqs"],
    "AWS Lambda": ["aws lambda", "lambda", "serverless"],
    "AWS IAM": ["iam", "aws iam", "instance profile", "rbac"],
    "AWS": ["aws", "amazon web services", "cloudformation", "cloudfront", "rds", "ecs", "eks"],
    "Azure": ["azure", "microsoft azure", "aks"],
    "GCP": ["gcp", "google cloud", "bigquery", "gke"],
    "Docker": ["docker", "containerization", "containers"],
    "Kubernetes": ["kubernetes", "k8s", "helm"],
    "Terraform": ["terraform", "iac", "infrastructure as code"],
    "CI/CD": ["ci/cd", "cicd", "github actions", "gitlab ci", "jenkins", "codepipeline", "circleci"],
    "Git": ["git", "github", "gitlab", "bitbucket"],
    "Linux": ["linux", "ubuntu", "centos", "bash", "shell scripting"],
    "REST APIs": ["rest api", "rest apis", "restful", "openapi", "swagger", "api design"],
    "GraphQL": ["graphql", "apollo"],
    "Microservices": ["microservices", "distributed systems", "service mesh"],
    "Boto3": ["boto3", "aws sdk"],
    "Machine Learning": ["machine learning", "ml", "scikit-learn", "sklearn", "xgboost", "lightgbm"],
    "Deep Learning": ["deep learning", "pytorch", "tensorflow", "keras", "neural networks"],
    "NLP": ["nlp", "natural language processing", "spacy", "nltk", "transformers", "hugging face", "bert", "llm", "llms", "rag"],
    "Generative AI": ["generative ai", "genai", "openai", "langchain", "prompt engineering", "bedrock"],
    "Computer Vision": ["computer vision", "opencv", "yolo", "image processing"],
    "Data Analysis": ["data analysis", "pandas", "numpy", "scipy", "matplotlib", "seaborn", "eda"],
    "Data Engineering": ["etl", "elt", "airflow", "dbt", "spark", "pyspark", "kafka", "snowflake", "data pipeline"],
    "Power BI": ["power bi", "powerbi"],
    "Tableau": ["tableau"],
    "Excel": ["excel", "pivot tables", "vlookup"],
    "Statistics": ["statistics", "statistical modeling", "a/b testing", "hypothesis testing", "bayesian"],
    "MLOps": ["mlops", "mlflow", "sagemaker", "model deployment", "kubeflow", "weights & biases"],
    "Cybersecurity": ["cybersecurity", "owasp", "penetration testing", "siem", "soc", "zero trust", "encryption"],
    "Testing / QA": ["pytest", "unittest", "jest", "cypress", "playwright", "selenium", "tdd", "qa", "automated testing"],
    "Agile / Scrum": ["agile", "scrum", "kanban", "jira", "sprint planning"],
    "System Design": ["system design", "scalability", "high availability", "architecture", "caching"],
    "UI/UX Design": ["ui/ux", "figma", "wireframing", "prototyping", "user research", "design systems"],
    "Product Management": ["product management", "roadmap", "stakeholder management", "okr", "kpis", "user stories"],
    "Communication": ["communication", "mentoring", "leadership", "cross-functional", "collaboration"],
}

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "while", "with", "without", "for", "from",
    "into", "onto", "upon", "about", "above", "below", "between", "through", "during", "before",
    "after", "to", "of", "in", "on", "at", "by", "as", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "will", "would", "shall", "should", "can",
    "could", "may", "might", "must", "this", "that", "these", "those", "it", "its", "we", "our",
    "you", "your", "they", "their", "he", "she", "his", "her", "who", "whom", "which", "what",
    "where", "when", "why", "how", "all", "any", "both", "each", "few", "more", "most", "other",
    "some", "such", "no", "nor", "not", "only", "own", "same", "so", "than", "too", "very", "also",
    "role", "team", "work", "working", "experience", "years", "year", "strong", "skills", "skill",
    "ability", "looking", "ideal", "candidate", "position", "company", "responsibilities",
    "requirements", "preferred", "required", "plus", "including", "using", "across", "within",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def generate_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def to_dynamodb_safe(obj: Any) -> Any:
    """Recursively convert floats to Decimal for Amazon DynamoDB compatibility."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return Decimal("0")
        return Decimal(str(round(obj, 4)))
    if isinstance(obj, dict):
        return {k: to_dynamodb_safe(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [to_dynamodb_safe(v) for v in obj]
    return obj


def from_dynamodb_safe(obj: Any) -> Any:
    """Recursively convert DynamoDB Decimals back to int/float for JSON responses."""
    if isinstance(obj, Decimal):
        if obj % 1 == 0:
            return int(obj)
        return float(obj)
    if isinstance(obj, dict):
        return {k: from_dynamodb_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [from_dynamodb_safe(v) for v in obj]
    return obj


def normalize_skill_list(raw: Any) -> list[str]:
    """Parse skills from list or comma/newline-separated string, deduplicating cleanly."""
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        items = re.split(r"[,;\n]+", raw)
    else:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        s = re.sub(r"\s+", " ", str(item).strip())
        if not s:
            continue
        key = s.lower()
        if key not in seen:
            seen.add(key)
            result.append(s)
    return result


def normalize_weights(raw: Any) -> dict[str, int]:
    """Ensure AI ranking weights are positive integers summing to 100."""
    if not isinstance(raw, dict):
        return dict(DEFAULT_WEIGHTS)
    parsed: dict[str, float] = {}
    for key in ("skills", "experience", "education", "semantic"):
        try:
            val = float(raw.get(key, DEFAULT_WEIGHTS[key]))
        except (TypeError, ValueError):
            val = float(DEFAULT_WEIGHTS[key])
        parsed[key] = max(0.0, val)
    total = sum(parsed.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    scaled = {k: int(round((v / total) * 100)) for k, v in parsed.items()}
    diff = 100 - sum(scaled.values())
    if diff != 0:
        largest_key = max(scaled, key=lambda k: scaled[k])
        scaled[largest_key] = max(0, scaled[largest_key] + diff)
    return scaled


def safe_float(value: Any, default: float = 0.0, min_val: float | None = None, max_val: float | None = None) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num):
        return default
    if min_val is not None:
        num = max(min_val, num)
    if max_val is not None:
        num = min(max_val, num)
    return num


def safe_int(value: Any, default: int = 0, min_val: int | None = None, max_val: int | None = None) -> int:
    return int(round(safe_float(value, float(default), min_val, max_val)))


def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()))


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ---------------------------------------------------------------------------
# Resume File Extraction & Metadata Parsing
# ---------------------------------------------------------------------------

def extract_text_from_upload(file_storage) -> tuple[str, str]:
    """Extract clean plain text from an uploaded resume file (.txt/.md/.csv/.pdf/.docx)."""
    filename = secure_filename(file_storage.filename or "resume.txt")
    if not filename or not allowed_file(filename):
        raise ValueError(
            f"Unsupported file format. Please upload one of: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )
    ext = filename.rsplit(".", 1)[1].lower()
    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError(f"Uploaded file '{filename}' is empty.")

    if ext in {"txt", "md", "csv"}:
        for encoding in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                text = raw_bytes.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw_bytes.decode("utf-8", errors="ignore")
    elif ext == "pdf":
        if PdfReader is None:
            raise ValueError("PDF parsing library (pypdf) is not installed. Paste text or upload .txt/.docx.")
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(pages)
        except Exception as exc:
            raise ValueError(f"Could not parse PDF '{filename}': {exc}") from exc
    elif ext == "docx":
        if python_docx is None:
            raise ValueError("DOCX parsing library (python-docx) is not installed. Paste text or upload .txt/.pdf.")
        try:
            document = python_docx.Document(io.BytesIO(raw_bytes))
            chunks = [p.text for p in document.paragraphs if p.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        chunks.append(row_text)
            text = "\n".join(chunks)
        except Exception as exc:
            raise ValueError(f"Could not parse DOCX '{filename}': {exc}") from exc
    else:
        raise ValueError(f"Unsupported extension: .{ext}")

    cleaned = re.sub(r"\r\n?", "\n", text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) < 20:
        raise ValueError(
            f"Extracted text from '{filename}' is too short or unreadable (possibly a scanned image PDF)."
        )
    return filename, cleaned[:30000]


def extract_contact_metadata(text: str, filename: str = "") -> dict[str, str]:
    """Heuristically extract candidate name, email, phone, location, and title from resume text."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    email_match = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
    email = email_match.group(0).lower() if email_match else ""

    phone_match = re.search(r"(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)?\d{3}[\s.\-]\d{4}", text)
    phone = phone_match.group(0).strip() if phone_match else ""

    # Candidate name heuristic: first clean short line without email/URL/headers
    skip_words = {"resume", "curriculum", "vitae", "cv", "summary", "profile", "experience", "education", "skills", "contact"}
    name = ""
    for line in lines[:5]:
        cleaned = re.sub(r"[^A-Za-z\s.\-']", "", line).strip()
        words = cleaned.split()
        if (
            2 <= len(words) <= 4
            and "@" not in line
            and "http" not in line.lower()
            and not any(w.lower() in skip_words for w in words)
            and not re.search(r"\d", line)
        ):
            name = " ".join(w.capitalize() if w.isupper() else w for w in words)
            break

    if not name and filename:
        stem = Path(filename).stem
        stem = re.sub(r"(?i)(resume|cv|final|updated|\d+)", " ", stem)
        stem = re.sub(r"[_\-.]+", " ", stem).strip()
        if stem:
            name = " ".join(w.capitalize() for w in stem.split()[:4])

    # Location heuristic (City, ST or City, Country)
    location = ""
    header_block = "\n".join(lines[:6])
    loc_match = re.search(
        r"\b([A-Z][a-zA-Z\s]{2,20},\s*(?:[A-Z]{2}|India|USA|US|UK|Canada|Germany|Singapore|Remote|Bengaluru|Bangalore))\b",
        header_block,
    )
    if loc_match:
        location = loc_match.group(1).strip()

    # Title heuristic from second/third line
    current_title = ""
    title_keywords = (
        "engineer", "developer", "architect", "scientist", "analyst", "manager",
        "designer", "lead", "specialist", "consultant", "administrator", "intern", "director",
    )
    for line in lines[1:6]:
        low = line.lower()
        if any(k in low for k in title_keywords) and len(line) <= 70 and "@" not in line:
            current_title = line.split("|")[0].split("•")[0].strip()
            break

    return {
        "full_name": name,
        "email": email,
        "phone": phone,
        "location": location,
        "current_title": current_title,
    }


# ---------------------------------------------------------------------------
# AI Resume Ranking & NLP Scoring Engine
# ---------------------------------------------------------------------------

def _term_pattern(term: str) -> re.Pattern:
    """Build a safe boundary-aware regex pattern that handles symbols like C++, C#, .NET, Node.js."""
    escaped = re.escape(term.strip())
    left = r"(?<![A-Za-z0-9])" if re.match(r"^[A-Za-z0-9]", term) else ""
    right = r"(?![A-Za-z0-9])" if re.search(r"[A-Za-z0-9]$", term) else ""
    return re.compile(f"{left}{escaped}{right}", re.IGNORECASE)


def _canonical_skill_label(skill: str) -> str:
    low = skill.strip().lower()
    for canonical, aliases in SKILL_TAXONOMY.items():
        if low == canonical.lower() or low in [a.lower() for a in aliases]:
            return canonical
    return skill.strip()


def _skill_present_in_text(skill: str, text: str) -> bool:
    """Check whether a skill or any known alias appears in resume text."""
    canonical = _canonical_skill_label(skill)
    candidates = {skill.strip(), canonical}
    if canonical in SKILL_TAXONOMY:
        candidates.update(SKILL_TAXONOMY[canonical])

    for alias in candidates:
        if not alias:
            continue
        # Special guard for short ambiguous word "go"
        if alias.lower() == "go":
            if re.search(r"\b(?:golang|go\s+lang|in\s+go|go\s+developer|go\s+services|go\s+backend)\b", text, re.I):
                return True
            continue
        if _term_pattern(alias).search(text):
            return True
    return False


def extract_skills_from_text(text: str, extra_skills: list[str] | None = None) -> list[str]:
    """Identify canonical technical and domain skills present in resume text."""
    found: list[str] = []
    seen: set[str] = set()

    for canonical, aliases in SKILL_TAXONOMY.items():
        matched = False
        if canonical == "Go":
            matched = _skill_present_in_text("Go", text)
        else:
            for alias in [canonical] + aliases:
                if _term_pattern(alias).search(text):
                    matched = True
                    break
        if matched and canonical.lower() not in seen:
            seen.add(canonical.lower())
            found.append(canonical)

    for skill in (extra_skills or []):
        clean = skill.strip()
        if clean and clean.lower() not in seen and _skill_present_in_text(clean, text):
            seen.add(clean.lower())
            found.append(clean)

    return found


def extract_experience_years(text: str) -> float:
    """Estimate total relevant years of experience from explicit statements or date ranges."""
    # 1. Explicit mentions like "6+ years of experience", "3.5 yrs experience"
    explicit_vals: list[float] = []
    patterns = [
        r"(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:hands-on\s+|professional\s+|relevant\s+|industry\s+|total\s+)?experience",
        r"experience\s*[:\-]\s*(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)",
        r"over\s+(\d{1,2}(?:\.\d+)?)\s*(?:years?|yrs?)",
    ]
    for pat in patterns:
        for match in re.finditer(pat, text, re.IGNORECASE):
            val = safe_float(match.group(1), 0.0, 0.0, 40.0)
            if val > 0:
                explicit_vals.append(val)

    # 2. Employment date ranges like "2019 - 2024", "2022 - Present"
    current_year = datetime.now(timezone.utc).year
    intervals: list[tuple[int, int]] = []
    for match in re.finditer(
        r"\b(20\d{2}|19\d{2})\s*(?:-|–|—|to)\s*(20\d{2}|19\d{2}|present|current|now)\b",
        text,
        re.IGNORECASE,
    ):
        start_yr = int(match.group(1))
        end_raw = match.group(2).lower()
        end_yr = current_year if end_raw in {"present", "current", "now"} else int(end_raw)
        if 1985 <= start_yr <= current_year and start_yr <= end_yr <= current_year + 1:
            # Exclude typical 4-year graduation spans if directly preceded by education cues
            span_start = max(0, match.start() - 45)
            context = text[span_start:match.start()].lower()
            if any(edu in context for edu in ("university", "college", "b.s", "b.tech", "m.s", "m.tech", "bachelor", "master", "phd", "degree", "institute")):
                continue
            intervals.append((start_yr, end_yr))

    # Merge overlapping intervals
    interval_years = 0.0
    if intervals:
        intervals.sort()
        merged: list[list[int]] = [[intervals[0][0], intervals[0][1]]]
        for s, e in intervals[1:]:
            if s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        interval_years = float(sum(max(1, e - s) if e == s else (e - s) for s, e in merged))
        interval_years = min(interval_years, 35.0)

    if explicit_vals and interval_years > 0:
        return round(max(max(explicit_vals), interval_years), 1)
    if explicit_vals:
        return round(max(explicit_vals), 1)
    if interval_years > 0:
        return round(interval_years, 1)
    return 0.0


def extract_education_level(text: str) -> str:
    """Detect the highest education level mentioned in a resume."""
    checks = [
        ("PhD", r"\b(?:ph\.?d\.?|doctorate|doctor\s+of\s+philosophy)\b"),
        ("Master's", r"\b(?:master'?s?|m\.?s\.?c?|m\.?tech|m\.?e\.?|m\.?b\.?a\.?|m\.?c\.?a\.?|msc\s+in|ms\s+in)\b"),
        ("Bachelor's", r"\b(?:bachelor'?s?|b\.?s\.?c?|b\.?tech|b\.?e\.?|b\.?c\.?a\.?|b\.?a\.?|b\.?eng|undergraduate\s+degree)\b"),
        ("Associate", r"\b(?:associate'?s?\s+degree|a\.?s\.?\s+in|diploma\s+in)\b"),
        ("Bootcamp / Certificate", r"\b(?:bootcamp|certified|certification|aws\s+certified|coursera|nanodegree)\b"),
    ]
    for label, pattern in checks:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return "Not Specified"


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.\-]{1,}", text.lower())
    return [t.strip(".-") for t in tokens if t not in STOPWORDS and len(t) > 1]


def compute_semantic_similarity(job_text: str, resume_text: str) -> float:
    """
    Lightweight TF-IDF-weighted cosine similarity with sub-linear TF scaling.
    Scores how well the resume's overall vocabulary, achievements, and domain
    context align with the target job description (0–100 scale).
    """
    job_tokens = _tokenize(job_text)
    res_tokens = _tokenize(resume_text)
    if not job_tokens or not res_tokens:
        return 0.0

    # Unigrams + bigrams for stronger phrase relevance
    job_bigrams = [f"{job_tokens[i]}_{job_tokens[i+1]}" for i in range(len(job_tokens) - 1)]
    res_bigrams = [f"{res_tokens[i]}_{res_tokens[i+1]}" for i in range(len(res_tokens) - 1)]

    job_counts = Counter(job_tokens + job_bigrams)
    res_counts = Counter(res_tokens + res_bigrams)

    # IDF-like weighting boosting rare domain terms over generic words
    vocab = set(job_counts.keys()) | set(res_counts.keys())
    if not vocab:
        return 0.0

    dot = 0.0
    job_norm = 0.0
    res_norm = 0.0
    for term in vocab:
        df = (1 if term in job_counts else 0) + (1 if term in res_counts else 0)
        idf = math.log(3.0 / (1.0 + df)) + 1.0
        # Slight boost for multi-word domain bigrams
        if "_" in term:
            idf *= 1.25
        jw = (1.0 + math.log(job_counts[term])) * idf if term in job_counts else 0.0
        rw = (1.0 + math.log(res_counts[term])) * idf if term in res_counts else 0.0
        dot += jw * rw
        job_norm += jw * jw
        res_norm += rw * rw

    if job_norm <= 0 or res_norm <= 0:
        return 0.0
    cosine = dot / (math.sqrt(job_norm) * math.sqrt(res_norm))
    # Map typical resume-JD cosine similarity range [0.05..0.60] onto an intuitive 0..100 score
    scaled = min(100.0, max(0.0, (cosine / 0.52) * 100.0))
    return round(scaled, 1)


def classify_fit_label(score: float) -> str:
    if score >= 82:
        return "Strong Match"
    if score >= 66:
        return "Good Match"
    if score >= 48:
        return "Moderate Match"
    return "Weak Match"


def score_resume_against_job(
    resume_text: str,
    job: dict[str, Any],
    experience_override: float | None = None,
    education_override: str | None = None,
) -> dict[str, Any]:
    """
    Core AI-inspired ranking algorithm producing:
      - total weighted score (0–100)
      - component breakdown (skills, experience, education, semantic)
      - matched/missing required skills & matched preferred skills
      - parsed skills, years of experience, education level
      - human-readable AI evaluation summary
    """
    required_skills = normalize_skill_list(job.get("required_skills", []))
    preferred_skills = normalize_skill_list(job.get("preferred_skills", []))
    min_exp = safe_float(job.get("min_experience", 0), 0.0, 0.0, 30.0)
    req_edu = job.get("education_level", "Bachelor's")
    weights = normalize_weights(job.get("weights", DEFAULT_WEIGHTS))

    parsed_skills = extract_skills_from_text(resume_text, required_skills + preferred_skills)

    matched_required = [s for s in required_skills if _skill_present_in_text(s, resume_text)]
    missing_required = [s for s in required_skills if s not in matched_required]
    matched_preferred = [s for s in preferred_skills if _skill_present_in_text(s, resume_text)]

    # 1. Skills score (required worth 80%, preferred worth 20%)
    if required_skills:
        req_ratio = len(matched_required) / len(required_skills)
    else:
        req_ratio = 0.75
    if preferred_skills:
        pref_ratio = len(matched_preferred) / len(preferred_skills)
        skills_score = round((req_ratio * 80.0) + (pref_ratio * 20.0), 1)
    else:
        skills_score = round(req_ratio * 100.0, 1)

    # 2. Experience score
    detected_exp = extract_experience_years(resume_text)
    exp_years = experience_override if (experience_override is not None and experience_override > 0) else detected_exp
    if min_exp <= 0:
        exp_score = 100.0 if exp_years >= 1 else 75.0
    elif exp_years >= min_exp:
        bonus = min(12.0, (exp_years - min_exp) * 3.0)
        exp_score = min(100.0, round(88.0 + bonus, 1))
    else:
        ratio = exp_years / min_exp if min_exp > 0 else 0
        exp_score = round(max(12.0, ratio * 85.0), 1)

    # 3. Education score
    detected_edu = extract_education_level(resume_text)
    edu_level = education_override if (education_override and education_override in EDUCATION_RANK and education_override != "Not Specified") else detected_edu
    req_rank = EDUCATION_RANK.get(req_edu, 0)
    cand_rank = EDUCATION_RANK.get(edu_level, 0)
    if req_rank == 0:
        edu_score = 90.0 if cand_rank > 0 else 75.0
    elif cand_rank >= req_rank:
        edu_score = 100.0 if cand_rank > req_rank else 92.0
    elif cand_rank == 0:
        edu_score = 45.0
    else:
        edu_score = round(max(35.0, (cand_rank / req_rank) * 85.0), 1)

    # 4. Semantic / Contextual Relevance score
    job_context = " ".join([
        str(job.get("title", "")),
        str(job.get("department", "")),
        str(job.get("description", "")),
        " ".join(required_skills),
        " ".join(preferred_skills),
    ])
    semantic_score = compute_semantic_similarity(job_context, resume_text)

    # Weighted total
    total_score = round(
        (skills_score * weights["skills"]
         + exp_score * weights["experience"]
         + edu_score * weights["education"]
         + semantic_score * weights["semantic"]) / 100.0,
        1,
    )
    total_score = min(100.0, max(0.0, total_score))
    fit_label = classify_fit_label(total_score)

    # Compose clear recruiter-facing AI summary
    summary_parts: list[str] = [
        f"{fit_label} ({total_score:.1f}/100) for {job.get('title', 'this role')}."
    ]
    if required_skills:
        summary_parts.append(
            f"Matched {len(matched_required)}/{len(required_skills)} required skills"
            + (f" ({', '.join(matched_required[:5])}{'…' if len(matched_required) > 5 else ''})" if matched_required else "")
            + "."
        )
    if matched_preferred:
        summary_parts.append(
            f"Bonus alignment with {', '.join(matched_preferred[:4])}."
        )
    if missing_required:
        summary_parts.append(
            f"Key gaps: {', '.join(missing_required[:4])}."
        )
    if min_exp > 0:
        if exp_years >= min_exp:
            summary_parts.append(f"Meets experience bar ({exp_years:g} yrs vs {min_exp:g}+ yrs required).")
        else:
            summary_parts.append(f"Below preferred experience ({exp_years:g} yrs vs {min_exp:g}+ yrs required).")
    summary_parts.append(f"Education detected: {edu_level}.")

    # Quantifiable impact highlight detection
    impact_hits = re.findall(r"\b\d+(?:\.\d+)?%\b|\$\d+[KMB]?\b", resume_text)
    if impact_hits:
        summary_parts.append(f"Shows {len(impact_hits)} quantified achievement indicator(s).")

    return {
        "score_total": total_score,
        "fit_label": fit_label,
        "score_breakdown": {
            "skills": round(skills_score, 1),
            "experience": round(exp_score, 1),
            "education": round(edu_score, 1),
            "semantic": round(semantic_score, 1),
        },
        "weights_used": weights,
        "parsed_skills": parsed_skills,
        "matched_required_skills": matched_required,
        "missing_required_skills": missing_required,
        "matched_preferred_skills": matched_preferred,
        "experience_years": exp_years,
        "education_level": edu_level,
        "ai_summary": " ".join(summary_parts),
    }


# ---------------------------------------------------------------------------
# Seed Demo Data Generator (Domain-Specific: Resume Sorting)
# ---------------------------------------------------------------------------

def build_seed_data() -> dict[str, list[dict[str, Any]]]:
    now = utc_now_iso()

    jobs = [
        {
            "job_id": "job_cloud_backend",
            "title": "Senior Python & AWS Backend Engineer",
            "department": "Platform Engineering",
            "location": "Bengaluru / Hybrid",
            "employment_type": "Full-Time",
            "status": "Open",
            "min_experience": 4,
            "education_level": "Bachelor's",
            "auto_shortlist_threshold": 80,
            "required_skills": ["Python", "Flask", "AWS", "Amazon DynamoDB", "REST APIs", "Docker", "Git"],
            "preferred_skills": ["Boto3", "Amazon SNS", "AWS IAM", "Terraform", "CI/CD", "Kubernetes"],
            "weights": {"skills": 45, "experience": 25, "education": 10, "semantic": 20},
            "description": (
                "Design and operate highly available backend microservices and REST APIs using Python, Flask, "
                "and Boto3 on Amazon EC2. Architect low-latency DynamoDB data models with IAM least-privilege "
                "roles and event-driven Amazon SNS notifications. Automate Docker deployments through CI/CD "
                "pipelines and collaborate on system design reviews."
            ),
            "created_at": "2026-12-01T09:00:00Z",
            "updated_at": now,
        },
        {
            "job_id": "job_ml_nlp",
            "title": "AI / NLP Machine Learning Engineer",
            "department": "Applied AI",
            "location": "Remote",
            "employment_type": "Full-Time",
            "status": "Open",
            "min_experience": 3,
            "education_level": "Master's",
            "auto_shortlist_threshold": 78,
            "required_skills": ["Python", "Machine Learning", "NLP", "Deep Learning", "SQL", "AWS"],
            "preferred_skills": ["Generative AI", "MLOps", "Docker", "FastAPI", "Statistics", "Data Analysis"],
            "weights": {"skills": 45, "experience": 20, "education": 15, "semantic": 20},
            "description": (
                "Build production NLP and semantic ranking models for resume intelligence, candidate-job matching, "
                "and entity extraction. Deploy deep learning and LLM/RAG pipelines on AWS with MLOps monitoring, "
                "A/B testing, and robust evaluation metrics. Partner closely with backend and product teams."
            ),
            "created_at": "2026-12-03T11:30:00Z",
            "updated_at": now,
        },
        {
            "job_id": "job_fullstack",
            "title": "Full-Stack Software Engineer",
            "department": "Product Engineering",
            "location": "Hyderabad / Hybrid",
            "employment_type": "Full-Time",
            "status": "Open",
            "min_experience": 2,
            "education_level": "Bachelor's",
            "auto_shortlist_threshold": 76,
            "required_skills": ["JavaScript", "React", "HTML5", "CSS3", "REST APIs", "Git", "SQL"],
            "preferred_skills": ["TypeScript", "Node.js", "Python", "AWS", "Testing / QA", "UI/UX Design"],
            "weights": {"skills": 40, "experience": 25, "education": 10, "semantic": 25},
            "description": (
                "Deliver responsive, accessible web applications and interactive recruitment analytics dashboards. "
                "Build reusable UI components in React/TypeScript, clean HTML5/CSS3 layouts, and scalable REST API "
                "integrations with SQL and cloud backends. Write automated tests and champion UX polish."
            ),
            "created_at": "2026-12-05T14:15:00Z",
            "updated_at": now,
        },
        {
            "job_id": "job_data_analyst",
            "title": "Senior Talent & Product Data Analyst",
            "department": "Analytics & BI",
            "location": "Mumbai / Hybrid",
            "employment_type": "Full-Time",
            "status": "Open",
            "min_experience": 3,
            "education_level": "Bachelor's",
            "auto_shortlist_threshold": 75,
            "required_skills": ["SQL", "Python", "Data Analysis", "Statistics", "Power BI", "Excel"],
            "preferred_skills": ["Tableau", "AWS", "Data Engineering", "Communication", "Product Management"],
            "weights": {"skills": 40, "experience": 25, "education": 15, "semantic": 20},
            "description": (
                "Turn hiring funnel, candidate scoring, and conversion data into executive insights. Write optimized "
                "SQL queries, run statistical analyses and A/B tests in Python, and build self-serve Power BI/Tableau "
                "dashboards for recruiting leadership and hiring managers."
            ),
            "created_at": "2026-12-07T08:45:00Z",
            "updated_at": now,
        },
    ]
    job_map = {j["job_id"]: j for j in jobs}

    raw_candidates = [
        # --- Senior Python & AWS Backend Engineer ---
        {
            "candidate_id": "cand_001",
            "job_id": "job_cloud_backend",
            "full_name": "Aarav Deshmukh",
            "email": "aarav.deshmukh@example.com",
            "phone": "+91 98201 44120",
            "location": "Bengaluru, India",
            "current_title": "Senior Cloud Backend Engineer",
            "resume_filename": "Aarav_Deshmukh_AWS_Backend.pdf",
            "status": "Shortlisted",
            "rating": 5,
            "source": "Recruiter Upload",
            "created_at": "2026-12-10T10:20:00Z",
            "notes": [
                {"id": "note_101", "author": "Priya Nair (Lead Recruiter)", "text": "Exceptional DynamoDB + IAM instance profile architecture experience. Moving to technical round.", "created_at": "2026-12-11T09:15:00Z"}
            ],
            "resume_text": (
                "Aarav Deshmukh | Senior Cloud Backend Engineer | Bengaluru, India | aarav.deshmukh@example.com\n"
                "Summary: 6+ years of experience designing high-availability backend microservices and REST APIs in Python, "
                "Flask, and Boto3 on AWS. Reduced API p95 latency by 42% and cloud spend by $180K annually.\n"
                "Experience:\n"
                "Senior Backend Engineer, FinStack Cloud (2022 - Present)\n"
                "- Architected Python Flask REST APIs deployed on Amazon EC2 Auto Scaling groups with IAM roles and instance profiles.\n"
                "- Designed single-table and multi-table Amazon DynamoDB schemas handling 12,000 requests/sec using GSIs.\n"
                "- Built event-driven alerting workflows with Amazon SNS and AWS Lambda for real-time compliance events.\n"
                "- Automated Docker image builds and Kubernetes deployments with Terraform and GitHub Actions CI/CD.\n"
                "Backend Developer, CloudScale Labs (2020 - 2022)\n"
                "- Built distributed microservices with Python, FastAPI, PostgreSQL, Redis, Docker, and Git.\n"
                "- Led system design reviews and mentored 4 junior engineers.\n"
                "Education: B.Tech in Computer Science, NIT Surathkal (2016 - 2020).\n"
                "Skills: Python, Flask, Boto3, AWS, Amazon DynamoDB, Amazon EC2, Amazon SNS, AWS IAM, REST APIs, Docker, Kubernetes, Terraform, CI/CD, Git, Linux, System Design."
            ),
        },
        {
            "candidate_id": "cand_002",
            "job_id": "job_cloud_backend",
            "full_name": "Meera Kulkarni",
            "email": "meera.kulkarni@example.com",
            "phone": "+91 98455 31892",
            "location": "Pune, India",
            "current_title": "Python Backend Developer",
            "resume_filename": "Meera_Kulkarni_Resume.docx",
            "status": "Interview",
            "rating": 4,
            "source": "Candidate Portal",
            "created_at": "2026-12-11T14:05:00Z",
            "notes": [
                {"id": "note_102", "author": "Rohan Verma (Hiring Manager)", "text": "Strong Flask & AWS foundations. Check depth on Terraform during system design interview.", "created_at": "2026-12-12T16:40:00Z"}
            ],
            "resume_text": (
                "Meera Kulkarni | Python Backend Developer | Pune, India\n"
                "Summary: Backend engineer with 4.5 years of experience building scalable web APIs in Python and Flask on AWS.\n"
                "Experience:\n"
                "Software Engineer II, PayGrid Systems (2022 - Present)\n"
                "- Developed REST APIs with Python, Flask, Boto3, and Amazon DynamoDB supporting 2M monthly users.\n"
                "- Integrated Amazon SNS notifications for transaction alerts and automated webhook delivery.\n"
                "- Containerized services with Docker and maintained Jenkins CI/CD pipelines on Linux EC2 instances.\n"
                "Junior Developer, InfoEdge Tech (2020 - 2022)\n"
                "- Maintained Django APIs, SQL databases, Git workflows, and pytest unit test suites (85% coverage).\n"
                "Education: Master's in Computer Applications (MCA), Pune University.\n"
                "Certifications: AWS Certified Developer - Associate.\n"
                "Skills: Python, Flask, Django, AWS, Boto3, Amazon DynamoDB, Amazon SNS, Amazon EC2, REST APIs, Docker, CI/CD, Git, SQL, Testing / QA."
            ),
        },
        {
            "candidate_id": "cand_003",
            "job_id": "job_cloud_backend",
            "full_name": "Karthik Subramanian",
            "email": "karthik.s@example.com",
            "phone": "+91 97910 22510",
            "location": "Chennai, India",
            "current_title": "Software Engineer",
            "resume_filename": "Karthik_Subramanian_CV.pdf",
            "status": "New",
            "rating": 3,
            "source": "Candidate Portal",
            "created_at": "2026-12-14T08:30:00Z",
            "notes": [],
            "resume_text": (
                "Karthik Subramanian | Software Engineer | Chennai, India\n"
                "3 years of experience developing backend applications in Python, Django, and PostgreSQL.\n"
                "Experience:\n"
                "Software Engineer, RetailPulse (2023 - Present)\n"
                "- Created REST APIs with Django REST Framework and Flask for inventory tracking.\n"
                "- Deployed services using Docker and AWS EC2 with Amazon S3 for report exports.\n"
                "- Improved SQL query response times by 35% through indexing.\n"
                "Education: B.E. in Information Technology, Anna University.\n"
                "Skills: Python, Django, Flask, SQL, REST APIs, Docker, Git, AWS, Linux."
            ),
        },
        {
            "candidate_id": "cand_004",
            "job_id": "job_cloud_backend",
            "full_name": "Vikramaditya Rao",
            "email": "vikram.rao@example.com",
            "phone": "+91 96112 77834",
            "location": "Hyderabad, India",
            "current_title": "Junior Java Developer",
            "resume_filename": "Vikram_Rao_Java.txt",
            "status": "Rejected",
            "rating": 2,
            "source": "Recruiter Upload",
            "created_at": "2026-12-15T12:00:00Z",
            "notes": [
                {"id": "note_103", "author": "Priya Nair (Lead Recruiter)", "text": "Primarily Java/Spring background with limited Python and DynamoDB exposure. Keep on file for Java roles.", "created_at": "2026-12-16T11:00:00Z"}
            ],
            "resume_text": (
                "Vikramaditya Rao | Junior Java Developer | Hyderabad, India\n"
                "2 years of experience working with Java, Spring Boot, MySQL, and basic Git workflows.\n"
                "Built internal billing tools and CRUD endpoints. Familiar with HTML5, CSS3, and Agile Scrum sprints.\n"
                "Education: B.Tech in Electronics and Communication.\n"
                "Skills: Java, SQL, REST APIs, Git, Agile / Scrum, HTML5, CSS3."
            ),
        },
        # --- AI / NLP Machine Learning Engineer ---
        {
            "candidate_id": "cand_005",
            "job_id": "job_ml_nlp",
            "full_name": "Dr. Ananya Sharma",
            "email": "ananya.sharma@example.com",
            "phone": "+91 98114 90231",
            "location": "Bengaluru, India",
            "current_title": "Senior NLP Scientist",
            "resume_filename": "Ananya_Sharma_NLP_ML.pdf",
            "status": "Shortlisted",
            "rating": 5,
            "source": "Recruiter Upload",
            "created_at": "2026-12-09T11:15:00Z",
            "notes": [
                {"id": "note_104", "author": "Siddharth Jain (AI Lead)", "text": "Published work on semantic document ranking and production RAG pipelines. Top priority candidate.", "created_at": "2026-12-10T15:20:00Z"}
            ],
            "resume_text": (
                "Dr. Ananya Sharma | Senior NLP Scientist | Bengaluru, India\n"
                "Summary: 6 years of experience applying Machine Learning, NLP, Deep Learning, and Generative AI to semantic "
                "search, resume ranking, and document intelligence. Boosted candidate matching precision by 31%.\n"
                "Experience:\n"
                "Senior ML Engineer, TalentGraph AI (2022 - Present)\n"
                "- Designed transformer-based NLP ranking and RAG systems using PyTorch, Hugging Face, and LangChain.\n"
                "- Deployed inference APIs via FastAPI and Docker on AWS SageMaker with full MLOps tracking in MLflow.\n"
                "- Ran online A/B testing, statistical calibration, and SQL/Python evaluation dashboards.\n"
                "Research Scientist, LexiCore Labs (2020 - 2022)\n"
                "- Built named entity extraction and multi-label classification pipelines with spaCy and scikit-learn.\n"
                "Education: PhD in Computer Science (Natural Language Processing), IISc Bengaluru.\n"
                "Skills: Python, Machine Learning, NLP, Deep Learning, Generative AI, MLOps, AWS, SQL, Docker, FastAPI, Statistics, Data Analysis."
            ),
        },
        {
            "candidate_id": "cand_006",
            "job_id": "job_ml_nlp",
            "full_name": "Nikhil Bansal",
            "email": "nikhil.bansal@example.com",
            "phone": "+91 98732 60198",
            "location": "Gurugram, India",
            "current_title": "Machine Learning Engineer",
            "resume_filename": "Nikhil_Bansal_MLE.pdf",
            "status": "Interview",
            "rating": 4,
            "source": "Candidate Portal",
            "created_at": "2026-12-12T09:50:00Z",
            "notes": [],
            "resume_text": (
                "Nikhil Bansal | Machine Learning Engineer | Gurugram, India\n"
                "4 years of experience delivering ML and NLP pipelines in Python, PyTorch, and scikit-learn.\n"
                "Experience:\n"
                "ML Engineer, HireSense Technologies (2022 - Present)\n"
                "- Developed job-to-resume matching engines using TF-IDF, sentence transformers, and XGBoost.\n"
                "- Automated model retraining workflows with Docker, AWS EC2, S3, and FastAPI endpoints.\n"
                "- Collaborated with product managers on KPI design and SQL analytics.\n"
                "Education: Master's in Data Science, IIIT Hyderabad.\n"
                "Skills: Python, Machine Learning, NLP, Deep Learning, SQL, AWS, Docker, FastAPI, Data Analysis, Statistics."
            ),
        },
        {
            "candidate_id": "cand_007",
            "job_id": "job_ml_nlp",
            "full_name": "Riya Patel",
            "email": "riya.patel@example.com",
            "phone": "+91 99250 11345",
            "location": "Ahmedabad, India",
            "current_title": "Data Scientist",
            "resume_filename": "Riya_Patel_DS.docx",
            "status": "New",
            "rating": 3,
            "source": "Candidate Portal",
            "created_at": "2026-12-16T17:10:00Z",
            "notes": [],
            "resume_text": (
                "Riya Patel | Data Scientist | Ahmedabad, India\n"
                "2.5 years of experience in Machine Learning, Python, Pandas, SQL, and predictive modeling.\n"
                "Built customer churn models with scikit-learn and basic NLP sentiment analysis with NLTK.\n"
                "Created dashboards in Tableau and Power BI. Exploring Generative AI and AWS fundamentals.\n"
                "Education: Bachelor's in Statistics, Gujarat University.\n"
                "Skills: Python, Machine Learning, NLP, SQL, Data Analysis, Statistics, Tableau, Power BI."
            ),
        },
        # --- Full-Stack Software Engineer ---
        {
            "candidate_id": "cand_008",
            "job_id": "job_fullstack",
            "full_name": "Sneha Iyer",
            "email": "sneha.iyer@example.com",
            "phone": "+91 98400 55921",
            "location": "Hyderabad, India",
            "current_title": "Full-Stack Engineer",
            "resume_filename": "Sneha_Iyer_FullStack.pdf",
            "status": "Hired",
            "rating": 5,
            "source": "Recruiter Upload",
            "created_at": "2026-12-08T13:10:00Z",
            "notes": [
                {"id": "note_105", "author": "Aditi Menon (Eng Manager)", "text": "Offer accepted! Outstanding React/TypeScript craft and clean REST API integration skills.", "created_at": "2026-12-18T18:00:00Z"}
            ],
            "resume_text": (
                "Sneha Iyer | Full-Stack Engineer | Hyderabad, India\n"
                "Summary: 5 years of experience building responsive analytics dashboards and full-stack SaaS applications.\n"
                "Experience:\n"
                "Senior Frontend & Full-Stack Engineer, MetricFlow (2022 - Present)\n"
                "- Built interactive React, TypeScript, HTML5, and CSS3 dashboards improving recruiter task completion by 38%.\n"
                "- Developed Node.js and Python Flask REST APIs backed by PostgreSQL SQL and AWS services.\n"
                "- Added end-to-end automated testing with Cypress, Playwright, and Jest.\n"
                "- Partnered closely with UI/UX Design using Figma design systems.\n"
                "Education: B.Tech in Computer Science, BITS Pilani.\n"
                "Skills: JavaScript, TypeScript, React, Node.js, Python, Flask, HTML5, CSS3, REST APIs, SQL, AWS, Git, Testing / QA, UI/UX Design."
            ),
        },
        {
            "candidate_id": "cand_009",
            "job_id": "job_fullstack",
            "full_name": "Arjun Mehta",
            "email": "arjun.mehta@example.com",
            "phone": "+91 98212 88402",
            "location": "Mumbai, India",
            "current_title": "React Frontend Developer",
            "resume_filename": "Arjun_Mehta_Frontend.pdf",
            "status": "Shortlisted",
            "rating": 4,
            "source": "Candidate Portal",
            "created_at": "2026-12-13T10:45:00Z",
            "notes": [],
            "resume_text": (
                "Arjun Mehta | React Frontend Developer | Mumbai, India\n"
                "3.5 years of experience crafting modern web apps with React, Next.js, JavaScript, TypeScript, HTML5, and CSS3/Tailwind.\n"
                "Experience:\n"
                "Frontend Engineer, CareerLoop (2022 - Present)\n"
                "- Built candidate filtering UIs, reusable component libraries, and REST API integrations.\n"
                "- Wrote Jest tests, used Git daily, and collaborated on Figma wireframes.\n"
                "Some exposure to Node.js and SQL queries for analytics views.\n"
                "Education: Bachelor's in Information Technology, Mumbai University.\n"
                "Skills: JavaScript, TypeScript, React, Next.js, HTML5, CSS3, REST APIs, Git, SQL, Node.js, Testing / QA, UI/UX Design."
            ),
        },
        {
            "candidate_id": "cand_010",
            "job_id": "job_fullstack",
            "full_name": "Devansh Kapoor",
            "email": "devansh.kapoor@example.com",
            "phone": "+91 97111 40987",
            "location": "Noida, India",
            "current_title": "Web Developer",
            "resume_filename": "Devansh_Kapoor_Web.txt",
            "status": "New",
            "rating": 3,
            "source": "Candidate Portal",
            "created_at": "2026-12-17T07:20:00Z",
            "notes": [],
            "resume_text": (
                "Devansh Kapoor | Web Developer | Noida, India\n"
                "2 years of experience building websites with HTML5, CSS3, JavaScript, and basic React.\n"
                "Integrated simple REST APIs and managed code with Git. Familiar with MySQL basics and WordPress.\n"
                "Education: B.Sc in Computer Science.\n"
                "Skills: HTML5, CSS3, JavaScript, React, REST APIs, Git, SQL."
            ),
        },
        # --- Senior Talent & Product Data Analyst ---
        {
            "candidate_id": "cand_011",
            "job_id": "job_data_analyst",
            "full_name": "Ishita Sengupta",
            "email": "ishita.sengupta@example.com",
            "phone": "+91 98300 71249",
            "location": "Kolkata, India",
            "current_title": "Senior Product Data Analyst",
            "resume_filename": "Ishita_Sengupta_Analytics.pdf",
            "status": "Shortlisted",
            "rating": 5,
            "source": "Recruiter Upload",
            "created_at": "2026-12-10T15:35:00Z",
            "notes": [
                {"id": "note_106", "author": "Kavita Rao (Analytics Head)", "text": "Strong storytelling with Power BI & Python cohort analysis. Great match for executive reporting.", "created_at": "2026-12-12T10:10:00Z"}
            ],
            "resume_text": (
                "Ishita Sengupta | Senior Product Data Analyst | Kolkata, India\n"
                "Summary: 5+ years turning funnel, recruiting, and SaaS engagement metrics into executive insights.\n"
                "Experience:\n"
                "Senior Data Analyst, WorkPulse Analytics (2022 - Present)\n"
                "- Built Power BI and Tableau dashboards tracking hiring funnel conversion and time-to-hire KPIs (cut reporting time by 60%).\n"
                "- Authored complex SQL pipelines on AWS Redshift/Snowflake and automated ETL checks using Python and Pandas.\n"
                "- Led A/B testing, statistical modeling, and stakeholder presentations with product management.\n"
                "Data Analyst, InsightBridge (2020 - 2022)\n"
                "- Automated Excel pivot table reporting and executive weekly decks.\n"
                "Education: Master's in Economics & Analytics, Jadavpur University.\n"
                "Skills: SQL, Python, Data Analysis, Statistics, Power BI, Tableau, Excel, AWS, Data Engineering, Communication, Product Management."
            ),
        },
        {
            "candidate_id": "cand_012",
            "job_id": "job_data_analyst",
            "full_name": "Rahul Tiwari",
            "email": "rahul.tiwari@example.com",
            "phone": "+91 98930 62314",
            "location": "Indore, India",
            "current_title": "Business Data Analyst",
            "resume_filename": "Rahul_Tiwari_BI.pdf",
            "status": "Interview",
            "rating": 4,
            "source": "Candidate Portal",
            "created_at": "2026-12-14T11:55:00Z",
            "notes": [],
            "resume_text": (
                "Rahul Tiwari | Business Data Analyst | Indore, India\n"
                "3.5 years of experience in SQL, Excel, Power BI, Python, and Data Analysis.\n"
                "Built recruitment SLA scorecards and KPI dashboards for HR operations teams. Comfortable with statistical "
                "hypothesis testing, data cleaning with Pandas, and executive communication.\n"
                "Education: Bachelor's in Engineering, SGSITS Indore.\n"
                "Skills: SQL, Python, Data Analysis, Statistics, Power BI, Excel, Communication."
            ),
        },
        {
            "candidate_id": "cand_013",
            "job_id": "job_data_analyst",
            "full_name": "Tanvi Joshi",
            "email": "tanvi.joshi@example.com",
            "phone": "+91 98230 14478",
            "location": "Pune, India",
            "current_title": "MIS & Reporting Executive",
            "resume_filename": "Tanvi_Joshi_MIS.txt",
            "status": "New",
            "rating": 2,
            "source": "Candidate Portal",
            "created_at": "2026-12-19T09:05:00Z",
            "notes": [],
            "resume_text": (
                "Tanvi Joshi | MIS & Reporting Executive | Pune, India\n"
                "2 years creating weekly Excel trackers, pivot tables, VLOOKUP reports, and basic SQL extracts.\n"
                "Assisted HR managers with attendance sheets and candidate interview scheduling.\n"
                "Education: Bachelor's in Commerce (B.Com).\n"
                "Skills: Excel, SQL, Communication."
            ),
        },
        {
            "candidate_id": "cand_014",
            "job_id": "job_cloud_backend",
            "full_name": "Harshvardhan Nair",
            "email": "harsh.nair@example.com",
            "phone": "+91 94470 33185",
            "location": "Kochi, India",
            "current_title": "Cloud & DevOps Engineer",
            "resume_filename": "Harsh_Nair_CloudDevOps.pdf",
            "status": "Shortlisted",
            "rating": 4,
            "source": "Recruiter Upload",
            "created_at": "2026-12-18T14:25:00Z",
            "notes": [],
            "resume_text": (
                "Harshvardhan Nair | Cloud & DevOps Engineer | Kochi, India\n"
                "Summary: 5 years building AWS cloud platforms, IAM security policies, Terraform automation, and Python tooling.\n"
                "Experience:\n"
                "Cloud Engineer, ScaleOps (2022 - Present)\n"
                "- Built Python Flask internal tools with Boto3 interacting with Amazon DynamoDB, EC2, S3, and Amazon SNS alerts.\n"
                "- Authored least-privilege AWS IAM roles and EC2 instance profiles for zero-key production deployments.\n"
                "- Managed Docker, Kubernetes, Terraform IaC, and GitHub Actions CI/CD pipelines achieving 99.98% uptime.\n"
                "Education: B.Tech in Computer Science, CUSAT.\n"
                "Skills: Python, Flask, Boto3, AWS, Amazon DynamoDB, Amazon EC2, Amazon SNS, AWS IAM, Docker, Kubernetes, Terraform, CI/CD, Git, Linux, Cybersecurity."
            ),
        },
    ]

    candidates: list[dict[str, Any]] = []
    for raw in raw_candidates:
        job = job_map[raw["job_id"]]
        analysis = score_resume_against_job(raw["resume_text"], job)
        cand = {
            **raw,
            **analysis,
            "updated_at": raw["created_at"],
        }
        candidates.append(cand)

    notifications = [
        {
            "notification_id": "notif_001",
            "event_type": "HIGH_MATCH_ALERT",
            "subject": "High Match Detected: Aarav Deshmukh (Senior Python & AWS Backend Engineer)",
            "message": "Aarav Deshmukh scored strongly for Senior Python & AWS Backend Engineer with full coverage of Python, Flask, AWS, DynamoDB, and Docker.",
            "recipient": "recruiting-alerts@company.local",
            "related_id": "cand_001",
            "job_id": "job_cloud_backend",
            "channel": "Local Simulator",
            "status": "Simulated",
            "sns_message_id": "local-sns-0001a2b3",
            "created_at": "2026-12-10T10:20:05Z",
        },
        {
            "notification_id": "notif_002",
            "event_type": "HIGH_MATCH_ALERT",
            "subject": "High Match Detected: Dr. Ananya Sharma (AI / NLP Machine Learning Engineer)",
            "message": "Dr. Ananya Sharma exceeded the auto-shortlist threshold (78) with PhD NLP credentials and production RAG experience.",
            "recipient": "recruiting-alerts@company.local",
            "related_id": "cand_005",
            "job_id": "job_ml_nlp",
            "channel": "Local Simulator",
            "status": "Simulated",
            "sns_message_id": "local-sns-0002c4d5",
            "created_at": "2026-12-09T11:15:10Z",
        },
        {
            "notification_id": "notif_003",
            "event_type": "STATUS_CHANGED",
            "subject": "Candidate Moved to Interview: Meera Kulkarni",
            "message": "Status updated from Shortlisted to Interview for Senior Python & AWS Backend Engineer.",
            "recipient": "hiring-panel@company.local",
            "related_id": "cand_002",
            "job_id": "job_cloud_backend",
            "channel": "Local Simulator",
            "status": "Simulated",
            "sns_message_id": "local-sns-0003e6f7",
            "created_at": "2026-12-12T16:40:12Z",
        },
        {
            "notification_id": "notif_004",
            "event_type": "NEW_APPLICATION",
            "subject": "New Resume Submitted: Harshvardhan Nair",
            "message": "Resume uploaded via Recruiter Workbench for Senior Python & AWS Backend Engineer.",
            "recipient": "recruiting-alerts@company.local",
            "related_id": "cand_014",
            "job_id": "job_cloud_backend",
            "channel": "Local Simulator",
            "status": "Simulated",
            "sns_message_id": "local-sns-0004g8h9",
            "created_at": "2026-12-18T14:25:04Z",
        },
        {
            "notification_id": "notif_005",
            "event_type": "STATUS_CHANGED",
            "subject": "Candidate Hired: Sneha Iyer",
            "message": "Sneha Iyer has been marked Hired for Full-Stack Software Engineer. Onboarding notification queued.",
            "recipient": "hr-onboarding@company.local",
            "related_id": "cand_008",
            "job_id": "job_fullstack",
            "channel": "Local Simulator",
            "status": "Simulated",
            "sns_message_id": "local-sns-0005i0j1",
            "created_at": "2026-12-18T18:00:08Z",
        },
    ]

    return {
        "jobs": jobs,
        "candidates": candidates,
        "notifications": notifications,
    }


# ---------------------------------------------------------------------------
# Data Access Layer: Local Demo Mode vs AWS DynamoDB + SNS Mode
# ---------------------------------------------------------------------------

class StorageError(RuntimeError):
    """Raised when DynamoDB or local persistence fails."""


class LocalJSONStore:
    """Thread-safe persistent JSON storage inside instance/demo_data.json."""

    mode = "local"

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        with self._lock:
            if not self.path.exists() or self.path.stat().st_size == 0:
                seed = build_seed_data()
                self._write(seed)

    def _read(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            if not self.path.exists():
                seed = build_seed_data()
                self._write(seed)
                return seed
            try:
                with self.path.open("r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (json.JSONDecodeError, OSError):
                seed = build_seed_data()
                self._write(seed)
                return seed
            for key in ("jobs", "candidates", "notifications"):
                if not isinstance(data.get(key), list):
                    data[key] = []
            return data

    def _write(self, data: dict[str, list[dict[str, Any]]]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
                os.replace(tmp_name, self.path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise

    # Jobs
    def list_jobs(self) -> list[dict[str, Any]]:
        return list(self._read()["jobs"])

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return next((j for j in self._read()["jobs"] if j.get("job_id") == job_id), None)

    def put_job(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            idx = next((i for i, j in enumerate(data["jobs"]) if j.get("job_id") == job["job_id"]), None)
            if idx is None:
                data["jobs"].append(job)
            else:
                data["jobs"][idx] = job
            self._write(data)
        return job

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            data = self._read()
            before = len(data["jobs"])
            data["jobs"] = [j for j in data["jobs"] if j.get("job_id") != job_id]
            if len(data["jobs"]) == before:
                return False
            self._write(data)
            return True

    # Candidates
    def list_candidates(self, job_id: str | None = None) -> list[dict[str, Any]]:
        items = self._read()["candidates"]
        if job_id:
            items = [c for c in items if c.get("job_id") == job_id]
        return list(items)

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        return next((c for c in self._read()["candidates"] if c.get("candidate_id") == candidate_id), None)

    def put_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            idx = next(
                (i for i, c in enumerate(data["candidates"]) if c.get("candidate_id") == candidate["candidate_id"]),
                None,
            )
            if idx is None:
                data["candidates"].append(candidate)
            else:
                data["candidates"][idx] = candidate
            self._write(data)
        return candidate

    def delete_candidate(self, candidate_id: str) -> bool:
        with self._lock:
            data = self._read()
            before = len(data["candidates"])
            data["candidates"] = [c for c in data["candidates"] if c.get("candidate_id") != candidate_id]
            if len(data["candidates"]) == before:
                return False
            self._write(data)
            return True

    # Notifications
    def list_notifications(self) -> list[dict[str, Any]]:
        items = list(self._read()["notifications"])
        items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
        return items

    def put_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            data["notifications"].insert(0, notification)
            data["notifications"] = data["notifications"][:250]
            self._write(data)
        return notification

    def delete_notification(self, notification_id: str) -> bool:
        with self._lock:
            data = self._read()
            before = len(data["notifications"])
            data["notifications"] = [n for n in data["notifications"] if n.get("notification_id") != notification_id]
            if len(data["notifications"]) == before:
                return False
            self._write(data)
            return True


class DynamoDBStore:
    """Amazon DynamoDB backend using Boto3 default credential chain (IAM Role / Instance Profile)."""

    mode = "aws"

    def __init__(
        self,
        region: str,
        jobs_table: str,
        candidates_table: str,
        notifications_table: str,
    ) -> None:
        self.region = region
        self.jobs_table_name = jobs_table
        self.candidates_table_name = candidates_table
        self.notifications_table_name = notifications_table
        self.dynamodb = boto3.resource("dynamodb", region_name=region)
        self.jobs_table = self.dynamodb.Table(jobs_table)
        self.candidates_table = self.dynamodb.Table(candidates_table)
        self.notifications_table = self.dynamodb.Table(notifications_table)

    def health_check(self) -> dict[str, Any]:
        tables_status = {}
        for label, tbl in (
            ("jobs", self.jobs_table),
            ("candidates", self.candidates_table),
            ("notifications", self.notifications_table),
        ):
            tbl.load()
            tables_status[label] = {
                "name": tbl.name,
                "status": tbl.table_status,
                "item_count": tbl.item_count,
            }
        return tables_status

    def _scan_all(self, table) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {}
        while True:
            resp = table.scan(**kwargs)
            items.extend(from_dynamodb_safe(i) for i in resp.get("Items", []))
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key
        return items

    def _handle_error(self, action: str, exc: Exception) -> None:
        if isinstance(exc, ClientError):
            code = exc.response.get("Error", {}).get("Code", "ClientError")
            msg = exc.response.get("Error", {}).get("Message", str(exc))
            raise StorageError(f"DynamoDB error during {action} ({code}): {msg}") from exc
        if isinstance(exc, (NoCredentialsError, PartialCredentialsError)):
            raise StorageError(
                "AWS credentials not available. Attach an IAM Role / Instance Profile on EC2 or switch to APP_MODE=local."
            ) from exc
        if isinstance(exc, (EndpointConnectionError, BotoCoreError)):
            raise StorageError(f"AWS connectivity error during {action}: {exc}") from exc
        raise StorageError(f"Unexpected error during {action}: {exc}") from exc

    # Jobs
    def list_jobs(self) -> list[dict[str, Any]]:
        try:
            return self._scan_all(self.jobs_table)
        except Exception as exc:
            self._handle_error("list_jobs", exc)
            return []

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        try:
            resp = self.jobs_table.get_item(Key={"job_id": job_id})
            item = resp.get("Item")
            return from_dynamodb_safe(item) if item else None
        except Exception as exc:
            self._handle_error("get_job", exc)
            return None

    def put_job(self, job: dict[str, Any]) -> dict[str, Any]:
        try:
            self.jobs_table.put_item(Item=to_dynamodb_safe(job))
            return job
        except Exception as exc:
            self._handle_error("put_job", exc)
            return job

    def delete_job(self, job_id: str) -> bool:
        try:
            existing = self.get_job(job_id)
            if not existing:
                return False
            self.jobs_table.delete_item(Key={"job_id": job_id})
            return True
        except Exception as exc:
            self._handle_error("delete_job", exc)
            return False

    # Candidates
    def list_candidates(self, job_id: str | None = None) -> list[dict[str, Any]]:
        try:
            if job_id:
                try:
                    resp = self.candidates_table.query(
                        IndexName="JobIdScoreIndex",
                        KeyConditionExpression="job_id = :jid",
                        ExpressionAttributeValues={":jid": job_id},
                        ScanIndexForward=False,
                    )
                    return [from_dynamodb_safe(i) for i in resp.get("Items", [])]
                except ClientError as gsi_err:
                    # Fallback cleanly if GSI wasn't provisioned yet
                    code = gsi_err.response.get("Error", {}).get("Code", "")
                    if code not in {"ValidationException", "ResourceNotFoundException"}:
                        raise
                    items = self._scan_all(self.candidates_table)
                    return [c for c in items if c.get("job_id") == job_id]
            return self._scan_all(self.candidates_table)
        except Exception as exc:
            self._handle_error("list_candidates", exc)
            return []

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        try:
            resp = self.candidates_table.get_item(Key={"candidate_id": candidate_id})
            item = resp.get("Item")
            return from_dynamodb_safe(item) if item else None
        except Exception as exc:
            self._handle_error("get_candidate", exc)
            return None

    def put_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        try:
            self.candidates_table.put_item(Item=to_dynamodb_safe(candidate))
            return candidate
        except Exception as exc:
            self._handle_error("put_candidate", exc)
            return candidate

    def delete_candidate(self, candidate_id: str) -> bool:
        try:
            existing = self.get_candidate(candidate_id)
            if not existing:
                return False
            self.candidates_table.delete_item(Key={"candidate_id": candidate_id})
            return True
        except Exception as exc:
            self._handle_error("delete_candidate", exc)
            return False

    # Notifications
    def list_notifications(self) -> list[dict[str, Any]]:
        try:
            items = self._scan_all(self.notifications_table)
            items.sort(key=lambda n: n.get("created_at", ""), reverse=True)
            return items
        except Exception as exc:
            self._handle_error("list_notifications", exc)
            return []

    def put_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        try:
            self.notifications_table.put_item(Item=to_dynamodb_safe(notification))
            return notification
        except Exception as exc:
            self._handle_error("put_notification", exc)
            return notification

    def delete_notification(self, notification_id: str) -> bool:
        try:
            self.notifications_table.delete_item(Key={"notification_id": notification_id})
            return True
        except Exception as exc:
            self._handle_error("delete_notification", exc)
            return False


class NotificationService:
    """Publishes real Amazon SNS alerts in AWS mode or simulates & logs them in Local Demo mode."""

    def __init__(self, store: LocalJSONStore | DynamoDBStore, region: str, topic_arn: str) -> None:
        self.store = store
        self.region = region
        self.topic_arn = topic_arn
        self._sns_client = None
        if store.mode == "aws" and topic_arn:
            self._sns_client = boto3.client("sns", region_name=region)

    def publish(
        self,
        event_type: str,
        subject: str,
        message: str,
        recipient: str = "recruiting-alerts@company.local",
        related_id: str = "",
        job_id: str = "",
    ) -> dict[str, Any]:
        notification: dict[str, Any] = {
            "notification_id": generate_id("notif"),
            "event_type": event_type,
            "subject": subject[:100],
            "message": message[:1000],
            "recipient": recipient,
            "related_id": related_id,
            "job_id": job_id,
            "created_at": utc_now_iso(),
        }

        if self.store.mode == "aws" and self._sns_client and self.topic_arn:
            try:
                resp = self._sns_client.publish(
                    TopicArn=self.topic_arn,
                    Subject=notification["subject"],
                    Message=notification["message"],
                    MessageAttributes={
                        "event_type": {"DataType": "String", "StringValue": event_type},
                    },
                )
                notification["channel"] = "Amazon SNS"
                notification["status"] = "Sent"
                notification["sns_message_id"] = resp.get("MessageId", "")
            except (ClientError, NoCredentialsError, PartialCredentialsError, BotoCoreError) as exc:
                notification["channel"] = "Amazon SNS"
                notification["status"] = "Failed"
                notification["sns_message_id"] = ""
                notification["error"] = str(exc)[:300]
        else:
            notification["channel"] = "Local Simulator"
            notification["status"] = "Simulated"
            notification["sns_message_id"] = f"local-sns-{uuid.uuid4().hex[:8]}"

        self.store.put_notification(notification)
        return notification


def initialize_backend() -> tuple[LocalJSONStore | DynamoDBStore, str]:
    """
    Choose AWS DynamoDB mode or Local Demo mode cleanly.
    In `auto` mode, AWS is attempted ONLY if credentials/region are present AND
    DynamoDB tables are reachable via Boto3's default credential chain.
    """
    if REQUESTED_MODE == "local":
        return LocalJSONStore(LOCAL_DATA_PATH), "Local demo mode explicitly enabled (APP_MODE=local)."

    if REQUESTED_MODE == "aws":
        store = DynamoDBStore(
            region=AWS_REGION,
            jobs_table=DYNAMODB_JOBS_TABLE,
            candidates_table=DYNAMODB_CANDIDATES_TABLE,
            notifications_table=DYNAMODB_NOTIFICATIONS_TABLE,
        )
        try:
            store.health_check()
            return store, f"Connected to Amazon DynamoDB in {AWS_REGION} via IAM / default credential chain."
        except Exception as exc:
            return store, f"APP_MODE=aws requested, but DynamoDB health check reported: {exc}"

    # Auto mode: attempt AWS only when running with a valid credential provider & existing tables
    try:
        session = boto3.Session(region_name=AWS_REGION)
        if session.get_credentials() is not None:
            candidate_store = DynamoDBStore(
                region=AWS_REGION,
                jobs_table=DYNAMODB_JOBS_TABLE,
                candidates_table=DYNAMODB_CANDIDATES_TABLE,
                notifications_table=DYNAMODB_NOTIFICATIONS_TABLE,
            )
            candidate_store.health_check()
            return candidate_store, f"Auto-connected to Amazon DynamoDB in {AWS_REGION}."
    except Exception as exc:
        reason = f"AWS DynamoDB unavailable ({type(exc).__name__}); running in persistent Local Demo Mode."
        return LocalJSONStore(LOCAL_DATA_PATH), reason

    return (
        LocalJSONStore(LOCAL_DATA_PATH),
        "No AWS credentials/tables detected; running in persistent Local Demo Mode (instance/demo_data.json).",
    )


# ---------------------------------------------------------------------------
# Flask App Initialization
# ---------------------------------------------------------------------------

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
app.config["JSON_SORT_KEYS"] = False

store, MODE_REASON = initialize_backend()
notifier = NotificationService(store=store, region=AWS_REGION, topic_arn=SNS_TOPIC_ARN)


@app.context_processor
def inject_global_context() -> dict[str, Any]:
    return {
        "app_name": APP_NAME,
        "app_tagline": APP_TAGLINE,
        "app_mode": store.mode,
        "mode_label": "AWS Cloud Mode" if store.mode == "aws" else "Local Demo Mode",
        "aws_region": AWS_REGION,
        "pipeline_statuses": PIPELINE_STATUSES,
        "education_levels": [label for label, _ in EDUCATION_LEVELS],
        "employment_types": EMPLOYMENT_TYPES,
    }


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.errorhandler(StorageError)
def handle_storage_error(exc: StorageError):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(exc), "mode": store.mode}), 503
    return render_template("index.html", startup_error=str(exc)), 503


@app.errorhandler(HTTPException)
def handle_http_error(exc: HTTPException):
    if request.path.startswith("/api/"):
        return jsonify({"error": exc.description, "status": exc.code}), exc.code
    return exc


@app.errorhandler(413)
def handle_too_large(_exc):
    return jsonify({"error": f"Uploaded file exceeds the {MAX_UPLOAD_MB} MB limit."}), 413


# ---------------------------------------------------------------------------
# Internal Query & Enrichment Helpers
# ---------------------------------------------------------------------------

def enrich_candidate(candidate: dict[str, Any], job_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    job = job_map.get(candidate.get("job_id", ""))
    enriched = dict(candidate)
    enriched["job_title"] = job.get("title", "Unknown Role") if job else "Archived Role"
    enriched["job_department"] = job.get("department", "") if job else ""
    return enriched


def filter_and_sort_candidates(
    candidates: list[dict[str, Any]],
    args: dict[str, Any],
) -> list[dict[str, Any]]:
    job_id = str(args.get("job_id", "")).strip()
    status = str(args.get("status", "")).strip()
    education = str(args.get("education", "")).strip()
    skill = str(args.get("skill", "")).strip().lower()
    query = str(args.get("q", "")).strip().lower()
    min_score = safe_float(args.get("min_score", 0), 0.0, 0.0, 100.0)
    max_score = safe_float(args.get("max_score", 100), 100.0, 0.0, 100.0)
    min_exp = safe_float(args.get("min_exp", 0), 0.0, 0.0, 50.0)
    sort_by = str(args.get("sort", "score_desc")).strip().lower()

    filtered: list[dict[str, Any]] = []
    for c in candidates:
        if job_id and job_id != "all" and c.get("job_id") != job_id:
            continue
        if status and status != "all" and c.get("status") != status:
            continue
        if education and education != "all" and c.get("education_level") != education:
            continue
        score = safe_float(c.get("score_total", 0))
        if score < min_score or score > max_score:
            continue
        exp = safe_float(c.get("experience_years", 0))
        if exp < min_exp:
            continue
        if skill:
            all_skills = [s.lower() for s in c.get("parsed_skills", [])]
            matched_skills = [s.lower() for s in c.get("matched_required_skills", [])]
            if not any(skill in s for s in all_skills + matched_skills):
                continue
        if query:
            haystack = " ".join([
                str(c.get("full_name", "")),
                str(c.get("email", "")),
                str(c.get("current_title", "")),
                str(c.get("location", "")),
                str(c.get("job_title", "")),
                " ".join(c.get("parsed_skills", [])),
                str(c.get("ai_summary", "")),
            ]).lower()
            if query not in haystack:
                continue
        filtered.append(c)

    sort_key_map = {
        "score_desc": (lambda c: safe_float(c.get("score_total", 0)), True),
        "score_asc": (lambda c: safe_float(c.get("score_total", 0)), False),
        "exp_desc": (lambda c: safe_float(c.get("experience_years", 0)), True),
        "exp_asc": (lambda c: safe_float(c.get("experience_years", 0)), False),
        "recent": (lambda c: str(c.get("created_at", "")), True),
        "name_asc": (lambda c: str(c.get("full_name", "")).lower(), False),
        "rating_desc": (lambda c: safe_int(c.get("rating", 0)), True),
    }
    key_fn, reverse = sort_key_map.get(sort_by, sort_key_map["score_desc"])
    filtered.sort(key=key_fn, reverse=reverse)
    return filtered


def create_candidate_record(payload: dict[str, Any], resume_text: str, resume_filename: str, source: str) -> dict[str, Any]:
    job_id = str(payload.get("job_id", "")).strip()
    if not job_id:
        raise ValueError("Please select a target job role.")
    job = store.get_job(job_id)
    if not job:
        raise ValueError("Selected job role does not exist.")

    resume_text = resume_text.strip()
    if len(resume_text) < 20:
        raise ValueError("Resume content must be at least 20 characters long.")

    extracted = extract_contact_metadata(resume_text, resume_filename)
    full_name = str(payload.get("full_name") or extracted.get("full_name") or "").strip()
    if not full_name:
        raise ValueError("Candidate full name is required.")

    email = str(payload.get("email") or extracted.get("email") or "").strip().lower()
    if email and not is_valid_email(email):
        raise ValueError("Please provide a valid email address.")

    phone = str(payload.get("phone") or extracted.get("phone") or "").strip()
    location = str(payload.get("location") or extracted.get("location") or "").strip()
    current_title = str(payload.get("current_title") or extracted.get("current_title") or "").strip()

    exp_override = None
    if payload.get("experience_years") not in (None, ""):
        exp_val = safe_float(payload.get("experience_years"), -1.0, 0.0, 50.0)
        if exp_val >= 0:
            exp_override = exp_val

    edu_override = str(payload.get("education_level") or "").strip() or None

    analysis = score_resume_against_job(
        resume_text=resume_text,
        job=job,
        experience_override=exp_override,
        education_override=edu_override,
    )

    threshold = safe_float(job.get("auto_shortlist_threshold", 80), 80.0, 0.0, 100.0)
    auto_shortlist = str(payload.get("auto_shortlist", "")).lower() in {"true", "1", "yes", "on"}
    initial_status = "Shortlisted" if (auto_shortlist and analysis["score_total"] >= threshold) else "New"

    now = utc_now_iso()
    candidate: dict[str, Any] = {
        "candidate_id": generate_id("cand"),
        "job_id": job_id,
        "full_name": full_name[:120],
        "email": email[:160],
        "phone": phone[:40],
        "location": location[:100],
        "current_title": current_title[:120],
        "resume_filename": resume_filename[:180] if resume_filename else "pasted_resume.txt",
        "resume_text": resume_text[:30000],
        **analysis,
        "status": initial_status,
        "rating": 5 if analysis["score_total"] >= 85 else (4 if analysis["score_total"] >= 72 else 3),
        "notes": [],
        "source": source,
        "created_at": now,
        "updated_at": now,
    }
    store.put_candidate(candidate)

    # Emit Amazon SNS / Local Simulated notifications
    notifier.publish(
        event_type="NEW_APPLICATION",
        subject=f"New Resume Submitted: {candidate['full_name']}",
        message=(
            f"{candidate['full_name']} submitted via {source} for '{job['title']}'. "
            f"AI Score: {candidate['score_total']}/100 ({candidate['fit_label']})."
        ),
        related_id=candidate["candidate_id"],
        job_id=job_id,
    )
    if candidate["score_total"] >= threshold:
        notifier.publish(
            event_type="HIGH_MATCH_ALERT",
            subject=f"High Match ({candidate['score_total']}/100): {candidate['full_name']}",
            message=(
                f"{candidate['full_name']} met/exceeded the threshold ({threshold:g}) for '{job['title']}'. "
                f"Status: {candidate['status']}. Key skills matched: {', '.join(candidate['matched_required_skills'][:6]) or 'N/A'}."
            ),
            related_id=candidate["candidate_id"],
            job_id=job_id,
        )

    return candidate


# ---------------------------------------------------------------------------
# HTML Page Routes
# ---------------------------------------------------------------------------

@app.route("/")
def page_dashboard():
    return render_template("index.html", active_page="dashboard")


@app.route("/jobs")
def page_jobs():
    return render_template("jobs.html", active_page="jobs")


@app.route("/candidates")
def page_candidates():
    return render_template("candidates.html", active_page="candidates")


@app.route("/upload")
def page_upload():
    return render_template("upload.html", active_page="upload")


@app.route("/candidates/<candidate_id>")
def page_candidate_detail(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        abort(404)
    return render_template("candidate_detail.html", active_page="candidates", candidate_id=candidate_id)


@app.route("/compare")
def page_compare():
    return render_template("compare.html", active_page="compare")


@app.route("/notifications")
def page_notifications():
    return render_template("notifications.html", active_page="notifications")


@app.route("/apply")
def page_apply():
    return render_template("apply.html", active_page="apply")


# ---------------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/health", methods=["GET"])
def api_health():
    jobs = store.list_jobs()
    candidates = store.list_candidates()
    notifications = store.list_notifications()
    return jsonify({
        "status": "ok",
        "app": APP_NAME,
        "mode": store.mode,
        "mode_reason": MODE_REASON,
        "aws_region": AWS_REGION,
        "timestamp": utc_now_iso(),
        "counts": {
            "jobs": len(jobs),
            "candidates": len(candidates),
            "notifications": len(notifications),
        },
    })


@app.route("/api/system/aws-info", methods=["GET"])
def api_aws_info():
    """Return strictly non-secret AWS configuration metadata (never credentials)."""
    info: dict[str, Any] = {
        "mode": store.mode,
        "requested_mode": REQUESTED_MODE,
        "mode_reason": MODE_REASON,
        "aws_region": AWS_REGION,
        "auth_method": "Boto3 Default Credential Provider Chain (EC2 IAM Role / Instance Profile)",
        "credentials_hardcoded": False,
        "tables": {
            "jobs": DYNAMODB_JOBS_TABLE,
            "candidates": DYNAMODB_CANDIDATES_TABLE,
            "notifications": DYNAMODB_NOTIFICATIONS_TABLE,
        },
        "sns_topic_configured": bool(SNS_TOPIC_ARN),
        "sns_topic_arn_masked": (
            f"arn:aws:sns:{AWS_REGION}:****:{SNS_TOPIC_ARN.split(':')[-1]}"
            if SNS_TOPIC_ARN and ":" in SNS_TOPIC_ARN
            else ""
        ),
        "local_storage_path": "instance/demo_data.json" if store.mode == "local" else None,
        "pdf_parser_available": PdfReader is not None,
        "docx_parser_available": python_docx is not None,
    }
    if store.mode == "aws" and isinstance(store, DynamoDBStore):
        try:
            info["dynamodb_health"] = store.health_check()
        except Exception as exc:
            info["dynamodb_error"] = str(exc)
    return jsonify(info)


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    jobs = store.list_jobs()
    job_map = {j["job_id"]: j for j in jobs}
    candidates = [enrich_candidate(c, job_map) for c in store.list_candidates()]
    notifications = store.list_notifications()[:6]

    total_candidates = len(candidates)
    open_jobs = sum(1 for j in jobs if j.get("status") == "Open")
    shortlisted = sum(1 for c in candidates if c.get("status") in {"Shortlisted", "Interview", "Hired"})
    strong_matches = sum(1 for c in candidates if safe_float(c.get("score_total", 0)) >= 80)
    avg_score = round(sum(safe_float(c.get("score_total", 0)) for c in candidates) / total_candidates, 1) if total_candidates else 0.0

    # Score distribution buckets
    buckets = [
        {"label": "0–39", "count": 0, "color": "#ef4444"},
        {"label": "40–59", "count": 0, "color": "#f59e0b"},
        {"label": "60–79", "count": 0, "color": "#3b82f6"},
        {"label": "80–100", "count": 0, "color": "#10b981"},
    ]
    for c in candidates:
        s = safe_float(c.get("score_total", 0))
        if s < 40:
            buckets[0]["count"] += 1
        elif s < 60:
            buckets[1]["count"] += 1
        elif s < 80:
            buckets[2]["count"] += 1
        else:
            buckets[3]["count"] += 1

    # Pipeline status counts
    pipeline = {status: 0 for status in PIPELINE_STATUSES}
    for c in candidates:
        st = c.get("status", "New")
        pipeline[st] = pipeline.get(st, 0) + 1

    # Top skill gaps across all candidates
    gap_counter: Counter[str] = Counter()
    skill_counter: Counter[str] = Counter()
    for c in candidates:
        for s in c.get("missing_required_skills", []):
            gap_counter[s] += 1
        for s in c.get("parsed_skills", []):
            skill_counter[s] += 1

    # Top candidates
    top_candidates = sorted(candidates, key=lambda c: safe_float(c.get("score_total", 0)), reverse=True)[:6]
    # Remove full resume text from dashboard summary payload
    top_slim = [{k: v for k, v in c.items() if k != "resume_text"} for c in top_candidates]

    # Per-job overview
    job_stats = []
    for j in jobs:
        jc = [c for c in candidates if c.get("job_id") == j["job_id"]]
        job_stats.append({
            "job_id": j["job_id"],
            "title": j["title"],
            "department": j.get("department", ""),
            "status": j.get("status", "Open"),
            "location": j.get("location", ""),
            "candidate_count": len(jc),
            "shortlisted_count": sum(1 for c in jc if c.get("status") in {"Shortlisted", "Interview", "Hired"}),
            "avg_score": round(sum(safe_float(c.get("score_total", 0)) for c in jc) / len(jc), 1) if jc else 0.0,
        })

    return jsonify({
        "kpis": {
            "open_jobs": open_jobs,
            "total_jobs": len(jobs),
            "total_candidates": total_candidates,
            "shortlisted": shortlisted,
            "strong_matches": strong_matches,
            "avg_score": avg_score,
            "notifications_count": len(store.list_notifications()),
        },
        "score_distribution": buckets,
        "pipeline": pipeline,
        "top_skills": [{"skill": k, "count": v} for k, v in skill_counter.most_common(8)],
        "top_skill_gaps": [{"skill": k, "count": v} for k, v in gap_counter.most_common(6)],
        "top_candidates": top_slim,
        "job_stats": job_stats,
        "recent_notifications": notifications,
        "mode": store.mode,
    })


# --- Jobs CRUD ---

@app.route("/api/jobs", methods=["GET"])
def api_list_jobs():
    jobs = store.list_jobs()
    candidates = store.list_candidates()
    enriched = []
    for j in jobs:
        jc = [c for c in candidates if c.get("job_id") == j["job_id"]]
        item = dict(j)
        item["candidate_count"] = len(jc)
        item["shortlisted_count"] = sum(1 for c in jc if c.get("status") in {"Shortlisted", "Interview", "Hired"})
        item["avg_score"] = round(sum(safe_float(c.get("score_total", 0)) for c in jc) / len(jc), 1) if jc else 0.0
        item["top_score"] = max((safe_float(c.get("score_total", 0)) for c in jc), default=0.0)
        enriched.append(item)
    enriched.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return jsonify({"jobs": enriched, "count": len(enriched)})


@app.route("/api/jobs/<job_id>", methods=["GET"])
def api_get_job(job_id: str):
    job = store.get_job(job_id)
    if not job:
        return jsonify({"error": "Job role not found."}), 404
    jc = store.list_candidates(job_id=job_id)
    item = dict(job)
    item["candidate_count"] = len(jc)
    return jsonify(item)


@app.route("/api/jobs", methods=["POST"])
def api_create_job():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    if not title or len(title) < 3:
        return jsonify({"error": "Job title must be at least 3 characters long."}), 400
    description = str(data.get("description", "")).strip()
    if len(description) < 15:
        return jsonify({"error": "Please provide a meaningful job description (at least 15 characters)."}), 400

    required_skills = normalize_skill_list(data.get("required_skills", []))
    if not required_skills:
        return jsonify({"error": "Add at least one required skill for AI ranking."}), 400

    preferred_skills = normalize_skill_list(data.get("preferred_skills", []))
    status = str(data.get("status", "Open")).strip()
    if status not in JOB_STATUSES:
        status = "Open"
    education = str(data.get("education_level", "Bachelor's")).strip()
    if education not in EDUCATION_RANK:
        education = "Bachelor's"

    now = utc_now_iso()
    job = {
        "job_id": generate_id("job"),
        "title": title[:140],
        "department": str(data.get("department", "Engineering")).strip()[:80],
        "location": str(data.get("location", "Remote")).strip()[:100],
        "employment_type": str(data.get("employment_type", "Full-Time")).strip()[:40],
        "status": status,
        "min_experience": safe_float(data.get("min_experience", 0), 0.0, 0.0, 30.0),
        "education_level": education,
        "auto_shortlist_threshold": safe_int(data.get("auto_shortlist_threshold", 80), 80, 10, 100),
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "weights": normalize_weights(data.get("weights", DEFAULT_WEIGHTS)),
        "description": description[:10000],
        "created_at": now,
        "updated_at": now,
    }
    store.put_job(job)
    notifier.publish(
        event_type="JOB_CREATED",
        subject=f"New Job Role Published: {job['title']}",
        message=f"Open position '{job['title']}' created with {len(required_skills)} required skills and auto-shortlist threshold {job['auto_shortlist_threshold']}.",
        related_id=job["job_id"],
        job_id=job["job_id"],
    )
    return jsonify(job), 201


@app.route("/api/jobs/<job_id>", methods=["PUT"])
def api_update_job(job_id: str):
    job = store.get_job(job_id)
    if not job:
        return jsonify({"error": "Job role not found."}), 404
    data = request.get_json(silent=True) or {}

    if "title" in data:
        title = str(data["title"]).strip()
        if len(title) < 3:
            return jsonify({"error": "Job title must be at least 3 characters long."}), 400
        job["title"] = title[:140]
    if "department" in data:
        job["department"] = str(data["department"]).strip()[:80]
    if "location" in data:
        job["location"] = str(data["location"]).strip()[:100]
    if "employment_type" in data:
        job["employment_type"] = str(data["employment_type"]).strip()[:40]
    if "status" in data and data["status"] in JOB_STATUSES:
        job["status"] = data["status"]
    if "min_experience" in data:
        job["min_experience"] = safe_float(data["min_experience"], 0.0, 0.0, 30.0)
    if "education_level" in data and data["education_level"] in EDUCATION_RANK:
        job["education_level"] = data["education_level"]
    if "auto_shortlist_threshold" in data:
        job["auto_shortlist_threshold"] = safe_int(data["auto_shortlist_threshold"], 80, 10, 100)
    if "required_skills" in data:
        req = normalize_skill_list(data["required_skills"])
        if not req:
            return jsonify({"error": "At least one required skill must be specified."}), 400
        job["required_skills"] = req
    if "preferred_skills" in data:
        job["preferred_skills"] = normalize_skill_list(data["preferred_skills"])
    if "weights" in data:
        job["weights"] = normalize_weights(data["weights"])
    if "description" in data:
        desc = str(data["description"]).strip()
        if len(desc) < 15:
            return jsonify({"error": "Job description must be at least 15 characters long."}), 400
        job["description"] = desc[:10000]

    job["updated_at"] = utc_now_iso()
    store.put_job(job)

    reranked = 0
    if data.get("rerank", True):
        for cand in store.list_candidates(job_id=job_id):
            analysis = score_resume_against_job(cand.get("resume_text", ""), job)
            cand.update(analysis)
            cand["updated_at"] = utc_now_iso()
            store.put_candidate(cand)
            reranked += 1

    return jsonify({"job": job, "reranked_candidates": reranked})


@app.route("/api/jobs/<job_id>/rerank", methods=["POST"])
def api_rerank_job(job_id: str):
    job = store.get_job(job_id)
    if not job:
        return jsonify({"error": "Job role not found."}), 404
    candidates = store.list_candidates(job_id=job_id)
    updated_count = 0
    for cand in candidates:
        analysis = score_resume_against_job(cand.get("resume_text", ""), job)
        cand.update(analysis)
        cand["updated_at"] = utc_now_iso()
        store.put_candidate(cand)
        updated_count += 1

    notifier.publish(
        event_type="JOB_RERANKED",
        subject=f"Rankings Refreshed: {job['title']}",
        message=f"Re-scored {updated_count} candidate(s) for '{job['title']}' using current AI weights {job.get('weights', DEFAULT_WEIGHTS)}.",
        related_id=job_id,
        job_id=job_id,
    )
    return jsonify({"job_id": job_id, "reranked": updated_count})


@app.route("/api/jobs/<job_id>", methods=["DELETE"])
def api_delete_job(job_id: str):
    delete_candidates = request.args.get("delete_candidates", "false").lower() in {"true", "1"}
    if not store.delete_job(job_id):
        return jsonify({"error": "Job role not found."}), 404
    removed_candidates = 0
    if delete_candidates:
        for cand in store.list_candidates(job_id=job_id):
            if store.delete_candidate(cand["candidate_id"]):
                removed_candidates += 1
    return jsonify({"deleted": job_id, "removed_candidates": removed_candidates})


# --- Candidates CRUD & AI Analysis ---

@app.route("/api/candidates", methods=["GET"])
def api_list_candidates():
    jobs = store.list_jobs()
    job_map = {j["job_id"]: j for j in jobs}
    raw_list = store.list_candidates(job_id=request.args.get("job_id") if request.args.get("job_id") not in (None, "", "all") else None)
    enriched = [enrich_candidate(c, job_map) for c in raw_list]
    filtered = filter_and_sort_candidates(enriched, request.args)
    slim = [{k: v for k, v in c.items() if k != "resume_text"} for c in filtered]
    return jsonify({"candidates": slim, "count": len(slim), "total": len(enriched)})


@app.route("/api/candidates/analyze", methods=["POST"])
def api_analyze_candidate():
    """Dry-run AI evaluation preview without persisting a record."""
    if request.content_type and "multipart/form-data" in request.content_type:
        job_id = request.form.get("job_id", "").strip()
        resume_text = request.form.get("resume_text", "").strip()
        filename = ""
        file_obj = request.files.get("resume_file")
        if file_obj and file_obj.filename:
            try:
                filename, resume_text = extract_text_from_upload(file_obj)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
    else:
        data = request.get_json(silent=True) or {}
        job_id = str(data.get("job_id", "")).strip()
        resume_text = str(data.get("resume_text", "")).strip()
        filename = str(data.get("resume_filename", "")).strip()

    job = store.get_job(job_id)
    if not job:
        return jsonify({"error": "Select a valid job role to analyze against."}), 400
    if len(resume_text) < 20:
        return jsonify({"error": "Provide at least 20 characters of resume text or upload a readable file."}), 400

    analysis = score_resume_against_job(resume_text, job)
    extracted = extract_contact_metadata(resume_text, filename)
    return jsonify({
        "analysis": analysis,
        "extracted": extracted,
        "resume_filename": filename,
        "resume_text_preview": resume_text[:2000],
        "job_title": job["title"],
    })


@app.route("/api/candidates", methods=["POST"])
def api_create_candidate():
    try:
        if request.content_type and "multipart/form-data" in request.content_type:
            payload = dict(request.form)
            resume_text = str(request.form.get("resume_text", "")).strip()
            resume_filename = ""
            file_obj = request.files.get("resume_file")
            if file_obj and file_obj.filename:
                resume_filename, resume_text = extract_text_from_upload(file_obj)
            source = str(request.form.get("source", "Recruiter Upload")).strip() or "Recruiter Upload"
        else:
            payload = request.get_json(silent=True) or {}
            resume_text = str(payload.get("resume_text", "")).strip()
            resume_filename = str(payload.get("resume_filename", "")).strip()
            source = str(payload.get("source", "Recruiter Upload")).strip() or "Recruiter Upload"

        candidate = create_candidate_record(payload, resume_text, resume_filename, source)
        return jsonify(candidate), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/candidates/bulk", methods=["POST"])
def api_bulk_upload_candidates():
    job_id = request.form.get("job_id", "").strip()
    auto_shortlist = request.form.get("auto_shortlist", "false")
    if not job_id or not store.get_job(job_id):
        return jsonify({"error": "Please select a valid target job role."}), 400

    files = request.files.getlist("resume_files")
    if not files or not any(f.filename for f in files):
        return jsonify({"error": "Please select one or more resume files (.pdf, .docx, .txt, .md)."}), 400

    succeeded = []
    failed = []
    for f in files:
        if not f.filename:
            continue
        try:
            fname, text = extract_text_from_upload(f)
            meta = extract_contact_metadata(text, fname)
            payload = {
                "job_id": job_id,
                "full_name": meta.get("full_name") or Path(fname).stem.replace("_", " ").title(),
                "email": meta.get("email", ""),
                "phone": meta.get("phone", ""),
                "location": meta.get("location", ""),
                "current_title": meta.get("current_title", ""),
                "auto_shortlist": auto_shortlist,
            }
            cand = create_candidate_record(payload, text, fname, "Bulk Upload")
            succeeded.append({
                "candidate_id": cand["candidate_id"],
                "full_name": cand["full_name"],
                "filename": fname,
                "score_total": cand["score_total"],
                "fit_label": cand["fit_label"],
                "status": cand["status"],
            })
        except Exception as exc:
            failed.append({"filename": f.filename, "error": str(exc)})

    return jsonify({
        "processed": len(succeeded) + len(failed),
        "succeeded": succeeded,
        "failed": failed,
    }), 201 if succeeded else 400


@app.route("/api/candidates/<candidate_id>", methods=["GET"])
def api_get_candidate(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    job = store.get_job(cand.get("job_id", ""))
    data = dict(cand)
    data["job"] = job
    data["job_title"] = job.get("title", "Archived Role") if job else "Archived Role"
    return jsonify(data)


@app.route("/api/candidates/<candidate_id>", methods=["PUT"])
def api_update_candidate(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    data = request.get_json(silent=True) or {}
    if "full_name" in data and str(data["full_name"]).strip():
        cand["full_name"] = str(data["full_name"]).strip()[:120]
    if "email" in data:
        email = str(data["email"]).strip().lower()
        if email and not is_valid_email(email):
            return jsonify({"error": "Invalid email address."}), 400
        cand["email"] = email
    if "phone" in data:
        cand["phone"] = str(data["phone"]).strip()[:40]
    if "location" in data:
        cand["location"] = str(data["location"]).strip()[:100]
    if "current_title" in data:
        cand["current_title"] = str(data["current_title"]).strip()[:120]
    if "rating" in data:
        cand["rating"] = safe_int(data["rating"], 3, 1, 5)
    if "status" in data and data["status"] in PIPELINE_STATUSES:
        old_status = cand.get("status", "New")
        cand["status"] = data["status"]
        if old_status != cand["status"]:
            notifier.publish(
                event_type="STATUS_CHANGED",
                subject=f"Candidate {cand['status']}: {cand['full_name']}",
                message=f"Pipeline status changed from {old_status} to {cand['status']}.",
                related_id=candidate_id,
                job_id=cand.get("job_id", ""),
            )
    cand["updated_at"] = utc_now_iso()
    store.put_candidate(cand)
    return jsonify(cand)


@app.route("/api/candidates/<candidate_id>/status", methods=["PATCH"])
def api_patch_candidate_status(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    data = request.get_json(silent=True) or {}
    new_status = str(data.get("status", "")).strip()
    if new_status not in PIPELINE_STATUSES:
        return jsonify({"error": f"Status must be one of: {', '.join(PIPELINE_STATUSES)}"}), 400

    old_status = cand.get("status", "New")
    cand["status"] = new_status
    cand["updated_at"] = utc_now_iso()
    store.put_candidate(cand)

    job = store.get_job(cand.get("job_id", ""))
    job_title = job.get("title", "Open Role") if job else "Open Role"
    notif = None
    if old_status != new_status:
        notif = notifier.publish(
            event_type="STATUS_CHANGED",
            subject=f"Status Updated ({new_status}): {cand['full_name']}",
            message=f"{cand['full_name']} moved from {old_status} to {new_status} for '{job_title}' (Score: {cand.get('score_total', 0)}/100).",
            related_id=candidate_id,
            job_id=cand.get("job_id", ""),
        )
    return jsonify({"candidate": cand, "notification": notif})


@app.route("/api/candidates/<candidate_id>/notes", methods=["POST"])
def api_add_candidate_note(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()
    if not text:
        return jsonify({"error": "Note text cannot be empty."}), 400
    author = str(data.get("author", "Recruiter")).strip()[:80] or "Recruiter"
    note = {
        "id": generate_id("note"),
        "author": author,
        "text": text[:2000],
        "created_at": utc_now_iso(),
    }
    notes = list(cand.get("notes", []))
    notes.insert(0, note)
    cand["notes"] = notes
    cand["updated_at"] = utc_now_iso()
    store.put_candidate(cand)
    return jsonify({"note": note, "notes": notes}), 201


@app.route("/api/candidates/<candidate_id>/rescore", methods=["POST"])
def api_rescore_candidate(candidate_id: str):
    cand = store.get_candidate(candidate_id)
    if not cand:
        return jsonify({"error": "Candidate not found."}), 404
    job = store.get_job(cand.get("job_id", ""))
    if not job:
        return jsonify({"error": "Associated job role no longer exists."}), 404
    analysis = score_resume_against_job(cand.get("resume_text", ""), job)
    cand.update(analysis)
    cand["updated_at"] = utc_now_iso()
    store.put_candidate(cand)
    return jsonify(cand)


@app.route("/api/candidates/<candidate_id>", methods=["DELETE"])
def api_delete_candidate(candidate_id: str):
    if not store.delete_candidate(candidate_id):
        return jsonify({"error": "Candidate not found."}), 404
    return jsonify({"deleted": candidate_id})


@app.route("/api/candidates/bulk-status", methods=["POST"])
def api_bulk_status():
    data = request.get_json(silent=True) or {}
    ids = data.get("candidate_ids", [])
    new_status = str(data.get("status", "")).strip()
    if not isinstance(ids, list) or not ids:
        return jsonify({"error": "Provide at least one candidate ID."}), 400
    if new_status not in PIPELINE_STATUSES:
        return jsonify({"error": f"Invalid status. Allowed: {', '.join(PIPELINE_STATUSES)}"}), 400

    updated = []
    for cid in ids:
        cand = store.get_candidate(str(cid))
        if not cand:
            continue
        cand["status"] = new_status
        cand["updated_at"] = utc_now_iso()
        store.put_candidate(cand)
        updated.append(cand["full_name"])

    if updated:
        notifier.publish(
            event_type="BULK_SHORTLIST_SUMMARY",
            subject=f"Bulk Update: {len(updated)} Candidate(s) -> {new_status}",
            message=f"Updated status to '{new_status}' for: {', '.join(updated[:10])}{'…' if len(updated) > 10 else ''}.",
        )
    return jsonify({"updated_count": len(updated), "updated_names": updated, "status": new_status})


@app.route("/api/candidates/export", methods=["GET"])
def api_export_candidates_csv():
    jobs = store.list_jobs()
    job_map = {j["job_id"]: j for j in jobs}
    enriched = [enrich_candidate(c, job_map) for c in store.list_candidates()]
    filtered = filter_and_sort_candidates(enriched, request.args)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Rank", "Candidate ID", "Full Name", "Email", "Location", "Job Role",
        "Total Score", "Fit Label", "Skills Score", "Experience Score", "Education Score",
        "Semantic Score", "Years Experience", "Education", "Status", "Rating",
        "Matched Required Skills", "Missing Required Skills", "Source", "Submitted At",
    ])
    for idx, c in enumerate(filtered, start=1):
        bd = c.get("score_breakdown", {})
        writer.writerow([
            idx,
            c.get("candidate_id", ""),
            c.get("full_name", ""),
            c.get("email", ""),
            c.get("location", ""),
            c.get("job_title", ""),
            c.get("score_total", 0),
            c.get("fit_label", ""),
            bd.get("skills", 0),
            bd.get("experience", 0),
            bd.get("education", 0),
            bd.get("semantic", 0),
            c.get("experience_years", 0),
            c.get("education_level", ""),
            c.get("status", ""),
            c.get("rating", 0),
            "; ".join(c.get("matched_required_skills", [])),
            "; ".join(c.get("missing_required_skills", [])),
            c.get("source", ""),
            c.get("created_at", ""),
        ])

    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=ranked_candidates.csv"},
    )


@app.route("/api/compare", methods=["GET"])
def api_compare_candidates():
    raw_ids = str(request.args.get("ids", "")).strip()
    ids = [i.strip() for i in raw_ids.split(",") if i.strip()][:4]
    job_map = {j["job_id"]: j for j in store.list_jobs()}
    selected = []
    for cid in ids:
        cand = store.get_candidate(cid)
        if cand:
            item = enrich_candidate(cand, job_map)
            item.pop("resume_text", None)
            selected.append(item)

    all_skills = sorted({s for c in selected for s in (c.get("parsed_skills", []) + c.get("matched_required_skills", []) + c.get("missing_required_skills", []))})
    return jsonify({"candidates": selected, "skill_matrix": all_skills})


# --- Notifications API ---

@app.route("/api/notifications", methods=["GET"])
def api_list_notifications():
    items = store.list_notifications()
    event_filter = str(request.args.get("event_type", "")).strip()
    if event_filter and event_filter != "all":
        items = [n for n in items if n.get("event_type") == event_filter]
    return jsonify({"notifications": items, "count": len(items), "mode": store.mode})


@app.route("/api/notifications/test", methods=["POST"])
def api_test_notification():
    data = request.get_json(silent=True) or {}
    subject = str(data.get("subject", "Resume Sorting Test Alert")).strip() or "Resume Sorting Test Alert"
    message = str(data.get("message", "Verification message from the AI Resume Ranking & Candidate Filtering Platform.")).strip()
    recipient = str(data.get("recipient", "recruiting-alerts@company.local")).strip()
    notif = notifier.publish(
        event_type="SYSTEM_TEST",
        subject=subject,
        message=message,
        recipient=recipient,
    )
    return jsonify(notif), 201


@app.route("/api/notifications/<notification_id>", methods=["DELETE"])
def api_delete_notification(notification_id: str):
    if not store.delete_notification(notification_id):
        return jsonify({"error": "Notification not found."}), 404
    return jsonify({"deleted": notification_id})


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes"}
    print(f"=== {APP_NAME} ({store.mode.upper()} MODE) ===")
    print(f"Mode detail: {MODE_REASON}")
    print(f"Listening on http://{host}:{port}")
    app.run(host=host, port=port, debug=debug)
