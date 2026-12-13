"""Production CV parser: validated uploads, layout-aware PDF/DOCX extraction,
Gemini multimodal fallback for scanned/Canva PDFs and CV photos, and an
Indonesia-aware structuring prompt + offline heuristic parser.

Entry points:
- ``parse_cv_upload(filename, data, ai)`` -> (raw_text, StructuredCV, embedding)
- ``parse_cv(raw_text, ai)`` -> (StructuredCV, embedding)   # backwards compatible
- ``extract_text_from_bytes(filename, data)`` -> str        # backwards compatible
"""
from __future__ import annotations

import io
import logging
import re
import time
import zipfile
from pathlib import Path
from typing import Optional

from app.ai.client import AIClient
from app.models import StructuredCV

logger = logging.getLogger(__name__)

# ── Limits ───────────────────────────────────────────────────────────────

MAX_CV_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 5
MIN_PDF_TEXT_CHARS = 150  # below this a PDF is treated as scanned / image-only
MIN_CV_TEXT_CHARS = 40  # below this there is nothing worth structuring

IMAGE_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
SUPPORTED_EXTS = {".pdf", ".docx", ".txt", *IMAGE_EXTS}

_MAGIC = {
    "pdf": b"%PDF-",
    "docx": b"PK\x03\x04",
    "jpeg": b"\xff\xd8\xff",
    "png": b"\x89PNG\r\n\x1a\n",
}
_BINARY_MAGICS = (*_MAGIC.values(), b"\xd0\xcf\x11\xe0", b"GIF8", b"RIFF", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf")


class CVValidationError(ValueError):
    """Raised for CV uploads we refuse or cannot read. ``code`` maps to an i18n key ``cv_err_{code}``."""

    CODES = ("too_large", "unsupported_type", "invalid_magic", "encrypted_pdf", "corrupted_file", "empty_cv")

    def __init__(self, code: str, message: str = "") -> None:
        if code not in self.CODES:
            raise ValueError(f"unknown CVValidationError code: {code}")
        self.code = code
        super().__init__(message or code)


# ── Skill & role taxonomy ────────────────────────────────────────────────
# Canonical names are shared with the job classifier (app/ai/classifier.py), so a CV skill and a
# JD skill land on the same string. Aliases catch Indonesian / abbreviated spellings.

_KNOWN_SKILLS = [
    # Tech
    "Python", "TypeScript", "JavaScript", "Java", "Go", "C++", "C#", "Rust", "SQL", "PHP", "Kotlin", "Swift",
    "Flutter", "Laravel", "React", "Next.js", "Vue", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot",
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Docker", "Kubernetes", "AWS", "GCP", "Azure", "Git", "Linux",
    "REST API", "Machine Learning", "Deep Learning", "NLP", "Computer Vision", "LLM",
    "PyTorch", "TensorFlow", "Scikit-learn", "Pandas", "Spark", "Airflow", "Tableau", "Power BI", "Looker Studio",
    "Excel", "VBA", "MATLAB", "R",
    # Engineering (process / chemical / mechanical / industrial / civil)
    "Process Engineering", "Aspen HYSYS", "Aspen Plus", "AutoCAD", "SolidWorks", "CATIA", "ANSYS", "PFD", "P&ID",
    "Mass & Energy Balance", "Heat Exchanger Design", "HAZOP", "HSE / K3", "Lean Six Sigma", "Root Cause Analysis",
    "Quality Control", "Quality Assurance", "ISO 9001", "ISO 14001", "ISO 45001", "GMP", "HACCP", "Maintenance",
    "PLC", "SCADA", "Minitab", "Kaizen", "5S", "SAP2000", "ETABS", "Civil 3D", "Revit", "Primavera P6",
    # Finance / tax / accounting
    "Financial Modeling", "Valuation", "Accounting", "Bloomberg", "Financial Analysis", "Financial Reporting",
    "Budgeting", "Audit", "Taxation", "Brevet A/B", "PSAK", "IFRS", "SAP", "Accurate", "Zahir", "Jurnal.id",
    "MYOB", "e-Faktur", "Accounts Payable", "Accounts Receivable", "Bank Reconciliation", "Credit Analysis",
    # Supply chain / operations
    "Supply Chain", "PPIC", "Procurement", "Logistics", "Inventory Management", "Warehouse Management",
    "Demand Planning", "Vendor Management", "Purchasing", "Export Import", "ERP", "Operations",
    # HR
    "Recruitment", "Talent Acquisition", "Payroll", "Employee Relations", "Onboarding", "HRIS",
    "Training & Development", "Performance Management", "Labor Law",
    # Marketing / sales / product / design
    "Marketing", "Digital Marketing", "Social Media Marketing", "Content Marketing", "SEO", "SEM",
    "Google Analytics", "Google Ads", "Meta Ads", "Copywriting", "Market Research", "Brand Management",
    "CRM", "Sales", "Business Development", "Key Account Management", "Consulting",
    "Figma", "UI/UX", "User Research", "Product Management", "Canva", "Adobe Photoshop", "Adobe Illustrator",
    "Project Management", "Data Analysis", "Public Speaking",
    # Health / law / laboratory (so these grads aren't left with no skills offline)
    "Nursing Care", "Basic Life Support", "Medical Records", "Midwifery", "Pharmacy",
    "Legal Drafting", "Contract Review", "Legal Research", "Litigation",
    "Good Laboratory Practice", "PCR", "Microbiology",
]

_SKILL_ALIASES: dict[str, list[str]] = {
    "Go": ["go", "golang"],
    "Node.js": ["node.js", "nodejs"],
    "Vue": ["vue", "vue.js", "vuejs"],
    "Next.js": ["next.js", "nextjs"],
    "Machine Learning": ["machine learning", "pembelajaran mesin"],
    "Excel": ["excel", "ms excel", "microsoft excel"],
    "R": ["r programming", "r studio", "rstudio", "bahasa r"],
    "Process Engineering": ["process engineering", "process engineer", "teknik proses", "rekayasa proses"],
    "Aspen HYSYS": ["aspen hysys", "hysys"],
    "AutoCAD": ["autocad", "auto cad"],
    "Mass & Energy Balance": ["mass balance", "energy balance", "neraca massa", "neraca energi", "mass and energy balance"],
    "Heat Exchanger Design": ["heat exchanger", "alat penukar panas"],
    "HSE / K3": ["hse", "k3", "k3l", "hsse", "ehs", "ak3", "keselamatan dan kesehatan kerja", "occupational health and safety"],
    "Lean Six Sigma": ["lean six sigma", "six sigma", "lean manufacturing"],
    "Root Cause Analysis": ["root cause analysis", "rca", "fishbone"],
    "Quality Control": ["quality control", "qc", "pengendalian mutu", "kontrol kualitas"],
    "Quality Assurance": ["quality assurance", "qa", "penjaminan mutu"],
    "GMP": ["gmp", "cpob", "good manufacturing practice"],
    "Maintenance": ["maintenance", "pemeliharaan", "perawatan mesin"],
    "Kaizen": ["kaizen", "continuous improvement"],
    "Financial Analysis": ["financial analysis", "analisis keuangan", "analisa keuangan"],
    "Financial Reporting": ["financial reporting", "laporan keuangan", "financial statement"],
    "Budgeting": ["budgeting", "anggaran", "penganggaran"],
    "Audit": ["audit", "auditing", "internal audit", "external audit"],
    "Accounting": ["accounting", "akuntansi"],
    "Taxation": ["taxation", "tax", "perpajakan", "pajak", "pph 21", "pph 23", "ppn", "spt"],
    "Brevet A/B": ["brevet", "brevet a", "brevet b", "brevet a&b", "brevet a & b", "brevet ab"],
    "SAP": ["sap", "sap fico", "sap mm", "sap sd", "sap pp", "sap s/4hana", "sap erp"],
    "Accurate": ["accurate accounting", "accurate online", "accurate 5", "software accurate", "aplikasi accurate", "accurate (software"],
    "Zahir": ["zahir", "zahir accounting"],
    "Jurnal.id": ["jurnal.id", "mekari jurnal"],
    "e-Faktur": ["e-faktur", "efaktur", "e-bupot", "e-spt"],
    "Accounts Payable": ["accounts payable", "account payable", "hutang usaha", "utang usaha"],
    "Accounts Receivable": ["accounts receivable", "account receivable", "piutang usaha", "piutang"],
    "Bank Reconciliation": ["bank reconciliation", "rekonsiliasi bank"],
    "Credit Analysis": ["credit analysis", "analisis kredit", "credit analyst"],
    "Supply Chain": ["supply chain", "rantai pasok", "scm"],
    "PPIC": ["ppic", "production planning", "production planning and inventory control", "perencanaan produksi"],
    "Procurement": ["procurement", "pengadaan", "e-procurement", "sourcing"],
    "Logistics": ["logistics", "logistik", "distribusi", "distribution"],
    "Inventory Management": ["inventory management", "inventory control", "manajemen persediaan", "stock opname", "inventory"],
    "Warehouse Management": ["warehouse", "warehousing", "gudang", "wms"],
    "Demand Planning": ["demand planning", "forecasting demand", "demand forecasting"],
    "Vendor Management": ["vendor management", "supplier management", "manajemen vendor"],
    "Purchasing": ["purchasing", "pembelian", "purchase order"],
    "Export Import": ["export import", "ekspor impor", "exim", "customs clearance", "kepabeanan"],
    "Operations": ["operations", "operasional"],
    "Recruitment": ["recruitment", "rekrutmen", "recruiting", "perekrutan"],
    "Talent Acquisition": ["talent acquisition"],
    "Payroll": ["payroll", "penggajian"],
    "Employee Relations": ["employee relations", "hubungan industrial", "industrial relations"],
    "HRIS": ["hris", "talenta", "gadjian"],
    "Training & Development": ["training and development", "training & development", "learning and development", "l&d", "pelatihan dan pengembangan"],
    "Performance Management": ["performance management", "penilaian kinerja"],
    "Labor Law": ["labor law", "labour law", "uu ketenagakerjaan", "hukum ketenagakerjaan", "uu cipta kerja"],
    "Digital Marketing": ["digital marketing", "pemasaran digital"],
    "Social Media Marketing": ["social media marketing", "social media", "media sosial", "instagram ads", "tiktok ads"],
    "Content Marketing": ["content marketing", "content creator", "content writing", "konten"],
    "Market Research": ["market research", "riset pasar", "survei pasar"],
    "Meta Ads": ["meta ads", "facebook ads"],
    "CRM": ["crm", "salesforce", "hubspot"],
    "Business Development": ["business development", "bizdev", "pengembangan bisnis"],
    "Key Account Management": ["key account", "account management"],
    "Adobe Photoshop": ["photoshop", "adobe photoshop"],
    "Adobe Illustrator": ["illustrator", "adobe illustrator"],
    "Project Management": ["project management", "manajemen proyek"],
    "Data Analysis": ["data analysis", "analisis data", "analisa data", "data analytics"],
    "Public Speaking": ["public speaking"],
    "UI/UX": ["ui/ux", "ux design", "ui design", "ux research"],
    "Product Management": ["product management", "product manager", "product owner"],
    "Looker Studio": ["looker studio", "google data studio", "data studio"],
    "REST API": ["rest api", "restful", "rest apis"],
    "Primavera P6": ["primavera", "primavera p6"],
    "Civil 3D": ["civil 3d", "autocad civil"],
    "Nursing Care": ["nursing care", "asuhan keperawatan", "askep"],
    "Basic Life Support": ["basic life support", "bls", "btcls", "bhd", "bantuan hidup dasar", "ppgd", "acls"],
    "Medical Records": ["medical records", "rekam medis", "rekam medik"],
    "Midwifery": ["midwifery", "kebidanan", "asuhan kebidanan"],
    "Pharmacy": ["pharmacy", "kefarmasian", "pelayanan farmasi", "compounding", "dispensing"],
    "Legal Drafting": ["legal drafting", "contract drafting", "penyusunan kontrak", "drafting perjanjian", "drafting kontrak"],
    "Contract Review": ["contract review", "review kontrak", "telaah kontrak", "review perjanjian"],
    "Legal Research": ["legal research", "riset hukum", "penelitian hukum"],
    "Litigation": ["litigation", "litigasi"],
    "Good Laboratory Practice": ["good laboratory practice", "glp"],
    "PCR": ["pcr", "qpcr", "rt-pcr"],
    "Microbiology": ["microbiology", "mikrobiologi", "analisis mikrobiologi", "uji mikrobiologi"],
}

_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        skill,
        re.compile(
            "|".join(rf"(?<![\w]){re.escape(p.lower())}(?![\w])" for p in _SKILL_ALIASES.get(skill, [skill]))
        ),
    )
    for skill in _KNOWN_SKILLS
]

