const ICONS = {
  pin: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>',
  wallet: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="14" x="2" y="5" rx="2"/><line x1="2" x2="22" y1="10" y2="10"/></svg>',
  clock: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
  mail: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>',
  shieldCheck: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/></svg>',
  check: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
  spark: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>',
  external: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>',
  bookmark: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>',
  bookmarkFilled: '<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>',
  x: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
  arrowRight: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>',
  upload: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" x2="12" y1="3" y2="15"/></svg>',
  fileText: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/></svg>',
  copy: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>',
  refresh: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg>',
  lightbulb: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>',
  ban: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/></svg>',
  briefcase: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="14" x="2" y="7" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>',
  download: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>',
};

const I18N = {
  id: {
    nav_loker: "Loker",
    nav_chat: "Chat AI",
    nav_saved: "Tersimpan",
    nav_profile: "Profil",
    active_jobs: "{n} loker 0–2 thn aktif",
    need_cv_title: "Upload CV Kamu Dulu",
    need_cv_desc: "Kirim CV (PDF, DOCX, atau foto). ShareLok akan menghitung skor ATS, membaca posisi yang cocok, dan mencarikan loker terverifikasi 0–2 tahun pengalaman.",
    go_profile: "Upload CV Sekarang",
    choose_loc_first: "Pilih Lokasi Kerjamu",
    choose_loc_desc: "Pilih minimal 1 area kerja agar rekomendasi loker langsung akurat.",
    finding_match: "Mencari loker paling cocok dengan CV kamu...",
    match_pct: "{pct}% Cocok",
    verified_yoe: "{min}–{max} thn pengalaman",
    why_match: "Kenapa cocok dengan CV kamu",
    btn_apply: "Buka Portal Lowongan",
    bar_portal: "Portal",
    btn_tailor: "Siapkan CV & Lamaran",
    btn_tailor_short: "Paket Lamaran",
    btn_save: "Simpan",
    btn_saved_done: "Disimpan",
    btn_skip: "Lewati",
    btn_next: "Lanjut",
    btn_next_full: "Loker Berikutnya",
    btn_pdf: "Download CV ATS (PDF)",
    caught_up_title: "Semua Loker Sudah Dicek",
    caught_up_desc: "Belum ada loker baru yang cocok untuk preferensimu saat ini. Coba ubah lokasi di Profil, tanya Chat AI, atau reset feed.",
    chat_welcome: "Halo! Aku ShareLok, asisten karier AI kamu. Tanya soal loker terakhir, minta review CV, atau cari loker spesifik (mis. \"cariin loker HR di Solo/Jogja\").",
    chat_placeholder: "Tanya loker, review CV, atau latihan interview...",
    chat_send: "Kirim",
    chat_chips: [
      "Cariin loker HR di Solo/Jogja",
      "Review CV aku dong",
      "Latihan interview buat loker tadi",
      "Loker tadi WFO & syarat IPK berapa?",
    ],
    saved_empty_title: "Belum Ada Lowongan Tersimpan",
    saved_empty_desc: "Tap tombol Simpan di kartu loker untuk memantau lamaranmu di sini.",
    status_saved: "Disimpan",
    status_applied: "Sudah Lamar",
    status_interviewing: "Interview",
    upload_title: "Upload / Perbarui CV (PDF, DOCX, Foto)",
    upload_hint: "Maksimal 5 MB · Bisa baca CV Canva atau foto HP",
    uploading: "Membaca CV & menghitung skor ATS...",
    ats_title: "Skor Kesiapan CV ATS",
    copy_score: "Bagikan / Salin Skor CV",
    roles_title: "Posisi Incaran",
    add_role_ph: "Tambah posisi lain (mis. HR Generalist)",
    add_btn: "Tambah",
    loc_title: "Lokasi Kerja Incaran",
    deal_title: "Filter Blokir (Dealbreaker)",
    nosales_btn: "Tanpa Sales / Canvassing",
    start_hunting: "Cari Loker Sekarang",
    reset_btn: "Reset Feed Loker",
    tailor_title: "Paket Lamaran Siap Kirim",
    copy_dm: "Salin Pesan HR",
    copy_email: "Salin Email",
    open_email: "Buka Aplikasi Email",
    skip_title: "Kurang cocoknya di mana?",
    skip_domain: "Beda bidang (blokir posisi sejenis)",
    skip_senior: "Terlalu senior",
    skip_location: "Lokasi kejauhan",
    copied: "Disalin ke clipboard!",
    saved_toast: "Lowongan disimpan!",
    cv_parsed_toast: "CV berhasil dibaca!",
    reset_done: "Feed di-reset ({n} lowongan dibersihkan).",
    ats_short: "ATS {s}/100",
  },
  en: {
    nav_loker: "Matches",
    nav_chat: "AI Chat",
    nav_saved: "Saved",
    nav_profile: "Profile",
    active_jobs: "{n} active 0–2 YOE jobs",
    need_cv_title: "Upload Your CV First",
    need_cv_desc: "Drop a PDF, DOCX, or photo CV. ShareLok scores your ATS readiness, infers target roles, and finds verified 0–2 YOE full-time matches.",
    go_profile: "Upload CV Now",
    choose_loc_first: "Pick Your Target Locations",
    choose_loc_desc: "Select at least 1 area to unlock tailored job cards.",
    finding_match: "Finding your best CV-aligned match...",
    match_pct: "{pct}% Fit",
    verified_yoe: "{min}–{max} YOE full-time",
    why_match: "Why this fits your CV",
    btn_apply: "Open Job Portal",
    bar_portal: "Portal",
    btn_tailor: "Prepare CV & Apply",
    btn_tailor_short: "Tailoring Kit",
    btn_save: "Save",
    btn_saved_done: "Saved",
    btn_skip: "Skip",
    btn_next: "Next",
    btn_next_full: "Next Match",
    btn_pdf: "Download Tailored CV (PDF)",
    caught_up_title: "You're All Caught Up",
    caught_up_desc: "No unseen matching roles right now. Try adjusting locations in Profile, asking AI Chat, or resetting your feed.",
    chat_welcome: "Hey! I'm ShareLok, your AI career agent. Ask about the latest job card, request a CV review, or search naturally (e.g. \"HR roles in Solo/Jogja\").",
    chat_placeholder: "Search jobs, review CV, or practice interview...",
    chat_send: "Send",
    chat_chips: [
      "Find HR roles in Solo/Jogja",
      "Review my CV",
      "Mock interview for last job",
      "Is the last role WFO or hybrid?",
    ],
    saved_empty_title: "No Saved Applications Yet",
    saved_empty_desc: "Tap Save on any match card to track your application pipeline here.",
    status_saved: "Saved",
    status_applied: "Applied",
    status_interviewing: "Interviewing",
    upload_title: "Upload / Update CV (PDF, DOCX, Photo)",
    upload_hint: "Max 5 MB · Supports Canva PDFs & phone photos",
    uploading: "Reading CV & calculating ATS score...",
    ats_title: "ATS CV Readiness Score",
    copy_score: "Share / Copy CV Score",
    roles_title: "Target Roles",
    add_role_ph: "Add custom role (e.g. Process Engineer)",
    add_btn: "Add",
    loc_title: "Target Locations",
    deal_title: "Blocked Roles / Dealbreakers",
    nosales_btn: "No Sales / Canvassing",
    start_hunting: "Start Finding Matches",
    reset_btn: "Reset Job Feed",
    tailor_title: "Ready-to-Send Application Kit",
    copy_dm: "Copy HR DM",
    copy_email: "Copy Email",
    open_email: "Open Email App",
    skip_title: "What felt off?",
    skip_domain: "Wrong field (block similar roles)",
    skip_senior: "Too senior",
    skip_location: "Location too far",
    copied: "Copied to clipboard!",
    saved_toast: "Saved to pipeline!",
    cv_parsed_toast: "CV parsed successfully!",
    reset_done: "Feed reset ({n} cleared).",
    ats_short: "ATS {s}/100",
  },
};

