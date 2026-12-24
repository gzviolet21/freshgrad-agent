const ICONS = {
  fileText: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/></svg>',
  pin: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>',
  wallet: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="14" x="2" y="5" rx="2"/><line x1="2" x2="22" y1="10" y2="10"/></svg>',
  clock: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
  calendar: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="4" rx="2"/><line x1="16" x2="16" y1="2" y2="6"/><line x1="8" x2="8" y1="2" y2="6"/><line x1="3" x2="21" y1="10" y2="10"/></svg>',
  mail: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg>',
  laptop: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 16V7a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9m16 0H4m16 0 1.28 2.55a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45L4 16"/></svg>',
  building: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="16" height="20" x="4" y="2" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01"/><path d="M16 6h.01"/><path d="M12 6h.01"/><path d="M12 10h.01"/><path d="M12 14h.01"/><path d="M16 10h.01"/><path d="M16 14h.01"/><path d="M8 10h.01"/><path d="M8 14h.01"/></svg>',
  shieldCheck: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/></svg>',
  check: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
  search: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>',
  external: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>',
  bookmark: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>',
  bookmarkFilled: '<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"/></svg>',
  x: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
  arrowRight: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>',
  trash: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>',
  undo: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/></svg>',
  upload: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" x2="12" y1="3" y2="15"/></svg>',
  fileText: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/></svg>',
  copy: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>',
  refresh: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg>',
  lightbulb: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>',
  ban: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/></svg>',
  briefcase: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="20" height="14" x="2" y="7" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>',
  download: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>',
  chevronDown: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
};

const I18N = {
  id: {
    nav_loker: "Loker",
    nav_chat: "Chat AI",
    nav_saved: "Tersimpan",
    nav_profile: "Profil",
    screen_titles: {
      loker: "Loker — ShareLok",
      chat: "Chat AI — ShareLok",
      saved: "Tersimpan — ShareLok",
      profile: "Profil & CV — ShareLok",
    },
    tagline: "Teman cari kerja fresh grad",
    need_cv_title: "Upload CV Kamu Dulu",
    need_cv_desc: "Kirim CV (PDF, DOCX, atau foto). ShareLok akan menghitung skor ATS, membaca posisi yang cocok, dan mencarikan loker terverifikasi 0–2 tahun pengalaman.",
    go_profile: "Upload CV Sekarang",
    sample_match_label: "Contoh kartu loker dari database live",
    choose_loc_first: "Pilih Lokasi Kerjamu",
    choose_loc_desc: "Pilih minimal 1 area kerja agar rekomendasi loker langsung akurat.",
    refine_loc_title: "Biar makin pas, kamu mau kerja di mana?",
    preview_loc_label: "Seluruh Indonesia + Remote",
    finding_match: "Menyiapkan kartu loker paling cocok...",
    match_pct: "{pct}% Cocok",
    verified_yoe: "{min}–{max} thn pengalaman",
    yoe_short: "{min}–{max} thn",
    salary_short: "Gaji ?",
    why_match: "Kenapa cocok dengan CV kamu",
    salary_missing: "Gaji tidak dicantumkan",
    mode_remote: "Remote",
    mode_hybrid: "Hybrid",
    mode_onsite: "On-site",
    swipe_hint: "Geser kanan simpan · kiri lewati",
    undo_btn: "Undo",
    btn_apply: "Buka Portal Lowongan",
    bar_portal: "Portal",
    bar_apply: "Lamar",
    bar_email: "Email HR",
    source_link: "Lihat postingan asli · {host}",
    psikotes_link: "Latihan psikotes {test} gratis di Aptly",
    form_sheet_title: "Lamar lewat formulir",
    form_sheet_desc: "Tombol Lamar membuka formulir (mis. Google Form) yang biasanya tidak menyebut posisinya. Cek dulu postingan aslinya supaya kamu tahu posisi dan syaratnya.",
    form_sheet_excerpt: "Isi postingan",
    form_open_post: "Lihat postingan asli",
    form_open_form: "Buka formulir",
    btn_tailor: "Siapkan CV & Lamaran",
    btn_tailor_short: "Paket Lamaran",
    btn_save: "Simpan",
    btn_saved_done: "Disimpan",
    btn_skip: "Lewati",
    btn_next: "Lanjut",
    btn_next_full: "Cek Lagi",
    btn_docx: "Download CV (.docx)",
    btn_pdf: "Download CV (.pdf)",
    btn_template_docx: "Download Template CV ATS (.docx)",
    caught_up_title: "Semua Loker Sudah Dicek",
    caught_up_desc: "Kamu sudah lihat semua loker yang cocok saat ini. Loker baru masuk tiap 2 jam. Sambil menunggu, coba ubah filter atau tampilkan lagi loker yang sudah dilewati.",
    feed_error_title: "Loker gagal dimuat",
    feed_error_desc: "Koneksi atau server lagi bermasalah. Coba lagi sebentar.",
    btn_change_filters: "Ubah Filter",
    chat_welcome: "Halo! Aku ShareLok, asisten karier AI kamu. Tanya soal loker terakhir, minta review CV, atau cari loker spesifik (mis. \"cariin loker HR di Bandung atau Jogja\").",
    chat_input_label: "Tanya loker atau review CV",
    chat_placeholder: "Tanya loker atau review CV...",
    chat_send: "Kirim",
    chat_chips: [
      "Cariin loker HR di Solo/Jogja",
      "Review CV aku dong",
      "Latihan interview buat loker tadi",
      "Loker tadi WFO & syarat IPK berapa?",
    ],
    saved_empty_title: "Belum Ada Lowongan Tersimpan",
    saved_empty_desc: "Geser kanan atau tap Simpan di kartu loker untuk memantau lamaranmu di sini.",
    status_saved: "Disimpan",
    status_applied: "Sudah Lamar",
    status_interviewing: "Interview",
    upload_title: "Upload / Perbarui CV (PDF, DOCX,\u00A0Foto)",
    upload_hint: "Maksimal 5 MB · Bisa baca CV Canva atau foto\u00A0HP",
    uploading: "Membaca CV & menghitung skor ATS...",
    loading_match_stages: [
      "Menyaring loker 0–2 thn sesuai preferensi...",
      "Menilai kecocokan CV dengan AI...",
      "Sebentar lagi selesai, menyiapkan kartu loker...",
    ],
    loading_tailor_stages: [
      "Menganalisis kata kunci ATS lowongan...",
      "Menyusun ulang poin CV & draft DM HR...",
      "Memverifikasi fakta CV, sebentar lagi...",
    ],
    loading_cv_stages: [
      "Membaca teks & struktur CV...",
      "Mengekstrak skill & menghitung skor ATS...",
      "CV berbentuk gambar/Canva bisa memakan ~10 detik...",
    ],
    ats_title: "Skor Kesiapan CV ATS",
    copy_score: "Bagikan / Salin Skor CV",
    roles_title: "Posisi Incaran",
    add_role_label: "Tambah posisi manual",
    add_role_ph: "Mis. HR Generalist",
    add_btn: "Tambah",
    prefs_toggle_title: "Atur preferensi (opsional)",
    prefs_toggle_sub: "Lokasi, industri, gaji & filter blokir",
    loc_title: "Lokasi Kerja Incaran",
    industry_title: "Filter Industri (Opsional)",
    industry_hint: "Kosongkan untuk melihat semua industri.",
    salary_title: "Filter Gaji Minimum",
    salary_only_lbl: "Hanya loker yang cantumkan gaji",
    deal_title: "Filter Blokir (Dealbreaker)",
    nosales_btn: "Tanpa Sales / Canvassing",
    add_neg_label: "Tambah kata kunci blokir",
    add_neg_ph: "Mis. outbound",
    start_hunting: "Cari Loker Sekarang",
    reset_btn: "Reset Feed Loker",
    reset_confirm_title: "Reset Feed Loker?",
    reset_confirm_desc: "Semua riwayat loker yang sudah kamu lihat atau lewati akan dihapus dari feed. Loker tersimpan tetap aman.",
    cancel_btn: "Batal",
    reset_confirm_action: "Tahan untuk Reset Feed",
    hold_confirm_hint: "Tahan tombol sampai penuh untuk konfirmasi",
    saved_search_ph: "Cari loker tersimpan...",
    saved_search_empty: "Tidak ada loker yang cocok dengan pencarian.",
    saved_header_count: "{n} tersimpan",
    tailor_title: "Paket Lamaran Siap Kirim",
    tailor_gaps_title: "⚠️ Loker ini juga minta:",
    tailor_gaps_note: "CV kamu belum menunjukkan ini, jadi tidak dimasukkan. Tambahkan hanya kalau memang benar.",
    tailor_bullets_none: "Tidak ada saran AI yang lolos cek fakta, jadi CV kamu tetap pakai poin aslimu yang diurutkan sesuai loker ini.",
    copy_dm: "Salin Pesan HR",
    copy_email: "Salin Teks Email",
    open_gmail: "Buka Draft di Gmail",
    open_email: "Aplikasi Email",
    attach_note: "Jangan lupa lampirkan file CV ATS yang sudah kamu download sebelum menekan Kirim.",
    skip_title: "Kurang cocoknya di mana?",
    skip_domain: "Beda bidang (blokir posisi sejenis)",
    skip_senior: "Terlalu senior",
    skip_location: "Lokasi kejauhan",
    skip_industry: "Bukan industri ini (blokir {ind})",
    skip_custom_label: "Alasan lain (opsional)",
    skip_custom_ph: "Misal: shift malam, kontrak, gaji kurang...",
    skip_custom_submit: "Lewati",
    skip_custom_block: "Sembunyikan juga loker dengan kata ini",
    skip_custom_saved_toast: "Makasih masukannya!",
    industry_blocked_toast: "Industri diblokir: {ind}",
    blocked_ind_title: "Industri diblokir",
    blocked_ind_hint: "Ketuk untuk tampilkan lagi.",
    delete_saved: "Hapus",
    delete_saved_title: "Hapus dari Tersimpan?",
    delete_saved_desc: "Loker ini dihapus dari daftar Tersimpan dan tidak muncul lagi di feed.",
    delete_saved_action: "Tahan untuk Hapus",
    deleted_saved_toast: "Dihapus dari Tersimpan",
    copied: "Disalin ke clipboard!",
    saved_toast: "Lowongan disimpan!",
    cv_parsed_toast: "CV berhasil dibaca!",
    reset_done: "Feed di-reset ({n} lowongan dibersihkan).",
    ats_short: "ATS {s}/100",
    stamp_save: "SIMPAN",
    stamp_skip: "LEWATI",
  },
  en: {
    nav_loker: "Matches",
    nav_chat: "AI Chat",
    nav_saved: "Saved",
    nav_profile: "Profile",
    screen_titles: {
      loker: "Matches — ShareLok",
      chat: "AI Chat — ShareLok",
      saved: "Saved — ShareLok",
      profile: "Profile & CV — ShareLok",
    },
    tagline: "Your fresh-grad career buddy",
    need_cv_title: "Upload Your CV First",
    need_cv_desc: "Drop a PDF, DOCX, or photo CV. ShareLok scores your ATS readiness, infers target roles, and finds verified 0–2 YOE full-time matches.",
    go_profile: "Upload CV Now",
    sample_match_label: "Live sample match preview",
    choose_loc_first: "Pick Your Target Locations",
    choose_loc_desc: "Select at least 1 area to unlock tailored job cards.",
    refine_loc_title: "Want sharper matches? Where do you want to work?",
    preview_loc_label: "All Indonesia + Remote",
    finding_match: "Preparing your best CV-aligned cards...",
    match_pct: "{pct}% Fit",
    verified_yoe: "{min}–{max} YOE full-time",
    yoe_short: "{min}–{max} yrs",
    salary_short: "Salary ?",
    why_match: "Why this fits your CV",
    salary_missing: "Salary not disclosed",
    mode_remote: "Remote",
    mode_hybrid: "Hybrid",
    mode_onsite: "On-site",
    swipe_hint: "Swipe right to save · left to skip",
    undo_btn: "Undo",
    btn_apply: "Open Job Portal",
    bar_portal: "Portal",
    bar_apply: "Apply",
    bar_email: "Email HR",
    source_link: "View original post · {host}",
    psikotes_link: "Practise {test} psikotes free on Aptly",
    form_sheet_title: "Apply via form",
    form_sheet_desc: "Apply opens a form (e.g. Google Form) that usually doesn't name the position. Check the original post first so you know the role and requirements.",
    form_sheet_excerpt: "From the post",
    form_open_post: "View original post",
    form_open_form: "Open form",
    btn_tailor: "Prepare CV & Apply",
    btn_tailor_short: "Tailoring Kit",
    btn_save: "Save",
    btn_saved_done: "Saved",
    btn_skip: "Skip",
    btn_next: "Next",
    btn_next_full: "Check Again",
    btn_docx: "Download CV (.docx)",
    btn_pdf: "Download CV (.pdf)",
    btn_template_docx: "Download ATS CV Template (.docx)",
    caught_up_title: "You're All Caught Up",
    caught_up_desc: "You've seen every matching job for now. New jobs arrive every 2 hours. Meanwhile, change your filters or bring back the jobs you skipped.",
    feed_error_title: "Couldn't load jobs",
    feed_error_desc: "The connection or server had a problem. Try again in a moment.",
    btn_change_filters: "Change Filters",
    chat_welcome: "Hey! I'm ShareLok, your AI career agent. Ask about the latest job card, request a CV review, or search naturally (e.g. \"HR roles in Bandung or Jogja\").",
    chat_input_label: "Ask about jobs or CV",
    chat_placeholder: "Ask about jobs or CV...",
    chat_send: "Send",
    chat_chips: [
      "Find HR roles in Solo/Jogja",
      "Review my CV",
      "Mock interview for last job",
      "Is the last role WFO or hybrid?",
    ],
    saved_empty_title: "No Saved Applications Yet",
    saved_empty_desc: "Swipe right or tap Save on any match card to track your application pipeline here.",
    status_saved: "Saved",
    status_applied: "Applied",
    status_interviewing: "Interviewing",
    upload_title: "Upload / Update CV (PDF, DOCX,\u00A0Photo)",
    upload_hint: "Max 5 MB · Supports Canva PDFs & phone\u00A0photos",
    uploading: "Reading CV & calculating ATS score...",
    loading_match_stages: [
      "Filtering 0–2 yr roles for your preferences...",
      "Scoring CV fit with AI...",
      "Almost done, preparing your job cards...",
    ],
    loading_tailor_stages: [
      "Analyzing job ATS keywords...",
      "Tailoring CV bullets & HR DM draft...",
      "Verifying CV facts, almost ready...",
    ],
    loading_cv_stages: [
      "Reading CV text & structure...",
      "Extracting skills & calculating ATS score...",
      "Scanned/Canva PDFs can take ~10s, hang tight...",
    ],
    ats_title: "ATS CV Readiness Score",
    copy_score: "Share / Copy CV Score",
    roles_title: "Target Roles",
    add_role_label: "Add custom role",
    add_role_ph: "e.g. Process Engineer",
    add_btn: "Add",
    prefs_toggle_title: "Set preferences (optional)",
    prefs_toggle_sub: "Location, industry, salary & blocked terms",
    loc_title: "Target Locations",
    industry_title: "Industry Filter (Optional)",
    industry_hint: "Leave all unselected to see every industry.",
    salary_title: "Minimum Salary Filter",
    salary_only_lbl: "Only show jobs with listed salary",
    deal_title: "Blocked Roles / Dealbreakers",
    nosales_btn: "No Sales / Canvassing",
    add_neg_label: "Add blocked keyword",
    add_neg_ph: "e.g. outbound",
    start_hunting: "Start Finding Matches",
    reset_btn: "Reset Job Feed",
    reset_confirm_title: "Reset Job Feed?",
    reset_confirm_desc: "All seen and skipped jobs in your feed will be cleared. Saved applications stay intact.",
    cancel_btn: "Cancel",
    reset_confirm_action: "Hold to Reset Feed",
    hold_confirm_hint: "Press and hold until full to confirm",
    saved_search_ph: "Search saved jobs...",
    saved_search_empty: "No saved jobs match your search.",
    saved_header_count: "{n} saved",
    tailor_title: "Ready-to-Send Application Kit",
    tailor_gaps_title: "⚠️ The job also asks for:",
    tailor_gaps_note: "Your CV doesn't show these, so they were left out. Only add them if they're true.",
    tailor_bullets_none: "No AI rewrite passed the fact check, so your CV keeps your own bullets, ordered for this job.",
    copy_dm: "Copy HR DM",
    copy_email: "Copy Email Text",
    open_gmail: "Draft in Gmail",
    open_email: "Email App",
    attach_note: "Remember to attach your downloaded tailored CV before sending.",
    skip_title: "What felt off?",
    skip_domain: "Wrong field (block similar roles)",
    skip_senior: "Too senior",
    skip_location: "Location too far",
    skip_industry: "Not this industry (block {ind})",
    skip_custom_label: "Other reason (optional)",
    skip_custom_ph: "e.g. night shift, contract, low salary...",
    skip_custom_submit: "Skip",
    skip_custom_block: "Also hide jobs matching this phrase",
    skip_custom_saved_toast: "Thanks for the feedback!",
    industry_blocked_toast: "Industry blocked: {ind}",
    blocked_ind_title: "Blocked industries",
    blocked_ind_hint: "Tap to show it again.",
    delete_saved: "Delete",
    delete_saved_title: "Remove from Saved?",
    delete_saved_desc: "This job leaves your Saved list and won't come back to the feed.",
    delete_saved_action: "Hold to Delete",
    deleted_saved_toast: "Removed from Saved",
    copied: "Copied to clipboard!",
    saved_toast: "Saved to pipeline!",
    cv_parsed_toast: "CV parsed successfully!",
    reset_done: "Feed reset ({n} cleared).",
    ats_short: "ATS {s}/100",
    stamp_save: "SAVE",
    stamp_skip: "SKIP",
  },
};

