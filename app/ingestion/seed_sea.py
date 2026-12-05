from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import Job


def get_sea_seed_jobs() -> list[Job]:
    """Curated Southeast Asia (SG / ID / MY) fresh-grad full-time roles to eliminate Day-1 cold start."""
    now = datetime.now(timezone.utc)
    return [
        Job(
            external_id="sea-seed-001",
            source="curated_sea",
            title="Graduate Software Engineer (2026/2027)",
            company="Grab",
            company_summary="SEA superapp · public (NASDAQ) · 10k+ staff",
            location="Singapore (Hybrid)",
            country="Singapore",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="SGD 6,000–7,500/mo",
            deadline_at=now + timedelta(days=5),
            recruiter_contact="Early Careers SG · campus@grab.example",
            apply_url="https://grab.careers/jobs/graduate-software-engineer-sg",
            description_text=(
                "Full-time graduate software engineer role for fresh computer science and engineering graduates "
                "(0-1 years of experience). Work on distributed backend systems in Go, Python, and PostgreSQL, "
                "or mobile/web surfaces in TypeScript and React. Visa sponsorship available for top graduates."
            ),
            skills_required=["Python", "Go", "TypeScript", "React", "PostgreSQL", "Docker"],
        ),
        Job(
            external_id="sea-seed-002",
            source="curated_sea",
            title="Junior Backend Engineer (Fresh Graduate)",
            company="GoTo Financial",
            company_summary="Indonesia fintech & payments leader · 5k+ staff",
            location="Jakarta, Indonesia (Hybrid)",
            country="Indonesia",
            is_remote=False,
            min_yoe=0,
            max_yoe=2,
            is_fresh_grad=True,
            visa_sponsored=False,
            salary_text="IDR 12,000,000–17,000,000/mo",
            deadline_at=now + timedelta(days=3),
            recruiter_contact="Tech Recruiting ID · careers-id@gotofinancial.example",
            apply_url="https://www.gotocompany.com/careers/junior-backend-engineer",
            description_text=(
                "Join our core payments engineering team in Jakarta. Open to 2025/2026 fresh graduates with 0-2 years "
                "of experience. Strong fundamentals in Python, Go, Java, SQL, Redis, and REST/gRPC APIs. "
                "Local work authorization in Indonesia required."
            ),
            skills_required=["Python", "Go", "Java", "SQL", "PostgreSQL", "Redis"],
        ),
        Job(
            external_id="sea-seed-003",
            source="curated_sea",
            title="Graduate Data Analyst",
            company="Shopee",
            company_summary="Leading SEA e-commerce platform · Sea Group",
            location="Singapore",
            country="Singapore",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="SGD 5,200–6,500/mo",
            deadline_at=now + timedelta(days=2),
            recruiter_contact="Campus Hiring Team · earlycareers@shopee.example",
            apply_url="https://careers.shopee.sg/job-detail/graduate-data-analyst",
            description_text=(
                "Analyze marketplace conversion, logistics, and buyer retention across Southeast Asia. "
                "Ideal for fresh graduates (0-1 YOE) fluent in SQL, Python, Pandas, Tableau, and Excel."
            ),
            skills_required=["SQL", "Python", "Pandas", "Tableau", "Excel", "Power BI"],
        ),
        Job(
            external_id="sea-seed-004",
            source="curated_sea",
            title="Management Trainee — Commercial & Operations (2026 Intake)",
            company="Bank Mandiri",
            company_summary="Indonesia's largest state-owned bank · 38k+ staff",
            location="Jakarta, Indonesia",
            country="Indonesia",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=False,
            salary_text="IDR 10,000,000–13,500,000/mo",
            deadline_at=now + timedelta(days=7),
            recruiter_contact="Officer Development Program · odp@bankmandiri.example",
            apply_url="https://www.bankmandiri.co.id/careers/odp-2026",
            description_text=(
                "Accelerated 18-month Officer Development Program (Management Trainee) for high-potential fresh graduates "
                "from Business, Economics, Engineering, or Finance. Rotations across corporate banking, strategy, and risk."
            ),
            skills_required=["Excel", "Financial Modeling", "Operations", "Consulting", "SQL"],
        ),
        Job(
            external_id="sea-seed-005",
            source="curated_sea",
            title="Associate Product Manager (New Grad)",
            company="Traveloka",
            company_summary="SEA travel & lifestyle unicorn · Jakarta & SG",
            location="Jakarta, Indonesia (Hybrid)",
            country="Indonesia",
            is_remote=False,
            min_yoe=0,
            max_yoe=2,
            is_fresh_grad=True,
            visa_sponsored=False,
            salary_text="IDR 13,000,000–18,000,000/mo",
            deadline_at=now + timedelta(days=6),
            recruiter_contact="Product Talent ID · apm@traveloka.example",
            apply_url="https://www.traveloka.com/en-id/careers/apm-new-grad",
            description_text=(
                "Own user-facing flight and hotel booking experiments. Open to fresh graduates (0-2 YOE) who combine "
                "product sense, SQL analytics, Figma wireframing, and user research."
            ),
            skills_required=["Product Management", "SQL", "Figma", "User Research", "Google Analytics"],
        ),
        Job(
            external_id="sea-seed-006",
            source="curated_sea",
            title="Junior Full-Stack Engineer (TypeScript / Python)",
            company="Xendit",
            company_summary="YC-backed SEA payments infrastructure · 800+ staff",
            location="Remote (Indonesia / Malaysia / Singapore)",
            country="Remote",
            is_remote=True,
            min_yoe=0,
            max_yoe=2,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="USD 1,600–2,600/mo",
            deadline_at=now + timedelta(days=9),
            recruiter_contact="Engineering Recruiting · talent@xendit.example",
            apply_url="https://www.xendit.co/en/careers/junior-fullstack-engineer",
            description_text=(
                "Build merchant dashboards and payment APIs for thousands of businesses across Indonesia, Philippines, "
                "and Malaysia. 0-2 years of experience; TypeScript, React, Node.js, Python, PostgreSQL, and AWS."
            ),
            skills_required=["TypeScript", "React", "Node.js", "Python", "PostgreSQL", "AWS"],
        ),
        Job(
            external_id="sea-seed-007",
            source="curated_sea",
            title="Graduate Technology Analyst (Software & Cloud)",
            company="Maybank",
            company_summary="Malaysia's largest banking group · 40k+ staff",
            location="Kuala Lumpur, Malaysia (Hybrid)",
            country="Malaysia",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=False,
            salary_text="MYR 4,800–6,000/mo",
            deadline_at=now + timedelta(days=4),
            recruiter_contact="Global Maybank Apprentice · apprentice@maybank.example",
            apply_url="https://www.maybank.com/careers/graduate-tech-analyst",
            description_text=(
                "2-year rotational technology graduate program in Kuala Lumpur covering cloud engineering, "
                "Java/Spring Boot microservices, Python automation, and cybersecurity. 0-1 YOE fresh grads."
            ),
            skills_required=["Java", "Spring Boot", "Python", "SQL", "AWS", "Docker"],
        ),
        Job(
            external_id="sea-seed-008",
            source="curated_sea",
            title="Junior AI / Machine Learning Engineer",
            company="AI Singapore / Sea AI Lab Partner",
            company_summary="Applied AI research & engineering hub · Singapore",
            location="Singapore",
            country="Singapore",
            is_remote=False,
            min_yoe=0,
            max_yoe=2,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="SGD 5,800–7,200/mo",
            deadline_at=now + timedelta(days=8),
            recruiter_contact="AI Talent Team · hiring@aisingapore.example",
            apply_url="https://aisingapore.org/careers/junior-ml-engineer",
            description_text=(
                "Build production LLM and computer vision pipelines for Southeast Asian languages. "
                "Open to fresh B.Sc./M.Sc. graduates with strong Python, PyTorch, FastAPI, and Docker skills."
            ),
            skills_required=["Python", "PyTorch", "FastAPI", "Docker", "Scikit-learn", "SQL"],
        ),
        Job(
            external_id="sea-seed-009",
            source="curated_sea",
            title="Graduate Investment Banking / Corporate Finance Analyst",
            company="DBS Bank",
            company_summary="Leading Asian financial services group · Singapore",
            location="Singapore",
            country="Singapore",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="SGD 7,000–8,500/mo",
            deadline_at=now + timedelta(days=2),
            recruiter_contact="DBS Early Careers · gradhiring@dbs.example",
            apply_url="https://www.dbs.com/careers/graduate-finance-analyst",
            description_text=(
                "Support M&A, ECM/DCM transactions, and valuation modeling across ASEAN. "
                "Open to 2026/2027 fresh graduates with strong Financial Modeling, Valuation, Accounting, and Excel skills."
            ),
            skills_required=["Financial Modeling", "Valuation", "Accounting", "Excel", "Bloomberg"],
        ),
        Job(
            external_id="sea-seed-010",
            source="curated_sea",
            title="Junior UI/UX Product Designer",
            company="Carsome",
            company_summary="SEA's largest integrated car e-commerce platform · MY",
            location="Kuala Lumpur, Malaysia (Hybrid)",
            country="Malaysia",
            is_remote=False,
            min_yoe=0,
            max_yoe=2,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="MYR 4,500–6,200/mo",
            deadline_at=now + timedelta(days=10),
            recruiter_contact="Design Recruiting MY · design@carsome.example",
            apply_url="https://www.carsome.my/careers/junior-ui-ux-designer",
            description_text=(
                "Design end-to-end mobile and web journeys for car buyers across Malaysia, Indonesia, and Thailand. "
                "Fresh grads (0-2 YOE) with a strong Figma portfolio and user research experience."
            ),
            skills_required=["Figma", "UI/UX", "User Research", "Product Management"],
        ),
        Job(
            external_id="sea-seed-011",
            source="curated_sea",
            title="Graduate Growth & Performance Marketing Associate",
            company="ShopBack",
            company_summary="Shopping & rewards platform across APAC · SG & MY",
            location="Kuala Lumpur, Malaysia (Hybrid)",
            country="Malaysia",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=False,
            salary_text="MYR 4,200–5,500/mo",
            deadline_at=now + timedelta(days=6),
            recruiter_contact="Growth Team MY · people@shopback.example",
            apply_url="https://corporate.shopback.com/careers/graduate-growth-marketing",
            description_text=(
                "Run paid acquisition, SEO, and CRM retention experiments for Malaysia and Singapore campaigns. "
                "Great for fresh graduates skilled in Marketing, SEO, Google Analytics, Copywriting, and Excel."
            ),
            skills_required=["Marketing", "SEO", "Google Analytics", "Copywriting", "Excel"],
        ),
        Job(
            external_id="sea-seed-012",
            source="curated_sea",
            title="Business Analyst — Southeast Asia Graduate Program",
            company="Boston Consulting Group (BCG) SEA",
            company_summary="Global strategy consulting firm · Jakarta / SG / KL",
            location="Jakarta / Singapore / Kuala Lumpur",
            country="Indonesia",
            is_remote=False,
            min_yoe=0,
            max_yoe=1,
            is_fresh_grad=True,
            visa_sponsored=True,
            salary_text="Competitive + Sign-on Bonus",
            deadline_at=now + timedelta(days=5),
            recruiter_contact="SEA Campus Recruiting · searecruiting@bcg.example",
            apply_url="https://careers.bcg.com/sea-associate-graduate",
            description_text=(
                "Solve high-impact strategy and digital transformation cases for ASEAN enterprises. "
                "Open to final-year students and fresh graduates (0-1 YOE) from all majors with strong analytical, "
                "Excel, SQL, and consulting problem-solving skills."
            ),
            skills_required=["Consulting", "Excel", "SQL", "Financial Modeling", "Operations"],
        ),
    ]