# Precompute a single master regex for 1-pass skill scanning across long JDs,
# crediting every skill whose pattern matches an extracted alias hit.
_ALL_ALIASES_DESC: list[str] = sorted(
    {p.lower() for skill in _KNOWN_SKILLS for p in _SKILL_ALIASES.get(skill, [skill])},
    key=len,
    reverse=True,
)
_ALIAS_TO_SKILL_INDICES: dict[str, tuple[int, ...]] = {
    alias: tuple(idx for idx, (_, pat) in enumerate(_SKILL_PATTERNS) if pat.search(alias))
    for alias in _ALL_ALIASES_DESC
}
_SKILL_MASTER_RE: re.Pattern[str] = re.compile(
    rf"(?=(?<![\w])({'|'.join(re.escape(a) for a in _ALL_ALIASES_DESC)})(?![\w]))"
)


def find_known_skills(text: str, max_skills: Optional[int] = None) -> list[str]:
    """Canonical skills (taxonomy order) mentioned in ``text``, honoring Indonesian aliases."""
    lower = text.lower()
    hit_indices: set[int] = set()
    for m in _SKILL_MASTER_RE.finditer(lower):
        hit_indices.update(_ALIAS_TO_SKILL_INDICES.get(m.group(1), ()))
    found = [_KNOWN_SKILLS[idx] for idx in sorted(hit_indices)]
    return found[:max_skills] if max_skills else found