const LOCATIONS = [
  { key: "Jabodetabek", id: "Jabodetabek + Karawang, Serang", en: "Jabodetabek + Karawang, Serang" },
  { key: "Bandung/Jabar", id: "Bandung / Jabar", en: "Bandung / West Java" },
  { key: "Solo/Jogja", id: "Solo / Jogja", en: "Solo / Jogja" },
  { key: "Semarang/Jateng", id: "Semarang / Jateng", en: "Semarang / Central Java" },
  { key: "Surabaya/Jatim", id: "Surabaya / Jatim", en: "Surabaya / East Java" },
  { key: "Bali/Nusra", id: "Bali & Nusra", en: "Bali & Nusra" },
  { key: "Sumatera", id: "Sumatera", en: "Sumatera" },
  { key: "Kalimantan/Sulawesi", id: "Kalimantan & Sulawesi", en: "Kalimantan & Sulawesi" },
  { key: "Indonesia", id: "Seluruh Indonesia", en: "All Indonesia" },
  { key: "Remote", id: "Remote", en: "Remote" },
  { key: "SEA", id: "SG / MY / SEA", en: "SG / MY / SEA" },
];

const INDUSTRIES = [
  "Tech & Startup",
  "Banking & Fintech",
  "FMCG & Retail",
  "Manufacturing & Engineering",
  "Energy & Mining",
  "Healthcare & Pharma",
  "Consulting & Agency",
  "Logistics & Supply Chain",
  "BUMN & Government",
  "Media, Education & Hospitality",
];

const SALARY_THRESHOLDS = [
  { val: 0, id: "Semua Gaji", en: "Any Salary" },
  { val: 4000000, id: "≥ Rp 4 jt", en: "≥ Rp 4M" },
  { val: 5000000, id: "≥ Rp 5 jt", en: "≥ Rp 5M" },
  { val: 7000000, id: "≥ Rp 7 jt", en: "≥ Rp 7M" },
  { val: 10000000, id: "≥ Rp 10 jt", en: "≥ Rp 10M" },
];

const SALES_KW = ["sales", "canvassing", "telemarketing", "direct sales", "field sales", "door to door"];

const SKIP_STACK_KEY = "sl_skip_undo";
const SKIP_STACK_MAX = 30;

const state = {
  tab: "loker",
  user: null,
  cv: null,
  atsScore: null,
  savedCount: 0,
  currentJob: null,
  sampleJob: null,
  jobQueue: [],
  actedIds: new Set(),
  lastSwiped: null,
  // Skipped (Lewati) cards stay undoable: a stack kept in localStorage, so undo survives
  // the next card, filter changes and a page reload.
  skipStack: loadSkipStack(),
  savedItems: [],
  savedSearch: "",
  savedSearchOpen: false,
  wasSkeleton: false,
  chatHistory: [],
  loadingMatch: false,
  prefetching: false,
  uploadingCv: false,
  chatBusy: false,
  prefsExpanded: null,
};

const $ = (sel) => document.querySelector(sel);