const LOCATIONS = [
  { key: "Jabodetabek", id: "Jabodetabek", en: "Jabodetabek" },
  { key: "Solo/Jogja", id: "Solo / Jogja", en: "Solo / Jogja" },
  { key: "Indonesia", id: "Seluruh Indonesia", en: "All Indonesia" },
  { key: "Remote", id: "Remote", en: "Remote" },
  { key: "SEA", id: "SG / MY / SEA", en: "SG / MY / SEA" },
];

const SALES_KW = ["sales", "canvassing", "telemarketing", "direct sales", "field sales", "door to door"];

const state = {
  tab: "loker",
  user: null,
  cv: null,
  atsScore: null,
  activeJobsCount: 0,
  savedCount: 0,
  currentJob: null,
  savedItems: [],
  chatHistory: [],
  loadingMatch: false,
  uploadingCv: false,
  chatBusy: false,
};

const $ = (sel) => document.querySelector(sel);

function lang() {
  return state.user?.language === "en" ? "en" : "id";
}

function tr(key, vars = {}) {
  let txt = I18N[lang()][key] ?? I18N.id[key] ?? key;
  for (const [k, v] of Object.entries(vars)) {
    txt = txt.replaceAll(`{${k}}`, String(v));
  }
  return txt;
}

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function companyInitials(name) {
  const words = String(name || "SL")
    .replace(/[^A-Za-z0-9\s]/g, " ")
    .trim()
    .split(/\s+/)
    .filter((w) => w && !["PT", "CV", "UD", "TBK", "PERSERO", "INC", "LTD"].includes(w.toUpperCase()));
  if (!words.length) return "SL";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0]}${words[1][0]}`.toUpperCase();
}

function findJobUrl(jobId) {
  if (state.currentJob && state.currentJob.id === jobId && state.currentJob.apply_url) {
    return state.currentJob.apply_url;
  }
  const found = (state.savedItems || []).find((j) => j.id === jobId);
  return found?.apply_url || "";
}

let toastTimer = null;
function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2400);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Error ${res.status}`);
  }
  return data;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(tr("copied"));
  } catch {
    showToast("Salin manual teks di atas.");
  }
}

