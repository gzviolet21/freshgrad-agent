"""Deterministic 0-100 CV ATS Readiness Scorer for ShareLok Web UI & sharing."""

from __future__ import annotations

import re

from app.i18n import Lang
from app.models import UserCV

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+62|62|08)[0-9\s\-]{8,15}")
_METRIC_RE = re.compile(r"(?:\d+\s*%|\b(?:rp|idr|usd)\s*[\d.,]+|\b\d{2,}\+?\s*(?:orang|peserta|users?|klien|projects?|proyek|mahasiswa|kandidat|jam|hari)\b)", re.I)


def compute_cv_ats_score(cv: UserCV, lang: Lang = "id") -> dict[str, object]:
    """Compute a 4-pillar 0-100 ATS readiness score, strengths, actionable tips, and share text."""
    s = cv.structured
    raw = cv.raw_text or ""
    strengths: list[str] = []
    tips: list[str] = []

    # Pillar 1: Education, Major & GPA (25 pts)
    edu_pts = 0
    if s.degree:
        edu_pts += 10
    if s.major:
        edu_pts += 7
    if s.university:
        edu_pts += 4
    if s.gpa:
        edu_pts += 4
        strengths.append(f"Pendidikan & IPK lengkap ({s.gpa})" if lang == "id" else f"Education & GPA clear ({s.gpa})")
    else:
        tips.append(
            "Cantumkan IPK bila ≥ 3.00 dan nama jurusan lengkap untuk lolos filter kampus/MT."
            if lang == "id"
            else "Include your GPA if ≥ 3.00 and full major name for graduate screening."
        )

    # Pillar 2: Skills Depth & Target Clarity (25 pts)
    skill_cnt = len(s.skills)
    skills_pts = min(20, skill_cnt * 3) + (5 if s.inferred_roles else 0)
    if skill_cnt >= 5:
        strengths.append(
            f"{skill_cnt} skill teknis/relevan terbaca ATS"
            if lang == "id"
            else f"{skill_cnt} ATS-readable skills detected"
        )
    else:
        tips.append(
            "Tambahkan 5–10 kata kunci skill spesifik sesuai posisi incaranmu."
            if lang == "id"
            else "Add 5–10 concrete domain & tool keywords aligned to your target role."
        )

    # Pillar 3: Projects/Experience & Measurable Impact (25 pts)
    exp_cnt = len(s.projects_and_experience)
    has_metrics = bool(_METRIC_RE.search(raw))
    exp_pts = min(15, exp_cnt * 5) + (10 if has_metrics else 0)
    if exp_cnt >= 2 and has_metrics:
        strengths.append(
            "Pengalaman/proyek sudah memuat hasil terukur"
            if lang == "id"
            else "Projects/experience include quantified results"
        )
    else:
        tips.append(
            "Tambahkan angka terukur di poin pengalaman (mis. efisiensi %, jumlah peserta/proyek)."
            if lang == "id"
            else "Add measurable metrics to bullets (e.g. %, team size, cost/time saved)."
        )

    # Pillar 4: Contact & ATS Parseability (25 pts)
    has_email = bool(_EMAIL_RE.search(raw))
    has_phone = bool(_PHONE_RE.search(raw))
    parse_pts = (8 if has_email else 0) + (7 if has_phone else 0) + (10 if len(raw.strip()) >= 400 else 4)
    if has_email and has_phone and len(raw.strip()) >= 400:
        strengths.append(
            "Teks CV mudah dibaca mesin ATS & kontak lengkap"
            if lang == "id"
            else "Clean ATS-parseable text and complete contact info"
        )
    elif not (has_email and has_phone):
        tips.append(
            "Pastikan email aktif dan nomor WhatsApp terbaca sebagai teks (bukan gambar/ikon)."
            if lang == "id"
            else "Ensure email and phone number appear as selectable text (not inside images)."
        )

    score = max(15, min(100, edu_pts + skills_pts + exp_pts + parse_pts))
    if score >= 85:
        grade = "A"
        label = "Sangat Siap ATS!" if lang == "id" else "ATS-Ready!"
    elif score >= 70:
        grade = "B"
        label = "Cukup Kuat — Sedikit Poles" if lang == "id" else "Strong — Minor Polish"
    else:
        grade = "C"
        label = "Perlu Optimasi ATS" if lang == "id" else "Needs ATS Optimization"

    top_role = s.inferred_roles[0] if s.inferred_roles else "Fresh Graduate"
    if lang == "id":
        share_text = (
            f"Skor CV ATS aku di ShareLok: {score}/100 (Grade {grade}) 🎯\n"
            f"Posisi cocok: {', '.join(s.inferred_roles[:2]) or top_role}\n"
            f"Cek skor CV & loker 0–2 tahun pengalaman terverifikasi gratis di ShareLok!"
        )
    else:
        share_text = (
            f"My ShareLok ATS CV Score: {score}/100 (Grade {grade}) 🎯\n"
            f"Best fit roles: {', '.join(s.inferred_roles[:2]) or top_role}\n"
            f"Check your CV score & verified 0-2 YOE jobs for free on ShareLok!"
        )

    return {
        "score": score,
        "grade": grade,
        "label": label,
        "pillars": [
            {
                "key": "education",
                "label": "Pendidikan & IPK" if lang == "id" else "Education & GPA",
                "points": edu_pts,
                "max": 25,
            },
            {
                "key": "skills",
                "label": "Skill & Posisi" if lang == "id" else "Skills & Target Role",
                "points": skills_pts,
                "max": 25,
            },
            {
                "key": "experience",
                "label": "Pengalaman & Dampak" if lang == "id" else "Experience & Impact",
                "points": exp_pts,
                "max": 25,
            },
            {
                "key": "structure",
                "label": "Struktur & Kontak" if lang == "id" else "Structure & Contact",
                "points": parse_pts,
                "max": 25,
            },
        ],
        "strengths": strengths[:3],
        "tips": tips[:3],
        "share_text": share_text,
    }