function loadSkipStack() {
  try {
    const raw = JSON.parse(localStorage.getItem(SKIP_STACK_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((e) => e?.job?.id) : [];
  } catch {
    return [];
  }
}

function saveSkipStack() {
  try { localStorage.setItem(SKIP_STACK_KEY, JSON.stringify(state.skipStack)); } catch {}
}

function pushSkip(job, unblock = false, unblockIndustry = false, unblockKeyword = "", unblockKeywords = []) {
  state.skipStack = state.skipStack.filter((e) => e.job.id !== job.id);
  state.skipStack.push({ job: { ...job }, unblock, unblockIndustry, unblockKeyword, unblockKeywords });
  if (state.skipStack.length > SKIP_STACK_MAX) state.skipStack = state.skipStack.slice(-SKIP_STACK_MAX);
  saveSkipStack();
}

function canUndo() {
  return !!state.lastSwiped || state.skipStack.length > 0;
}

function undoButtonHtml() {
  return canUndo() ? `<button type="button" class="btn-undo" id="btn-undo">${ICONS.undo} ${esc(tr("undo_btn"))}</button>` : "";
}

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

const _stageTimers = new Map();
function startLoadingStages(key, selector, stages) {
  stopLoadingStages(key);
  const list = Array.isArray(stages) && stages.length ? stages : [""];
  let idx = 0;
  const id = setInterval(() => {
    const el = document.querySelector(selector);
    if (!el) {
      stopLoadingStages(key);
      return;
    }
    idx = Math.min(idx + 1, list.length - 1);
    el.textContent = list[idx];
  }, 3200);
  _stageTimers.set(key, id);
}

function stopLoadingStages(key) {
  const id = _stageTimers.get(key);
  if (id) {
    clearInterval(id);
    _stageTimers.delete(key);
  }
}

function renderLoadingBlock(stageId, initialText) {
  return `
    <div class="loading-progress"></div>
    <div class="loading-banner">
      <div class="spinner" aria-hidden="true"></div>
      <span id="${esc(stageId)}">${esc(initialText)}</span>
    </div>`;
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
  const queued = (state.jobQueue || []).find((j) => j.id === jobId);
  if (queued?.apply_url) return queued.apply_url;
  const saved = (state.savedItems || []).find((j) => j.id === jobId);
  return saved?.apply_url || "";
}

// Short forms for the two-per-row fact grid, so values aren't cut off mid-number.
function compactSalary(text) {
  const t = String(text || "");
  const nums = (t.match(/\d[\d.,]*/g) || [])
    .map((n) => Number(n.replace(/[.,](?=\d{3}(?:\D|$))/g, "").replace(",", ".")))
    .filter((n) => n >= 100000);
  if (!nums.length || !/rp|idr/i.test(t)) return t;
  const jt = (n) => (n / 1e6).toFixed(n % 1e6 === 0 ? 0 : 1).replace(".", ",");
  const suffix = /tahun|year|annum/i.test(t) ? (lang() === "id" ? "/thn" : "/yr") : "";
  return nums.length > 1 && nums[1] !== nums[0]
    ? `Rp ${jt(nums[0])}–${jt(nums[1])} jt${suffix}`
    : `Rp ${jt(nums[0])} jt${suffix}`;
}

const JAKARTA_SHORT = { selatan: "Jaksel", utara: "Jakut", barat: "Jakbar", timur: "Jaktim", pusat: "Jakpus" };

function compactLocation(text) {
  // "Jakarta Selatan, Indonesia" -> "Jaksel"; never let the chip end in "…".
  const parts = String(text || "")
    .split(",")
    .map((x) => x.trim())
    .filter((x) => x && !/^indonesia$/i.test(x))
    .map((x) => x.replace(/^(?:kota\s+|kabupaten\s+|kab\.?\s+)/i, ""))
    .map((x) => {
      const m = x.match(/^(?:dki\s+)?jakarta\s+(selatan|utara|barat|timur|pusat)$/i);
      return m ? JAKARTA_SHORT[m[1].toLowerCase()] : x;
    });
  if (!parts.length) return "Indonesia";
  const two = parts.slice(0, 2).join(", ");
  return two.length <= 16 ? two : parts[0];
}

function compactDeadline(text) {
  const t = String(text || "").replace(/\s*\([^)]*\)\s*$/, "");
  if (/^dibuka sampai posisi terisi$/i.test(t)) return "Sampai terisi";
  if (/^rolling applications$/i.test(t)) return "Rolling";
  return t;
}

function applyLabel(url) {
  // One label for every web link (it used to flip between "Lamar" and "Portal" with no
  // explanation); only an email application reads differently.
  return String(url || "").startsWith("mailto:") ? tr("bar_email") : tr("bar_apply");
}

function sourceLinkHtml(job) {
  if (!job.source_url) return "";
  return `<a class="source-link" href="${esc(job.source_url)}" target="_blank" rel="noopener noreferrer">${ICONS.fileText}<span>${esc(tr("source_link", { host: job.source_host || "web" }))}</span></a>`;
}

function psikotesLinkHtml(job) {
  // MT / ODP / BUMN / CPNS jobs: practice link to the matching Aptly test (app/channels/prep.py).
  if (!job.psikotes_url) return "";
  return `<a class="source-link" href="${esc(job.psikotes_url)}" target="_blank" rel="noopener">${ICONS.lightbulb}<span>${esc(tr("psikotes_link", { test: job.psikotes_test || "" }))}</span></a>`;
}

function applyButtonHtml(job, cls) {
  const label = esc(applyLabel(job.apply_target_url || job.apply_url));
  if (job.apply_kind === "form") {
    return `<button type="button" class="${cls}" data-form-apply="${job.id}">${ICONS.external}<span>${label}</span></button>`;
  }
  return `<a class="${cls}" href="${esc(job.apply_url)}" target="_blank" rel="noopener noreferrer">${ICONS.external}<span>${label}</span></a>`;
}

function liquidHeartIcon(filled) {
  return `<span class="liquid-heart-wrap" aria-hidden="true">
    <svg class="liquid-heart${filled ? " is-filled" : ""}" viewBox="0 0 24 24" fill="none">
      <defs>
        <clipPath id="sl-heart-clip">
          <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
        </clipPath>
      </defs>
      <g clip-path="url(#sl-heart-clip)">
        <rect class="liquid-wave" x="0" y="0" width="24" height="24" fill="var(--accent)"/>
      </g>
      <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" fill="none"/>
    </svg>
  </span>`;
}

function triggerSquash(el) {
  if (!el || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  el.classList.remove("is-squashing");
  void el.offsetWidth;
  el.classList.add("is-squashing");
}

function attachMagnetic(el, maxPull = 5) {
  if (!el || el.dataset.magneticBound === "1") return;
  if (!window.matchMedia?.("(hover: hover) and (pointer: fine)").matches) return;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  el.dataset.magneticBound = "1";
  el.classList.add("is-magnetic");
  el.addEventListener("pointermove", (e) => {
    const rect = el.getBoundingClientRect();
    const rx = (e.clientX - rect.left - rect.width / 2) / Math.max(1, rect.width / 2);
    const ry = (e.clientY - rect.top - rect.height / 2) / Math.max(1, rect.height / 2);
    el.classList.add("is-magnetic-active");
    el.style.transform = `translate3d(${(rx * maxPull).toFixed(1)}px, ${(ry * maxPull).toFixed(1)}px, 0)`;
  });
  const reset = () => {
    el.classList.remove("is-magnetic-active");
    el.style.transform = "";
  };
  el.addEventListener("pointerleave", reset);
  el.addEventListener("pointercancel", reset);
}

function attachHoldToConfirm(btn, onConfirm, durationMs = 700) {
  if (!btn) return;
  let rafId = 0;
  let start = 0;
  let fired = false;

  const setProgress = (p) => {
    btn.style.setProperty("--hold-progress", String(Math.max(0, Math.min(1, p))));
  };
  const cancel = () => {
    if (rafId) cancelAnimationFrame(rafId);
    rafId = 0;
    if (!fired) {
      btn.classList.remove("is-holding");
      setProgress(0);
    }
  };
  const complete = async () => {
    if (fired) return;
    fired = true;
    btn.classList.remove("is-holding");
    btn.classList.add("is-confirmed");
    setProgress(1);
    btn.disabled = true;
    await onConfirm();
  };
  const tick = (now) => {
    const p = Math.min(1, (now - start) / durationMs);
    setProgress(p);
    if (p >= 1) {
      rafId = 0;
      complete();
      return;
    }
    rafId = requestAnimationFrame(tick);
  };

  btn.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    if (fired || btn.disabled) return;
    e.preventDefault();
    start = performance.now();
    btn.classList.add("is-holding");
    try { btn.setPointerCapture(e.pointerId); } catch {}
    rafId = requestAnimationFrame(tick);
  });
  btn.addEventListener("pointerup", cancel);
  btn.addEventListener("pointerleave", cancel);
  btn.addEventListener("pointercancel", cancel);
  // Keyboard accessibility: Enter / Space confirms cleanly.
  btn.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      complete();
    }
  });
}

function setButtonProgress(btn, mode) {
  if (!btn) return;
  btn.classList.remove("is-progress", "is-done");
  btn.querySelector(".btn-progress-bar")?.remove();
  if (mode === "loading") {
    btn.classList.add("is-progress");
    btn.setAttribute("aria-busy", "true");
    const bar = document.createElement("span");
    bar.className = "btn-progress-bar";
    bar.setAttribute("aria-hidden", "true");
    btn.appendChild(bar);
  } else if (mode === "done") {
    btn.removeAttribute("aria-busy");
    btn.classList.add("is-done");
    setTimeout(() => btn.classList.remove("is-done"), 360);
  } else {
    btn.removeAttribute("aria-busy");
  }
}

function syncNavGlider() {
  const nav = $(".bottom-nav");
  const glider = $("#nav-pill-glider");
  const activeWrap = nav?.querySelector(".nav-item.active .nav-icon-wrap");
  if (!nav || !glider || !activeWrap) return;
  const navRect = nav.getBoundingClientRect();
  const wrapRect = activeWrap.getBoundingClientRect();
  if (!wrapRect.width || !navRect.width) return;
  const x = wrapRect.left - navRect.left;
  const y = wrapRect.top - navRect.top;
  glider.style.width = `${wrapRect.width}px`;
  glider.style.height = `${wrapRect.height}px`;
  glider.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  glider.style.opacity = "1";
  nav.classList.add("has-glider");
}

function openFormApplySheet(job) {
  const originEl = arguments.length > 1 ? arguments[1] : null;
  const excerpt = job.description_excerpt
    ? `<h3 class="reasons-title">${esc(tr("form_sheet_excerpt"))}</h3><p class="form-excerpt">${esc(job.description_excerpt)}</p>`
    : "";
  openSheet(
    tr("form_sheet_title"),
    `<p class="empty-desc">${esc(tr("form_sheet_desc"))}</p>
     <p class="form-job-title">${esc(job.title)} ${esc(job.company)}</p>
     ${excerpt}
     <div class="action-grid" style="margin-top:12px">
       ${job.source_url ? `<a class="btn btn-outline" href="${esc(job.source_url)}" target="_blank" rel="noopener noreferrer">${ICONS.fileText} ${esc(tr("form_open_post"))}</a>` : ""}
       <a class="btn btn-primary" href="${esc(job.apply_url)}" target="_blank" rel="noopener noreferrer">${ICONS.external} ${esc(tr("form_open_form"))}</a>
     </div>`,
    originEl
  );
}

function bindFormApply(root, jobsById) {
  root.querySelectorAll("[data-form-apply]").forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      const job = jobsById(Number(btn.dataset.formApply));
      if (job) openFormApplySheet(job, btn);
    };
  });
}

function workModeBadge(job) {
  const mode = (job.work_mode || (job.is_remote ? "remote" : "onsite")).toLowerCase();
  if (mode === "remote") return { cls: "mode-remote", label: tr("mode_remote") };
  if (mode === "hybrid") return { cls: "mode-hybrid", label: tr("mode_hybrid") };
  return { cls: "mode-onsite", label: tr("mode_onsite") };
}

let toastTimer = null;
function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2400);
}

function captureWebRef() {
  try {
    const params = new URLSearchParams(window.location.search);
    const rawRef = (params.get("ref") || params.get("start") || "").trim();
    const rawSrc = (params.get("src") || "").trim();
    const val = rawRef || (rawSrc ? (rawSrc.toLowerCase().startsWith("src_") ? rawSrc : `src_${rawSrc}`) : "");
    if (val) sessionStorage.setItem("sharelok_ref", val);
    return sessionStorage.getItem("sharelok_ref") || "";
  } catch {
    return "";
  }
}

function refHeaders() {
  const ref = captureWebRef();
  return ref ? { "X-Sharelok-Ref": ref } : {};
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...refHeaders(), ...(opts.headers || {}) },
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

let lastFocusedEl = null;
let sheetKeydownHandler = null;

function openSheet(title, htmlContent, originEl = null) {
  const backdrop = $("#sheet-backdrop");
  const sheetCard = backdrop.querySelector(".sheet-card");
  const wasHidden = backdrop.classList.contains("hidden");
  if (wasHidden) {
    lastFocusedEl = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  }
  const sourceEl = originEl instanceof HTMLElement ? originEl : lastFocusedEl;
  if (sheetCard) {
    if (sourceEl && typeof sourceEl.getBoundingClientRect === "function") {
      const r = sourceEl.getBoundingClientRect();
      const vw = Math.max(1, window.innerWidth);
      const ox = Math.max(12, Math.min(88, Math.round(((r.left + r.width / 2) / vw) * 100)));
      sheetCard.style.setProperty("--sheet-ox", `${ox}%`);
      sheetCard.style.setProperty("--sheet-oy", "100%");
      sheetCard.classList.add("from-origin");
    } else {
      sheetCard.classList.remove("from-origin");
    }
  }
  $("#sheet-title").textContent = title;
  $("#sheet-body").innerHTML = htmlContent;
  backdrop.classList.remove("hidden");
  if (!sheetKeydownHandler) {
    sheetKeydownHandler = (e) => {
      if (e.key === "Escape" && !backdrop.classList.contains("hidden")) {
        e.preventDefault();
        closeSheet();
      }
    };
    document.addEventListener("keydown", sheetKeydownHandler);
  }
  requestAnimationFrame(() => {
    const closeBtn = $("#sheet-close");
    if (closeBtn) closeBtn.focus({ preventScroll: true });
  });
}

function closeSheet() {
  $("#sheet-backdrop").classList.add("hidden");
  if (sheetKeydownHandler) {
    document.removeEventListener("keydown", sheetKeydownHandler);
    sheetKeydownHandler = null;
  }
  if (lastFocusedEl && typeof lastFocusedEl.focus === "function") {
    lastFocusedEl.focus({ preventScroll: true });
    lastFocusedEl = null;
  }
}