function openSheet(title, htmlContent) {
  $("#sheet-title").textContent = title;
  $("#sheet-body").innerHTML = htmlContent;
  $("#sheet-backdrop").classList.remove("hidden");
}

function closeSheet() {
  $("#sheet-backdrop").classList.add("hidden");
}

function updateChrome() {
  const cur = lang();
  document.documentElement.lang = cur;
  $("#lang-toggle").innerHTML = `
    <span class="lang-opt ${cur === "id" ? "active" : ""}">ID</span>
    <span class="lang-sep">/</span>
    <span class="lang-opt ${cur === "en" ? "active" : ""}">EN</span>`;
  $("#active-jobs-pill").textContent = tr("active_jobs", { n: state.activeJobsCount });
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = tr(el.dataset.i18n);
  });
  const badge = $("#saved-badge");
  if (state.savedCount > 0) {
    badge.textContent = String(state.savedCount);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
  $("#chat-input").placeholder = tr("chat_placeholder");
  const sendLabel = $("#chat-send-btn .send-label");
  if (sendLabel) sendLabel.textContent = tr("chat_send");
}

function setTab(tabName) {
  state.tab = tabName;
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  $(`#tab-${tabName}`).classList.add("active");
  document.querySelectorAll(".nav-item").forEach((n) => {
    n.classList.toggle("active", n.dataset.tab === tabName);
  });
  if (tabName === "saved") loadSaved();
  if (tabName === "chat") loadChat();
  renderAll();
}

