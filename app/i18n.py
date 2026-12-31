"""Bot copy in English and Bahasa Indonesia.

Every user-facing string lives in ``STRINGS`` under the same key for both
languages, and ``t(lang, key, **kwargs)`` fills it in. The Indonesian copy uses
the casual "kamu" tone fresh grads expect from a bot, except for text that goes
to employers (recruiter DMs), which uses the formal "saya" / "Bapak/Ibu" tone.

Templates are plain ``str.format`` strings. Escape HTML in values *before*
passing them in; the templates themselves may contain Telegram HTML tags.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

Lang = Literal["en", "id"]
SUPPORTED_LANGS: tuple[Lang, ...] = ("en", "id")
DEFAULT_LANG: Lang = "en"

_ID_ALIASES = {"id", "in", "ind", "id-id", "id_id", "bahasa", "indonesia", "indonesian", "bahasa indonesia"}


def normalize_lang(value: Any) -> Lang:
    """Map anything (None, 'ID', 'id-ID', 'Bahasa', a Telegram language_code) to 'en' or 'id'."""
    return "id" if str(value or "").strip().lower() in _ID_ALIASES else "en"


def lang_of(user: Any) -> Lang:
    """Language of a User (or anything with a ``language`` attribute); 'en' if missing."""
    return normalize_lang(getattr(user, "language", DEFAULT_LANG))


STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # Greetings (WIB time of day)
        "greet_morning": "Morning",
        "greet_midday": "Afternoon",
        "greet_afternoon": "Afternoon",
        "greet_evening": "Evening",
        "name_fallback": "there",
        # Match card
        "card_header": "{greeting} {name}, 1 new match 🎯 <b>({pct}% CV fit)</b>",
        "card_yoe": "✅ {min_yoe}–{max_yoe} YOE verified",
        "card_why": "<b>✨ Why it fits your CV:</b>",
        "card_source": "📄 Original post: {url}",
        "card_psikotes": "📝 This hiring usually has a psikotes stage. Practise {test} free: {url}",
        # Deadlines
        "deadline_rolling": "Rolling applications",
        "deadline_today": "Closes today ({date})",
        "deadline_tomorrow": "Closes tomorrow ({date})",
        "deadline_days": "Closes in {days} days ({date})",
        "fresh_today": "🔥 Posted today",
        "fresh_yesterday": "🔥 Posted yesterday",
        "fresh_days": "⚡ Posted {days}d ago",
        "instant_alert_prefix": "🚨 <b>Fresh Match (&lt;24h) — Apply Early!</b>\n\n",
        # CV summary
        "cv_title": "<b>Got your CV! Here's what I extracted:</b>",
        "cv_education": "🎓 <b>Education:</b> {degree}{grad}",
        "cv_roles": "🎯 <b>Inferred Target Roles:</b> {roles}",
        "cv_skills": "🛠 <b>Top Skills:</b> {skills}",
        "cv_major": "📚 <b>Major:</b> {major}",
        "cv_gpa": " · GPA {gpa}",
        "cv_certs": "📜 <b>Certifications:</b> {certs}",
        "cv_confirm": "Does this look right?",
        "cv_default_roles": "Generalist Graduate",
        "cv_default_skills": "Not explicitly listed",
        "cv_default_degree": "Fresh Graduate",
        "cv_class_of": " (Class of {year})",
        # Tailoring kit
        "tailor_title": "⚡ <b>Tailored Kit for {title} @ {company}</b>",
        "tailor_keywords": "<b>1. Priority ATS Keywords:</b>",
        "tailor_bullets": "<b>2. CV Bullet Tweaks:</b>",
        "tailor_dm": "<b>3. Ready-to-Send Recruiter DM:</b>",
        "tailor_gaps": (
            "⚠️ <b>The job also asks for:</b> {keywords}\n"
            "<i>Your CV doesn't show these, so I left them out. Only add them if they're true.</i>"
        ),
        "tailor_bullets_none": (
            "<i>No AI rewrite passed the fact check, so your CV keeps your own bullets, "
            "ordered for this job.</i>"
        ),
        "tailor_email": "<b>4. Ready-to-Send Application Email:</b>",
        # Fit reasons (offline ranking)
        "reason_skills": "Matches your {skills} skills",
        "reason_track": "Aligned with your inferred track ({role})",
        "reason_verified": "Verified 0–{max_yoe} YOE fresh-grad full-time role",
        "reason_overall": "Strong overall profile fit for {company}",
        # Tailoring fallback (offline)
        "fb_skill_1": "analytical",
        "fb_skill_2": "project delivery",
        "fb_name": "[Your Name]",
        "fb_degree": "degree",
        "fb_degree_phrase": "a {degree}",
        "fb_degree_phrase_empty": "a fresh graduate",
        "fb_domain": "this domain",
        "fb_bullet_1": "Highlight measurable impact from your {skill_1} / {skill_2} project directly tied to {title} requirements.",
        "fb_bullet_2": "Mirror JD terminology ({keywords}) in your Skills and Experience sections to pass ATS screening.",
        "fb_bullet_3": "Lead with your {degree} and availability for full-time work in {location}.",
        "fb_dm": (
            "Hi {company} Early Careers team, I'm {name}, {degree_phrase} "
            "with hands-on experience in {skills}. "
            "I just applied for the {title} ({location}) role and would love to connect or share how "
            "my projects align with your team. Thank you!"
        ),
        # Buttons
        "btn_apply": "🔗 Apply Now",
        "btn_psikotes": "📝 Practise psikotes: {test}",
        "btn_tailor": "⚡ Tailor CV & DM",
        "btn_cv_pdf": "📄 Download Tailored CV (PDF)",
        "btn_cv_docx": "📝 Editable CV (Word)",
        "btn_save": "🔖 Save",
        "btn_more": "➡️ Next Match",
        "btn_skip": "👎 Not for me",
        "btn_cv_ok": "Confirm Roles ✅",
        "btn_cv_edit": "Type Custom Roles ✏️",
        "btn_deal_nosales": "🚫 No Sales/Canvassing",
        "btn_deal_skip": "Skip ✅",
        "btn_reason_domain": "Wrong field",
        "btn_reason_senior": "Too senior",
        "btn_reason_location": "Location",
        "btn_reason_custom": "✍️ Other reason",
        "btn_loc_jabodetabek": "🏙️ Jabodetabek",
        "btn_loc_solo_jogja": "🏛️ Solo / Jogja",
        "btn_loc_indonesia": "🇮🇩 All Indonesia",
        "btn_loc_remote": "💻 Remote (ID / APAC)",
        "btn_loc_sea": "🌏 SG / MY / All SEA",
        "btn_loc_bandung": "⛰️ Bandung / West Java",
        "btn_loc_semarang": "🏯 Semarang / Central Java",
        "btn_loc_surabaya": "🌉 Surabaya / East Java",
        "btn_loc_bali": "🏝️ Bali & Nusra",
        "btn_loc_sumatera": "🌴 Sumatera",
        "btn_loc_kalsul": "🌳 Kalimantan & Sulawesi",
        "btn_visa_no": "Yes, I can work without visa ✅",
        "btn_visa_yes": "I need visa sponsorship 🌍",
        "btn_mark_applied": "Mark Applied: {company}",
        # Bot messages
        "start_intro": (
            "Hey {name}! 👋\n\n"
            "I'm your <b>Fresh-Grad Full-Time Job Agent</b> for <b>Indonesia (Jabodetabek) & SEA</b>.\n"
            "• Only verified <b>0–2 YOE full-time</b> roles (no magang or fake entry-level spam)\n"
            "• Matched directly to your CV + 1-tap CV tailoring & recruiter DMs\n\n"
            "📄 <b>Step 1 of 3:</b> Drop your <b>CV (PDF, DOCX or a photo)</b> right here to get started.\n"
            "📝 No CV yet? Type /template for a blank ATS CV template.\n\n"
            "🇮🇩 Mau pakai Bahasa Indonesia? Ketik /lang"
        ),
        "need_cv_first": "Drop your CV (PDF, DOCX or photo) first so I can find roles aligned to your background!",
        "caught_up": "You're all caught up — no new verified fresh-grad matches right now. I'll ping you as soon as one appears!",
        "cv_prompt": "Send your updated CV (PDF, DOCX or photo) right here and I'll refresh your profile!",
        "settings_prompt": "Where are you looking for full-time roles?",
        "saved_empty": "No saved jobs yet! Tap 🔖 Save on any match card to track it here.",
        "saved_header": "<b>🔖 Your Saved & Active Applications:</b>\n",
        "badge_applied": "✅ Applied",
        "badge_saved": "🔖 Saved",
        "invite": (
            "<b>🎁 Invite Graduating Friends</b>\n\n"
            "Know someone hunting for their first full-time job? Tap <b>📤 Share to a friend</b> "
            "below, or send them your link:\n{link}\n\n"
            "Friends who joined through you: <b>{count}</b>"
        ),
        "btn_share_friend": "📤 Share to a friend",
        "invite_share_text": (
            "I'm using ShareLok to find fresh-grad full-time jobs that match my CV. "
            "Send it your CV and see what it finds for you:"
        ),
        "bad_file": "Please upload your CV as a PDF, DOCX, or a clear JPG/PNG photo.",
        "reading_cv": "Reading your CV and aligning target roles...",
        "cv_unreadable": (
            "I couldn't extract readable text from that file (it might be a scanned image PDF). "
            "Try uploading a text-based PDF or DOCX!"
        ),
        "cv_err_too_large": "That file is over 5 MB 😅 Please send a smaller CV (export the PDF again or compress it).",
        "cv_err_unsupported_type": "I can read CVs as <b>PDF</b>, <b>DOCX</b>, or a <b>JPG/PNG photo</b>. Please send one of those.",
        "cv_err_invalid_magic": (
            "That file's content doesn't match its extension (e.g. a renamed file). "
            "Please export your CV again as a real PDF or DOCX."
        ),
        "cv_err_encrypted_pdf": "That PDF is password-protected 🔒 Please remove the password and send it again.",
        "cv_err_corrupted_file": "That file looks damaged and I couldn't open it. Please re-export your CV and try again.",
        "cv_err_empty_cv": (
            "I couldn't read any CV text from that file. Try a text-based PDF or DOCX, "
            "or a sharper, well-lit photo of your CV."
        ),
        "cv_err_generic": "Something went wrong while reading your CV. Please try again in a moment.",
        "roles_updated": "Updated your target roles! 📍 Next: where do you want to work?",
        "awaiting_cv_text": "Drop your CV as a PDF, DOCX or photo right here, and I'll set up your matches automatically!",
        "help_text": "Use /match for a new job, /saved to check your pipeline, /cv to update your resume, /template for a blank ATS CV, or /lang to switch language. /help shows everything I can do.",
        # Telegram "/" menu descriptions (BOT_COMMANDS in telegram_bot.py)
        "cmd_match": "Next verified fresh-grad match",
        "cmd_saved": "Saved & applied jobs",
        "cmd_cv": "Upload a new CV",
        "cmd_template": "Blank ATS CV template (Word)",
        "cmd_settings": "Change work location",
        "cmd_lang": "English / Bahasa Indonesia",
        "cmd_reset": "Clear skipped jobs & filters",
        "cmd_invite": "Invite friends",
        "cmd_help": "Everything I can do",
        "help_full": (
            "<b>🤖 What I can do</b>\n\n"
            "/match — next verified 0–2 YOE full-time match\n"
            "/saved — your saved & applied jobs (with 48h deadline reminders)\n"
            "/cv — upload a new CV (PDF, DOCX or photo)\n"
            "/template — blank ATS CV template (Word)\n"
            "/settings — change your work location\n"
            "/lang — switch English / Bahasa Indonesia\n"
            "/reset — clear skipped jobs and blocked keywords\n"
            "/invite — invite friends\n\n"
            "On a match card, tap <b>⚡ Tailor CV & DM</b> to get a recruiter message and a tailored CV "
            "as <b>PDF</b> or editable <b>Word</b>. You can also just chat, e.g. "
            "<i>\"cari loker data analyst di Bandung\"</i> or <i>\"no sales jobs\"</i>."
        ),
        "cv_refreshed": "CV refreshed! Pulling a fresh match for you...",
        "step2_location": "📍 <b>Step 2 of 3:</b> Where are you looking for full-time roles?",
        "edit_roles_prompt": (
            "Reply with your preferred roles separated by commas "
            "(e.g. `Backend Engineer, Data Analyst, Management Trainee`)."
        ),
        "loc_ack": "Got it ({locs}).\n\n🛂 <b>Quick check:</b> Can you work there without visa sponsorship?",
        "loc_saved": "Got it ({locs}).",
        "dealbreaker_prompt": "🚫 <b>Last tap (optional):</b> Any dealbreakers? I'll hide those roles for you.",
        "deal_saved": "🚫 Got it — no sales, canvassing or telemarketing roles.",
        "cv_roles_hint": "<i>👇 Tap a role to turn it on/off, then confirm.</i>",
        "first_match_intro": "🎯 <b>Got your CV!</b> Here's a role that already fits it:",
        "first_match_refine": "✨ <b>Want sharper matches?</b> Check your target roles below and tap Confirm. Then I'll ask where you want to work (2 taps).",
        "role_min_one": "Keep at least 1 target role selected 🙂",
        "all_set": "You're all set! Checking verified 0–2 YOE full-time matches aligned to your CV...",
        "saved_ack": (
            "🔖 Saved <b>{title}</b> @ {company}. "
            "I'll remind you 48 hours before it closes! View anytime via /saved."
        ),
        "already_applied_ack": "✅ <b>{title}</b> @ {company} is already marked as Applied, so I kept it that way.",
        "already_interviewing_ack": "✅ <b>{title}</b> @ {company} is already at the Interview stage, so I kept it that way.",
        "applied_ack": "🎉 Marked <b>{title}</b> @ {company} as Applied! Good luck!",
        "upload_cv_first": "Upload your CV first via /cv so I can tailor it!",
        "tailoring_wait": "Tailoring your CV bullets & recruiter DM...",
        "cv_pdf_wait": "📄 Generating your tailored 1-page ATS PDF CV...",
        "cv_pdf_caption": "📄 Tailored ATS CV for <b>{title}</b> @ {company} — ready to attach!",
        "cv_docx_wait": "📝 Generating your tailored CV as an editable Word file...",
        "cv_docx_caption": "📝 Editable CV for <b>{title}</b> @ {company}. Open it in Word or Google Docs to adjust, then export to PDF.",
        "template_caption": (
            "📝 <b>Blank ATS CV template</b> (Word). Fill it in, delete the guide page, and export to PDF.\n"
            "Send the finished CV back here and I'll match jobs to it."
        ),
        "searching_next_match": "🔍 Looking for your next verified match...",
        "skip_reason_prompt": "Hidden 👌 What was off? (1 tap helps me learn)",
        "skip_learned_domain": "✅ Noted — I'll stop showing <b>{keyword}</b> roles. Here's your next match:",
        "skip_thanks": "✅ Thanks for the feedback! Here's your next match:",
        "skip_custom_prompt": "Type a short reason (e.g. night shift, contract, low salary), or send /cancel.",
        "reminder": (
            "⏰ <b>Deadline Reminder!</b>\n\n"
            "Your saved role <b>{title}</b> @ {company} ({deadline}).\n"
            "🔗 {link}"
        ),
        "lang_prompt": "🌐 <b>Choose your language</b> for match cards, CV tailoring and recruiter DMs:",
        "lang_set": "✅ Language set to <b>English</b>. Match cards, CV tailoring and recruiter DMs will now be in English.",
        "reset_done": (
            "🔄 <b>Feed reset!</b> Cleared {cleared} seen/skipped jobs and your blocked-keyword filters "
            "(your /saved and Applied jobs are safe).\n\n"
            "Send /match for fresh recommendations or /cv to upload a new CV."
        ),
    },
    "id": {
        "greet_morning": "Selamat pagi",
        "greet_midday": "Selamat siang",
        "greet_afternoon": "Selamat sore",
        "greet_evening": "Selamat malam",
        "name_fallback": "Kak",
        "card_header": "{greeting} {name}, ada 1 lowongan baru yang cocok 🎯 <b>({pct}% sesuai CV)</b>",
        "card_yoe": "✅ Terverifikasi {min_yoe}–{max_yoe} thn pengalaman",
        "card_why": "<b>✨ Kenapa cocok dengan CV kamu:</b>",
        "card_source": "📄 Postingan asli: {url}",
        "card_psikotes": "📝 Rekrutmen ini biasanya ada psikotes. Latihan {test} gratis: {url}",
        "deadline_rolling": "Dibuka sampai posisi terisi",
        "deadline_today": "Ditutup hari ini ({date})",
        "deadline_tomorrow": "Ditutup besok ({date})",
        "deadline_days": "Ditutup {days} hari lagi ({date})",
        "fresh_today": "🔥 Baru hari ini",
        "fresh_yesterday": "🔥 Baru kemarin",
        "fresh_days": "⚡ Diposting {days} hari lalu",
        "instant_alert_prefix": "🚨 <b>Lowongan Baru (&lt;24 jam) — Segera Lamar!</b>\n\n",
        "cv_title": "<b>CV kamu sudah aku terima! Ini hasil bacaanku:</b>",
        "cv_education": "🎓 <b>Pendidikan:</b> {degree}{grad}",
        "cv_roles": "🎯 <b>Posisi yang Cocok:</b> {roles}",
        "cv_skills": "🛠 <b>Skill Utama:</b> {skills}",
        "cv_major": "📚 <b>Jurusan:</b> {major}",
        "cv_gpa": " · IPK {gpa}",
        "cv_certs": "📜 <b>Sertifikasi:</b> {certs}",
        "cv_confirm": "Sudah sesuai?",
        "cv_default_roles": "Fresh Graduate (Umum)",
        "cv_default_skills": "Belum tercantum jelas",
        "cv_default_degree": "Fresh Graduate",
        "cv_class_of": " (Lulusan {year})",
        "tailor_title": "⚡ <b>Paket Lamaran untuk {title} @ {company}</b>",
        "tailor_keywords": "<b>1. Kata Kunci ATS Prioritas:</b>",
        "tailor_bullets": "<b>2. Saran Poin CV:</b>",
        "tailor_dm": "<b>3. Pesan Siap Kirim ke HR/Recruiter:</b>",
        "tailor_gaps": (
            "⚠️ <b>Loker ini juga minta:</b> {keywords}\n"
            "<i>CV kamu belum menunjukkan ini, jadi tidak aku masukkan. Tambahkan hanya kalau memang benar.</i>"
        ),
        "tailor_bullets_none": (
            "<i>Tidak ada saran AI yang lolos cek fakta, jadi CV kamu tetap pakai poin aslimu, "
            "diurutkan sesuai loker ini.</i>"
        ),
        "tailor_email": "<b>4. Email Lamaran Siap Kirim:</b>",
        "reason_skills": "Cocok dengan skill {skills} kamu",
        "reason_track": "Sejalan dengan jalur karier kamu ({role})",
        "reason_verified": "Full-time terverifikasi untuk fresh graduate (0–{max_yoe} thn pengalaman)",
        "reason_overall": "Profil kamu secara umum cocok untuk {company}",
        "fb_skill_1": "analisis",
        "fb_skill_2": "manajemen proyek",
        "fb_name": "[Nama Kamu]",
        "fb_degree": "latar belakang pendidikan",
        "fb_degree_phrase": "lulusan {degree}",
        "fb_degree_phrase_empty": "seorang fresh graduate",
        "fb_domain": "bidang ini",
        "fb_bullet_1": "Tonjolkan hasil terukur dari proyek {skill_1} / {skill_2} kamu yang langsung relevan dengan kebutuhan posisi {title}.",
        "fb_bullet_2": "Gunakan istilah yang sama dengan JD ({keywords}) di bagian Skill dan Pengalaman agar lolos screening ATS.",
        "fb_bullet_3": "Awali dengan {degree} kamu dan kesiapan bekerja full-time di {location}.",
        "fb_dm": (
            "Yth. Tim Rekrutmen {company},\n\n"
            "Perkenalkan, saya {name}, {degree_phrase} dengan pengalaman langsung di {skills}. "
            "Saya baru saja melamar posisi {title} ({location}) dan sangat tertarik untuk berdiskusi "
            "lebih lanjut mengenai bagaimana pengalaman dan proyek saya dapat berkontribusi bagi tim "
            "Bapak/Ibu. Terima kasih atas waktu dan perhatiannya.\n\nHormat saya,\n{name}"
        ),
        "btn_apply": "🔗 Lamar Sekarang",
        "btn_psikotes": "📝 Latihan psikotes: {test}",
        "btn_tailor": "⚡ Sesuaikan CV & Pesan",
        "btn_cv_pdf": "📄 Download CV ATS (PDF)",
        "btn_cv_docx": "📝 CV Bisa Diedit (Word)",
        "btn_save": "🔖 Simpan",
        "btn_more": "➡️ Loker Berikutnya",
        "btn_skip": "👎 Kurang cocok",
        "btn_cv_ok": "Konfirmasi Posisi ✅",
        "btn_cv_edit": "Ketik Posisi Sendiri ✏️",
        "btn_deal_nosales": "🚫 Tanpa Sales/Canvassing",
        "btn_deal_skip": "Lanjut ✅",
        "btn_reason_domain": "Beda bidang",
        "btn_reason_senior": "Terlalu senior",
        "btn_reason_location": "Lokasi kejauhan",
        "btn_reason_custom": "✍️ Alasan lain",
        "btn_loc_jabodetabek": "🏙️ Jabodetabek",
        "btn_loc_solo_jogja": "🏛️ Solo / Jogja",
        "btn_loc_indonesia": "🇮🇩 Seluruh Indonesia",
        "btn_loc_remote": "💻 Remote (ID / APAC)",
        "btn_loc_sea": "🌏 SG / MY / Seluruh SEA",
        "btn_loc_bandung": "⛰️ Bandung / Jabar",
        "btn_loc_semarang": "🏯 Semarang / Jateng",
        "btn_loc_surabaya": "🌉 Surabaya / Jatim",
        "btn_loc_bali": "🏝️ Bali & Nusra",
        "btn_loc_sumatera": "🌴 Sumatera",
        "btn_loc_kalsul": "🌳 Kalimantan & Sulawesi",
        "btn_visa_no": "Ya, bisa kerja tanpa visa ✅",
        "btn_visa_yes": "Saya butuh sponsor visa 🌍",
        "btn_mark_applied": "Tandai Sudah Lamar: {company}",
        "start_intro": (
            "Halo {name}! 👋\n\n"
            "Aku <b>Agen Loker Full-Time untuk Fresh Graduate</b> di <b>Indonesia (Jabodetabek) & SEA</b>.\n"
            "• Hanya lowongan <b>full-time 0–2 tahun pengalaman</b> yang sudah diverifikasi (tanpa magang atau loker \"entry-level\" palsu)\n"
            "• Dicocokkan langsung dengan CV kamu + sesuaikan CV & pesan ke HR dalam 1 klik\n\n"
            "📄 <b>Langkah 1 dari 3:</b> Kirim <b>CV kamu (PDF, DOCX, atau foto)</b> di sini untuk mulai.\n"
            "📝 Belum punya CV? Ketik /template untuk template CV ATS kosong.\n\n"
            "🇬🇧 Prefer English? Type /lang"
        ),
        "need_cv_first": "Kirim CV kamu (PDF, DOCX, atau foto) dulu ya, biar aku bisa carikan lowongan yang sesuai dengan latar belakangmu!",
        "caught_up": "Semua lowongan sudah kamu lihat — belum ada lowongan fresh graduate baru yang cocok. Nanti aku kabari begitu ada yang baru!",
        "cv_prompt": "Kirim CV terbaru kamu (PDF, DOCX, atau foto) di sini, nanti profilmu aku perbarui!",
        "settings_prompt": "Kamu cari kerja full-time di mana?",
        "saved_empty": "Belum ada lowongan yang disimpan! Klik 🔖 Simpan di kartu lowongan untuk memantaunya di sini.",
        "saved_header": "<b>🔖 Lowongan Tersimpan & Lamaran Aktif:</b>\n",
        "badge_applied": "✅ Sudah Lamar",
        "badge_saved": "🔖 Disimpan",
        "invite": (
            "<b>🎁 Ajak Teman Seangkatan</b>\n\n"
            "Punya teman yang lagi cari kerja full-time pertama? Klik <b>📤 Bagikan ke teman</b> "
            "di bawah, atau kirim link kamu:\n{link}\n\n"
            "Teman yang bergabung lewat kamu: <b>{count}</b>"
        ),
        "btn_share_friend": "📤 Bagikan ke teman",
        "invite_share_text": (
            "Aku pakai ShareLok buat cari loker full-time fresh graduate yang cocok sama CV. "
            "Kirim CV kamu, nanti dicarikan lowongan yang pas:"
        ),
        "bad_file": "Upload CV dalam format PDF, DOCX, atau foto JPG/PNG yang jelas ya.",
        "reading_cv": "Lagi baca CV kamu dan mencocokkan posisi yang sesuai...",
        "cv_unreadable": (
            "Aku nggak bisa membaca teks dari file itu (mungkin PDF hasil scan/gambar). "
            "Coba upload PDF berbasis teks atau DOCX ya!"
        ),
        "cv_err_too_large": "Ukuran file lebih dari 5 MB 😅 Kirim CV yang lebih kecil ya (export ulang PDF-nya atau kompres dulu).",
        "cv_err_unsupported_type": "Aku bisa membaca CV dalam format <b>PDF</b>, <b>DOCX</b>, atau <b>foto JPG/PNG</b>. Kirim salah satunya ya.",
        "cv_err_invalid_magic": (
            "Isi file ini nggak sesuai dengan format/ekstensinya (misalnya file yang di-rename). "
            "Coba export ulang CV kamu sebagai PDF atau DOCX asli ya."
        ),
        "cv_err_encrypted_pdf": "PDF ini dikunci password 🔒 Hapus password-nya dulu lalu kirim lagi ya.",
        "cv_err_corrupted_file": "File ini sepertinya rusak dan nggak bisa aku buka. Coba export ulang CV kamu lalu kirim lagi ya.",
        "cv_err_empty_cv": (
            "Aku nggak menemukan teks CV di file itu. Coba kirim PDF berbasis teks atau DOCX, "
            "atau foto CV yang lebih tajam dan terang ya."
        ),
        "cv_err_generic": "Ada kendala saat membaca CV kamu. Coba lagi sebentar lagi ya.",
        "roles_updated": "Posisi incaran kamu sudah diperbarui! 📍 Selanjutnya: kamu mau kerja di mana?",
        "awaiting_cv_text": "Kirim CV kamu dalam bentuk PDF, DOCX, atau foto di sini, nanti aku siapkan lowongan yang cocok otomatis!",
        "help_text": "Ketik /match untuk lowongan baru, /saved untuk cek lamaranmu, /cv untuk perbarui CV, /template untuk template CV ATS kosong, atau /lang untuk ganti bahasa. /help untuk lihat semua fitur.",
        # Telegram "/" menu descriptions (BOT_COMMANDS in telegram_bot.py)
        "cmd_match": "Loker fresh grad berikutnya",
        "cmd_saved": "Loker tersimpan & dilamar",
        "cmd_cv": "Upload CV baru",
        "cmd_template": "Template CV ATS kosong (Word)",
        "cmd_settings": "Ganti lokasi kerja",
        "cmd_lang": "Bahasa Indonesia / English",
        "cmd_reset": "Hapus loker dilewati & filter",
        "cmd_invite": "Ajak teman",
        "cmd_help": "Semua fitur",
        "help_full": (
            "<b>🤖 Yang bisa aku bantu</b>\n\n"
            "/match — loker full-time 0–2 tahun berikutnya\n"
            "/saved — loker yang kamu simpan & lamar (ada pengingat 48 jam sebelum deadline)\n"
            "/cv — upload CV baru (PDF, DOCX, atau foto)\n"
            "/template — template CV ATS kosong (Word)\n"
            "/settings — ganti lokasi kerja\n"
            "/lang — ganti Bahasa Indonesia / English\n"
            "/reset — hapus loker yang dilewati & kata kunci yang diblokir\n"
            "/invite — ajak teman\n\n"
            "Di kartu loker, tekan <b>⚡ Sesuaikan CV & Pesan</b> untuk dapat pesan ke HR dan CV khusus loker itu "
            "dalam <b>PDF</b> atau <b>Word</b> yang bisa diedit. Kamu juga bisa langsung chat, misalnya "
            "<i>\"cari loker data analyst di Bandung\"</i> atau <i>\"jangan kasih sales\"</i>."
        ),
        "cv_refreshed": "CV sudah diperbarui! Aku carikan lowongan baru untukmu...",
        "step2_location": "📍 <b>Langkah 2 dari 3:</b> Kamu cari kerja full-time di mana?",
        "edit_roles_prompt": (
            "Balas dengan posisi yang kamu incar, pisahkan dengan koma "
            "(contoh: `Backend Engineer, Data Analyst, Management Trainee`)."
        ),
        "loc_ack": "Oke ({locs}).\n\n🛂 <b>Cek cepat:</b> Apakah kamu bisa bekerja di sana tanpa sponsor visa?",
        "loc_saved": "Oke ({locs}).",
        "dealbreaker_prompt": "🚫 <b>Terakhir (opsional):</b> Ada posisi yang pasti kamu hindari? Nanti aku sembunyikan.",
        "deal_saved": "🚫 Oke — lowongan sales, canvassing, atau telemarketing nggak akan aku tampilkan.",
        "cv_roles_hint": "<i>👇 Klik posisi untuk pilih/batal, lalu konfirmasi.</i>",
        "first_match_intro": "🎯 <b>CV kamu sudah terbaca!</b> Ini 1 lowongan yang sudah cocok:",
        "first_match_refine": "✨ <b>Mau rekomendasi yang lebih pas?</b> Cek posisi incaran di bawah lalu klik Konfirmasi. Setelah itu aku tanya lokasi kerjamu (2 tap).",
        "role_min_one": "Pilih minimal 1 posisi incaran ya 🙂",
        "all_set": "Siap! Aku cek lowongan full-time 0–2 tahun pengalaman yang cocok dengan CV kamu...",
        "saved_ack": (
            "🔖 <b>{title}</b> @ {company} sudah disimpan. "
            "Aku ingatkan 48 jam sebelum ditutup! Cek kapan saja lewat /saved."
        ),
        "already_applied_ack": "✅ <b>{title}</b> @ {company} sudah ditandai Sudah Lamar, jadi statusnya tetap.",
        "already_interviewing_ack": "✅ <b>{title}</b> @ {company} sudah di tahap Interview, jadi statusnya tetap.",
        "applied_ack": "🎉 <b>{title}</b> @ {company} ditandai Sudah Lamar! Semoga lancar ya!",
        "upload_cv_first": "Upload CV kamu dulu lewat /cv supaya bisa aku sesuaikan!",
        "tailoring_wait": "Lagi menyesuaikan poin CV & pesan untuk HR...",
        "cv_pdf_wait": "📄 Lagi bikin file CV ATS 1 halaman khusus loker ini...",
        "cv_pdf_caption": "📄 CV ATS khusus untuk <b>{title}</b> @ {company} — siap langsung dilampirkan!",
        "cv_docx_wait": "📝 Lagi bikin CV khusus loker ini dalam format Word yang bisa diedit...",
        "cv_docx_caption": "📝 CV yang bisa diedit untuk <b>{title}</b> @ {company}. Buka di Word atau Google Docs untuk disesuaikan, lalu simpan jadi PDF.",
        "template_caption": (
            "📝 <b>Template CV ATS kosong</b> (Word). Isi, hapus halaman panduannya, lalu simpan jadi PDF.\n"
            "Kirim CV yang sudah jadi ke sini, nanti aku carikan loker yang cocok."
        ),
        "searching_next_match": "🔍 Lagi nyari loker berikutnya yang paling cocok buat kamu...",
        "skip_reason_prompt": "Disembunyikan 👌 Kurang cocoknya di mana? (1 klik bantu aku belajar)",
        "skip_learned_domain": "✅ Siap — lowongan <b>{keyword}</b> nggak akan aku tampilkan lagi. Ini lowongan berikutnya:",
        "skip_thanks": "✅ Makasih masukannya! Ini lowongan berikutnya:",
        "skip_custom_prompt": "Tulis alasan singkatnya (misal: shift malam, kontrak, gaji kurang), atau ketik /batal.",
        "reminder": (
            "⏰ <b>Pengingat Deadline!</b>\n\n"
            "Lowongan tersimpan kamu <b>{title}</b> @ {company} ({deadline}).\n"
            "🔗 {link}"
        ),
        "lang_prompt": "🌐 <b>Pilih bahasa</b> untuk kartu lowongan, penyesuaian CV, dan pesan ke HR:",
        "lang_set": "✅ Bahasa diubah ke <b>Bahasa Indonesia</b>. Kartu lowongan, saran CV, dan pesan ke HR sekarang pakai Bahasa Indonesia.",
        "reset_done": (
            "🔄 <b>Feed di-reset!</b> {cleared} lowongan yang sudah dilihat/dilewati dan filter blokir sudah dibersihkan "
            "(lowongan /saved & yang sudah dilamar tetap aman).\n\n"
            "Ketik /match untuk cari lowongan baru atau /cv untuk upload CV baru."
        ),
    },
}

# Locale-independent day/month names (strftime %a/%b depends on the OS locale).
_DAYS = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "id": ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"),
}
_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "id": ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"),
}


def t(lang: Any, key: str, **kwargs: Any) -> str:
    """Look up ``key`` in the user's language (falling back to English) and format it."""
    table = STRINGS[normalize_lang(lang)]
    template = table.get(key)
    if template is None:
        template = STRINGS["en"][key]  # KeyError here means a genuinely unknown key
    return template.format(**kwargs) if kwargs else template


def short_date(dt: datetime, lang: Any = DEFAULT_LANG) -> str:
    """'Fri 05 Dec' / 'Jum 05 Des'."""
    code = normalize_lang(lang)
    return f"{_DAYS[code][dt.weekday()]} {dt.day:02d} {_MONTHS[code][dt.month - 1]}"


def greeting_for_hour(hour: int, lang: Any = DEFAULT_LANG) -> str:
    """Time-of-day greeting for a local (WIB) hour.

    English keeps the original 3 buckets; Indonesian uses the 4 natural ones
    (pagi < 11, siang < 15, sore < 18, malam).
    """
    hour %= 24
    if normalize_lang(lang) == "id":
        if hour < 11:
            key = "greet_morning"
        elif hour < 15:
            key = "greet_midday"
        elif hour < 18:
            key = "greet_afternoon"
        else:
            key = "greet_evening"
    else:
        key = "greet_morning" if hour < 12 else ("greet_afternoon" if hour < 18 else "greet_evening")
    return t(lang, key)