function openConfirmSheet({ title, desc, confirmLabel, cancelLabel, onConfirm, originEl = null }) {
  openSheet(
    title,
    `<p class="empty-desc">${esc(desc)}</p>
     <div class="action-grid" style="margin-top:0">
       <button type="button" class="btn btn-outline" id="confirm-cancel">${esc(cancelLabel)}</button>
       <button type="button" class="btn btn-danger-soft btn-hold" id="confirm-ok">
         <span class="btn-hold-fill" aria-hidden="true"></span>
         <span class="btn-hold-label">${esc(confirmLabel)}</span>
       </button>
     </div>
     <p class="hold-hint">${esc(tr("hold_confirm_hint"))}</p>`,
    originEl
  );
  $("#confirm-cancel").onclick = () => closeSheet();
  attachHoldToConfirm($("#confirm-ok"), async () => {
    closeSheet();
    await onConfirm();
  });
}

function updateChrome() {
  const cur = lang();
  document.documentElement.lang = cur;
  const shell = $(".app-shell");
  if (shell) shell.classList.toggle("is-chat", state.tab === "chat");
  const h1 = $("#active-screen-heading");
  const titles = I18N[cur].screen_titles || {};
  if (h1 && titles[state.tab]) h1.textContent = titles[state.tab];
  $("#lang-toggle").innerHTML = `
    <span class="lang-opt ${cur === "id" ? "active" : ""}">ID</span>
    <span class="lang-sep">/</span>
    <span class="lang-opt ${cur === "en" ? "active" : ""}">EN</span>`;
  $("#active-jobs-pill").textContent = tr("tagline");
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
  const chatInput = $("#chat-input");
  const chatLabel = $("#chat-input-label");
  if (chatLabel) chatLabel.textContent = tr("chat_input_label");
  if (chatInput) {
    chatInput.placeholder = tr("chat_placeholder");
    chatInput.setAttribute("aria-label", tr("chat_input_label"));
  }
  const sendLabel = $("#chat-send-btn .send-label");
  if (sendLabel) sendLabel.textContent = tr("chat_send");
  requestAnimationFrame(syncNavGlider);
}

function setTab(tabName) {
  state.tab = tabName;
  const shell = $(".app-shell");
  if (shell) shell.classList.toggle("is-chat", tabName === "chat");
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  $(`#tab-${tabName}`).classList.add("active");
  document.querySelectorAll(".nav-item").forEach((n) => {
    n.classList.toggle("active", n.dataset.tab === tabName);
  });
  syncNavGlider();
  if (tabName === "saved") loadSaved();
  if (tabName === "chat") loadChat();
  renderAll();
}

// Same exit motion for swipe gestures and the Lewati/Lanjut buttons, so a
// tap feels identical to a swipe. Resolves once the card is off-screen.
function flyOutCard(dir, stampClass = null) {
  const card = $("#swipe-card");
  if (!card) return Promise.resolve();
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  if (stampClass) {
    const stamp = card.querySelector(`.${stampClass}`);
    if (stamp) stamp.style.opacity = "1";
  }
  card.classList.remove("dragging", "card-enter");
  card.style.pointerEvents = "none";
  card.style.transform = `translate3d(${dir * 420}px, 24px, 0) rotate(${dir * 14}deg)`;
  card.style.opacity = "0";
  return new Promise((resolve) => setTimeout(resolve, reduced ? 0 : 200));
}

// Show the swipe gesture once (nudge right, then left, with the hint), instead of relying on
// the small grey hint text under the card.
function maybePlaySwipeDemo() {
  let seen = false;
  try { seen = localStorage.getItem("sl_swipe_demo") === "1"; } catch {}
  const card = $("#swipe-card");
  if (seen || !card) return;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  try { localStorage.setItem("sl_swipe_demo", "1"); } catch {}
  const tip = document.createElement("div");
  tip.className = "swipe-demo-tip";
  tip.textContent = tr("swipe_hint");
  card.appendChild(tip);
  card.classList.add("swipe-demo");
  setTimeout(() => {
    card.classList.remove("swipe-demo");
    tip.remove();
  }, 2600);
}

function attachSwipeHandlers(card, job) {
  if (!card || !job) return;
  let startX = 0;
  let startY = 0;
  let lastX = 0;
  let lastTime = 0;
  let smoothVx = 0; // px/ms horizontal velocity for dynamic tilt
  let dx = 0;
  let dy = 0;
  let active = false;
  let lockedAxis = null; // "h" or "v"
  const saveStamp = card.querySelector(".stamp-save");
  const skipStamp = card.querySelector(".stamp-skip");
  const THRESHOLD = 95;

  card.onpointerdown = (e) => {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    if (e.target.closest("button, a, input")) return;
    startX = e.clientX;
    startY = e.clientY;
    lastX = e.clientX;
    lastTime = performance.now();
    smoothVx = 0;
    dx = 0;
    dy = 0;
    active = true;
    lockedAxis = null;
    card.classList.add("dragging");
    try { card.setPointerCapture(e.pointerId); } catch {}
  };

  card.onpointermove = (e) => {
    if (!active) return;
    const now = performance.now();
    const dt = Math.max(8, now - lastTime);
    const instantVx = (e.clientX - lastX) / dt;
    smoothVx = smoothVx * 0.65 + instantVx * 0.35;
    lastX = e.clientX;
    lastTime = now;

    dx = e.clientX - startX;
    dy = e.clientY - startY;
    if (!lockedAxis && (Math.abs(dx) > 10 || Math.abs(dy) > 10)) {
      lockedAxis = Math.abs(dx) > Math.abs(dy) ? "h" : "v";
    }
    if (lockedAxis !== "h") return;
    const rot = Math.max(-15, Math.min(15, dx * 0.04 + smoothVx * 6.5));
    card.style.transform = `translate3d(${dx}px, ${dy * 0.16}px, 0) rotate(${rot}deg)`;
    const progress = Math.min(1, Math.abs(dx) / THRESHOLD);
    if (saveStamp) saveStamp.style.opacity = dx > 12 ? String(progress) : "0";
    if (skipStamp) skipStamp.style.opacity = dx < -12 ? String(progress) : "0";
  };

  const finishDrag = () => {
    if (!active) return;
    active = false;
    card.classList.remove("dragging");
    const isFlick = Math.abs(dx) > 42 && Math.abs(smoothVx) > 0.65;
    if (lockedAxis === "h" && (Math.abs(dx) >= THRESHOLD || isFlick)) {
      const dir = dx > 0 ? 1 : -1;
      flyOutCard(dir).then(() => completeSwipe(job, dir > 0 ? "save" : "dismiss"));
    } else {
      card.style.transform = "";
      if (saveStamp) saveStamp.style.opacity = "0";
      if (skipStamp) skipStamp.style.opacity = "0";
    }
  };

  card.onpointerup = finishDrag;
  card.onpointercancel = finishDrag;
}

function attachRefineLoc(root, html) {
  // Below the card on purpose: the job is the first thing a new user sees.
  root.insertAdjacentHTML("beforeend", html);
  root.querySelectorAll("#quick-loc-chips [data-loc]").forEach((btn) => {
    btn.onclick = async () => {
      await updatePrefs({ target_locations: [btn.dataset.loc] });
      await prefetchDeck(true);
    };
  });
}