function renderLoker() {
  const root = $("#tab-loker");
  if (!state.cv) {
    root.innerHTML = `
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.fileText}</div>
        <h2 class="empty-title">${esc(tr("need_cv_title"))}</h2>
        <p class="empty-desc">${esc(tr("need_cv_desc"))}</p>
        <button class="btn btn-primary" id="cta-go-profile">${ICONS.upload} ${esc(tr("go_profile"))}</button>
      </div>`;
    $("#cta-go-profile").onclick = () => setTab("profile");
    return;
  }

  if (!state.user?.target_locations?.length) {
    root.innerHTML = `
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.pin}</div>
        <h2 class="empty-title">${esc(tr("choose_loc_first"))}</h2>
        <p class="empty-desc">${esc(tr("choose_loc_desc"))}</p>
        <div class="chip-group" id="quick-loc-chips">
          ${LOCATIONS.map((l) => `<button class="chip" data-loc="${esc(l.key)}">${esc(l[lang()])}</button>`).join("")}
        </div>
      </div>`;
    root.querySelectorAll("[data-loc]").forEach((btn) => {
      btn.onclick = async () => {
        await updatePrefs({ target_locations: [btn.dataset.loc] });
        await fetchNextMatch();
      };
    });
    return;
  }

  if (state.loadingMatch) {
    root.innerHTML = `
      <div class="card">
        <div class="skeleton" style="width:45%"></div>
        <div class="skeleton" style="width:85%;height:26px"></div>
        <div class="skeleton" style="width:65%"></div>
        <div class="skeleton" style="width:100%;height:76px"></div>
        <p class="small-muted" style="text-align:center;margin:6px 0 0">${esc(tr("finding_match"))}</p>
      </div>`;
    return;
  }

  const locSummary = (state.user?.target_locations || []).join(", ");
  const atsBadge = state.atsScore
    ? `<button type="button" class="context-ats" id="ctx-ats-btn">${esc(tr("ats_short", { s: state.atsScore.score }))}</button>`
    : "";
  const contextBar = `
    <div class="feed-context-bar">
      <button type="button" class="context-pill" id="ctx-loc-btn">${ICONS.pin} ${esc(locSummary)}</button>
      ${atsBadge}
    </div>`;

  const job = state.currentJob;
  if (!job) {
    root.innerHTML = `
      ${contextBar}
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.briefcase}</div>
        <h3 class="empty-title">${esc(tr("caught_up_title"))}</h3>
        <p class="empty-desc">${esc(tr("caught_up_desc"))}</p>
        <div class="action-grid">
          <button class="btn btn-soft" id="btn-to-profile">${esc(tr("nav_profile"))}</button>
          <button class="btn btn-primary" id="btn-retry-match">${esc(tr("btn_next_full"))} ${ICONS.arrowRight}</button>
        </div>
      </div>`;
    $("#ctx-loc-btn").onclick = () => setTab("profile");
    if ($("#ctx-ats-btn")) $("#ctx-ats-btn").onclick = () => setTab("profile");
    $("#btn-to-profile").onclick = () => setTab("profile");
    $("#btn-retry-match").onclick = () => fetchNextMatch();
    return;
  }

  const reasonsHtml = job.fit_reasons?.length
    ? `<div class="reasons-box">
        <div class="reasons-title">${esc(tr("why_match"))}</div>
        <ul class="reasons-list">
          ${job.fit_reasons.slice(0, 3).map((r) => `<li><span class="check-ic">${ICONS.check}</span><span>${esc(r)}</span></li>`).join("")}
        </ul>
      </div>`
    : "";

  const isSaved = job.status === "saved" || job.status === "applied" || job.status === "interviewing";

  root.innerHTML = `
    ${contextBar}
    <div class="card">
      <div class="job-head">
        <div class="company-monogram">${esc(companyInitials(job.company))}</div>
        <div class="job-head-main">
          <div class="job-head-top">
            <h2 class="job-title">${esc(job.title)}</h2>
            ${job.score_pct != null ? `<span class="match-badge">${esc(tr("match_pct", { pct: job.score_pct }))}</span>` : ""}
          </div>
          <div class="job-company">${esc(job.company)}${job.company_summary ? ` · ${esc(job.company_summary)}` : ""}</div>
        </div>
      </div>

      <div class="meta-pills">
        <span class="meta-pill">${ICONS.pin} ${esc(job.location)}</span>
        <span class="meta-pill">${ICONS.shieldCheck} ${esc(tr("verified_yoe", { min: job.min_yoe, max: job.max_yoe }))}</span>
        ${job.salary_text ? `<span class="meta-pill">${ICONS.wallet} ${esc(job.salary_text)}</span>` : ""}
        ${job.freshness_badge ? `<span class="meta-pill fresh">${esc(job.freshness_badge)}</span>` : ""}
        ${job.deadline_text ? `<span class="meta-pill">${ICONS.clock} ${esc(job.deadline_text)}</span>` : ""}
        ${job.hr_email ? `<span class="meta-pill">${ICONS.mail} ${esc(job.hr_email)}</span>` : ""}
      </div>

      ${reasonsHtml}

      <button type="button" class="btn btn-primary" id="btn-tailor">${ICONS.spark} ${esc(tr("btn_tailor"))}</button>

      <div class="secondary-bar">
        <a class="btn-bar" href="${esc(job.apply_url)}" target="_blank" rel="noopener">
          ${ICONS.external}
          <span>${esc(tr("bar_portal"))}</span>
        </a>
        <button type="button" class="btn-bar ${isSaved ? "is-saved" : ""}" id="btn-save">
          ${isSaved ? ICONS.bookmarkFilled : ICONS.bookmark}
          <span>${esc(isSaved ? tr("btn_saved_done") : tr("btn_save"))}</span>
        </button>
        <button type="button" class="btn-bar is-muted" id="btn-skip">
          ${ICONS.x}
          <span>${esc(tr("btn_skip"))}</span>
        </button>
        <button type="button" class="btn-bar" id="btn-next">
          ${ICONS.arrowRight}
          <span>${esc(tr("btn_next"))}</span>
        </button>
      </div>
    </div>`;

  $("#ctx-loc-btn").onclick = () => setTab("profile");
  if ($("#ctx-ats-btn")) $("#ctx-ats-btn").onclick = () => setTab("profile");
  $("#btn-tailor").onclick = () => openTailoringSheet(job.id);
  $("#btn-save").onclick = () => actOnJob(job.id, "save");
  $("#btn-skip").onclick = () => openSkipSheet(job.id);
  $("#btn-next").onclick = () => fetchNextMatch();
}