_ROLE_HINTS: list[tuple[str, list[str]]] = [
    ("Junior Software Engineer", ["python", "java", "typescript", "javascript", "react", "node.js", "golang", "c++", "fastapi", "spring boot", "flutter", "laravel", "software", "backend", "frontend"]),
    ("Graduate Data Analyst", ["sql", "pandas", "tableau", "power bi", "excel", "python", "analytics", "data analysis", "analisis data", "looker studio"]),
    ("Junior Machine Learning / AI Engineer", ["pytorch", "tensorflow", "scikit-learn", "llm", "machine learning", "deep learning", "nlp", "computer vision"]),
    ("Associate Product Manager", ["product management", "product manager", "figma", "user research", "roadmap"]),
    ("Management Trainee / Business Analyst", ["consulting", "operations", "strategy", "management trainee", "business analyst", "business", "operasional"]),
    ("Graduate Finance / Investment Analyst", ["financial modeling", "valuation", "bloomberg", "finance", "keuangan", "investment", "investasi", "credit analysis", "analisis kredit"]),
    ("Junior Accountant / Tax Staff", ["accounting", "akuntansi", "tax", "pajak", "perpajakan", "brevet", "audit", "psak", "accurate", "zahir", "e-faktur", "sap fico", "jurnal.id", "laporan keuangan"]),
    ("Junior Process Engineer", ["process engineering", "teknik kimia", "chemical engineering", "aspen hysys", "hysys", "aspen plus", "pfd", "p&id", "neraca massa", "mass balance", "heat exchanger", "hazop", "refinery", "kilang", "petrokimia"]),
    ("Graduate Mechanical / Maintenance Engineer", ["teknik mesin", "mechanical engineering", "autocad", "solidworks", "catia", "ansys", "maintenance", "pemeliharaan"]),
    ("Production / Quality Engineer", ["teknik industri", "industrial engineering", "lean six sigma", "six sigma", "quality control", "quality assurance", "kaizen", "5s", "minitab", "iso 9001", "gmp", "produksi", "production"]),
    ("HSE / K3 Officer", ["hse", "k3", "k3l", "hsse", "ak3", "keselamatan", "iso 45001", "safety"]),
    ("Supply Chain / PPIC Staff", ["supply chain", "rantai pasok", "ppic", "procurement", "pengadaan", "logistics", "logistik", "inventory", "warehouse", "gudang", "purchasing", "demand planning", "export import"]),
    ("HR Generalist / Recruitment Staff", ["recruitment", "rekrutmen", "talent acquisition", "payroll", "penggajian", "hris", "employee relations", "hubungan industrial", "psikologi", "psychology", "human resource", "sdm"]),
    ("Junior UI/UX Designer", ["figma", "ui/ux", "wireframe", "prototyping", "ux design", "ui design"]),
    ("Graduate Growth / Marketing Associate", ["marketing", "pemasaran", "seo", "google analytics", "copywriting", "campaign", "digital marketing", "social media", "content", "meta ads", "brand"]),
    ("Sales / Business Development Associate", ["sales", "penjualan", "business development", "key account", "crm"]),
    ("Perawat / Nurse", ["keperawatan", "perawat", "nursing", "ners", "asuhan keperawatan", "askep", "str perawat", "btcls", "ppgd", "rumah sakit"]),
    ("Bidan / Midwife", ["kebidanan", "bidan", "midwife", "midwifery", "str bidan"]),
    ("Pharmacy Staff / Asisten Apoteker", ["farmasi", "apoteker", "pharmacy", "pharmacist", "kefarmasian", "tenaga teknis kefarmasian"]),
    ("Legal Staff / Legal Officer", ["ilmu hukum", "sarjana hukum", "fakultas hukum", "faculty of law", "bachelor of law", "llb", "legal", "legal drafting", "contract review", "paralegal", "litigasi", "litigation", "perjanjian", "advokat"]),
    ("Laboratory Analyst", ["laboratorium", "laboratory", "mikrobiologi", "microbiology", "pcr", "biologi", "biology", "analis kimia", "good laboratory practice"]),
    ("Junior Civil / Site Engineer", ["teknik sipil", "civil engineering", "sap2000", "etabs", "civil 3d", "revit", "primavera", "konstruksi", "construction"]),
]
_ROLE_HINT_PATTERNS = [
    (role, [re.compile(rf"(?<!\w){re.escape(kw)}(?!\w)") for kw in kws]) for role, kws in _ROLE_HINTS
]

_INDUSTRY_HINTS: list[tuple[str, list[str]]] = [
    ("Oil & Gas", ["oil and gas", "oil & gas", "migas", "pertamina", "refinery", "kilang", "upstream", "downstream", "lng"]),
    ("Petrochemical", ["petrochemical", "petrokimia", "chandra asri", "polymer", "polimer"]),
    ("Mining", ["mining", "tambang", "pertambangan", "nikel", "nickel", "batubara", "coal"]),
    ("Energy & Utilities", ["renewable", "energi terbarukan", "power plant", "pltu", "pln", "geothermal", "panas bumi"]),
    ("Manufacturing", ["manufacturing", "manufaktur", "pabrik", "plant", "factory", "produksi"]),
    ("FMCG", ["fmcg", "consumer goods", "unilever", "wings", "indofood", "mayora", "nestle", "p&g"]),
    ("Pharmaceutical & Healthcare", ["pharma", "farmasi", "kalbe", "hospital", "rumah sakit", "healthcare"]),
    ("Banking & Financial Services", ["bank", "perbankan", "banking", "multifinance", "leasing", "insurance", "asuransi", "sekuritas"]),
    ("Fintech", ["fintech", "payment", "e-wallet", "pinjol", "p2p lending"]),
    ("Audit & Accounting", ["kap", "big 4", "big four", "deloitte", "pwc", "kpmg", "ey ", "kantor akuntan publik"]),
    ("Technology", ["software", "saas", "startup", "tech company", "it consultant", "aplikasi"]),
    ("E-commerce", ["e-commerce", "ecommerce", "marketplace", "tokopedia", "shopee", "lazada", "blibli"]),
    ("Logistics & Transportation", ["logistics", "logistik", "freight", "shipping", "ekspedisi", "transportation"]),
    ("Construction & Property", ["construction", "konstruksi", "kontraktor", "property", "properti", "real estate"]),
    ("Consulting", ["consulting", "konsultan", "consultancy"]),
    ("Telecommunications", ["telco", "telekomunikasi", "telkomsel", "indosat", "xl axiata"]),
    ("Retail", ["retail", "ritel", "alfamart", "indomaret"]),
    ("Automotive", ["automotive", "otomotif", "astra", "toyota", "honda"]),
]
_INDUSTRY_PATTERNS = [
    (ind, [re.compile(rf"(?<!\w){re.escape(kw.strip())}(?!\w)") for kw in kws]) for ind, kws in _INDUSTRY_HINTS
]