function renderLoker() {
  const root = $("#tab-loker");
  if (!state.cv) {
    const s = state.sampleJob;
    const sampleHtml = s
      ? `
      <div class="card" style="margin-top:12px;opacity:.96">
        <div class="small-muted" style="margin-bottom:8px;font-weight:700">${ICONS.fileText} ${esc(tr("sample_match_label"))}</div>
        <div class="job-head">
          <div class="company-monogram">${esc(companyInitials(s.company))}</div>
          <div class="job-head-main">
            <div class="job-head-top">
              <h2 class="job-title">${esc(s.title)}</h2>
              ${s.score_pct != null ? `<span class="match-badge">${esc(tr("match_pct", { pct: s.score_pct }))}</span>` : ""}
            </div>
            <div class="job-company">${esc(s.company)}</div>
          </div>
        </div>
        <div class="meta-pills">
          <span class="meta-pill">${ICONS.pin} ${esc(s.location)}</span>
          ${s.salary_text ? `<span class="meta-pill salary-yes">${ICONS.wallet} ${esc(s.salary_text)}</span>` : ""}
        </div>
        ${(s.fit_reasons || []).length ? `<ul class="reasons-list" style="margin-top:10px">${s.fit_reasons.map((r) => `<li><span class="check-ic">${ICONS.check}</span><span>${esc(r)}</span></li>`).join("")}</ul>` : ""}
      </div>`
      : "";
    root.innerHTML = `
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.fileText}</div>
        <h2 class="empty-title">${esc(tr("need_cv_title"))}</h2>
        <p class="empty-desc">${esc(tr("need_cv_desc"))}</p>
        <button class="btn btn-primary" id="cta-go-profile">${ICONS.upload} ${esc(tr("go_profile"))}</button>
      </div>${sampleHtml}`;
    $("#cta-go-profile").onclick = () => setTab("profile");
    attachMagnetic($("#cta-go-profile"));
    return;
  }

  if (state.loadingMatch && !state.currentJob) {
    state.wasSkeleton = true;
    const stages = tr("loading_match_stages");
    root.innerHTML = `
      <div class="card">
        <div class="skeleton" style="width:45%"></div>
        <div class="skeleton" style="width:85%;height:26px"></div>
        <div class="skeleton" style="width:65%"></div>
        <div class="skeleton" style="width:100%;height:76px"></div>
        ${renderLoadingBlock("match-loading-stage", stages[0] || tr("finding_match"))}
      </div>`;
    startLoadingStages("match", "#match-loading-stage", stages);
    return;
  }
  stopLoadingStages("match");

  const hasLocs = !!state.user?.target_locations?.length;
  const locSummary = hasLocs ? state.user.target_locations.join(", ") : tr("preview_loc_label");
  // First match comes before setup: with no location yet the deck runs Indonesia-wide + remote,
  // and this card asks for an area so the next cards get sharper.
  const refineLoc = hasLocs
    ? ""
    : `
    <div class="card refine-loc-card">
      <div class="refine-loc-title">${ICONS.pin} ${esc(tr("refine_loc_title"))}</div>
      <div class="chip-group" id="quick-loc-chips">
        ${LOCATIONS.map((l) => `<button class="chip" data-loc="${esc(l.key)}">${esc(l[lang()])}</button>`).join("")}
      </div>
    </div>`;
  // One score on the feed: the card's "% Cocok". The CV's ATS score lives in Profile.
  const atsBadge = "";
  const contextBar = `
    <div class="feed-context-bar">
      <button type="button" class="context-pill" id="ctx-loc-btn">${ICONS.pin} ${esc(locSummary)}</button>
      ${atsBadge}
    </div>`;

  const job = state.currentJob;
  if (!job) {
    root.innerHTML = `
      ${contextBar}
      <div class="card empty-card" id="feed-end-card">
        <div class="empty-badge">${ICONS.briefcase}</div>
        <h2 class="empty-title">${esc(tr(state.feedError ? "feed_error_title" : "caught_up_title"))}</h2>
        <p class="empty-desc">${esc(tr(state.feedError ? "feed_error_desc" : "caught_up_desc"))}</p>
        <div class="action-grid">
          <button class="btn btn-soft" id="btn-to-profile">${esc(tr("btn_change_filters"))}</button>
          <button class="btn btn-primary" id="btn-retry-match">${esc(tr("btn_next_full"))}</button>
        </div>
        ${state.feedError ? "" : `<button class="btn btn-outline btn-full" id="btn-empty-reset" style="margin-top:10px">${esc(tr("reset_btn"))}</button>`}
      </div>
      ${canUndo() ? `<div class="swipe-hint-bar"><span></span>${undoButtonHtml()}</div>` : ""}`;
    if (refineLoc) attachRefineLoc(root, refineLoc);
    $("#ctx-loc-btn").onclick = () => setTab("profile");
    if ($("#ctx-ats-btn")) $("#ctx-ats-btn").onclick = () => setTab("profile");
    $("#btn-to-profile").onclick = () => setTab("profile");
    $("#btn-retry-match").onclick = () => prefetchDeck(true);
    if ($("#btn-empty-reset")) $("#btn-empty-reset").onclick = () => confirmResetFeed();
    if ($("#btn-undo")) $("#btn-undo").onclick = () => undoLastSwipe();
    return;
  }

  const reasonsHtml = job.fit_reasons?.length
    ? `<div class="reasons-box">
        <h3 class="reasons-title">${esc(tr("why_match"))}</h3>
        <ul class="reasons-list">
          ${job.fit_reasons.slice(0, 2).map((r) => `<li><span class="check-ic">${ICONS.check}</span><span class="reason-text">${esc(r)}</span></li>`).join("")}
        </ul>
      </div>`
    : "";

  const isSaved = job.status === "saved" || job.status === "applied" || job.status === "interviewing";
  const mode = workModeBadge(job);
  const salaryPill = job.has_salary && job.salary_text
    ? `<span class="meta-pill salary-yes" title="${esc(job.salary_text)}">${ICONS.wallet} <span class="pill-text">${esc(compactSalary(job.salary_text))}</span></span>`
    : `<span class="meta-pill salary-no" title="${esc(tr("salary_missing"))}">${ICONS.wallet} <span class="pill-text">${esc(tr("salary_short"))}</span></span>`;
  const hasDeckPeek = state.jobQueue.length > 0;
  const enterAnim = state.cardEnter;
  const handoffAnim = state.wasSkeleton;
  state.cardEnter = false;
  state.wasSkeleton = false;

  root.innerHTML = `
    ${contextBar}
    <div class="deck-stage">
      ${hasDeckPeek ? `<div class="deck-peek"></div>` : ""}
      <div class="card swipe-card${handoffAnim ? " skeleton-handoff" : enterAnim ? " card-enter" : ""}" id="swipe-card">
        <span class="swipe-stamp stamp-save">${esc(tr("stamp_save"))}</span>
        <span class="swipe-stamp stamp-skip">${esc(tr("stamp_skip"))}</span>

        <div class="job-head">
          <div class="company-monogram">${esc(companyInitials(job.company))}</div>
          <div class="job-head-main">
            <div class="job-head-top">
              <h2 class="job-title">${esc(job.title)}</h2>
              ${job.score_pct != null ? `<span class="match-badge">${esc(tr("match_pct", { pct: job.score_pct }))}</span>` : ""}
            </div>
            <div class="job-company"${job.company_summary ? ` title="${esc(job.company_summary)}"` : ""}>${esc(job.company)}</div>
            ${sourceLinkHtml(job)}
            ${psikotesLinkHtml(job)}
          </div>
        </div>

        <div class="meta-pills meta-grid">
          <span class="meta-pill" title="${esc(job.location)}">${ICONS.pin} <span class="pill-text">${esc(compactLocation(job.location))}</span></span>
          <span class="meta-pill ${mode.cls}">${ICONS.laptop} <span class="pill-text">${esc(mode.label)}</span></span>
          <span class="meta-pill" title="${esc(tr("verified_yoe", { min: job.min_yoe, max: job.max_yoe }))}">${ICONS.shieldCheck} <span class="pill-text">${esc(tr("yoe_short", { min: job.min_yoe, max: job.max_yoe }))}</span></span>
          ${salaryPill}
          ${job.freshness_badge
            ? `<span class="meta-pill fresh"><span class="pill-text">${esc(job.freshness_badge)}</span></span>`
            : job.posted_date_text ? `<span class="meta-pill">${ICONS.calendar} <span class="pill-text">${esc(job.posted_date_text)}</span></span>` : ""}
          ${job.deadline_text ? `<span class="meta-pill" title="${esc(job.deadline_text)}">${ICONS.clock} <span class="pill-text">${esc(compactDeadline(job.deadline_text))}</span></span>` : ""}
        </div>

        ${reasonsHtml}

        <button type="button" class="btn btn-primary" id="btn-tailor">${ICONS.fileText} ${esc(tr("btn_tailor"))}</button>

        <div class="secondary-bar">
          ${applyButtonHtml(job, "btn-bar")}
          <button type="button" class="btn-bar ${isSaved ? "is-saved" : ""}" id="btn-save">
            ${liquidHeartIcon(isSaved)}
            <span>${esc(isSaved ? tr("btn_saved_done") : tr("btn_save"))}</span>
          </button>
          <button type="button" class="btn-bar is-skip" id="btn-skip">
            ${ICONS.x}
            <span>${esc(tr("btn_skip"))}</span>
          </button>
          <button type="button" class="btn-bar" id="btn-next">
            ${ICONS.arrowRight}
            <span>${esc(tr("btn_next"))}</span>
          </button>
        </div>
      </div>
    </div>
    <div class="swipe-hint-bar">
      <span class="swipe-hint-text">${esc(tr("swipe_hint"))}</span>
      ${undoButtonHtml()}
    </div>`;

  if (refineLoc) attachRefineLoc(root, refineLoc);
  $("#ctx-loc-btn").onclick = () => setTab("profile");
  if ($("#ctx-ats-btn")) $("#ctx-ats-btn").onclick = () => setTab("profile");
  attachMagnetic($("#btn-tailor"));
  $("#btn-tailor").onclick = (e) => openTailoringSheet(job.id, e.currentTarget);
  bindFormApply(root, () => job);
  $("#btn-save").onclick = (e) => {
    const saveBtn = e.currentTarget;
    saveBtn.classList.add("is-popping");
    saveBtn.querySelector(".liquid-heart")?.classList.add("is-filled");
    setTimeout(() => completeSwipe(job, "save", true), 160);
  };
  $("#btn-skip").onclick = (e) => openSkipSheet(job.id, e.currentTarget);
  $("#btn-next").onclick = async () => {
    if (state.cardBusy) return;
    state.cardBusy = true;
    try {
      await flyOutCard(-1);
      await advanceDeck(job, "next");
    } finally {
      state.cardBusy = false;
    }
  };
  if ($("#btn-undo")) $("#btn-undo").onclick = () => undoLastSwipe();
  attachSwipeHandlers($("#swipe-card"), job);
  // A new card starts at the top: the title used to sit under the sticky header after scrolling.
  if (enterAnim || state.lastRenderedJobId !== job.id) window.scrollTo({ top: 0 });
  state.lastRenderedJobId = job.id;
  maybePlaySwipeDemo();
}