function renderProfile() {
  const root = $("#tab-profile");
  const u = state.user || {};
  const cv = state.cv;
  const ats = state.atsScore;
  const selectedLocs = new Set(u.target_locations || []);
  const hasSalesBlock = (u.negative_keywords || []).some((k) => k.toLowerCase().includes("sales"));

  let atsHtml = "";
  if (cv && ats) {
    const r = 32;
    const circ = 2 * Math.PI * r;
    const offset = circ * (1 - Math.max(0, Math.min(100, ats.score)) / 100);
    const pillarsHtml = (ats.pillars || []).length
      ? `<div class="pillar-list">
          ${ats.pillars
            .map((p) => {
              const pct = Math.max(0, Math.min(100, Math.round((p.points / (p.max || 25)) * 100)));
              return `
              <div class="pillar-row">
                <div class="pillar-meta">
                  <span class="pillar-label">${esc(p.label)}</span>
                  <span class="pillar-val">${esc(p.points)}/${esc(p.max)}</span>
                </div>
                <div class="pillar-track"><div class="pillar-fill" style="width:${pct}%"></div></div>
              </div>`;
            })
            .join("")}
        </div>`
      : "";

    atsHtml = `
      <div class="card">
        <div class="score-header">
          <div class="ats-ring-wrap">
            <svg class="ats-ring-svg" width="78" height="78" viewBox="0 0 78 78">
              <circle cx="39" cy="39" r="${r}" fill="none" stroke="var(--surface-subtle)" stroke-width="6.5"></circle>
              <circle cx="39" cy="39" r="${r}" fill="none" stroke="var(--accent)" stroke-width="6.5" stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}" class="ats-ring-prog"></circle>
            </svg>
            <div class="ats-ring-center">
              <span class="score-num">${esc(ats.score)}</span>
              <span class="score-grade">Grade ${esc(ats.grade)}</span>
            </div>
          </div>
          <div style="min-width:0;flex:1">
            <div class="small-muted">${esc(tr("ats_title"))}</div>
            <h3 style="margin:2px 0 4px;font-size:16.5px;font-weight:800">${esc(ats.label)}</h3>
            <div class="small-muted">${esc(cv.degree || "")}${cv.major ? ` · ${esc(cv.major)}` : ""}${cv.gpa ? ` · IPK ${esc(cv.gpa)}` : ""}</div>
          </div>
        </div>
        ${pillarsHtml}
        ${ats.strengths?.length ? `<ul class="insight-list">${ats.strengths.map((s) => `<li><span class="ic-good">${ICONS.check}</span><span>${esc(s)}</span></li>`).join("")}</ul>` : ""}
        ${ats.tips?.length ? `<ul class="insight-list tips">${ats.tips.map((tip) => `<li><span class="ic-tip">${ICONS.lightbulb}</span><span>${esc(tip)}</span></li>`).join("")}</ul>` : ""}
        <button class="btn btn-soft" style="width:100%" id="btn-copy-score">${ICONS.copy} ${esc(tr("copy_score"))}</button>
      </div>`;
  }

  const rolesHtml = cv
    ? `<div class="card">
        <div class="section-head">${ICONS.briefcase} <span>${esc(tr("roles_title"))}</span></div>
        <div class="chip-group">
          ${(cv.role_options || [])
            .map((r) => {
              const on = (cv.inferred_roles || []).some((x) => x.toLowerCase() === r.toLowerCase());
              return `<button class="chip ${on ? "selected" : ""}" data-role="${esc(r)}">${on ? ICONS.check : ""} ${esc(r)}</button>`;
            })
            .join("")}
        </div>
        <div class="input-row">
          <input id="custom-role-input" type="text" placeholder="${esc(tr("add_role_ph"))}" />
          <button class="btn btn-soft" id="btn-add-role">${esc(tr("add_btn"))}</button>
        </div>
      </div>`
    : "";

  const negChips = (u.negative_keywords || [])
    .map((kw) => `<button class="chip chip-danger" data-rm-kw="${esc(kw)}">${esc(kw)} ${ICONS.x}</button>`)
    .join("");

  root.innerHTML = `
    <div class="card">
      <div class="section-head">${ICONS.fileText} <span>${esc(tr("upload_title"))}</span></div>
      <p class="small-muted" style="margin:4px 0 12px">${esc(tr("upload_hint"))}</p>
      <label class="dropzone" for="cv-file-input">
        <div class="dropzone-icon">${state.uploadingCv ? ICONS.clock : ICONS.upload}</div>
        <div style="font-weight:700;font-size:13.5px">${esc(state.uploadingCv ? tr("uploading") : cv ? `${cv.filename} (Klik untuk ganti)` : tr("go_profile"))}</div>
        <input id="cv-file-input" type="file" accept=".pdf,.docx,.jpg,.jpeg,.png" ${state.uploadingCv ? "disabled" : ""} />
      </label>
    </div>
    ${atsHtml}
    ${rolesHtml}
    <div class="card">
      <div class="section-head">${ICONS.pin} <span>${esc(tr("loc_title"))}</span></div>
      <div class="chip-group">
        ${LOCATIONS.map((l) => `<button class="chip ${selectedLocs.has(l.key) ? "selected" : ""}" data-pref-loc="${esc(l.key)}">${selectedLocs.has(l.key) ? ICONS.check : ""} ${esc(l[lang()])}</button>`).join("")}
      </div>
    </div>
    <div class="card">
      <div class="section-head">${ICONS.ban} <span>${esc(tr("deal_title"))}</span></div>
      <div class="chip-group">
        <button class="chip ${hasSalesBlock ? "selected" : ""}" id="btn-toggle-nosales">${hasSalesBlock ? ICONS.check : ""} ${esc(tr("nosales_btn"))}</button>
        ${negChips}
      </div>
    </div>
    ${cv ? `<button class="btn btn-primary" style="margin-bottom:10px" id="btn-start-hunting">${ICONS.spark} ${esc(tr("start_hunting"))}</button>` : ""}
    <button class="btn btn-outline" style="width:100%" id="btn-reset-feed">${ICONS.refresh} ${esc(tr("reset_btn"))}</button>
  `;

  $("#cv-file-input").onchange = (e) => {
    const f = e.target.files?.[0];
    if (f) uploadCvFile(f);
  };
  if ($("#btn-copy-score")) {
    $("#btn-copy-score").onclick = () => copyText(ats.share_text);
  }
  root.querySelectorAll("[data-role]").forEach((btn) => {
    btn.onclick = async () => {
      const role = btn.dataset.role;
      let cur = [...(cv.inferred_roles || [])];
      const idx = cur.findIndex((x) => x.toLowerCase() === role.toLowerCase());
      if (idx >= 0) {
        if (cur.length <= 1) return showToast("Minimal pilih 1 posisi.");
        cur.splice(idx, 1);
      } else {
        cur.push(role);
      }
      await updatePrefs({ inferred_roles: cur });
    };
  });
  if ($("#btn-add-role")) {
    $("#btn-add-role").onclick = async () => {
      const val = $("#custom-role-input").value.trim();
      if (!val) return;
      const cur = [...new Set([...(cv.inferred_roles || []), val])].slice(0, 5);
      await updatePrefs({ inferred_roles: cur });
    };
  }
  root.querySelectorAll("[data-pref-loc]").forEach((btn) => {
    btn.onclick = async () => {
      const loc = btn.dataset.prefLoc;
      const cur = new Set(u.target_locations || []);
      if (cur.has(loc)) {
        if (cur.size <= 1) return showToast("Minimal pilih 1 lokasi.");
        cur.delete(loc);
      } else {
        cur.add(loc);
      }
      state.currentJob = null;
      await updatePrefs({ target_locations: [...cur] });
    };
  });
  $("#btn-toggle-nosales").onclick = async () => {
    const cur = new Set((u.negative_keywords || []).map((x) => x.toLowerCase()));
    if (hasSalesBlock) {
      SALES_KW.forEach((k) => cur.delete(k));
    } else {
      SALES_KW.forEach((k) => cur.add(k));
    }
    state.currentJob = null;
    await updatePrefs({ negative_keywords: [...cur] });
  };
  root.querySelectorAll("[data-rm-kw]").forEach((btn) => {
    btn.onclick = async () => {
      const target = btn.dataset.rmKw.toLowerCase();
      const next = (u.negative_keywords || []).filter((k) => k.toLowerCase() !== target);
      await updatePrefs({ negative_keywords: next });
    };
  });
  if ($("#btn-start-hunting")) {
    $("#btn-start-hunting").onclick = async () => {
      setTab("loker");
      if (!state.currentJob) await fetchNextMatch();
    };
  }
  $("#btn-reset-feed").onclick = async () => {
    const res = await api("/api/web/reset", { method: "POST" });
    state.user = res.user;
    state.currentJob = null;
    showToast(tr("reset_done", { n: res.cleared }));
    renderAll();
  };
}

