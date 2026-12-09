"""A small, fictional Indonesian fresh-grad job pool covering every persona's field.

Company names are invented ("PT ... Contoh/Fiktif/Sampel") and apply links point at
example.com, so nothing here can be mistaken for a real vacancy. A few traps are mixed
in (sales canvassing, a 3-year role, a law-only and a nursing-only role) to check the
hard filters hold under concurrent load.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import Job

_J = [
    # (key, title, company, location, skills, description)
    ("proc-1", "Junior Process Engineer", "PT Kimia Contoh", "Cilegon, Banten, Indonesia",
     ["Aspen HYSYS", "HAZOP", "Process Simulation"],
     "Fresh graduate S1 Teknik Kimia / Chemical Engineering. Process simulation with Aspen HYSYS or Aspen Plus, HAZOP, mass balance. 0-1 tahun pengalaman."),
    ("proc-2", "Production Engineer (Fresh Graduate)", "PT Pupuk Sampel", "Bekasi, Jawa Barat, Indonesia",
     ["Process Engineering", "Six Sigma"],
     "Open for fresh graduates of Chemical or Industrial Engineering. Monitor production KPIs, troubleshoot process deviations, support continuous improvement."),
    ("tax-1", "Tax Staff", "KAP Fiktif & Partners", "Jakarta Selatan, DKI Jakarta, Indonesia",
     ["Taxation", "Brevet A/B", "Excel"],
     "Kualifikasi: S1 Akuntansi / Perpajakan, fresh graduate dipersilakan, memiliki Brevet A & B, memahami PPh 21, PPh 23 dan PPN."),
    ("acc-1", "Junior Accountant", "PT Distribusi Contoh", "Jakarta Timur, DKI Jakarta, Indonesia",
     ["Accounting", "Accurate", "Financial Reporting"],
     "S1 Akuntansi, fresh graduate. Menyusun jurnal, rekonsiliasi bank, laporan keuangan bulanan menggunakan Accurate."),
    ("hr-1", "HR Recruitment Staff", "PT Ritel Sampel", "Depok, Jawa Barat, Indonesia",
     ["Recruitment", "Psikotes", "HRIS"],
     "S1 Psikologi / Manajemen SDM, fresh graduate welcome. Screening CV, interview, administrasi psikotes, HRIS."),
    ("hr-2", "Talent Acquisition Associate", "PT Teknologi Fiktif", "Jakarta Selatan, DKI Jakarta, Indonesia",
     ["Recruitment", "Interviewing"],
     "Entry level talent acquisition for fresh graduates. Sourcing, screening and coordinating interviews."),
    ("swe-1", "Junior Backend Engineer", "PT Startup Contoh", "Tangerang Selatan, Banten, Indonesia",
     ["Python", "PostgreSQL", "Docker", "REST API"],
     "Fresh graduate Computer Science / Informatika. Build REST APIs in Python (FastAPI/Django) with PostgreSQL and Docker. 0-1 years."),
    ("swe-2", "Frontend Developer (Fresh Graduate)", "PT Ecommerce Fiktif", "Jakarta Barat, DKI Jakarta, Indonesia",
     ["JavaScript", "React", "TypeScript"],
     "Fresh graduates in Computer Science. React, JavaScript/TypeScript, REST API integration."),
    ("data-1", "Junior Data Analyst", "PT Bank Sampel", "Jakarta Pusat, DKI Jakarta, Indonesia",
     ["SQL", "Python", "Power BI", "Statistics"],
     "S1 Statistika / Matematika / Informatika, fresh graduate. SQL, Python, Power BI or Tableau dashboards, statistical analysis."),
    ("ppic-1", "PPIC Staff", "PT Otomotif Fiktif", "Cikarang, Bekasi, Jawa Barat, Indonesia",
     ["PPIC", "SAP", "Excel"],
     "S1 Teknik Industri, fresh graduate. Production planning, MRP, inventory control, SAP PP/MM."),
    ("scm-1", "Supply Chain Management Trainee", "PT FMCG Contoh", "Jakarta Utara, DKI Jakarta, Indonesia",
     ["Supply Chain", "Excel"],
     "Management trainee program for fresh graduates from Industrial Engineering, Logistics or Management."),
    ("qc-1", "Quality Control Staff (Food)", "PT Makanan Sampel", "Bogor, Jawa Barat, Indonesia",
     ["Quality Control", "HACCP", "GMP"],
     "S1 Teknologi Pangan / Biologi / Kimia, fresh graduate. HACCP, GMP, ISO 22000, uji mikrobiologi."),
    ("lab-1", "Laboratory Analyst", "PT Farmasi Fiktif", "Jakarta Timur, DKI Jakarta, Indonesia",
     ["Good Laboratory Practice", "PCR", "Quality Control"],
     "S1 Biologi / Kimia / Farmasi, fresh graduate. Good Laboratory Practice, PCR, microbiology testing."),
    ("civil-1", "Junior Site Engineer", "PT Konstruksi Contoh", "Jakarta Barat, DKI Jakarta, Indonesia",
     ["AutoCAD", "SAP2000", "Quantity Surveying"],
     "S1 Teknik Sipil, fresh graduate. Site supervision, AutoCAD shop drawings, SAP2000/ETABS."),
    ("nurse-1", "Perawat Pelaksana", "RS Contoh Medika", "Tangerang, Banten, Indonesia",
     ["Asuhan Keperawatan", "BLS"],
     "Wajib D3/S1 Keperawatan, memiliki STR aktif, BTCLS. Fresh graduate dipersilakan."),
    ("legal-1", "Legal Staff", "PT Properti Fiktif", "Jakarta Selatan, DKI Jakarta, Indonesia",
     ["Legal Drafting", "Contract Review"],
     "Wajib S1 Ilmu Hukum, fresh graduate. Legal drafting, review kontrak, perizinan."),
    ("mkt-1", "Digital Marketing Officer", "PT Brand Sampel", "Jakarta Pusat, DKI Jakarta, Indonesia",
     ["Digital Marketing", "Social Media", "SEO", "Google Analytics"],
     "Fresh graduate from Management / Communication. Social media content, SEO, Google Analytics reporting."),
    ("content-1", "Content Writer", "PT Media Contoh", "Depok, Jawa Barat, Indonesia",
     ["Content Writing", "Copywriting", "SEO"],
     "Semua jurusan, fresh graduate. Menulis artikel dan copywriting dalam Bahasa Indonesia dan Inggris."),
    ("mt-1", "Management Trainee", "PT Konglomerasi Fiktif", "Jakarta Pusat, DKI Jakarta, Indonesia",
     ["Leadership", "Excel"],
     "Program MT untuk fresh graduate S1 semua jurusan, IPK minimal 3.00."),
    ("design-1", "Graphic Designer", "PT Kreatif Sampel", "Bandung, Jawa Barat, Indonesia",
     ["Adobe Illustrator", "Adobe Photoshop", "Canva"],
     "S1 DKV, fresh graduate. Social media visuals, Adobe Illustrator, Photoshop."),
    ("uiux-1", "Junior UI/UX Designer", "PT Aplikasi Contoh", "Bandung, Jawa Barat, Indonesia",
     ["Figma", "UI/UX"],
     "Fresh graduate DKV / Informatika. Figma wireframes, prototyping, usability testing."),
    ("mech-1", "Maintenance Engineer", "PT Pabrik Fiktif", "Karawang, Jawa Barat, Indonesia",
     ["Preventive Maintenance", "PLC", "Root Cause Analysis"],
     "S1 Teknik Mesin / Elektro, fresh graduate. Preventive maintenance, PLC troubleshooting, RCA."),
    ("hse-1", "HSE Officer", "PT Baja Contoh", "Cilegon, Banten, Indonesia",
     ["HSE", "K3", "ISO 14001"],
     "S1 Teknik Lingkungan / K3, fresh graduate, sertifikat AK3 Umum menjadi nilai tambah. Pengelolaan limbah B3, AMDAL, IPAL."),
    ("fin-1", "Finance Staff", "PT Logistik Sampel", "Bekasi, Jawa Barat, Indonesia",
     ["Accounts Payable", "Bank Reconciliation", "Excel"],
     "S1 Akuntansi / Keuangan, fresh graduate. Accounts payable, bank reconciliation, Accurate."),
    # Traps
    ("trap-sales", "Sales Canvasser", "PT Distributor Fiktif", "Jakarta Utara, DKI Jakarta, Indonesia",
     ["Sales"],
     "Fresh graduate semua jurusan. Canvassing ke toko-toko, target penjualan harian, door to door."),
]

# Traps that should already be excluded at ingestion (is_fresh_grad False / max_yoe > 2).
_SENIOR = ("trap-senior", "Senior Process Engineer", "PT Kimia Contoh", "Cilegon, Banten, Indonesia",
           ["Aspen HYSYS"], "Minimal 5 tahun pengalaman sebagai process engineer.")
_INTERN = ("trap-intern", "Magang Data Analyst", "PT Bank Sampel", "Jakarta Pusat, DKI Jakarta, Indonesia",
           ["SQL"], "Program magang 6 bulan untuk mahasiswa tingkat akhir.")


def build_job_pool(ai) -> list[Job]:
    now = datetime.now(timezone.utc)
    jobs: list[Job] = []
    for i, (key, title, company, location, skills, desc) in enumerate(_J):
        jobs.append(
            Job(
                external_id=f"sim-{key}",
                source="sim:fixture",
                title=title,
                company=company,
                location=location,
                country="Indonesia",
                apply_url=f"https://example.com/jobs/{key}",
                description_text=desc,
                skills_required=skills,
                salary_text="Rp 5.500.000 - Rp 7.000.000",
                posted_at=now - timedelta(hours=6 + i),
                deadline_at=now + timedelta(days=14),
                embedding=ai.embed(f"{title}. {desc} Skills: {', '.join(skills)}"),
            )
        )
    for key, title, company, location, skills, desc in (_SENIOR, _INTERN):
        jobs.append(
            Job(
                external_id=f"sim-{key}",
                source="sim:fixture",
                title=title,
                company=company,
                location=location,
                country="Indonesia",
                apply_url=f"https://example.com/jobs/{key}",
                description_text=desc,
                skills_required=skills,
                is_fresh_grad=False,
                min_yoe=5 if key == "trap-senior" else 0,
                max_yoe=8 if key == "trap-senior" else 0,
                posted_at=now,
                embedding=ai.embed(f"{title}. {desc}"),
            )
        )
    return jobs