function renderProfile() {
  const root = $("#tab-profile");
  const u = state.user || {};
  const cv = state.cv;
  const ats = state.atsScore;
  const selectedLocs = new Set(u.target_locations || []);
  const selectedInds = new Set(u.preferred_industries || []);
  const minSal = Number(u.min_salary_idr || 0);
  const salaryOnly = Boolean(u.salary_only);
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
            <h2 class="ats-heading">${esc(ats.label)}</h2>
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
        <h2 class="section-head">${ICONS.briefcase} <span>${esc(tr("roles_title"))}</span></h2>
        <div class="chip-group">
          ${(cv.role_options || [])
            .map((r) => {
              const on = (cv.inferred_roles || []).some((x) => x.toLowerCase() === r.toLowerCase());
              return `<button class="chip ${on ? "selected" : ""}" data-role="${esc(r)}">${on ? ICONS.check : ""} ${esc(r)}</button>`;
            })
            .join("")}
        </div>
        <label class="field-label" for="custom-role-input">${esc(tr("add_role_label"))}</label>
        <div class="input-row">
          <input id="custom-role-input" type="text" placeholder="${esc(tr("add_role_ph"))}" />
          <button type="button" class="btn btn-soft" id="btn-add-role">${esc(tr("add_btn"))}</button>
        </div>
      </div>`
    : "";

  const negChips = (u.negative_keywords || [])
    .map((kw) => `<button type="button" class="chip chip-danger" data-rm-kw="${esc(kw)}">${esc(kw)} ${ICONS.x}</button>`)
    .join("");

  const prefsOpen = state.prefsExpanded !== null ? state.prefsExpanded : Boolean(cv);
  const resetBtnHtml = `<button type="button" class="btn btn-outline" style="width:100%" id="btn-reset-feed">${ICONS.refresh} ${esc(tr("reset_btn"))}</button>`;

  root.innerHTML = `
    <div class="card">
      <h2 class="section-head">${ICONS.fileText} <span>${esc(tr("upload_title"))}</span></h2>
      <p class="small-muted upload-hint-text">${esc(tr("upload_hint"))}</p>
      <label class="dropzone ${state.uploadingCv ? "is-busy" : ""}" for="cv-file-input">
        <div class="dropzone-icon">${state.uploadingCv ? `<div class="spinner" style="width:22px;height:22px" aria-hidden="true"></div>` : ICONS.upload}</div>
        <div class="dropzone-label" id="cv-upload-stage">${esc(state.uploadingCv ? (tr("loading_cv_stages")[0] || tr("uploading")) : cv ? `${cv.filename} (Klik untuk ganti)` : tr("go_profile"))}</div>
        <input id="cv-file-input" type="file" accept=".pdf,.docx,.jpg,.jpeg,.png" ${state.uploadingCv ? "disabled" : ""} />
      </label>
      ${state.uploadingCv ? `<div class="loading-progress" style="margin-top:8px"></div>` : ""}
      <a class="btn btn-soft" style="width:100%;margin-top:10px" href="/api/web/cv/template.docx?lang=${esc(lang())}" target="_blank">${ICONS.download} ${esc(tr("btn_template_docx"))}</a>
    </div>
    ${atsHtml}
    ${rolesHtml}
    <button type="button" class="prefs-toggle" id="btn-toggle-prefs" aria-expanded="${prefsOpen ? "true" : "false"}" aria-controls="prefs-panel">
      <span class="prefs-toggle-copy">
        <span class="prefs-toggle-title">${esc(tr("prefs_toggle_title"))}</span>
        <span class="prefs-toggle-sub">${esc(tr("prefs_toggle_sub"))}</span>
      </span>
      <span class="prefs-chevron">${ICONS.chevronDown}</span>
    </button>
    <div id="prefs-panel" class="${prefsOpen ? "" : "hidden"}">
      <div class="card">
        <h2 class="section-head">${ICONS.pin} <span>${esc(tr("loc_title"))}</span></h2>
        <div class="chip-group">
          ${LOCATIONS.map((l) => `<button type="button" class="chip ${selectedLocs.has(l.key) ? "selected" : ""}" data-pref-loc="${esc(l.key)}">${selectedLocs.has(l.key) ? ICONS.check : ""} ${esc(l[lang()])}</button>`).join("")}
        </div>
      </div>
      <div class="card">
        <h2 class="section-head">${ICONS.building} <span>${esc(tr("industry_title"))}</span></h2>
        <p class="small-muted" style="margin:4px 0 6px">${esc(tr("industry_hint"))}</p>
        <div class="chip-group">
          ${INDUSTRIES.map((ind) => `<button type="button" class="chip ${selectedInds.has(ind) ? "selected" : ""}" data-pref-ind="${esc(ind)}">${selectedInds.has(ind) ? ICONS.check : ""} ${esc(ind)}</button>`).join("")}
        </div>
        ${(u.blocked_industries || []).length ? `
        <p class="small-muted" style="margin:12px 0 6px"><strong>${esc(tr("blocked_ind_title"))}</strong> · ${esc(tr("blocked_ind_hint"))}</p>
        <div class="chip-group">
          ${u.blocked_industries.map((ind) => `<button type="button" class="chip chip-danger" data-unblock-ind="${esc(ind)}">${esc(ind)} ${ICONS.x}</button>`).join("")}
        </div>` : ""}
      </div>
      <div class="card">
        <h2 class="section-head">${ICONS.wallet} <span>${esc(tr("salary_title"))}</span></h2>
        <div class="chip-group">
          ${SALARY_THRESHOLDS.map((s) => `<button type="button" class="chip ${minSal === s.val ? "selected" : ""}" data-pref-sal="${s.val}">${esc(s[lang()])}</button>`).join("")}
        </div>
        <div class="chip-group" style="margin-top:8px">
          <button type="button" class="chip ${salaryOnly ? "selected" : ""}" id="btn-toggle-sal-only">${salaryOnly ? ICONS.check : ""} ${esc(tr("salary_only_lbl"))}</button>
        </div>
      </div>
      <div class="card">
        <h2 class="section-head">${ICONS.ban} <span>${esc(tr("deal_title"))}</span></h2>
        <div class="chip-group">
          <button type="button" class="chip ${hasSalesBlock ? "selected" : ""}" id="btn-toggle-nosales">${hasSalesBlock ? ICONS.check : ""} ${esc(tr("nosales_btn"))}</button>
          ${negChips}
        </div>
        <label class="field-label" for="custom-neg-input">${esc(tr("add_neg_label"))}</label>
        <div class="input-row">
          <input id="custom-neg-input" type="text" placeholder="${esc(tr("add_neg_ph"))}" />
          <button type="button" class="btn btn-soft" id="btn-add-neg">${esc(tr("add_btn"))}</button>
        </div>
      </div>
      ${!cv ? resetBtnHtml : ""}
    </div>
    ${cv ? `<button type="button" class="btn btn-primary sticky-cta" id="btn-start-hunting">${ICONS.briefcase} ${esc(tr("start_hunting"))}</button>` : ""}
    ${cv ? resetBtnHtml : ""}
  `;

  $("#btn-toggle-prefs").onclick = () => {
    state.prefsExpanded = !prefsOpen;
    renderProfile();
  };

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
      let cur = [...((state.cv?.inferred_roles) || [])];
      const idx = cur.findIndex((x) => x.toLowerCase() === role.toLowerCase());
      if (idx >= 0) {
        if (cur.length <= 1) return showToast("Minimal pilih 1 posisi.");
        cur.splice(idx, 1);
      } else {
        cur.push(role);
      }
      resetDeckCache();
      updatePrefs({ inferred_roles: cur });
      triggerSquash(document.querySelector(`[data-role="${CSS.escape(role)}"]`));
    };
  });
  if ($("#btn-add-role")) {
    $("#btn-add-role").onclick = async () => {
      const val = $("#custom-role-input").value.trim();
      if (!val) return;
      const cur = [...new Set([...((state.cv?.inferred_roles) || []), val])].slice(0, 5);
      resetDeckCache();
      await updatePrefs({ inferred_roles: cur });
    };
  }
  root.querySelectorAll("[data-pref-loc]").forEach((btn) => {
    btn.onclick = async () => {
      const loc = btn.dataset.prefLoc;
      const cur = new Set(state.user?.target_locations || []);
      if (cur.has(loc)) {
        if (cur.size <= 1) return showToast("Minimal pilih 1 lokasi.");
        cur.delete(loc);
      } else {
        cur.add(loc);
      }
      resetDeckCache();
      updatePrefs({ target_locations: [...cur] });
      triggerSquash(document.querySelector(`[data-pref-loc="${CSS.escape(loc)}"]`));
    };
  });
  root.querySelectorAll("[data-pref-ind]").forEach((btn) => {
    btn.onclick = async () => {
      const ind = btn.dataset.prefInd;
      const cur = new Set(state.user?.preferred_industries || []);
      if (cur.has(ind)) cur.delete(ind);
      else cur.add(ind);
      resetDeckCache();
      // Picking an industry you once blocked unblocks it.
      const blocked = (state.user?.blocked_industries || []).filter((b) => b !== ind);
      updatePrefs({ preferred_industries: [...cur], blocked_industries: blocked });
      triggerSquash(document.querySelector(`[data-pref-ind="${CSS.escape(ind)}"]`));
    };
  });
  root.querySelectorAll("[data-unblock-ind]").forEach((btn) => {
    btn.onclick = async () => {
      const ind = btn.dataset.unblockInd;
      resetDeckCache();
      await updatePrefs({ blocked_industries: (state.user?.blocked_industries || []).filter((b) => b !== ind) });
    };
  });
  root.querySelectorAll("[data-pref-sal]").forEach((btn) => {
    btn.onclick = async () => {
      const val = Number(btn.dataset.prefSal || 0);
      resetDeckCache();
      updatePrefs({ min_salary_idr: val });
      triggerSquash(document.querySelector(`[data-pref-sal="${val}"]`));
    };
  });
  $("#btn-toggle-sal-only").onclick = async () => {
    resetDeckCache();
    updatePrefs({ salary_only: !state.user?.salary_only });
    triggerSquash($("#btn-toggle-sal-only"));
  };
  $("#btn-toggle-nosales").onclick = async () => {
    const cur = new Set((state.user?.negative_keywords || []).map((x) => x.toLowerCase()));
    const salesOn = [...cur].some((k) => k.includes("sales"));
    if (salesOn) {
      SALES_KW.forEach((k) => cur.delete(k));
    } else {
      SALES_KW.forEach((k) => cur.add(k));
    }
    resetDeckCache();
    updatePrefs({ negative_keywords: [...cur] });
    triggerSquash($("#btn-toggle-nosales"));
  };
  $("#btn-add-neg").onclick = async () => {
    const raw = $("#custom-neg-input").value.trim();
    if (!raw) return;
    const additions = raw
      .split(",")
      .map((x) => x.trim().toLowerCase())
      .filter((x) => x.length >= 2);
    if (!additions.length) return;
    const cur = [...(state.user?.negative_keywords || [])];
    const seen = new Set(cur.map((k) => k.toLowerCase()));
    additions.forEach((kw) => {
      if (!seen.has(kw)) {
        cur.push(kw);
        seen.add(kw);
      }
    });
    $("#custom-neg-input").value = "";
    resetDeckCache();
    await updatePrefs({ negative_keywords: cur.slice(-30) });
  };
  root.querySelectorAll("[data-rm-kw]").forEach((btn) => {
    btn.onclick = async () => {
      const target = btn.dataset.rmKw.toLowerCase();
      const next = (state.user?.negative_keywords || []).filter((k) => k.toLowerCase() !== target);
      resetDeckCache();
      await updatePrefs({ negative_keywords: next });
    };
  });
  if ($("#btn-start-hunting")) {
    attachMagnetic($("#btn-start-hunting"));
    $("#btn-start-hunting").onclick = async () => {
      setTab("loker");
      if (!state.currentJob) await prefetchDeck(true);
    };
  }
  $("#btn-reset-feed").onclick = (e) => confirmResetFeed(e.currentTarget);
}

function confirmResetFeed(originEl = null) {
  openConfirmSheet({
    title: tr("reset_confirm_title"),
    desc: tr("reset_confirm_desc"),
    confirmLabel: tr("reset_confirm_action"),
    cancelLabel: tr("cancel_btn"),
    originEl,
    onConfirm: async () => {
      try {
        const res = await api("/api/web/reset", { method: "POST" });
        // Reset brings every skipped job back anyway, so there is nothing left to undo.
        state.skipStack = [];
        saveSkipStack();
        state.user = res.user;
        resetDeckCache();
        showToast(tr("reset_done", { n: res.cleared }));
        renderAll();
        if (state.tab === "loker") prefetchDeck(true);
      } catch (err) {
        showToast(err.message);
      }
    },
  });
}

function confirmDeleteSaved(jobId, originEl = null) {
  openConfirmSheet({
    title: tr("delete_saved_title"),
    desc: tr("delete_saved_desc"),
    confirmLabel: tr("delete_saved_action"),
    cancelLabel: tr("cancel_btn"),
    originEl,
    onConfirm: async () => {
      // Dismissed (no reason) = out of Saved and out of the feed, nothing learned or blocked.
      const res = await actOnJob(jobId, "dismiss", false);
      if (!res) return;
      state.savedItems = state.savedItems.filter((j) => j.id !== jobId);
      showToast(tr("deleted_saved_toast"));
      renderAll();
    },
  });
}

function savedCardsHtml(items) {
  if (!items.length) {
    return `<div class="card empty-card"><p class="empty-desc" style="margin:0">${esc(tr("saved_search_empty"))}</p></div>`;
  }
  return items
    .map((job) => {
      const st = job.status || "saved";
      const mode = workModeBadge(job);
      return `
      <div class="card">
        <div class="saved-head">
          <div class="company-monogram">${esc(companyInitials(job.company))}</div>
          <div style="flex:1;min-width:0">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px">
              <h2 class="saved-title">${esc(job.title)}</h2>
              <span class="status-badge ${esc(st)}">${esc(tr(`status_${st}`))}</span>
            </div>
            <div class="saved-meta">
              <span>${esc(job.company)}</span>
              <span>${esc(job.location)}</span>
              <span>${esc(mode.label)}</span>
            </div>
            ${sourceLinkHtml(job)}
            ${psikotesLinkHtml(job)}
          </div>
        </div>
        <div class="chip-group" style="margin:12px 0">
          <button class="chip ${st === "saved" ? "selected" : ""}" data-status="saved" data-jid="${job.id}">${esc(tr("status_saved"))}</button>
          <button class="chip ${st === "applied" ? "selected" : ""}" data-status="applied" data-jid="${job.id}">${esc(tr("status_applied"))}</button>
          <button class="chip ${st === "interviewing" ? "selected" : ""}" data-status="interviewing" data-jid="${job.id}">${esc(tr("status_interviewing"))}</button>
          <button type="button" class="chip chip-delete" data-delete-jid="${job.id}" aria-label="${esc(tr("delete_saved"))}">${ICONS.trash} ${esc(tr("delete_saved"))}</button>
        </div>
        <div class="action-grid" style="margin-top:0">
          ${applyButtonHtml(job, "btn btn-outline")}
          <button class="btn btn-primary" data-tailor-id="${job.id}">${ICONS.fileText} ${esc(tr("btn_tailor_short"))}</button>
        </div>
      </div>`;
    })
    .join("");
}

function bindSavedListHandlers(root) {
  root.querySelectorAll("[data-status]").forEach((btn) => {
    btn.onclick = async () => {
      triggerSquash(btn);
      await actOnJob(Number(btn.dataset.jid), btn.dataset.status, false);
      await loadSaved();
    };
  });
  root.querySelectorAll("[data-delete-jid]").forEach((btn) => {
    btn.onclick = () => confirmDeleteSaved(Number(btn.dataset.deleteJid), btn);
  });
  bindFormApply(root, (id) => state.savedItems.find((j) => j.id === id));
  root.querySelectorAll("[data-tailor-id]").forEach((btn) => {
    btn.onclick = () => openTailoringSheet(Number(btn.dataset.tailorId), btn);
  });
}

function filterSavedItems(query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return state.savedItems;
  return state.savedItems.filter((j) =>
    `${j.title || ""} ${j.company || ""} ${j.location || ""}`.toLowerCase().includes(q)
  );
}

function renderSaved() {
  const root = $("#tab-saved");
  if (!state.savedItems.length) {
    root.innerHTML = `
      <div class="card empty-card">
        <div class="empty-badge">${ICONS.bookmark}</div>
        <h2 class="empty-title">${esc(tr("saved_empty_title"))}</h2>
        <p class="empty-desc">${esc(tr("saved_empty_desc"))}</p>
      </div>`;
    return;
  }

  const isOpen = !!state.savedSearchOpen || !!state.savedSearch;
  root.innerHTML = `
    <div class="saved-toolbar${isOpen ? " is-searching" : ""}" id="saved-toolbar">
      <div class="saved-count-label">${esc(tr("saved_header_count", { n: state.savedItems.length }))}</div>
      <div class="search-expand${isOpen ? " is-open" : ""}" id="saved-search-wrap">
        <button type="button" class="search-expand-btn" id="saved-search-btn" aria-label="${esc(tr("saved_search_ph"))}">${ICONS.search}</button>
        <input type="search" class="search-expand-input" id="saved-search-input" value="${esc(state.savedSearch)}" placeholder="${esc(tr("saved_search_ph"))}" aria-label="${esc(tr("saved_search_ph"))}" />
        <button type="button" class="search-expand-clear" id="saved-search-clear" aria-label="${esc(tr("cancel_btn"))}">${ICONS.x}</button>
      </div>
    </div>
    <div id="saved-list">${savedCardsHtml(filterSavedItems(state.savedSearch))}</div>`;

  const listEl = $("#saved-list");
  const toolbar = $("#saved-toolbar");
  const wrap = $("#saved-search-wrap");
  const input = $("#saved-search-input");
  const btn = $("#saved-search-btn");
  const clearBtn = $("#saved-search-clear");

  bindSavedListHandlers(listEl);

  btn.onclick = () => {
    state.savedSearchOpen = true;
    wrap.classList.add("is-open");
    toolbar.classList.add("is-searching");
    requestAnimationFrame(() => input.focus());
  };
  input.oninput = () => {
    state.savedSearch = input.value;
    listEl.innerHTML = savedCardsHtml(filterSavedItems(state.savedSearch));
    bindSavedListHandlers(listEl);
  };
  clearBtn.onclick = () => {
    state.savedSearch = "";
    state.savedSearchOpen = false;
    input.value = "";
    wrap.classList.remove("is-open");
    toolbar.classList.remove("is-searching");
    listEl.innerHTML = savedCardsHtml(state.savedItems);
    bindSavedListHandlers(listEl);
  };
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
  if (state.tab === "loker") renderLoker();
  else if (state.tab === "profile") renderProfile();
  else if (state.tab === "saved") renderSaved();
  else if (state.tab === "chat") renderChat();
}

function resetDeckCache() {
  state.currentJob = null;
  state.jobQueue = [];
  state.actedIds = new Set();
  state.lastSwiped = null;
}

async function prefetchDeck(replaceCurrent = false) {
  if (!state.cv) return;
  if (state.prefetching) {
    // A background prefetch is already running. Returning here used to leave a flown-out
    // card on screen (blank feed) when the deck ran dry mid-request: wait for it instead,
    // then fetch again only if there is still nothing to show.
    if (replaceCurrent || !state.currentJob) {
      state.loadingMatch = true;
      renderLoker();
    }
    await state.prefetchPromise;
    if (state.currentJob) return;
    return prefetchDeck(true);
  }
  state.prefetching = true;
  state.feedError = null;
  let release;
  state.prefetchPromise = new Promise((resolve) => (release = resolve));
  if (replaceCurrent || !state.currentJob) {
    state.loadingMatch = true;
    renderLoker();
  }
  try {
    const excludeSet = new Set(state.actedIds || []);
    if (!replaceCurrent && state.currentJob?.id) excludeSet.add(state.currentJob.id);
    (state.jobQueue || []).forEach((j) => {
      if (j?.id) excludeSet.add(j.id);
    });
    const res = await api("/api/web/match/batch", {
      method: "POST",
      body: JSON.stringify({
        limit: 8,
        exclude_ids: Array.from(excludeSet),
        mark_first_sent: replaceCurrent || !state.currentJob,
      }),
    });
    const batch = (res.jobs || []).filter((j) => j?.id && !state.actedIds.has(j.id));
    if (replaceCurrent || !state.currentJob) {
      state.currentJob = batch[0] || null;
      state.jobQueue = batch.slice(1);
    } else {
      const seen = new Set(excludeSet);
      if (state.currentJob?.id) seen.add(state.currentJob.id);
      (state.jobQueue || []).forEach((j) => {
        if (j?.id) seen.add(j.id);
      });
      batch.forEach((j) => {
        if (j?.id && !seen.has(j.id) && !state.actedIds.has(j.id)) {
          state.jobQueue.push(j);
          seen.add(j.id);
        }
      });
    }
  } catch (err) {
    state.feedError = err.message || "error";
    showToast(err.message);
  } finally {
    // The deck may have emptied while this request was in flight: promote the queue.
    if (!state.currentJob && state.jobQueue?.length) {
      state.currentJob = state.jobQueue.shift();
      state.cardEnter = true;
    }
    state.prefetching = false;
    state.loadingMatch = false;
    release();
    renderAll();
  }
}

async function completeSwipe(job, action, keepIfSaveButton = false, reason = null, extra = null) {
  if (!job) return;
  if (keepIfSaveButton && action === "save") {
    await actOnJob(job.id, "save", false, null, job);
    return;
  }

  state.actedIds.add(job.id);
  state.jobQueue = (state.jobQueue || []).filter((j) => j?.id !== job.id);
  state.lastSwiped = { job, action };
  if (state.jobQueue.length > 0) {
    state.currentJob = state.jobQueue.shift();
    state.cardEnter = true;
    renderAll();
  } else {
    state.currentJob = null;
    state.loadingMatch = true;
    renderLoker();
  }

  const res = await actOnJob(job.id, action, false, reason, job, extra);
  if (action === "dismiss") {
    // The last action is now on the skip stack; lastSwiped only tracks an undoable save.
    if (state.lastSwiped?.job?.id === job.id) state.lastSwiped = null;
    const learnedKws = res?.learned_keywords?.length
      ? res.learned_keywords
      : (res?.learned_keyword ? [res.learned_keyword] : []);
    pushSkip(job, learnedKws.length > 0, !!res?.blocked_industry, res?.learned_keyword || "", learnedKws);
    if (res?.blocked_industry) dropQueuedIndustry(res.blocked_industry);
    if (learnedKws.length) dropQueuedKeywords(learnedKws);
    renderAll();
  }
  // Preload early: with the server-side deck cache a batch is instant, so ask while 4 are left.
  if (!state.currentJob || state.jobQueue.length < 4) {
    prefetchDeck(!state.currentJob);
  }
}

// Cards already queued in the browser were fetched before the block: drop that industry now.
function dropQueuedIndustry(industry) {
  state.jobQueue = (state.jobQueue || []).filter((j) => j?.industry !== industry);
  if (state.currentJob?.industry === industry) {
    state.currentJob = state.jobQueue.shift() || null;
    state.cardEnter = true;
    if (!state.currentJob) state.loadingMatch = true;
  }
  if (!state.currentJob || state.jobQueue.length < 4) prefetchDeck(!state.currentJob);
}

function titleMatchesBlockedKeywords(title, keywords) {
  if (!title || !keywords?.length) return false;
  const raw = String(title).toLowerCase();
  const norm = ` ${raw.replace(/[^a-z0-9]+/g, " ").trim()} `;
  return keywords.some((kw) => {
    const k = String(kw || "").trim().toLowerCase();
    if (!k) return false;
    if (k.length <= 3) {
      const escaped = k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      return new RegExp(`(^|[^a-z0-9])${escaped}([^a-z0-9]|$)`).test(raw);
    }
    if (raw.includes(k)) return true;
    const nk = k.replace(/[^a-z0-9]+/g, " ").trim();
    return !!nk && norm.includes(` ${nk} `);
  });
}

// Cards already queued in the browser were fetched before the domain block: purge them now.
function dropQueuedKeywords(keywords) {
  state.jobQueue = (state.jobQueue || []).filter((j) => !titleMatchesBlockedKeywords(j?.title, keywords));
  if (state.currentJob && titleMatchesBlockedKeywords(state.currentJob.title, keywords)) {
    state.currentJob = state.jobQueue.shift() || null;
    state.cardEnter = true;
    if (!state.currentJob) state.loadingMatch = true;
  }
  if (!state.currentJob || state.jobQueue.length < 4) prefetchDeck(!state.currentJob);
}

async function advanceDeck(job, _mode) {
  if (job?.id) {
    state.actedIds.add(job.id);
    state.jobQueue = (state.jobQueue || []).filter((j) => j?.id !== job.id);
    if (_mode === "next") {
      actOnJob(job.id, "seen", false, null, job);
    }
  }
  if (state.jobQueue.length > 0) {
    state.currentJob = state.jobQueue.shift();
    state.cardEnter = true;
    renderAll();
    if (state.jobQueue.length <= 4) prefetchDeck(false);
    return;
  }
  state.currentJob = null;
  state.loadingMatch = true;
  renderLoker();
  await prefetchDeck(true);
}

async function undoLastSwipe() {
  // A save swiped just now is undone first; otherwise bring back the latest skipped card.
  let prev = state.lastSwiped;
  let unblock = false;
  let unblockIndustry = false;
  let unblockKeyword = "";
  let unblockKeywords = [];
  if (prev) {
    state.lastSwiped = null;
  } else {
    const entry = state.skipStack.pop();
    if (!entry) return;
    saveSkipStack();
    prev = entry;
    unblock = !!entry.unblock;
    unblockIndustry = !!entry.unblockIndustry;
    unblockKeyword = entry.unblockKeyword || "";
    unblockKeywords = Array.isArray(entry.unblockKeywords) ? entry.unblockKeywords : [];
  }
  state.actedIds.delete(prev.job.id);
  state.jobQueue = (state.jobQueue || []).filter((j) => j?.id !== prev.job.id);
  if (state.currentJob && state.currentJob.id !== prev.job.id) {
    state.jobQueue.unshift(state.currentJob);
  }
  state.currentJob = { ...prev.job, status: "sent" };
  state.loadingMatch = false;
  renderAll();
  try {
    const res = await api(`/api/web/matches/${prev.job.id}/action`, {
      method: "POST",
      body: JSON.stringify({
        action: "undo",
        unblock,
        unblock_keyword: unblockKeyword || null,
        unblock_keywords: unblockKeywords.length ? unblockKeywords : null,
        unblock_industry: unblockIndustry,
        score: prev.job.raw_score ?? null,
        fit_reasons: prev.job.fit_reasons || [],
      }),
    });
    state.user = res.user;
    state.savedCount = res.saved_count;
    updateChrome();
  } catch (err) {
    showToast(err.message);
  }
}

async function actOnJob(jobId, action, reloadOnDismiss = true, reason = null, jobObj = null, extra = null) {
  try {
    const res = await api(`/api/web/matches/${jobId}/action`, {
      method: "POST",
      body: JSON.stringify({
        action,
        reason,
        custom_reason: extra?.custom_reason || null,
        block_custom_keyword: !!extra?.block_custom_keyword,
        score: jobObj?.raw_score ?? null,
        fit_reasons: jobObj?.fit_reasons || null,
      }),
    });
    state.user = res.user;
    state.savedCount = res.saved_count;
    if (action === "save") {
      if (state.currentJob?.id === jobId) state.currentJob.status = "saved";
      showToast(tr("saved_toast"));
      renderAll();
    } else if (action === "dismiss") {
      if (res.learned_keyword) showToast(`Blokir: ${res.learned_keyword}`);
      else if (res.blocked_industry) showToast(tr("industry_blocked_toast", { ind: res.blocked_industry }));
      else if (reason === "custom" && extra?.custom_reason) showToast(tr("skip_custom_saved_toast"));
      if (reloadOnDismiss) await advanceDeck(jobObj, "dismiss");
    }
    return res;
  } catch (err) {
    showToast(err.message);
    return null;
  }
}

function openSkipSheet(jobId, originEl = null) {
  const job = state.currentJob?.id === jobId ? state.currentJob : null;
  openSheet(
    tr("skip_title"),
    `<div class="action-grid" style="margin-top:0">
      <button class="btn btn-outline btn-full" id="sk-domain">${esc(tr("skip_domain"))}</button>
      <button class="btn btn-outline btn-full" id="sk-senior">${esc(tr("skip_senior"))}</button>
      <button class="btn btn-outline btn-full" id="sk-loc">${esc(tr("skip_location"))}</button>
      ${job?.industry ? `<button class="btn btn-outline btn-full" id="sk-ind">${esc(tr("skip_industry", { ind: job.industry }))}</button>` : ""}
    </div>
    <form id="sk-custom-form" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border)">
      <label for="sk-custom-input" class="small-muted" style="display:block;margin-bottom:6px;font-weight:600">${esc(tr("skip_custom_label"))}</label>
      <div class="inline-form">
        <input id="sk-custom-input" type="text" maxlength="200" placeholder="${esc(tr("skip_custom_ph"))}" />
        <button type="submit" class="btn btn-primary" id="sk-custom-submit">${esc(tr("skip_custom_submit"))}</button>
      </div>
      <label class="small-muted" style="display:flex;align-items:center;gap:6px;margin-top:8px;cursor:pointer">
        <input id="sk-custom-block" type="checkbox" style="width:auto;margin:0" />
        <span>${esc(tr("skip_custom_block"))}</span>
      </label>
    </form>`,
    originEl
  );
  const handleReason = async (reason, extra = null) => {
    closeSheet();
    if (!job) {
      actOnJob(jobId, "dismiss", true, reason, null, extra);
      return;
    }
    if (state.cardBusy) return;
    state.cardBusy = true;
    try {
      // Same path as a left swipe: fly out, then advance the deck once.
      await flyOutCard(-1, "stamp-skip");
      await completeSwipe(job, "dismiss", false, reason, extra);
    } finally {
      state.cardBusy = false;
    }
  };
  $("#sk-domain").onclick = () => handleReason("domain");
  $("#sk-senior").onclick = () => handleReason("senior");
  $("#sk-loc").onclick = () => handleReason("location");
  if ($("#sk-ind")) $("#sk-ind").onclick = () => handleReason("industry");
  $("#sk-custom-form").onsubmit = (e) => {
    e.preventDefault();
    const note = ($("#sk-custom-input").value || "").trim();
    if (!note) {
      $("#sk-custom-input").focus();
      return;
    }
    const blockKw = !!$("#sk-custom-block")?.checked;
    handleReason("custom", { custom_reason: note, block_custom_keyword: blockKw });
  };
}

async function openTailoringSheet(jobId, originEl = null) {
  const tailorStages = tr("loading_tailor_stages");
  setButtonProgress(originEl, "loading");
  openSheet(
    tr("tailor_title"),
    `<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton" style="height:84px"></div>${renderLoadingBlock("tailor-loading-stage", tailorStages[0] || tr("btn_tailor"))}`,
    originEl
  );
  startLoadingStages("tailor", "#tailor-loading-stage", tailorStages);
  try {
    const data = await api(`/api/web/matches/${jobId}/tailor`);
    stopLoadingStages("tailor");
    setButtonProgress(originEl, "done");
    const mailtoHref = data.hr_email
      ? `mailto:${encodeURIComponent(data.hr_email)}?subject=${encodeURIComponent(data.email_subject || "")}&body=${encodeURIComponent(data.email_body || "")}`
      : "";
    const gmailHref = `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(data.hr_email || "")}&su=${encodeURIComponent(data.email_subject || "")}&body=${encodeURIComponent(data.email_body || "")}`;
    const applyUrl = findJobUrl(jobId);

    openSheet(
      `${data.job_title} @ ${data.company}`,
      `
      <div class="action-grid" style="margin-top:0;margin-bottom:8px">
        <a class="btn btn-primary" data-dl-progress="1" href="/api/web/matches/${jobId}/cv.docx" target="_blank">${ICONS.download} ${esc(tr("btn_docx"))}</a>
        <a class="btn btn-dark" data-dl-progress="1" href="/api/web/matches/${jobId}/cv.pdf" target="_blank">${ICONS.download} ${esc(tr("btn_pdf"))}</a>
      </div>
      ${applyUrl ? `<a class="btn btn-outline" style="width:100%;margin-bottom:10px" href="${esc(applyUrl)}" target="_blank" rel="noopener noreferrer">${ICONS.external} ${esc(tr("btn_apply"))}</a>` : ""}
      <span class="sheet-section-title">1. ATS Keywords</span>
      ${(data.ats_keywords || []).length ? `<div class="chip-group" style="margin-top:0;margin-bottom:8px">${data.ats_keywords.map((k) => `<span class="meta-pill">${esc(k)}</span>`).join("")}</div>` : ""}
      ${(data.unbacked_keywords || []).length ? `<div class="small-muted tailor-gaps" style="margin:2px 0 10px"><strong>${esc(tr("tailor_gaps_title"))}</strong> ${esc(data.unbacked_keywords.slice(0, 6).join(", "))}<br>${esc(tr("tailor_gaps_note"))}</div>` : ""}
      <span class="sheet-section-title">2. CV Bullet Suggestions</span>
      ${(data.bullet_rewrites || []).length
        ? `<ul class="reasons-list" style="margin-bottom:10px">${data.bullet_rewrites.map((b) => `<li><span class="check-ic">${ICONS.check}</span><span>${esc(b)}</span></li>`).join("")}</ul>`
        : `<p class="small-muted" style="margin:4px 0 10px">${esc(tr("tailor_bullets_none"))}</p>`}
      <span class="sheet-section-title">3. Recruiter / HR DM</span>
      <div class="copy-box" id="dm-box">${esc(data.recruiter_dm)}</div>
      <button class="btn btn-soft" style="width:100%;margin-bottom:8px" id="btn-copy-dm">${ICONS.copy} ${esc(tr("copy_dm"))}</button>
      <span class="sheet-section-title">4. Email Lamaran</span>
      ${data.hr_email ? `<div class="small-muted" style="margin-top:4px">To: <strong>${esc(data.hr_email)}</strong></div>` : ""}
      <div class="small-muted" style="margin-top:2px">Subject: <strong>${esc(data.email_subject)}</strong></div>
      <div class="copy-box">${esc(data.email_body)}</div>
      <div class="action-grid">
        <a class="btn btn-gmail ${mailtoHref ? "" : "btn-full"}" href="${gmailHref}" target="_blank" rel="noopener noreferrer">${ICONS.mail} ${esc(tr("open_gmail"))}</a>
        ${mailtoHref ? `<a class="btn btn-dark" href="${mailtoHref}">${ICONS.external} ${esc(tr("open_email"))}</a>` : ""}
        <button class="btn btn-soft btn-full" id="btn-copy-email">${ICONS.copy} ${esc(tr("copy_email"))}</button>
      </div>
      <p class="small-muted" style="margin:8px 0 0">${esc(tr("attach_note"))}</p>`,
      originEl
    );
    $("#sheet-body").querySelectorAll("[data-dl-progress]").forEach((link) => {
      link.addEventListener("click", () => {
        setButtonProgress(link, "loading");
        setTimeout(() => setButtonProgress(link, "done"), 900);
      });
    });
    $("#btn-copy-dm").onclick = () => copyText(data.recruiter_dm);
    $("#btn-copy-email").onclick = () => copyText(`Subject: ${data.email_subject}\n\n${data.email_body}`);
  } catch (err) {
    stopLoadingStages("tailor");
    setButtonProgress(originEl, "idle");
    closeSheet();
    showToast(err.message);
  }
}