function renderSaved() {
  const root = $("#tab-saved");
  if (!state.savedItems.length) {
    root.innerHTML = `
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.bookmark}</div>
        <h3 class="empty-title">${esc(tr("saved_empty_title"))}</h3>
        <p class="empty-desc">${esc(tr("saved_empty_desc"))}</p>
      </div>`;
    return;
  }

  root.innerHTML = state.savedItems
    .map((job) => {
      const st = job.status || "saved";
      return `
      <div class="card">
        <div class="saved-head">
          <div class="company-monogram">${esc(companyInitials(job.company))}</div>
          <div style="flex:1;min-width:0">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px">
              <div style="font-weight:800;font-size:15.5px;line-height:1.3">${esc(job.title)}</div>
              <span class="status-badge ${esc(st)}">${esc(tr(`status_${st}`))}</span>
            </div>
            <div class="small-muted" style="margin-top:3px">${esc(job.company)} · ${esc(job.location)}</div>
          </div>
        </div>
        <div class="chip-group" style="margin:12px 0">
          <button class="chip ${st === "saved" ? "selected" : ""}" data-status="saved" data-jid="${job.id}">${esc(tr("status_saved"))}</button>
          <button class="chip ${st === "applied" ? "selected" : ""}" data-status="applied" data-jid="${job.id}">${esc(tr("status_applied"))}</button>
          <button class="chip ${st === "interviewing" ? "selected" : ""}" data-status="interviewing" data-jid="${job.id}">${esc(tr("status_interviewing"))}</button>
        </div>
        <div class="action-grid" style="margin-top:0">
          <a class="btn btn-outline" href="${esc(job.apply_url)}" target="_blank" rel="noopener">${ICONS.external} ${esc(tr("bar_portal"))}</a>
          <button class="btn btn-primary" data-tailor-id="${job.id}">${ICONS.spark} ${esc(tr("btn_tailor_short"))}</button>
        </div>
      </div>`;
    })
    .join("");

  root.querySelectorAll("[data-status]").forEach((btn) => {
    btn.onclick = async () => {
      await actOnJob(Number(btn.dataset.jid), btn.dataset.status, false);
      await loadSaved();
    };
  });
  root.querySelectorAll("[data-tailor-id]").forEach((btn) => {
    btn.onclick = () => openTailoringSheet(Number(btn.dataset.tailorId));
  });
}