_CERT_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bBrevet\s*(?:Pajak\s*)?(?:A\s*(?:&|dan|and|/)\s*B|A\s*B|[ABC])?\b",
        r"\bAK3\s*Umum\b|\bAhli\s+K3(?:\s+Umum)?\b",
        r"\bLean\s+Six\s+Sigma\s+(?:White|Yellow|Green|Black)\s+Belt\b|\bSix\s+Sigma\s+(?:White|Yellow|Green|Black)\s+Belt\b",
        r"\bCFA\s+Level\s+(?:I{1,3}|[123])\b",
        r"\b(?:ACCA|CPA|CMA|FRM|CIA|PMP|CAPM|CSCP|CPIM|SHRM-CP|CHRP|WMI|WPPE|CCNA|CEH)\b",
        r"\bAWS\s+Certified\s+[A-Za-z\- ]{3,40}",
        r"\bGoogle\s+(?:Data\s+Analytics|Project\s+Management|UX\s+Design|Digital\s+Marketing[A-Za-z &]*)(?:\s+(?:Professional\s+)?Certificate)?\b",
        r"\b(?:TOEFL|IELTS|TOEIC)(?:\s*(?:ITP|iBT))?\s*[:\-]?\s*\d+(?:[.,]\d)?\b",
        r"\bSertifikasi\s+BNSP\b[^\n,;]{0,60}|\bBNSP\b[^\n,;]{0,40}",
        r"\bISO\s?(?:9001|14001|45001)\s+(?:Internal\s+)?(?:Auditor|Lead\s+Auditor)\b",
    )
]

_SECTION_HEADERS = {
    "certifications": ("certification", "certifications", "certificates", "licenses", "licenses & certifications",
                       "sertifikasi", "sertifikat", "pelatihan", "pelatihan & sertifikasi", "training", "trainings",
                       "training & certification", "courses"),
}
_ANY_HEADER_RE = re.compile(
    r"^(?:education|pendidikan|riwayat pendidikan|experience|work experience|pengalaman(?: kerja)?|"
    r"skills?|keahlian|kemampuan|projects?|proyek|organi[sz]ation(?:al)?(?: experience)?|organisasi|"
    r"pengalaman organisasi|achievements?|prestasi|awards?|languages?|bahasa|summary|profil|profile|about me|"
    r"tentang saya|internships?|magang|volunteer(?:ing)?|certifications?|certificates|sertifikasi|sertifikat|"
    r"pelatihan|training|courses|licenses.*|references?|referensi|contact|kontak|interests?|hobi)\s*:?$",
    re.IGNORECASE,
)

_LANG_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("English", ("english", "bahasa inggris", "inggris")),
    ("Indonesian", ("indonesian", "bahasa indonesia")),
    ("Malay", ("malay", "bahasa melayu")),
    ("Mandarin", ("mandarin", "chinese", "bahasa mandarin")),
    ("Japanese", ("japanese", "bahasa jepang", "jlpt")),
    ("Korean", ("korean", "bahasa korea", "topik")),
    ("Arabic", ("arabic", "bahasa arab")),
    ("German", ("german", "bahasa jerman")),
]

# ── Validation ───────────────────────────────────────────────────────────


def detect_cv_kind(filename: str, data: bytes) -> str:
    """Validate an upload and return its kind: ``pdf | docx | txt | jpeg | png``.

    Raises ``CVValidationError`` for empty, oversized, unsupported or mislabeled files.
    """
    if not data or not data.strip():
        raise CVValidationError("empty_cv", "file is empty")
    if len(data) > MAX_CV_BYTES:
        raise CVValidationError("too_large", f"{len(data)} bytes > {MAX_CV_BYTES}")
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise CVValidationError("unsupported_type", f"extension {ext or '(none)'} not supported")

    head = data[:1024]
    if ext == ".pdf":
        # PDF spec allows junk before the header; 1 KiB is what most readers tolerate.
        if _MAGIC["pdf"] not in head:
            raise CVValidationError("invalid_magic", "missing %PDF- header")
        return "pdf"
    if ext == ".docx":
        if not data.startswith(_MAGIC["docx"]):
            raise CVValidationError("invalid_magic", "not a ZIP/OOXML container")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise CVValidationError("corrupted_file", "ZIP has no word/document.xml")
        except zipfile.BadZipFile as exc:
            raise CVValidationError("corrupted_file", f"bad zip: {exc}") from exc
        return "docx"
    if ext in (".jpg", ".jpeg"):
        if not data.startswith(_MAGIC["jpeg"]):
            raise CVValidationError("invalid_magic", "missing JPEG SOI marker")
        return "jpeg"
    if ext == ".png":
        if not data.startswith(_MAGIC["png"]):
            raise CVValidationError("invalid_magic", "missing PNG signature")
        return "png"
    # .txt: refuse binaries renamed to .txt
    if data.startswith(_BINARY_MAGICS) or b"\x00" in head:
        raise CVValidationError("invalid_magic", "binary data in a .txt upload")
    return "txt"


# ── Text helpers ─────────────────────────────────────────────────────────

_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
                            " ": " ", " ": " ", "​": "", "­": "", "﻿": ""})


def _normalize_text(text: str) -> str:
    text = text.translate(_LIGATURES).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def looks_garbled(text: str) -> bool:
    """Heuristic for PDFs whose text layer is junk (broken font maps, Canva outlines, CID glyphs)."""
    if text.count("(cid:") >= 5:
        return True
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return True
    n = len(chars)
    if sum(c == "�" for c in chars) / n > 0.02:
        return True
    if sum(0xE000 <= ord(c) <= 0xF8FF for c in chars) / n > 0.05:
        return True
    if sum(c.isalpha() for c in chars) / n < 0.45:
        return True
    words = text.split()
    # Glyph runs with no spacing ("PengalamanKerjaPTPertaminaPersero...") are another broken-map tell.
    return bool(words) and sum(len(w) for w in words) / len(words) > 20


# ── PDF ──────────────────────────────────────────────────────────────────