async function uploadCvFile(file) {
  let goToFirstMatch = false;
  state.uploadingCv = true;
  renderProfile();
  startLoadingStages("cv", "#cv-upload-stage", tr("loading_cv_stages"));
  try {
    const buf = await file.arrayBuffer();
    const res = await fetch("/api/web/cv", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-Filename": encodeURIComponent(file.name || "cv.pdf"), ...refHeaders() },
      body: buf,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Upload gagal");
    state.user = data.user;
    state.cv = data.cv;
    state.atsScore = data.ats_score;
    resetDeckCache();
    showToast(tr("cv_parsed_toast"));
    // First upload (no location yet): go straight to the first match instead of setup.
    goToFirstMatch = !state.user?.target_locations?.length;
  } catch (err) {
    showToast(err.message);
  } finally {
    stopLoadingStages("cv");
    state.uploadingCv = false;
    renderAll();
  }
  if (goToFirstMatch) {
    setTab("loker");
    prefetchDeck(true);
  }
}

// Preference taps update the screen at once, then save in the background.
// One save is in flight at a time; taps made meanwhile are merged into the next save,
// so a quick second tap can't be overwritten by the first tap's reply.
let prefsInFlight = null;
let prefsPending = null;
let prefsWaiters = [];
let prefsConfirmed = null;

function applyPrefsLocally(patch) {
  const { inferred_roles: roles, ...userPatch } = patch;
  state.user = { ...(state.user || {}), ...userPatch };
  if (roles && state.cv) {
    const options = [...(state.cv.role_options || [])];
    roles.forEach((r) => {
      if (!options.some((o) => o.toLowerCase() === r.toLowerCase())) options.push(r);
    });
    state.cv = { ...state.cv, inferred_roles: roles, role_options: options.slice(0, 6) };
  }
}

function focusKeyOf(el) {
  if (!(el instanceof HTMLElement)) return null;
  for (const attr of ["data-pref-loc", "data-pref-ind", "data-pref-sal", "data-role", "data-rm-kw"]) {
    if (el.hasAttribute(attr)) return `[${attr}="${CSS.escape(el.getAttribute(attr))}"]`;
  }
  return el.id ? `#${CSS.escape(el.id)}` : null;
}

function rerenderKeepingFocus() {
  const key = focusKeyOf(document.activeElement);
  renderAll();
  if (key) document.querySelector(key)?.focus({ preventScroll: true });
}

function updatePrefs(patch) {
  if (!prefsInFlight && !prefsPending) {
    prefsConfirmed = { user: state.user, cv: state.cv, atsScore: state.atsScore };
  }
  applyPrefsLocally(patch);
  rerenderKeepingFocus();
  prefsPending = { ...(prefsPending || {}), ...patch };
  const done = new Promise((resolve) => prefsWaiters.push(resolve));
  if (!prefsInFlight) prefsInFlight = flushPrefs();
  return done;
}

async function flushPrefs() {
  while (prefsPending) {
    const body = prefsPending;
    const waiters = prefsWaiters;
    prefsPending = null;
    prefsWaiters = [];
    try {
      const res = await api("/api/web/preferences", { method: "PATCH", body: JSON.stringify(body) });
      prefsConfirmed = { user: res.user, cv: res.cv, atsScore: res.ats_score };
      if (!prefsPending) {
        // Nothing newer queued: the server's copy is the truth.
        state.user = res.user;
        state.cv = res.cv;
        state.atsScore = res.ats_score;
        rerenderKeepingFocus();
      }
    } catch (err) {
      // Drop this save and anything queued behind it, and show the last saved state again.
      prefsPending = null;
      waiters.push(...prefsWaiters);
      prefsWaiters = [];
      if (prefsConfirmed) {
        state.user = prefsConfirmed.user;
        state.cv = prefsConfirmed.cv;
        state.atsScore = prefsConfirmed.atsScore;
        rerenderKeepingFocus();
      }
      showToast(err.message);
    }
    waiters.forEach((resolve) => resolve());
  }
  prefsInFlight = null;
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
    if (res.last_job !== undefined) state.currentJob = res.last_job || state.currentJob;
    if (res.saved_count !== undefined) state.savedCount = res.saved_count;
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
  window.addEventListener("resize", syncNavGlider);
  $("#sheet-close").onclick = closeSheet;
  $("#sheet-backdrop").onclick = (e) => {
    if (e.target === $("#sheet-backdrop")) closeSheet();
  };
  $("#lang-toggle").onclick = (e) => {
    triggerSquash(e.currentTarget);
    updatePrefs({ language: lang() === "id" ? "en" : "id" });
  };
  $("#chat-form").onsubmit = (e) => {
    e.preventDefault();
    sendChatMessage($("#chat-input").value);
  };
  requestAnimationFrame(syncNavGlider);

  try {
    const me = await api("/api/web/me");
    state.user = me.user;
    state.cv = me.cv;
    state.atsScore = me.ats_score;
    state.savedCount = me.saved_count || 0;
    state.currentJob = me.last_job || null;
    if (!state.cv) {
      api(`/api/web/sample-match?lang=${lang()}`)
        .then((s) => {
          state.sampleJob = s.job || null;
          if (!state.cv && state.tab === "loker") renderLoker();
        })
        .catch(() => {});
      setTab("profile");
    } else {
      renderAll();
      prefetchDeck(!state.currentJob);
    }
  } catch (err) {
    showToast(err.message);
  }
}

boot();