function renderChat() {
  const box = $("#chat-messages");
  const chipsBox = $("#chat-chips");
  const msgs = state.chatHistory.length
    ? state.chatHistory
    : [{ role: "assistant", content: tr("chat_welcome") }];

  const typingHtml = state.chatBusy
    ? `<div class="bubble bubble-bot typing-bubble" aria-label="Mengetik"><span class="typing-dots"><span></span><span></span><span></span></span></div>`
    : "";

  box.innerHTML =
    msgs
      .map((m) => `<div class="bubble ${m.role === "user" ? "bubble-user" : "bubble-bot"}">${esc(m.content)}</div>`)
      .join("") + typingHtml;

  chipsBox.innerHTML = (I18N[lang()].chat_chips || [])
    .map((c) => `<button type="button" class="chat-chip">${esc(c)}</button>`)
    .join("");
  chipsBox.querySelectorAll(".chat-chip").forEach((btn) => {
    btn.onclick = () => sendChatMessage(btn.textContent);
  });

  box.scrollTop = box.scrollHeight;
}

function renderAll() {
  updateChrome();
  renderLoker();
  renderProfile();
  renderSaved();
  renderChat();
}

async function fetchNextMatch() {
  state.loadingMatch = true;
  renderLoker();
  try {
    const res = await api("/api/web/match/next", { method: "POST" });
    state.currentJob = res.job || null;
  } catch (err) {
    showToast(err.message);
  } finally {
    state.loadingMatch = false;
    renderAll();
  }
}

async function actOnJob(jobId, action, reloadOnDismiss = true, reason = null) {
  try {
    const res = await api(`/api/web/matches/${jobId}/action`, {
      method: "POST",
      body: JSON.stringify({ action, reason }),
    });
    state.user = res.user;
    state.savedCount = res.saved_count;
    if (action === "save") {
      if (state.currentJob?.id === jobId) state.currentJob.status = "saved";
      showToast(tr("saved_toast"));
      renderAll();
    } else if (action === "dismiss" && reloadOnDismiss) {
      if (res.learned_keyword) showToast(`Blokir: ${res.learned_keyword}`);
      await fetchNextMatch();
    }
  } catch (err) {
    showToast(err.message);
  }
}

function openSkipSheet(jobId) {
  openSheet(
    tr("skip_title"),
    `<div class="action-grid" style="margin-top:0">
      <button class="btn btn-outline btn-full" id="sk-domain">${esc(tr("skip_domain"))}</button>
      <button class="btn btn-outline btn-full" id="sk-senior">${esc(tr("skip_senior"))}</button>
      <button class="btn btn-outline btn-full" id="sk-loc">${esc(tr("skip_location"))}</button>
    </div>`
  );
  $("#sk-domain").onclick = () => { closeSheet(); actOnJob(jobId, "dismiss", true, "domain"); };
  $("#sk-senior").onclick = () => { closeSheet(); actOnJob(jobId, "dismiss", true, "senior"); };
  $("#sk-loc").onclick = () => { closeSheet(); actOnJob(jobId, "dismiss", true, "location"); };
}

