"""Conversational AI Career Agent router + query filtering for ShareLok.

Turns free-text messages (across Telegram and WhatsApp) into structured intents
and grounded replies using the user's CV, preferences, recent chat history, and
the last job card shown — with deterministic offline fallbacks when Gemini is off.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.ai.client import AIClient
from app.i18n import lang_of
from app.models import Job, User, UserCV

ChatIntent = Literal[
    "next_match",
    "search_jobs",
    "job_qa",
    "cv_review",
    "mock_interview",
    "tailor_last",
    "save_last",
    "update_location",
    "add_dealbreaker",
    "show_saved",
    "reset_feed",
    "switch_lang",
    "chitchat",
]


class ChatTurnDecision(BaseModel):
    intent: ChatIntent = "chitchat"
    reply_text: str = ""
    search_query: str = ""
    locations: list[str] = Field(default_factory=list)
    block_keywords: list[str] = Field(default_factory=list)
    target_lang: Optional[Literal["en", "id"]] = None


_STOPWORDS = {
    "loker", "lowongan", "kerja", "pekerjaan", "cari", "cariin", "carikan", "ada",
    "tolong", "dong", "ya", "nih", "kak", "min", "bot", "yang", "di", "ke", "untuk",
    "buat", "fresh", "graduate", "grad", "fulltime", "full", "time", "aja", "saja",
    "dong", "minta", "mau", "ingin", "kasih", "tampilin", "find", "search", "show",
    "any", "for", "the", "job", "jobs", "role", "roles", "position", "in", "at", "with",
    "please", "me", "more",
}

_LOC_KEYWORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(solo|surakarta|soloraya|jogja|yogyakarta|yogya|sleman|bantul|sukoharjo|karanganyar|diy)\b", re.I), "Solo/Jogja"),
    (re.compile(r"\b(jabodetabek|jakarta|bogor|depok|tangerang|bekasi|cikarang|karawang|bsd|serpong)\b", re.I), "Jabodetabek"),
    (re.compile(r"\b(remote|wfh)\b", re.I), "Remote"),
    (re.compile(r"\b(seluruh\s+indonesia|all\s+indonesia|indonesia)\b", re.I), "Indonesia"),
    (re.compile(r"\b(sea|southeast\s+asia|singapore|malaysia)\b", re.I), "SEA"),
)


def _extract_locations(text: str) -> list[str]:
    locs: list[str] = []
    for pat, label in _LOC_KEYWORDS:
        if pat.search(text) and label not in locs:
            locs.append(label)
    return locs


def _strip_location_words(text: str) -> str:
    cleaned = text
    for pat, _ in _LOC_KEYWORDS:
        cleaned = pat.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def filter_candidates_for_query(candidates: list[Job], query: str) -> list[Job]:
    """Filter/prioritize candidate jobs matching tokens in ``query``.

    If the query contains no meaningful search tokens, returns ``candidates`` as-is.
    """
    raw_tokens = re.findall(r"[a-zA-Z0-9+#/&-]{2,}", _strip_location_words(query).lower())
    tokens = [t for t in raw_tokens if t not in _STOPWORDS]
    if not tokens:
        return list(candidates)

    scored: list[tuple[int, Job]] = []
    for job in candidates:
        haystack = " ".join(
            [
                job.title,
                job.company,
                job.location,
                " ".join(job.skills_required),
                job.description_text[:1500],
            ]
        ).lower()
        hits = sum(1 for tok in tokens if re.search(rf"\b{re.escape(tok)}\b", haystack) or tok in haystack)
        if hits > 0:
            scored.append((hits, job))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [job for _, job in scored]


def _format_last_job_context(last_job: Optional[Job]) -> str:
    if last_job is None:
        return "None yet"
    parts = [
        f"Title: {last_job.title}",
        f"Company: {last_job.company}",
        f"Location: {last_job.location} (remote={last_job.is_remote})",
        f"Salary: {last_job.salary_text or 'Not stated'}",
        f"Deadline: {last_job.deadline_at.isoformat() if last_job.deadline_at else 'Rolling / not stated'}",
        f"YOE: {last_job.min_yoe}-{last_job.max_yoe}",
        f"Skills: {', '.join(last_job.skills_required[:10]) or 'N/A'}",
        f"Description:\n{last_job.description_text[:2800]}",
    ]
    return "\n".join(parts)


def _format_cv_context(cv: Optional[UserCV]) -> str:
    if cv is None:
        return "No CV uploaded yet"
    s = cv.structured
    return (
        f"Degree: {s.degree or 'N/A'} | Major: {s.major or 'N/A'} | GPA: {s.gpa or 'N/A'}\n"
        f"Target Roles: {', '.join(s.inferred_roles) or 'N/A'}\n"
        f"Skills: {', '.join(s.skills[:15]) or 'N/A'}\n"
        f"Certifications: {', '.join(s.certifications[:6]) or 'None'}\n"
        f"Experience/Projects: {'; '.join(s.projects_and_experience[:4]) or 'N/A'}\n"
        f"CV Excerpt: {cv.raw_text[:1500]}"
    )


def _heuristic_qa_from_job(job: Job, message_text: str, lang: str) -> str:
    lower = message_text.lower()
    facts: list[str] = []
    if any(k in lower for k in ("gaji", "salary", "bayar", "kompensasi")):
        facts.append(
            f"Gaji: {job.salary_text}" if job.salary_text else (
                "Gaji belum dicantumkan di lowongan ini." if lang == "id" else "Salary isn't listed on this posting."
            )
        )
    if any(k in lower for k in ("wfo", "wfh", "hybrid", "remote", "lokasi", "dimana", "di mana", "penempatan")):
        work_mode = "Remote/WFH" if job.is_remote else ("Hybrid" if "hybrid" in job.description_text.lower() else "On-site/WFO (cek detail)")
        facts.append(f"Lokasi: {job.location} ({work_mode})")
    if any(k in lower for k in ("ipk", "gpa", "nilai")):
        m = re.search(r"(?:ipk|gpa)[^\n.]{0,40}", job.description_text, re.I)
        facts.append(
            m.group(0).strip() if m else (
                "Syarat IPK spesifik tidak tertulis di deskripsi." if lang == "id" else "No specific GPA requirement is mentioned in the description."
            )
        )
    if any(k in lower for k in ("deadline", "tutup", "batas", "kapan")):
        facts.append(
            f"Deadline: {job.deadline_at.strftime('%d %b %Y')}" if job.deadline_at else (
                "Dibuka sampai posisi terisi (rolling)." if lang == "id" else "Open until filled (rolling)."
            )
        )
    if not facts:
        snippet = " ".join(job.description_text.split())[:380]
        if lang == "id":
            facts.append(f"Info dari lowongan {job.title} @ {job.company} ({job.location}): {snippet}")
        else:
            facts.append(f"Details from {job.title} @ {job.company} ({job.location}): {snippet}")
    return "\n".join(facts)


def _heuristic_chat_decision(
    user: User,
    cv: Optional[UserCV],
    last_job: Optional[Job],
    message_text: str,
) -> ChatTurnDecision:
    """Deterministic zero-cost intent router for offline tests and Gemini fallback."""
    lang = lang_of(user)
    text = (message_text or "").strip()
    lower = text.lower()

    # 1. Language switch
    if any(k in lower for k in ("pakai bahasa indonesia", "ganti ke indonesia", "bahasa indonesia aja", "switch to indonesian", "use indonesian")):
        return ChatTurnDecision(intent="switch_lang", target_lang="id")
    if any(k in lower for k in ("switch to english", "use english", "pakai bahasa inggris", "ganti ke inggris")):
        return ChatTurnDecision(intent="switch_lang", target_lang="en")

    # 2. Reset feed
    if any(k in lower for k in ("reset loker", "reset feed", "mulai ulang feed", "reset matches")):
        return ChatTurnDecision(intent="reset_feed")

    # 3. Saved list
    if any(k in lower for k in ("loker tersimpan", "yang disimpan", "saved jobs", "my saved", "daftar lamaran")):
        return ChatTurnDecision(intent="show_saved")

    # 4. Dealbreakers ("jangan kasih sales", "no telemarketing", "blokir bank")
    m_block = re.search(
        r"(?:jangan\s+(?:kasih|tampilin|munculin)|tanpa|hindari|blokir|no|avoid|exclude)\s+(.+)",
        lower,
    )
    if m_block and len(lower.split()) <= 8:
        raw_kw = re.sub(r"\b(ya|dong|aja|loker|lowongan|role|roles|jobs?)\b", "", m_block.group(1)).strip(" .,!?")
        kws = [k.strip() for k in re.split(r"[,/]|(?:\bdan\b|\batau\b|\band\b|\bor\b)", raw_kw) if k.strip()]
        if kws:
            return ChatTurnDecision(intent="add_dealbreaker", block_keywords=kws[:4])

    # 5. Save / Tailor last job
    if lower in ("simpan", "save", "simpan loker", "save job") or any(
        k in lower for k in ("simpan loker tadi", "simpan yang tadi", "save this", "save that", "save the job")
    ):
        return ChatTurnDecision(intent="save_last")

    if any(k in lower for k in ("tailor", "sesuaikan cv", "bikinin pesan", "buatkan pesan", "pesan hr", "dm hr", "cover letter", "cold dm")):
        return ChatTurnDecision(intent="tailor_last")

    # 6. Explicit location update ("ganti lokasi ke solo", "pindah ke jabodetabek", "cari di jogja aja")
    locs = _extract_locations(lower)
    is_loc_update = any(
        k in lower for k in ("ganti lokasi", "ubah lokasi", "pindah ke", "set lokasi", "change location", "switch location", "preferensi lokasi")
    )
    if is_loc_update:
        if locs:
            return ChatTurnDecision(intent="update_location", locations=locs)
        return ChatTurnDecision(
            intent="chitchat",
            reply_text=(
                "Mau pindah ke kota mana? Bilang aja misalnya 'pindah ke Solo/Jogja' atau 'Jabodetabek', atau ketik /settings."
                if lang == "id"
                else "Which location would you like? Just say e.g. 'Solo/Jogja' or 'Jabodetabek', or use /settings."
            ),
        )

    # 7. CV Review & Mock Interview
    if any(k in lower for k in ("review cv", "cek cv", "bedah cv", "kritik cv", "cv kurang", "improve cv", "roast cv")):
        if cv is None:
            reply = (
                "Kirim dulu CV kamu (PDF, DOCX, atau foto) di sini biar bisa aku review!"
                if lang == "id"
                else "Send your CV (PDF, DOCX, or photo) here first and I'll review it!"
            )
        else:
            skills_str = ", ".join(cv.structured.skills[:5]) or "skill teknis/soft skill utama"
            roles_str = ", ".join(cv.structured.inferred_roles[:2]) or "posisi incaranmu"
            if lang == "id":
                reply = (
                    f"Saran cepat buat CV kamu (target: {roles_str}):\n"
                    f"1. Tulis angka hasil di 2–3 pengalaman proyek/organisasi (mis. efisiensi waktu/biaya, jumlah peserta/data).\n"
                    f"2. Tonjolkan {skills_str} di bagian paling atas dekat Ringkasan Profil.\n"
                    f"3. Kalau ada lowongan incaran, tap 'Sesuaikan CV & Pesan' biar kata kunci ATS-nya pas."
                )
            else:
                reply = (
                    f"3 quick CV upgrades for {roles_str}:\n"
                    f"1. Add measurable outcomes to your top 2–3 projects/experiences.\n"
                    f"2. Surface {skills_str} near the top of your resume for quick recruiter scanning.\n"
                    f"3. Use 'Tailor CV & DM' on any match card to align ATS keywords to the specific JD."
                )
        return ChatTurnDecision(intent="cv_review", reply_text=reply)

    if any(k in lower for k in ("interview", "wawancara", "latihan interview", "mock interview")):
        target = last_job.title if last_job else (cv.structured.inferred_roles[0] if cv and cv.structured.inferred_roles else "Fresh Graduate")
        company = f" di {last_job.company}" if last_job else ""
        if lang == "id":
            reply = (
                f"Yuk latihan interview untuk posisi {target}{company}! Pertanyaan 1:\n"
                f"\"Ceritakan satu proyek atau pengalaman paling relevan yang membuktikan kamu siap kerja di peran {target} ini.\"\n\n"
                f"Balas di sini seperti ke HR, nanti aku kasih feedback."
            )
        else:
            reply = (
                f"Let's practice interviewing for {target}! Question 1:\n"
                f"\"Walk me through one project or experience that best prepares you for this {target} role.\"\n\n"
                f"Reply with your answer and I'll give you recruiter feedback."
            )
        return ChatTurnDecision(intent="mock_interview", reply_text=reply)

    # 8. Ad-hoc search vs simple next match
    has_search_verb = any(k in lower for k in ("ada loker", "cariin", "carikan", "cari loker", "cari lowongan", "find ", "search "))
    remaining_tokens = [
        t for t in re.findall(r"[a-zA-Z0-9+#/&-]{2,}", _strip_location_words(lower))
        if t not in _STOPWORDS
    ]
    if (has_search_verb or locs) and (remaining_tokens or locs):
        return ChatTurnDecision(
            intent="search_jobs",
            search_query=text,
            locations=locs,
        )

    if lower in ("loker", "next", "lanjut", "lagi", "berikutnya", "match", "carikan loker", "loker baru", "next match"):
        return ChatTurnDecision(intent="next_match")

    # 9. Job Q&A on last shown job
    if last_job is not None and (
        "?" in text
        or any(k in lower for k in ("gaji", "salary", "wfo", "wfh", "hybrid", "ipk", "gpa", "syarat", "lokasi", "deadline", "kualifikasi", "perusahaan", "tentang", "ini cocok"))
    ):
        return ChatTurnDecision(intent="job_qa", reply_text=_heuristic_qa_from_job(last_job, text, lang))

    # 10. Friendly chitchat fallback
    if lang == "id":
        reply = (
            "Aku ShareLok, asisten karier kamu! Kamu bisa langsung ngobrol di sini, misalnya:\n"
            "• \"Cariin loker HR di Solo/Jogja\"\n"
            "• \"Loker ini WFO atau hybrid? Syarat IPK berapa?\"\n"
            "• \"Review CV aku dong\" atau \"Latihan interview\"\n"
            "• \"Jangan kasih sales ya\" / \"Simpan loker tadi\""
        )
    else:
        reply = (
            "I'm ShareLok, your AI career agent! You can chat with me naturally, e.g.:\n"
            "• \"Find HR or analyst jobs in Solo/Jogja\"\n"
            "• \"Is this role WFO or hybrid? Any GPA requirement?\"\n"
            "• \"Review my CV\" or \"Mock interview for this job\"\n"
            "• \"No sales roles\" / \"Save that job\""
        )
    return ChatTurnDecision(intent="chitchat", reply_text=reply)


def decide_chat_turn(
    user: User,
    cv: Optional[UserCV],
    last_job: Optional[Job],
    history: list[dict[str, str]],
    message_text: str,
    ai: AIClient,
) -> ChatTurnDecision:
    """Resolve user intent and generate a grounded conversational response."""
    lang = lang_of(user)
    if ai.is_live:
        hist_lines = "\n".join(
            f"{m.get('role', 'user').upper()}: {m.get('content', '')[:300]}"
            for m in history[-8:]
        ) or "(no prior messages)"
        lang_rule = (
            "Write `reply_text` in casual, warm Bahasa Indonesia (aku/kamu) — unless answering a formal question."
            if lang == "id"
            else "Write `reply_text` in concise, helpful English."
        )
        prompt = (
            "You are ShareLok, a sharp, warm AI career agent for Indonesian fresh graduates (0-2 YOE).\n"
            "Given the user's profile, CV, the last job card shown, and recent chat history, classify the user's message "
            "into ONE intent and fill the structured output:\n"
            "- next_match: user asks for another/next job match without new topic/city constraints.\n"
            "- search_jobs: user asks for specific roles/companies/cities right now (put keywords in `search_query`; "
            "normalize any mentioned cities into `locations` using values from ['Jabodetabek','Solo/Jogja','Indonesia','Remote','SEA']).\n"
            "- update_location: user wants to permanently change their preferred job locations (`locations` from the list above).\n"
            "- add_dealbreaker: user wants to block/exclude certain roles/industries (`block_keywords`, 1-3 short phrases).\n"
            "- job_qa: user asks about the LAST SHOWN JOB (salary, WFO/WFH, GPA/IPK, major, deadline, why it fits, company). "
            "Answer STRICTLY from LAST SHOWN JOB facts in `reply_text` — if a detail is not listed, state clearly that it is not mentioned.\n"
            "- cv_review: user asks for CV feedback/critique. Give 3 specific, actionable improvements grounded in their CV.\n"
            "- mock_interview: user wants interview practice OR is answering your previous interview question. Give brief constructive feedback if they answered, then ask 1 crisp interview question.\n"
            "- tailor_last: user wants CV bullet rewrites or an HR DM/cover letter for the last shown job.\n"
            "- save_last: user asks to save/bookmark the last shown job.\n"
            "- show_saved: user wants to see their saved/applied jobs.\n"
            "- reset_feed: user wants to reset seen/dismissed matches.\n"
            "- switch_lang: user wants to change bot language (`target_lang`: 'id' or 'en').\n"
            "- chitchat: greeting, general career question, or unclear request.\n\n"
            f"Rules: {lang_rule} Keep `reply_text` <= 900 chars, plain text only (NO HTML tags like <b>).\n"
            "For action intents (next_match, search_jobs, update_location, add_dealbreaker, save_last, tailor_last, show_saved, reset_feed, switch_lang), "
            "`reply_text` can be empty or a 1-line intro.\n\n"
            f"USER: name={user.name or 'Candidate'}, lang={lang}, target_locations={user.target_locations}, blocked={user.negative_keywords}\n"
            f"CV:\n{_format_cv_context(cv)}\n\n"
            f"LAST SHOWN JOB:\n{_format_last_job_context(last_job)}\n\n"
            f"RECENT CHAT:\n{hist_lines}\n\n"
            f"USER MESSAGE: {message_text}"
        )
        decision = ai.generate_json(prompt, ChatTurnDecision)
        if decision is not None:
            return decision

    return _heuristic_chat_decision(user, cv, last_job, message_text)