def _import_fitz():
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:  # older PyMuPDF only ships the legacy name
        import fitz  # type: ignore
    return fitz


def _order_blocks(blocks: list[tuple[float, float, float, float, str]], page_width: float) -> list[str]:
    """Reading order for single- and two-column CVs.

    Full-width blocks (name banner, section rules, wide paragraphs) split the page into vertical
    bands; inside a band, the left column is read top-to-bottom before the right column, so a
    sidebar of skills is not interleaved line-by-line with the experience column.
    """
    mid = page_width / 2
    margin = page_width * 0.05
    blocks = sorted(blocks, key=lambda b: (round(b[1], 1), b[0]))
    out: list[str] = []
    band: list[tuple[float, float, float, float, str]] = []

    def flush() -> None:
        left = [b for b in band if (b[0] + b[2]) / 2 < mid]
        right = [b for b in band if (b[0] + b[2]) / 2 >= mid]
        for col in (left, right):
            out.extend(b[4] for b in sorted(col, key=lambda b: (b[1], b[0])))
        band.clear()

    for b in blocks:
        spans_gutter = b[0] < mid - margin and b[2] > mid + margin
        if spans_gutter:
            flush()
            out.append(b[4])
        else:
            band.append(b)
    flush()
    return out


def extract_pdf_text(data: bytes, max_pages: int = MAX_PDF_PAGES) -> str:
    """Layout-aware PDF text via PyMuPDF (first ``max_pages`` pages)."""
    fitz = _import_fitz()
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise CVValidationError("corrupted_file", f"cannot open PDF: {exc}") from exc
    try:
        if doc.needs_pass and not doc.authenticate(""):
            raise CVValidationError("encrypted_pdf", "PDF requires a password")
        if doc.page_count == 0:
            raise CVValidationError("corrupted_file", "PDF has no pages")
        pages: list[str] = []
        for i in range(min(doc.page_count, max_pages)):
            page = doc.load_page(i)
            raw_blocks = page.get_text("blocks")
            text_blocks = [
                (b[0], b[1], b[2], b[3], b[4].strip())
                for b in raw_blocks
                if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()
            ]
            pages.append("\n".join(_order_blocks(text_blocks, page.rect.width)))
        return _normalize_text("\n\n".join(pages))
    except CVValidationError:
        raise
    except Exception as exc:
        raise CVValidationError("corrupted_file", f"PDF parse failed: {exc}") from exc
    finally:
        doc.close()


def _pdf_needs_multimodal(text: str) -> bool:
    return len(text.strip()) < MIN_PDF_TEXT_CHARS or looks_garbled(text)


# ── DOCX ─────────────────────────────────────────────────────────────────

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _nearest(el, tags: tuple[str, ...]):
    parent = el.getparent()
    while parent is not None and parent.tag not in tags:
        parent = parent.getparent()
    return parent


def _in_fallback(el) -> bool:
    parent = el.getparent()
    while parent is not None:
        if parent.tag == _MC_FALLBACK:
            return True
        parent = parent.getparent()
    return False


def _docx_walk(container) -> list[str]:
    """Document-order text of a body/header/cell/text-box element: paragraphs, table rows
    (cells joined with ' | '), content controls, and text boxes (w:txbxContent).

    Text boxes appear twice in Word files (mc:Choice DrawingML + mc:Fallback VML); the fallback
    copy is skipped so nothing is duplicated.
    """
    out: list[str] = []
    for child in container:
        tag = child.tag
        if tag == f"{_W}p":
            own = "".join(
                (t.text or "") if t.tag == f"{_W}t" else " "
                for t in child.iter(f"{_W}t", f"{_W}tab")
                if _nearest(t, (f"{_W}p",)) is child and not _in_fallback(t)
            ).strip()
            if own:
                out.append(own)
            for box in child.iter(f"{_W}txbxContent"):
                if _nearest(box, (f"{_W}p",)) is child and not _in_fallback(box):
                    out.extend(_docx_walk(box))
        elif tag == f"{_W}tbl":
            for tr in child.iter(f"{_W}tr"):
                if _nearest(tr, (f"{_W}tbl",)) is not child:
                    continue
                cells = []
                for tc in tr.findall(f"{_W}tc"):
                    cell = " ".join(_docx_walk(tc)).strip()
                    if cell and (not cells or cells[-1] != cell):
                        cells.append(cell)
                if cells:
                    out.append(" | ".join(cells))
        elif tag == f"{_W}sdt":
            content = child.find(f"{_W}sdtContent")
            if content is not None:
                out.extend(_docx_walk(content))
        elif tag == f"{_W}sdtContent" or tag.endswith("}customXml") or tag.endswith("}smartTag"):
            out.extend(_docx_walk(child))
    return out


def extract_docx_text(data: bytes) -> str:
    """DOCX text: headers, body paragraphs, tables, text boxes, then footers."""
    try:
        import docx

        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise CVValidationError("corrupted_file", f"cannot open DOCX: {exc}") from exc

    headers: list[str] = []
    footers: list[str] = []
    try:
        for rel in document.part.rels.values():
            reltype = rel.reltype or ""
            if rel.is_external or not reltype.endswith(("/header", "/footer")):
                continue
            lines = _docx_walk(rel.target_part.element)
            (headers if reltype.endswith("/header") else footers).extend(lines)
    except Exception as exc:  # headers are a bonus; never fail the CV over them
        logger.debug("DOCX header/footer extraction skipped: %s", exc)

    body = _docx_walk(document.element.body)
    lines: list[str] = []
    for ln in [*headers, *body, *footers]:
        if ln and (not lines or lines[-1] != ln):
            lines.append(ln)
    return _normalize_text("\n".join(lines))


# ── Backwards-compatible plain extraction ────────────────────────────────