async function openTailoringSheet(jobId) {
  openSheet(tr("tailor_title"), `<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton" style="height:84px"></div>`);
  try {
    const data = await api(`/api/web/matches/${jobId}/tailor`);
    const mailtoHref = data.hr_email
      ? `mailto:${encodeURIComponent(data.hr_email)}?subject=${encodeURIComponent(data.email_subject || "")}&body=${encodeURIComponent(data.email_body || "")}`
      : "";
    const applyUrl = findJobUrl(jobId);
    openSheet(
      `${data.job_title} @ ${data.company}`,
      `
      <a class="btn btn-primary" style="margin-bottom:8px" href="/api/web/matches/${jobId}/cv.pdf" target="_blank">${ICONS.download} ${esc(tr("btn_pdf"))}</a>
      ${applyUrl ? `<a class="btn btn-outline" style="width:100%;margin-bottom:10px" href="${esc(applyUrl)}" target="_blank" rel="noopener">${ICONS.external} ${esc(tr("btn_apply"))}</a>` : ""}
      <span class="sheet-section-title">1. ATS Keywords</span>
      <div class="chip-group" style="margin-top:0;margin-bottom:8px">${(data.ats_keywords || []).map((k) => `<span class="meta-pill">${esc(k)}</span>`).join("")}</div>
      <span class="sheet-section-title">2. CV Bullet Suggestions</span>
      <ul class="reasons-list" style="margin-bottom:10px">${(data.bullet_rewrites || []).map((b) => `<li><span class="check-ic">${ICONS.check}</span><span>${esc(b)}</span></li>`).join("")}</ul>
      <span class="sheet-section-title">3. Recruiter / HR DM</span>
      <div class="copy-box" id="dm-box">${esc(data.recruiter_dm)}</div>
      <button class="btn btn-soft" style="width:100%;margin-bottom:8px" id="btn-copy-dm">${ICONS.copy} ${esc(tr("copy_dm"))}</button>
      <span class="sheet-section-title">4. Email Lamaran</span>
      ${data.hr_email ? `<div class="small-muted" style="margin-top:4px">To: <strong>${esc(data.hr_email)}</strong></div>` : ""}
      <div class="small-muted" style="margin-top:2px">Subject: <strong>${esc(data.email_subject)}</strong></div>
      <div class="copy-box">${esc(data.email_body)}</div>
      <div class="action-grid">
        <button class="btn btn-soft ${mailtoHref ? "" : "btn-full"}" id="btn-copy-email">${ICONS.copy} ${esc(tr("copy_email"))}</button>
        ${mailtoHref ? `<a class="btn btn-dark" href="${mailtoHref}">${ICONS.mail} ${esc(tr("open_email"))}</a>` : ""}
      </div>`
    );
    $("#btn-copy-dm").onclick = () => copyText(data.recruiter_dm);
    $("#btn-copy-email").onclick = () => copyText(`Subject: ${data.email_subject}\n\n${data.email_body}`);
  } catch (err) {
    closeSheet();
    showToast(err.message);
  }
}

async function uploadCvFile(file) {
  state.uploadingCv = true;
  renderProfile();
  try {
    const buf = await file.arrayBuffer();
    const res = await fetch("/api/web/cv", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-Filename": encodeURIComponent(file.name || "cv.pdf") },
      body: buf,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Upload gagal");
    state.user = data.user;
    state.cv = data.cv;
    state.atsScore = data.ats_score;
    state.currentJob = null;
    showToast(tr("cv_parsed_toast"));
  } catch (err) {
    showToast(err.message);
  } finally {
    state.uploadingCv = false;
    renderAll();
  }
}

async function updatePrefs(patch) {
  try {
    const res = await api("/api/web/preferences", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    state.user = res.user;
    state.cv = res.cv;
    state.atsScore = res.ats_score;
    renderAll();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadSaved() {
  try {
    const res = await api("/api/web/saved");
    state.savedItems = res.items || [];
    state.savedCount = res.saved_count || 0;
    renderAll();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadChat() {
  try {
    const res = await api("/api/web/chat");
    state.chatHistory = res.history || [];
    renderChat();
  } catch {}
}

async function sendChatMessage(text) {
  const clean = (text || "").trim();
  if (!clean || state.chatBusy) return;
  $("#chat-input").value = "";
  state.chatHistory = [...state.chatHistory, { role: "user", content: clean }];
  state.chatBusy = true;
  renderChat();
  try {
    const res = await api("/api/web/chat", {
      method: "POST",
      body: JSON.stringify({ message: clean }),
    });
    state.chatHistory = res.history || state.chatHistory;
    if (res.user) state.user = res.user;
    const me = await api("/api/web/me");
    state.currentJob = me.last_job || state.currentJob;
    state.savedCount = me.saved_count ?? state.savedCount;
  } catch (err) {
    state.chatHistory = [...state.chatHistory, { role: "assistant", content: err.message }];
  } finally {
    state.chatBusy = false;
    renderAll();
  }
}

async function boot() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => setTab(btn.dataset.tab);
  });
  $("#sheet-close").onclick = closeSheet;
  $("#sheet-backdrop").onclick = (e) => {
    if (e.target === $("#sheet-backdrop")) closeSheet();
  };
  $("#lang-toggle").onclick = () => updatePrefs({ language: lang() === "id" ? "en" : "id" });
  $("#chat-form").onsubmit = (e) => {
    e.preventDefault();
    sendChatMessage($("#chat-input").value);
  };

  try {
    const me = await api("/api/web/me");
    state.user = me.user;
    state.cv = me.cv;
    state.atsScore = me.ats_score;
    state.savedCount = me.saved_count || 0;
    state.activeJobsCount = me.active_jobs_count || 0;
    state.currentJob = me.last_job || null;
    if (!state.cv) {
      setTab("profile");
    } else {
      renderAll();
      if (!state.currentJob && state.user?.target_locations?.length) {
        fetchNextMatch();
      }
    }
  } catch (err) {
    showToast(err.message);
  }
}

boot();
