from __future__ import annotations

import io
import re
from pathlib import Path

from app.ai.client import AIClient
from app.models import StructuredCV


_KNOWN_SKILLS = [
    "Python", "TypeScript", "JavaScript", "Java", "Go", "C++", "C#", "Rust", "SQL",
    "React", "Next.js", "Vue", "Node.js", "FastAPI", "Django", "Spring Boot",
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Docker", "Kubernetes", "AWS", "GCP",
    "PyTorch", "TensorFlow", "Scikit-learn", "Pandas", "Spark", "Airflow", "Tableau", "Power BI",
    "Excel", "Financial Modeling", "Valuation", "Accounting", "Bloomberg",
    "Figma", "UI/UX", "User Research", "Product Management", "SEO", "Google Analytics",
    "Marketing", "Copywriting", "Sales", "Operations", "Supply Chain", "Consulting",
]

_ROLE_HINTS: list[tuple[str, list[str]]] = [
    ("Junior Software Engineer", ["python", "java", "typescript", "javascript", "react", "node.js", "go", "c++", "fastapi", "spring boot"]),
    ("Graduate Data Analyst", ["sql", "pandas", "tableau", "power bi", "excel", "python", "analytics"]),
    ("Junior Machine Learning / AI Engineer", ["pytorch", "tensorflow", "scikit-learn", "llm", "machine learning", "nlp"]),
    ("Associate Product Manager", ["product management", "figma", "user research", "roadmap", "sql"]),
    ("Management Trainee / Business Analyst", ["consulting", "excel", "operations", "strategy", "management", "business"]),
    ("Graduate Finance / Investment Analyst", ["financial modeling", "valuation", "accounting", "bloomberg", "finance"]),
    ("Junior UI/UX Designer", ["figma", "ui/ux", "wireframe", "prototyping", "design"]),
    ("Graduate Growth / Marketing Associate", ["marketing", "seo", "google analytics", "copywriting", "campaign"]),
]


def extract_text_from_bytes(filename: str, data: bytes) -> str:
    """Extract raw text from PDF, DOCX, or plain text CV uploads."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages).strip()

    if ext == ".docx":
        import docx

        doc = docx.Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()

    return data.decode("utf-8", errors="ignore").strip()


def _heuristic_parse_cv(raw_text: str) -> StructuredCV:
    lower = raw_text.lower()
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    full_name = lines[0][:60] if lines else "Candidate"

    skills = [s for s in _KNOWN_SKILLS if re.search(rf"(?<!\w){re.escape(s.lower())}(?!\w)", lower)]

    grad_match = re.search(r"\b(202[3-9])\b", raw_text)
    grad_year = int(grad_match.group(1)) if grad_match else None

    degree = ""
    for line in lines[:15]:
        if any(k in line.lower() for k in ("bachelor", "b.sc", "b.eng", "b.a.", "master", "m.sc", "computer science", "engineering", "economics", "business")):
            degree = line[:120]
            break

    role_scores: list[tuple[int, str]] = []
    for role, keywords in _ROLE_HINTS:
        hits = sum(1 for kw in keywords if kw in lower)
        if hits > 0:
            role_scores.append((hits, role))
    role_scores.sort(key=lambda x: x[0], reverse=True)
    inferred_roles = [r for _, r in role_scores[:3]] or ["Management Trainee / Graduate Associate"]

    projects = [
        line.lstrip("•-* ").strip()[:160]
        for line in lines
        if line.startswith(("•", "-", "*")) and len(line) > 25
    ][:5]

    langs = [
        lang
        for lang in ("English", "Indonesian", "Bahasa Indonesia", "Malay", "Mandarin", "Chinese")
        if lang.lower() in lower
    ]

    summary = f"{degree or 'Fresh graduate'} skilled in {', '.join(skills[:6]) or 'generalist problem solving'}."
    return StructuredCV(
        full_name=full_name,
        degree=degree,
        graduation_year=grad_year,
        skills=skills[:15],
        inferred_roles=inferred_roles,
        projects_and_experience=projects,
        languages=langs,
        summary=summary,
    )


def parse_cv(raw_text: str, ai: AIClient) -> tuple[StructuredCV, list[float]]:
    """Parse raw CV text into structured JSON + embedding vector."""
    prompt = (
        "You are an expert Southeast Asia early-career recruiter. "
        "Extract a structured candidate profile from the following fresh graduate CV. "
        "Infer 2 to 4 realistic full-time entry-level / fresh-grad target roles aligned with the CV.\n\n"
        f"CV TEXT:\n{raw_text[:12000]}"
    )
    structured = ai.generate_json(prompt, StructuredCV)
    if structured is None or (not structured.skills and not structured.inferred_roles):
        structured = _heuristic_parse_cv(raw_text)

    embed_text = (
        f"Roles: {', '.join(structured.inferred_roles)}. "
        f"Degree: {structured.degree}. "
        f"Skills: {', '.join(structured.skills)}. "
        f"Experience: {' '.join(structured.projects_and_experience)}. "
        f"Summary: {structured.summary}"
    )
    embedding = ai.embed(embed_text)
    return structured, embedding