def extract_text_from_bytes(filename: str, data: bytes) -> str:
    """Extract raw text from PDF, DOCX or plain-text uploads (no AI, no validation errors for
    unknown extensions — those are decoded as text like before)."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return extract_pdf_text(data)
    if ext == ".docx":
        return extract_docx_text(data)
    return _normalize_text(data.decode("utf-8", errors="ignore"))


# ── Heuristic (offline) structuring ──────────────────────────────────────

_DEGREE_RE = re.compile(
    r"\b(?:S-?1|S-?2|D-?3|D-?4|D-?III|D-?IV|Sarjana|Diploma|Magister|Bachelor(?:'s)?|Master(?:'s)?|"
    r"B\.\s?Sc|B\.\s?Eng|B\.\s?A\.|B\.\s?Com|M\.\s?Sc|MBA|S\.T\.?|S\.Kom|S\.E\.?|S\.Ak|S\.Psi|S\.Si|S\.I\.Kom|A\.Md)\b",
)
_MAJOR_STOP = r"(?=\s*(?:[,|(\-–—@•]|\bdi\b|\bat\b|\bfrom\b|Universitas|University|Institut|Politeknik|Sekolah|\d|$))"
_MAJOR_RES = [
    re.compile(r"(?:Program\s+Studi|Prodi|Jurusan|Major(?:ing)?(?:\s+in)?|Field\s+of\s+Study)\s*[:\-]?\s*([A-Z][A-Za-z&/ ]{2,50}?)" + _MAJOR_STOP),
    re.compile(r"\b(?:S-?1|S-?2|D-?3|D-?4|D-?III|D-?IV|Sarjana|Diploma(?:\s+(?:III|IV|3|4))?|Magister)\s+(?:Program\s+Studi\s+|Jurusan\s+|Prodi\s+)?([A-Z][A-Za-z&/ ]{2,50}?)" + _MAJOR_STOP),
    re.compile(r"\b(?:Bachelor|Master)(?:'s)?(?:\s+Degree)?\s+(?:of\s+(?:Science|Engineering|Arts|Business(?:\s+Administration)?|Applied\s+Science)\s+)?(?:in|of)\s+([A-Z][A-Za-z&/ ]{2,50}?)" + _MAJOR_STOP),
    re.compile(r"\b(?:B|M)\.\s?(?:Sc|Eng|A|Com)\.?\s+(?:in\s+)?([A-Z][A-Za-z&/ ]{2,50}?)" + _MAJOR_STOP),
]
_UNI_RES = [
    re.compile(r"\b((?:Universitas|Institut|Politeknik|Sekolah\s+Tinggi|STIE|STMIK)\s+[A-Z][A-Za-z.&'\- ]{2,60}?)(?=\s*(?:[,|(\-–—•]|\d|$))"),
    re.compile(r"\b((?:[A-Z][A-Za-z.&']+\s+){1,4}University)\b"),
    # Unambiguous acronyms only ("UI" would collide with "UI/UX").
    re.compile(r"\b(ITB|ITS|UGM|IPB|UNPAD|UNDIP|UNAIR|UNBRAW|BINUS|UPH|UMN|NUS|NTU|SMU|UTM)\b"),
]
_GPA_RE = re.compile(r"\b(?:IPK|GPA|CGPA|Indeks\s+Prestasi(?:\s+Kumulatif)?)\s*[:=\-]?\s*(\d[.,]\d{1,2})(?:\s*/\s*(\d[.,]\d{1,2}))?", re.IGNORECASE)
_GRAD_RES = [
    re.compile(r"(?:lulus|graduat\w*|class\s+of|angkatan\s+lulus|expected|wisuda)\D{0,25}((?:19|20)\d\d)", re.IGNORECASE),
    re.compile(r"\b(?:19|20)\d\d\s*[-–—]\s*((?:19|20)\d\d)\b"),
]
_NAME_SKIP_RE = re.compile(r"^(?:curriculum\s+vitae|resume|cv|daftar\s+riwayat\s+hidup|riwayat\s+hidup)$", re.IGNORECASE)
_BULLETS = ("•", "-", "*", "▪", "●", "◦", "–", "➢", "►", "✓")


def _first_match(res: list[re.Pattern[str]], lines: list[str]) -> str:
    for line in lines:
        for rx in res:
            m = rx.search(line)
            if m:
                return m.group(1).strip()
    return ""


def _guess_name(lines: list[str]) -> str:
    for line in lines[:6]:
        # Banner lines like "Dewi Lestari | dewi@mail.com | Bekasi": the name is the first segment.
        candidate = re.split(r"\s+[|•·]\s+|\s*\|\s*", line)[0].strip()
        if (
            not candidate
            or _NAME_SKIP_RE.match(candidate)
            or _ANY_HEADER_RE.match(candidate)
            or "@" in candidate
            or sum(c.isdigit() for c in candidate) > 3
        ):
            continue
        return candidate[:60]
    return lines[0][:60] if lines else "Candidate"


def _section_lines(lines: list[str], names: tuple[str, ...], limit: int = 8) -> list[str]:
    out: list[str] = []
    capturing = False
    for line in lines:
        clean = line.strip().rstrip(":").lower()
        if clean in names:
            capturing = True
            continue
        if capturing:
            if _ANY_HEADER_RE.match(line.strip()):
                break
            item = line.lstrip("".join(_BULLETS) + " ").strip()
            if 3 <= len(item) <= 120:
                out.append(item)
            if len(out) >= limit:
                break
    return out


def _dedupe(items: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        item = " ".join(str(item).split()).strip(" ,;")
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            out.append(item)
    return out[:limit]


def _extract_certifications(raw_text: str, lines: list[str]) -> list[str]:
    found = _section_lines(lines, _SECTION_HEADERS["certifications"])
    for rx in _CERT_PATTERNS:
        found.extend(m.group(0).strip() for m in rx.finditer(raw_text))
    # Drop regex fragments already contained in a fuller section line.
    lowered = [f.lower() for f in found]
    keep = [f for i, f in enumerate(found) if not any(i != j and f.lower() in o and f.lower() != o for j, o in enumerate(lowered))]
    return _dedupe(keep, 10)


def _extract_industries(lower: str) -> list[str]:
    return [ind for ind, pats in _INDUSTRY_PATTERNS if any(p.search(lower) for p in pats)][:4]


def _extract_languages(lower: str) -> list[str]:
    return [name for name, aliases in _LANG_ALIASES if any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", lower) for a in aliases)]


def _infer_roles(lower: str) -> list[str]:
    scored: list[tuple[int, int, str]] = []
    for idx, (role, pats) in enumerate(_ROLE_HINT_PATTERNS):
        hits = sum(1 for p in pats if p.search(lower))
        if hits:
            scored.append((hits, -idx, role))
    scored.sort(reverse=True)
    return [r for _, _, r in scored[:3]] or ["Management Trainee / Graduate Associate"]


_EDU_HEADER_RE = re.compile(r"^(?:education|pendidikan|riwayat pendidikan|academic background)\s*:?$", re.IGNORECASE)
_PROFILE_HEADER_RE = re.compile(r"^(?:summary|profil|profile|about me|tentang saya|ringkasan)\s*:?$", re.IGNORECASE)


def _section_indices(lines: list[str], header_re: re.Pattern[str]) -> list[int]:
    """Indices of the lines under a section header, up to the next section header."""
    out: list[int] = []
    inside = False
    for i, line in enumerate(lines):
        if header_re.match(line):
            inside = True
            continue
        if inside and _ANY_HEADER_RE.match(line):
            inside = False
        if inside:
            out.append(i)
    return out


def _education_first(lines: list[str]) -> list[str]:
    """Education-section lines first, profile/summary sentences last.

    A profile line like "Fresh graduate S1 Psikologi from Universitas X." names the
    degree too, but it is a sentence, not the degree.
    """
    edu = _section_indices(lines, _EDU_HEADER_RE)
    profile = set(_section_indices(lines, _PROFILE_HEADER_RE)) - set(edu)
    rest = [i for i in range(len(lines)) if i not in profile and i not in set(edu)]
    return [lines[i] for i in [*edu, *rest, *sorted(profile)]]


def _tidy_name(name: str) -> str:
    """'ANDI CONTOH' -> 'Andi Contoh' (all-caps CV banners); mixed case is left alone."""
    name = " ".join((name or "").split())
    if name.isupper() and any(c.isalpha() for c in name):
        return " ".join(w if len(w) <= 1 else w[0] + w[1:].lower() for w in name.split(" "))
    return name


def _heuristic_parse_cv(raw_text: str) -> StructuredCV:
    lower = raw_text.lower()
    raw_lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    lines = raw_lines[:]
    ordered = _education_first(raw_lines)

    degree = ""
    for line in ordered[:60]:
        if _DEGREE_RE.search(line) and len(line) <= 160:
            # Table rows ("Universitas X | S1 Akuntansi | IPK 3,71 | 2020 - 2024"): keep the degree cell.
            segment = next((seg for seg in re.split(r"\s*\|\s*", line) if _DEGREE_RE.search(seg)), line)
            degree = segment.strip()[:120]
            break
    if not degree:  # legacy fallback: a descriptive education line near the top
        for line in lines[:15]:
            if any(k in line.lower() for k in ("computer science", "engineering", "economics", "teknik", "akuntansi")):
                degree = line[:120]
                break

    gpa = None
    gm = _GPA_RE.search(raw_text)
    if gm:
        gpa = gm.group(1).replace(",", ".") + (f"/{gm.group(2).replace(',', '.')}" if gm.group(2) else "")

    grad_year: Optional[int] = None
    years = [int(y) for y in _GRAD_RES[0].findall(raw_text) if 1990 <= int(y) <= 2035]
    if years:
        grad_year = years[0]
    else:
        # "2020 – 2024" ranges count only on education lines (or the line right after one),
        # so internship/job date ranges don't masquerade as the graduation year.
        edu_idx = {i for i, ln in enumerate(lines) if _DEGREE_RE.search(ln) or _UNI_RES[0].search(ln) or _UNI_RES[1].search(ln)}
        edu_text = "\n".join(lines[i] for i in sorted(edu_idx | {i + 1 for i in edu_idx}) if i < len(lines))
        ends = [int(y) for y in _GRAD_RES[1].findall(edu_text) if 1990 <= int(y) <= 2035]
        grad_year = max(ends) if ends else None
    if grad_year is None:
        m = re.search(r"\b(202[0-9])\b", raw_text)
        grad_year = int(m.group(1)) if m else None

    skills = find_known_skills(raw_text)
    projects = [
        line.lstrip("".join(_BULLETS) + " ").strip()[:160]
        for line in lines
        if line.startswith(_BULLETS) and len(line) > 25
    ][:5]

    summary = f"{degree or 'Fresh graduate'} skilled in {', '.join(skills[:6]) or 'generalist problem solving'}."
    return StructuredCV(
        full_name=_tidy_name(_guess_name(lines)),
        degree=degree,
        university=_first_match(_UNI_RES, ordered[:80]),
        graduation_year=grad_year,
        skills=skills[:20],
        inferred_roles=_infer_roles(lower),
        projects_and_experience=projects,
        languages=_extract_languages(lower),
        summary=summary,
        major=_first_match(_MAJOR_RES, ordered[:80]),
        gpa=gpa,
        certifications=_extract_certifications(raw_text, lines),
        industries=_extract_industries(lower),
        estimated_fulltime_yoe=0.0,  # offline we don't guess; fresh grads default to 0
    )


# ── Gemini structuring ───────────────────────────────────────────────────

_INDONESIA_RULES = (
    "You are an expert Indonesian (Jabodetabek) and Southeast Asia early-career recruiter. "
    "The CV may be in English, Bahasa Indonesia, or mixed. Rules:\n"
    "- degree: full degree as written, e.g. 'S1 Teknik Kimia', 'D3 Akuntansi', 'Bachelor of Computer Science'. "
    "S1/Sarjana = Bachelor, D3/D4 = Diploma, S2/Magister = Master.\n"
    "- major: field of study only (e.g. 'Teknik Kimia', 'Akuntansi', 'Computer Science'); keep the CV's language.\n"
    "- university: institution name only. graduation_year: actual or expected graduation year (integer).\n"
    "- gpa: as written including scale, e.g. '3.65/4.00'. IPK = GPA. Null if absent.\n"
    "- skills: concrete hard skills and tools (e.g. Aspen HYSYS, AutoCAD, SAP, Accurate, Brevet A/B, PPIC, "
    "Python, SQL, HSE/K3). Max 20, no soft skills like 'teamwork'.\n"
    "- certifications: certificates/licenses (e.g. 'Brevet A & B', 'AK3 Umum', 'Lean Six Sigma Green Belt', "
    "'TOEFL ITP 550', 'Sertifikasi BNSP ...').\n"
    "- industries: 1-4 industries the candidate has exposure to or targets (e.g. 'Oil & Gas', 'FMCG', 'Banking').\n"
    "- estimated_fulltime_yoe: years of PAID FULL-TIME work only. EXCLUDE Magang/Internship/Kerja Praktik/PKL, "
    "Organisasi/BEM/Himpunan/UKM, Asisten Laboratorium/Dosen, volunteering, freelance side projects and "
    "thesis/Tugas Akhir. A fresh graduate with only internships has 0.\n"
    "- inferred_roles: 2-4 realistic FULL-TIME entry-level / fresh-graduate job titles used by Indonesian "
    "employers (e.g. 'Junior Process Engineer', 'Management Trainee', 'Tax Staff', 'PPIC Staff', "
    "'Junior Data Analyst'). Never internships, never senior titles.\n"
    "- projects_and_experience: up to 5 short bullets of the strongest experience/projects (internships OK here).\n"
    "- summary: one sentence in English.\n"
    "- Leave parse_method empty."
)


class _MultimodalCV(StructuredCV):
    """StructuredCV plus a verbatim transcription, for scanned PDFs / photos with no text layer."""

    raw_text: str = ""


def _gemini_text_prompt(raw_text: str) -> str:
    return f"{_INDONESIA_RULES}\n\nExtract a structured candidate profile from this CV.\n\nCV TEXT:\n{raw_text[:12000]}"


def _gemini_file_prompt() -> str:
    return (
        f"{_INDONESIA_RULES}\n- raw_text: a faithful plain-text transcription of ALL readable CV text, "
        "in reading order (left column before right column), one line per line.\n\n"
        "The attached file is a CV (it may be a scanned PDF, a Canva design, or a phone photo). "
        "Extract a structured candidate profile."
    )


def _finalize(structured: StructuredCV, raw_text: str, method: str, heuristic: Optional[StructuredCV] = None) -> StructuredCV:
    """Fill gaps from the heuristic parse, clamp/dedupe values and stamp ``parse_method``."""
    h = heuristic or _heuristic_parse_cv(raw_text)
    s = structured.model_copy(deep=True)
    for field in ("full_name", "degree", "university", "major", "summary"):
        if not str(getattr(s, field) or "").strip():
            setattr(s, field, getattr(h, field))
    s.full_name = _tidy_name(s.full_name)
    if s.graduation_year is None or not (1990 <= s.graduation_year <= 2035):
        s.graduation_year = h.graduation_year
    if not (s.gpa or "").strip():
        s.gpa = h.gpa
    # Canonical taxonomy names make CV↔JD skill overlap work; keep Gemini's own wording first.
    s.skills = _dedupe([*s.skills, *h.skills], 20)
    s.inferred_roles = _dedupe(s.inferred_roles or h.inferred_roles, 4)
    s.certifications = _dedupe(s.certifications or h.certifications, 10)
    s.industries = _dedupe(s.industries or h.industries, 4)
    s.languages = _dedupe(s.languages or h.languages, 6)
    s.projects_and_experience = _dedupe(s.projects_and_experience or h.projects_and_experience, 6)
    try:
        yoe = float(s.estimated_fulltime_yoe or 0.0)
    except (TypeError, ValueError):
        yoe = 0.0
    s.estimated_fulltime_yoe = round(min(max(yoe, 0.0), 40.0), 1)
    s.parse_method = method
    return s


def _embed_cv(structured: StructuredCV, ai: AIClient) -> list[float]:
    embed_text = (
        f"Roles: {', '.join(structured.inferred_roles)}. "
        f"Degree: {structured.degree}. "
        + (f"Major: {structured.major}. " if structured.major else "")
        + f"Skills: {', '.join(structured.skills)}. "
        + (f"Certifications: {', '.join(structured.certifications)}. " if structured.certifications else "")
        + (f"Industries: {', '.join(structured.industries)}. " if structured.industries else "")
        + f"Experience: {' '.join(structured.projects_and_experience)}. "
        f"Summary: {structured.summary}"
    )
    return ai.embed(embed_text)


# Public name for callers outside the parser (e.g. re-embedding after role calibration).
embed_cv = _embed_cv


def _cv_call_opts(ai: AIClient, *, multimodal: bool = False) -> dict[str, object]:
    settings = getattr(ai, "settings", None)
    level = str(getattr(settings, "gemini_cv_thinking_level", "") or "").strip().lower() or None
    timeout = float(getattr(settings, "gemini_cv_timeout_seconds", 0) or 0) or None
    if timeout and multimodal:
        timeout *= 1.5  # the model reads the whole file itself
    return {"thinking_level": level, "timeout_s": timeout}


def parse_cv(raw_text: str, ai: AIClient, *, source: str = "text") -> tuple[StructuredCV, list[float]]:
    """Parse raw CV text into structured JSON + embedding vector (Gemini, else offline heuristic)."""
    heuristic = _heuristic_parse_cv(raw_text)
    t0 = time.perf_counter()
    structured = ai.generate_json(_gemini_text_prompt(raw_text), StructuredCV, **_cv_call_opts(ai))
    t_gen = time.perf_counter() - t0
    if structured is None or (not structured.skills and not structured.inferred_roles):
        structured = _finalize(heuristic, raw_text, f"{source}:heuristic", heuristic)
    else:
        structured = _finalize(structured, raw_text, f"{source}:gemini", heuristic)
    t0 = time.perf_counter()
    embedding = _embed_cv(structured, ai)
    logger.info("CV parse (%s): %d chars, structure %.1fs, embed %.1fs",
                structured.parse_method, len(raw_text), t_gen, time.perf_counter() - t0)
    return structured, embedding


def _parse_multimodal(data: bytes, mime_type: str, ai: AIClient, source: str) -> Optional[tuple[str, StructuredCV]]:
    if not ai.is_live:
        return None
    t0 = time.perf_counter()
    result = ai.generate_json_from_file(
        _gemini_file_prompt(), data, mime_type, _MultimodalCV, **_cv_call_opts(ai, multimodal=True)
    )
    logger.info("CV multimodal read (%s, %d bytes): %.1fs, %s",
                mime_type, len(data), time.perf_counter() - t0, "ok" if result is not None else "no result")
    if result is None:
        return None
    raw_text = _normalize_text(result.raw_text or "")
    fields = result.model_dump(exclude={"raw_text"})
    structured = StructuredCV.model_validate(fields)
    if not raw_text:
        # Keep something meaningful in user_cvs.raw_text for tailoring prompts.
        raw_text = "\n".join(
            x for x in [structured.full_name, structured.degree, structured.university,
                        ", ".join(structured.skills), *structured.projects_and_experience] if x
        )
    if not structured.skills and not structured.inferred_roles and len(raw_text) < MIN_CV_TEXT_CHARS:
        return None
    return raw_text, _finalize(structured, raw_text, f"{source}:gemini")


def parse_cv_upload(filename: str, data: bytes, ai: AIClient) -> tuple[str, StructuredCV, list[float]]:
    """Validate, extract and structure an uploaded CV.

    - PDF: PyMuPDF layout-aware text (max 5 pages); if <150 chars or garbled, Gemini reads the PDF itself.
    - DOCX: paragraphs, tables, headers/footers and text boxes.
    - JPG/PNG: Gemini multimodal (requires a Gemini key).
    Raises ``CVValidationError`` (see ``CVValidationError.CODES``) when the file can't be used.
    """
    kind = detect_cv_kind(filename, data)

    if kind in ("jpeg", "png"):
        res = _parse_multimodal(data, "image/png" if kind == "png" else "image/jpeg", ai, "image_multimodal")
        if res is None:
            raise CVValidationError("empty_cv", "image CV needs Gemini multimodal and it returned nothing")
        raw_text, structured = res
        return raw_text, structured, _embed_cv(structured, ai)

    if kind == "pdf":
        text = extract_pdf_text(data)
        if _pdf_needs_multimodal(text):
            res = _parse_multimodal(data, "application/pdf", ai, "pdf_multimodal")
            if res is not None:
                raw_text, structured = res
                return raw_text, structured, _embed_cv(structured, ai)
            if looks_garbled(text):
                text = ""  # junk glyphs would only poison the heuristic parse
    elif kind == "docx":
        text = extract_docx_text(data)
    else:
        text = _normalize_text(data.decode("utf-8", errors="ignore"))

    if len(text) < MIN_CV_TEXT_CHARS:
        raise CVValidationError("empty_cv", f"only {len(text)} readable characters")
    structured, embedding = parse_cv(text, ai, source=kind)
    return text, structured, embedding
