"""Deterministic fake resumes for seeding, benchmarks and integration tests.

No real people: names, companies and schools are built from small word lists, emails use
example.com and phones 555-01xx. The same `seed` always gives the same resumes, so
benchmark runs are comparable.

Each resume follows one career track (vs random skills, which gave incoherent people
like a "Software Engineer" with ios, cypress and kubernetes): its skills, job titles,
bullets and projects come from that track, titles rise with years, and the summary is
written from the jobs. One or two listed skills never appear in the work, so the
ATS-style "listed only, no credit" case stays in the data.
"""

import random
from dataclasses import dataclass
from datetime import date
from string import Formatter

from app.models.resume import (
    Certification,
    Contact,
    Education,
    Job,
    NewResume,
    Project,
    SpokenLanguage,
    evidence_text,
    title_levels,
)
from app.models.skill import Skill
from app.services.kb_core import core_skills, tags_for
from app.services.kb_graph import ngram_keys
from app.services.kb_service import categories_named, evidence, skill_terms
from app.services.resume_parser import redact_contact, split_sections

FIRST = ["Ava", "Ben", "Chen", "Dana", "Eli", "Fatima", "Gus", "Hana", "Ivan", "Jia"]
FIRST += ["Kofi", "Lena", "Mo", "Nia", "Omar", "Priya", "Quinn", "Ravi", "Sara", "Tom"]
LAST = ["Ahmed", "Brown", "Chen", "Diaz", "Evans", "Fischer", "Garcia", "Ito", "Jones", "Kim"]
LAST += ["Lopez", "Mehta", "Novak", "Okafor", "Patel", "Rossi", "Singh", "Tanaka", "Ueda", "Wong"]
# Invented companies, each with the industry its bullets and the summary mention.
COMPANIES = {
    "Northwind Labs": "developer tools",
    "Bluefin Analytics": "analytics",
    "Cedar Health": "healthcare",
    "Lumen Retail": "e-commerce",
    "Orbital Freight": "logistics",
    "Brightpath Bank": "banking",
    "Keystone Insurance": "insurance",
    "Helio Energy": "energy",
    "Quarry Games": "gaming",
    "Riverbend Media": "media streaming",
    "Tidewater Travel": "travel",
    "Summit Payments": "payments",
    "Juniper Learning": "education",
    "Granite Telecom": "telecom",
    "Maple Robotics": "robotics",
}
CITIES = ["Dallas, TX", "Austin, TX", "Seattle, WA", "New York, NY", "Chicago, IL"]
CITIES += ["Denver, CO", "Remote"]
SCHOOLS = ["UT Dallas", "UT Austin", "Texas A&M", "Georgia Tech", "UIUC", "Purdue", "ASU"]
DEGREES = ["BS", "MS", "BA", "PhD"]
FIELDS = ["Computer Science", "Information Systems", "Electrical Engineering"]
FIELDS += ["Mathematics", "Data Science"]
# certification -> (issuer, the skill it proves)
CERTS = {
    "AWS Certified Solutions Architect - Associate": ("Amazon Web Services", "aws"),
    "Google Cloud Professional Cloud Architect": ("Google Cloud", "gcp"),
    "Microsoft Certified: Azure Fundamentals": ("Microsoft", "azure"),
    "Certified Kubernetes Administrator (CKA)": ("Cloud Native Computing Foundation", "kubernetes"),
    "HashiCorp Certified: Terraform Associate": ("HashiCorp", "terraform"),
}
LANGUAGES = ["Spanish", "Hindi", "Mandarin", "French", "Arabic", "Telugu", "German"]
LEVELS = ["native", "fluent", "professional", "basic"]


# Kinds of skill a bullet or project can ask for: "{db}" is filled with one of the
# person's work skills of that kind, and a template is used only if they have one.
# Typed slots (vs any skill anywhere) keep sentences true: "a Bash service handling
# 12M requests" can't happen.
GROUPS = {
    "lang": (
        "python",
        "java",
        "go",
        "nodejs",
        "typescript",
        "javascript",
        "scala",
        "kotlin",
        "swift",
        "r",
        "csharp",
        "ruby",
        "rust",
        "php",
        "cplusplus",
    ),
    "web": ("spring", "django", "fastapi", "flask", "dotnet"),
    "ui": ("react", "vue", "angular"),
    "markup": ("html", "css"),
    "design": ("figma",),
    "db": ("postgresql", "mysql", "mongodb", "redis", "dynamodb", "elasticsearch"),
    "warehouse": ("snowflake", "bigquery", "redshift"),
    "stream": ("kafka",),
    "cloud": ("aws", "gcp", "azure"),
    "aws": ("aws-lambda", "aws-s3", "aws-ec2", "dynamodb"),
    "container": ("docker", "kubernetes"),
    "iac": ("terraform", "ansible"),
    "ci": ("jenkins", "github-actions", "ci-cd"),
    "test": ("selenium", "cypress", "pytest", "junit"),
    "ml": ("scikit-learn", "pytorch", "tensorflow"),
    "mlarea": ("machine-learning", "deep-learning", "nlp", "llm"),
    "data": ("pandas", "spark", "airflow", "dbt", "sql", "etl"),
    "bi": ("tableau", "power-bi", "excel"),
    "mobile": ("ios", "android", "react-native", "flutter"),
    "pm": ("jira", "agile"),
    "sec": ("penetration-testing", "siem"),
    "os": ("linux", "bash"),
    "api": ("rest-api", "graphql", "microservices"),
    "vcs": ("git",),
}


@dataclass(frozen=True)
class Track:
    title: str  # base title; seniority is added by years ("Senior Backend Engineer")
    weight: int  # how common the track is
    skills: tuple[str, ...]  # KB ids this kind of person uses
    focus: tuple[str, ...]  # one sentence for the summary
    # Bullets: {n} count, {p} percent, {k} volume, {ind} the company's industry, and a
    # GROUPS key ({lang}, {db}, ...) for a skill of that kind. Some have no skill slot,
    # so every job gets at least a few.
    bullets: tuple[str, ...]
    projects: tuple[tuple[str, str], ...]  # (name, description with skill slots)
    earlier: tuple[str, ...] = ()  # tracks an earlier job may come from


TRACKS = {
    "software": Track(
        "Software Engineer",
        5,
        (
            "python",
            "java",
            "go",
            "typescript",
            "react",
            "nodejs",
            "postgresql",
            "docker",
            "aws",
            "git",
            "rest-api",
            "redis",
            "graphql",
            "kubernetes",
        ),
        (
            "Ships product features end to end, from the database schema to the UI.",
            "Turns vague product ideas into small, well-tested releases.",
        ),
        (
            "Built the {lang} backend for self-serve onboarding, used by {k} {ind} customers.",
            "Rewrote the search page in {ui}, cutting load time by {p}%.",
            "Designed the {db} schema for billing and migrated {k} records with zero downtime.",
            "Opened the reporting features to {n} partner companies through {api}.",
            "Packaged every service with {container}; new engineers run the stack in one command.",
            "Fixed a memory leak in a {lang} worker that had caused {n} outages a month.",
            "Shipped {n} customer-facing features a quarter for the {ind} product.",
            "Cut escaped bugs by {p}% by adding tests to every pull request.",
        ),
        (
            (
                "Team standup bot",
                "Chat bot written in {lang} that collects standup notes and "
                "posts a summary; history is stored in {db}. Used daily by {n} teams.",
            ),
            (
                "Expense splitter",
                "Web app in {ui} with a {lang} API for splitting group expenses; "
                "settles debts in the fewest payments.",
            ),
            (
                "Changelog CLI",
                "Open-source tool in {lang} that writes release notes from commit "
                "messages; {n}00+ stars.",
            ),
        ),
        ("qa", "frontend"),
    ),
    "backend": Track(
        "Backend Engineer",
        5,
        (
            "python",
            "java",
            "go",
            "nodejs",
            "spring",
            "django",
            "fastapi",
            "postgresql",
            "mysql",
            "redis",
            "kafka",
            "docker",
            "kubernetes",
            "aws",
            "microservices",
            "rest-api",
            "mongodb",
            "graphql",
        ),
        (
            "Builds reliable APIs and event-driven services that stay fast under load.",
            "Focused on data consistency, observability and clean service boundaries.",
        ),
        (
            "Designed and shipped a {lang} service handling {k} requests a day for the {ind} "
            "platform.",
            "Cut p95 API latency by {p}% with caching in {db} and query tuning.",
            "Split a monolith into {n} {api} services, so teams could deploy on their own.",
            "Built the {stream} pipeline that processes {k} order events daily with retries and "
            "idempotency keys.",
            "Rebuilt the payments API on {web}, retiring {n} legacy cron jobs.",
            "Moved services onto {container} and {cloud}, cutting hosting cost by {p}%.",
            "Wrote alerts and runbooks for the {ind} services; incidents fell {p}% in a year.",
            "Owned the public API's versioning and deprecation policy for {n} client teams.",
        ),
        (
            (
                "Rate limiter library",
                "Token-bucket rate limiter for {lang} services backed by "
                "{db}; adds under 1 ms per request.",
            ),
            (
                "Event-sourced ledger",
                "Double-entry ledger in {lang} that stores every change as "
                "an event in {stream}; rebuilds any balance at any point in time.",
            ),
            (
                "URL shortener at scale",
                "Shortener in {lang} backed by {db}, load-tested to "
                "{n}0k requests per second on one node.",
            ),
        ),
        ("software", "qa"),
    ),
    "frontend": Track(
        "Frontend Developer",
        4,
        (
            "javascript",
            "typescript",
            "react",
            "vue",
            "angular",
            "html",
            "css",
            "graphql",
            "cypress",
            "figma",
            "nodejs",
        ),
        (
            "Builds accessible, fast interfaces and the design systems behind them.",
            "Cares about Core Web Vitals, accessibility and pixel-accurate design hand-off.",
        ),
        (
            "Rebuilt the {ind} checkout in {ui}, lifting conversion by {p}%.",
            "Created a {ui} component library adopted by {n} product teams.",
            "Cut the main bundle by {p}% by code-splitting the {ui} app.",
            "Brought the dashboard to WCAG AA with semantic {markup}, fixing {n}0+ issues.",
            "Wrote {test} tests for the sign-up flow, catching {n} regressions before release.",
            "Turned {design} mock-ups into a responsive marketing site with {k} visits a month.",
            "Moved data fetching to {api}, removing {n} duplicate endpoints.",
            "Worked with designers to ship a new navigation used on every page.",
        ),
        (
            (
                "Accessible date picker",
                "Keyboard- and screen-reader-friendly date picker in "
                "{ui}; published as an open-source package.",
            ),
            (
                "Recipe planner",
                "Meal-planning app in {ui} that builds a weekly shopping list from "
                "chosen recipes; written in {lang}.",
            ),
            (
                "Portfolio site generator",
                "Static-site generator in {lang} that turns a Markdown "
                "folder into a portfolio; themes in {markup}.",
            ),
        ),
        ("software",),
    ),
    "mobile": Track(
        "Mobile Developer",
        2,
        (
            "swift",
            "ios",
            "kotlin",
            "android",
            "react-native",
            "flutter",
            "typescript",
            "graphql",
            "rest-api",
        ),
        (
            "Ships native and cross-platform apps with smooth, offline-first experiences.",
            "Owns mobile releases from first prototype to the app stores.",
        ),
        (
            "Built the {ind} app's offline mode in {mobile}, used by {k} monthly users.",
            "Cut cold-start time by {p}% in the {lang} app.",
            "Shipped push notifications and deep links in {mobile}, raising retention {p}%.",
            "Moved {n} screens to a shared {mobile} codebase for both phone platforms.",
            "Replaced polling with a {api} client, halving battery use in the background.",
            "Set up crash reporting and fixed the top {n} crashes, reaching 99.{n}% crash-free.",
        ),
        (
            (
                "Habit tracker",
                "Habit-tracking app in {mobile} that works offline and syncs when "
                "back online; written in {lang}.",
            ),
            (
                "Transit times widget",
                "Home-screen widget in {lang} showing live bus times from a city feed.",
            ),
        ),
        ("frontend", "software"),
    ),
    "data_eng": Track(
        "Data Engineer",
        4,
        (
            "python",
            "sql",
            "spark",
            "airflow",
            "kafka",
            "dbt",
            "snowflake",
            "bigquery",
            "redshift",
            "aws",
            "etl",
            "scala",
            "postgresql",
        ),
        (
            "Builds trustworthy data pipelines and warehouses that analysts can rely on.",
            "Focused on data quality, lineage and cost-efficient batch and streaming jobs.",
        ),
        (
            "Built {data} pipelines loading {k} rows a day into the {ind} warehouse.",
            "Moved nightly batch jobs to {stream} streaming, cutting data delay to {n} minutes.",
            "Modelled the finance marts in {warehouse}, giving one trusted revenue number.",
            "Cut warehouse spend by {p}% by partitioning and clustering {warehouse} tables.",
            "Wrote data-quality checks in {lang} that catch {n} broken loads a month.",
            "Orchestrated {n}0+ daily jobs with {data}, with retries and SLA alerts.",
            "Replicated the {db} production database to the warehouse with change data capture.",
            "Documented lineage for {n}0 core tables so every number can be traced.",
        ),
        (
            (
                "Open data lakehouse",
                "Loads city open-data feeds with {data} into {warehouse}; "
                "dashboards refresh every morning.",
            ),
            (
                "Change-data-capture demo",
                "Streams database changes through {stream} with "
                "exactly-once delivery, written in {lang}.",
            ),
        ),
        ("backend", "software"),
    ),
    "data_sci": Track(
        "Data Scientist",
        4,
        (
            "python",
            "r",
            "sql",
            "pandas",
            "scikit-learn",
            "machine-learning",
            "deep-learning",
            "pytorch",
            "tensorflow",
            "nlp",
            "llm",
            "tableau",
            "spark",
        ),
        (
            "Turns messy data into models and experiments that change product decisions.",
            "Works across forecasting, NLP and A/B testing, from notebook to production.",
        ),
        (
            "Built a churn model with {ml} that flags at-risk {ind} customers {n} weeks early.",
            "Ran {n} A/B tests analysed in {lang}; one pricing change added {p}% revenue.",
            "Applied {mlarea} to route {k} support tickets a month to the right team.",
            "Built a demand forecast in {lang}, cutting stock-outs by {p}%.",
            "Prepared training data for {k} customers with {data}, cutting prep time by {p}%.",
            "Created executive dashboards in {bi} tracking {n} core business metrics.",
            "Presented model results to leadership every quarter and set the team's roadmap.",
            "Defined the experiment guidelines used by {n} product teams.",
        ),
        (
            (
                "Clinical notes NER",
                "Named-entity model built with {ml} that finds drugs and doses "
                "in clinical notes; F1 0.8{n} on a public benchmark.",
            ),
            (
                "Housing price explorer",
                "Gradient-boosted price model in {lang} with a dashboard "
                "explaining each prediction.",
            ),
            (
                "Resume-job matcher",
                "Ranks job posts for a resume using {mlarea} and embeddings; written in {lang}.",
            ),
        ),
        ("data_eng",),
    ),
    "devops": Track(
        "DevOps Engineer",
        3,
        (
            "docker",
            "kubernetes",
            "terraform",
            "ansible",
            "jenkins",
            "github-actions",
            "ci-cd",
            "aws",
            "azure",
            "gcp",
            "linux",
            "bash",
            "python",
        ),
        (
            "Automates infrastructure and delivery so teams ship safely many times a day.",
            "Brings infrastructure as code, CI/CD and cost control to growing teams.",
        ),
        (
            "Moved {n}0 services onto {container}, cutting deploy time to {n} minutes.",
            "Wrote the {iac} modules for every environment; a new one takes a day, not weeks.",
            "Built {ci} pipelines with tests, security scans and one-click rollback.",
            "Cut {cloud} spend by {p}% with right-sizing and autoscaling.",
            "Hardened {os} base images and patched {n}0+ CVEs across the fleet.",
            "Set up monitoring for the {ind} platform with alerts tied to SLOs.",
            "Ran the on-call rotation and cut after-hours pages by {p}%.",
        ),
        (
            (
                "Homelab cluster",
                "Three-node {container} cluster on mini PCs, provisioned with "
                "{iac}; runs media, backups and monitoring.",
            ),
            (
                "Preview environments",
                "Spins up a full copy of the app for every pull request with "
                "{ci}; torn down on merge.",
            ),
        ),
        ("backend", "software"),
    ),
    "sre": Track(
        "SRE",
        2,
        (
            "kubernetes",
            "linux",
            "go",
            "python",
            "terraform",
            "aws",
            "gcp",
            "docker",
            "bash",
            "elasticsearch",
        ),
        (
            "Keeps large systems available and fast, and makes on-call calm.",
            "Brings SLOs, incident reviews and capacity planning to production teams.",
        ),
        (
            "Defined SLOs for {n} critical {ind} services and cut pages by {p}%.",
            "Led {n}0+ incident reviews and drove the follow-up fixes to completion.",
            "Wrote {lang} tooling that auto-remediates the {n} most common alerts.",
            "Planned capacity on {cloud} for peak traffic, holding 99.9{n}% availability.",
            "Moved logs to {db}, cutting search time during incidents by {p}%.",
            "Ran {container} upgrades across {n} clusters with no customer impact.",
        ),
        (
            (
                "Chaos test kit",
                "Injects latency and pod failures into {container} clusters on a "
                "schedule; written in {lang}.",
            ),
            (
                "SLO calculator",
                "CLI in {lang} that turns raw metrics into error budgets and burn-rate alerts.",
            ),
        ),
        ("devops", "backend"),
    ),
    "cloud": Track(
        "Cloud Architect",
        2,
        (
            "aws",
            "azure",
            "gcp",
            "terraform",
            "kubernetes",
            "aws-lambda",
            "aws-s3",
            "aws-ec2",
            "dynamodb",
            "microservices",
            "docker",
        ),
        (
            "Designs secure, cost-aware cloud platforms and leads migrations to them.",
            "Sets the landing zones, guardrails and reference architectures teams build on.",
        ),
        (
            "Led the {ind} data-centre exit to {cloud}, moving {n}0 applications in {n} months.",
            "Designed the multi-account {cloud} landing zone with guardrails for {n} teams.",
            "Re-architected batch jobs onto {aws}, cutting compute cost by {p}%.",
            "Wrote the reference architecture for {api} on {cloud}.",
            "Codified the platform in {iac} so every team starts from the same secure baseline.",
            "Ran architecture reviews for {n} products and closed {n}0+ risks.",
        ),
        (
            (
                "Serverless image service",
                "Resizes and caches images on demand with {aws}; costs "
                "pennies at {n}0k images a day.",
            ),
            (
                "Multi-region failover",
                "Health-checked failover between {cloud} regions, built "
                "with {iac} and tested monthly.",
            ),
        ),
        ("devops", "backend"),
    ),
    "qa": Track(
        "QA Engineer",
        3,
        (
            "selenium",
            "cypress",
            "pytest",
            "junit",
            "java",
            "python",
            "javascript",
            "ci-cd",
            "jira",
            "rest-api",
        ),
        (
            "Builds test automation that lets teams release with confidence.",
            "Owns test strategy, from API contracts to end-to-end suites.",
        ),
        (
            "Automated {n}00 regression cases with {test}, cutting the release cycle to {n} days.",
            "Built contract tests for the {api} of {n} {ind} services.",
            "Brought flaky tests below {n}% by stabilising the {test} suite.",
            "Added the test suite to {ci} so every pull request runs {n}00 checks.",
            "Wrote test tooling in {lang} that generates realistic test data.",
            "Tracked defects in {pm} and cut time-to-fix by {p}%.",
            "Ran the test plan for the {ind} launch with zero critical bugs in production.",
        ),
        (
            (
                "Visual regression bot",
                "Compares screenshots of each page with {test} and comments on pull requests.",
            ),
            (
                "Test data factory",
                "Generates realistic test data for {lang} suites with configurable rules.",
            ),
        ),
        ("software",),
    ),
    "pm": Track(
        "Product Manager",
        2,
        ("jira", "agile", "sql", "tableau", "figma", "excel", "power-bi"),
        (
            "Leads cross-functional teams from customer problem to shipped, measured outcome.",
            "Brings discovery, clear roadmaps and data-driven prioritisation.",
        ),
        (
            "Launched the {ind} self-service portal, cutting support calls by {p}%.",
            "Owned a roadmap for {n} engineers, run in {pm}, shipping {n} major releases a year.",
            "Ran {n}0 customer interviews and prototyped the new flow in {design}.",
            "Defined product metrics and built the {bi} dashboard leadership reviews weekly.",
            "Prioritised the backlog with {data} analysis, lifting activation by {p}%.",
            "Wrote the business case for a new {ind} product line, approved for {n} engineers.",
        ),
        (
            (
                "Pricing experiment playbook",
                "A step-by-step guide to running pricing tests, with a {bi} results tracker.",
            ),
            (
                "Feature request triage",
                "Groups customer requests by theme and reports the top asks in {bi}.",
            ),
        ),
        ("qa", "data_sci"),
    ),
    "security": Track(
        "Security Engineer",
        1,
        (
            "penetration-testing",
            "siem",
            "linux",
            "python",
            "aws",
            "bash",
            "kubernetes",
            "terraform",
        ),
        (
            "Finds and fixes security weaknesses before attackers do.",
            "Builds detection, response and secure-by-default tooling.",
        ),
        (
            "Ran {n} penetration tests on {ind} apps and tracked {n}0+ findings to closure.",
            "Built {sec} detections that cut mean time to detect by {p}%.",
            "Automated {cloud} security checks across {n}0 accounts in {lang}.",
            "Led incident response for {n} security events and wrote the playbooks.",
            "Hardened {os} hosts to CIS benchmarks across the fleet.",
        ),
        (
            (
                "Secrets scanner",
                "Scans repositories for leaked keys, written in {lang}; opens an "
                "issue for each finding.",
            ),
            ("Honeypot lab", "Low-interaction honeypots on {os} with alerts into a {sec}."),
        ),
        ("devops", "backend"),
    ),
}
# Bullets without a skill slot, so a job from a nearby track (whose skills the person may
# not list) still says what they did.
GENERAL = {
    "software": (
        "Shipped {n} customer-facing features a quarter for the {ind} product.",
        "Paired with product and design on discovery for {n} new features.",
    ),
    "backend": (
        "Owned the public API's versioning and deprecation policy for {n} client teams.",
        "Took part in a weekly on-call rotation for the {ind} platform.",
    ),
    "frontend": (
        "Worked with designers to ship a new navigation used on every page.",
        "Raised the Lighthouse performance score from {n}0 to 9{n}.",
    ),
    "mobile": (
        "Shipped {n} app-store releases a quarter with staged rollouts.",
        "Worked with designers on a new onboarding flow for the {ind} app.",
    ),
    "data_eng": (
        "Documented lineage for {n}0 core tables so every number can be traced.",
        "Worked with analysts to define {n} company-wide metrics.",
    ),
    "data_sci": (
        "Presented model results to leadership every quarter and set the team's roadmap.",
        "Defined the experiment guidelines used by {n} product teams.",
    ),
    "devops": (
        "Ran the on-call rotation and cut after-hours pages by {p}%.",
        "Wrote the incident process used across {n} engineering teams.",
    ),
    "sre": (
        "Led {n}0+ incident reviews and drove the follow-up fixes to completion.",
        "Ran game days that found {n} weak spots before customers did.",
    ),
    "cloud": (
        "Ran architecture reviews for {n} products and closed {n}0+ risks.",
        "Trained {n}0 engineers on the {ind} cloud standards.",
    ),
    "qa": (
        "Ran the test plan for the {ind} launch with zero critical bugs in production.",
        "Wrote the team's test strategy covering unit, API and end-to-end tests.",
    ),
    "pm": (
        "Wrote the business case for a new {ind} product line, approved for {n} engineers.",
        "Ran quarterly planning across design, engineering and sales.",
    ),
    "security": (
        "Led incident response for {n} security events and wrote the playbooks.",
        "Trained {n}00 employees on phishing and secure coding.",
    ),
}
LEADERSHIP = (
    "Mentored {n} engineers; two were promoted within a year.",
    "Ran design reviews and wrote the team's engineering guidelines.",
    "Interviewed {n}0+ candidates and redesigned the hiring loop.",
)


def _level(title: str, years: float) -> str:
    """Seniority by years before the job started: 'Senior Backend Engineer'."""
    if title == "Product Manager":
        names = ("Associate Product Manager", title, f"Senior {title}", f"Group {title}")
    else:
        names = (f"Junior {title}", title, f"Senior {title}", f"Lead {title}")
    return names[(years >= 2) + (years >= 5) + (years >= 8)]


def _skill(i: str) -> Skill:
    return core_skills()[i]


# Kinds of skill everyone on a track has (a backend engineer always has a language, a
# database and an API style), so their bullets and projects always have something to say.
CORE = {
    "software": ("lang", "db"),
    "backend": ("lang", "db", "api"),
    "frontend": ("ui", "lang", "markup"),
    "mobile": ("mobile", "lang"),
    "data_eng": ("data", "warehouse", "lang"),
    "data_sci": ("lang", "ml", "mlarea"),
    "devops": ("container", "iac", "ci", "cloud"),
    "sre": ("container", "lang", "cloud"),
    "cloud": ("cloud", "iac", "aws"),
    "qa": ("test", "lang"),
    "pm": ("pm", "bi"),
    "security": ("sec", "os", "lang"),
}
TODAY = date(2026, 12, 1)  # the extractor's fixed "now", so years agree with it


def _in_sentence(name: str) -> str:
    """KB names are written for lists ("Machine learning"); mid-sentence a common noun is
    lower-case, while names like "Power BI" or "GitHub Actions" stay as they are."""
    first, _, rest = name.partition(" ")
    return name[0].lower() + name[1:] if rest and rest.islower() and first[1:].islower() else name


def _slots(template: str) -> list[str]:
    return [f for _, f, _, _ in Formatter().parse(template) if f in GROUPS]


def _fill(
    rng: random.Random,
    template: str,
    used: list[str],
    industry: str,
    pending: set[str],
    allowed: tuple[str, ...],
) -> str | None:
    """The template with numbers and the person's skills filled in, or None when they have
    no skill of a kind it asks for. Skills not mentioned yet (`pending`) go first, so the
    work shows most of what the person uses."""
    picks = {}
    for slot in _slots(template):
        mine = [s for s in used if s in GROUPS[slot] and s in allowed]
        if not mine:
            return None
        fresh = [s for s in mine if s in pending]
        pick = rng.choice(fresh or mine)
        pending.discard(pick)
        picks[slot] = _in_sentence(_skill(pick).name)
    return template.format(
        n=rng.randint(2, 9),
        p=rng.randint(15, 60),
        k=rng.choice(["40k", "250k", "1.2M", "3M", "12M"]),
        ind=industry,
        **picks,
    )


def _pick(
    rng: random.Random,
    templates: tuple[str, ...],
    used: list[str],
    industry: str,
    count: int,
    pending: set[str],
    allowed: tuple[str, ...],
    seen: set[str],
) -> list[str]:
    """Up to `count` filled templates, those that can mention a pending skill first."""

    def fresh(t: str) -> bool:
        return any(s in pending for g in _slots(t) for s in GROUPS[g])

    # Templates this person already has go last, so a bullet isn't repeated across jobs.
    order = sorted(rng.sample(templates, len(templates)), key=lambda t: (t in seen, not fresh(t)))
    out: list[str] = []
    for template in order:
        # A long career can run out of new templates: fewer bullets beat repeated ones.
        if len(out) == count or (template in seen and len(out) >= 2):
            break
        if (text := _fill(rng, template, used, industry, pending, allowed)) is not None:
            seen.add(template)
            out.append(text)
    return out


def _skills(rng: random.Random, key: str) -> tuple[list[str], list[str]]:
    """(listed skills, the ones used at work): one of each core kind, then extras from the
    track. One or two extras are listed but never used (no ATS credit)."""
    track = TRACKS[key]
    core = [rng.choice([s for s in track.skills if s in GROUPS[g]]) for g in CORE[key]]
    core = list(dict.fromkeys(core))
    extras = rng.sample([s for s in track.skills if s not in core], rng.randint(2, 4))
    listed_only = rng.randint(1, 2)
    return core + extras, core + extras[: len(extras) - listed_only]


def _career(rng: random.Random, key: str) -> list[tuple[str, date, date | None]]:
    """(track key, start, end) per job, current job first."""
    jobs, end_year = [], 2026
    for i in range(rng.randint(1, 4)):
        start_year = end_year - rng.randint(1, 4)
        track = key
        if i > 0 and TRACKS[key].earlier and rng.random() < 0.25:
            track = rng.choice(TRACKS[key].earlier)  # moved over from a nearby role
        end = None if i == 0 else date(end_year, rng.randint(1, 12), 1)
        jobs.append((track, date(start_year, rng.randint(1, 12), 1), end))
        end_year = start_year
    return jobs


def _jobs(
    rng: random.Random,
    career: list[tuple[str, date, date | None]],
    used: list[str],
    pending: set[str],
) -> list[Job]:
    first = career[-1][1]
    jobs = []
    seen: set[str] = set()
    for track_key, start, end in career:
        track = TRACKS[track_key]
        company = rng.choice(list(COMPANIES))
        industry = COMPANIES[company]
        # Seniority by years at the end of the job (now, for the current one).
        years = ((end or TODAY) - first).days / 365.25
        count = rng.randint(3, 4)
        templates = tuple(dict.fromkeys(track.bullets + GENERAL[track_key]))  # no repeats
        bullets = _pick(rng, templates, used, industry, count, pending, track.skills, seen)
        if years >= 5:
            bullets += _pick(rng, LEADERSHIP, used, industry, 1, pending, (), seen)
        title = _level(track.title, years)
        jobs.append(Job(company=company, title=title, start=start, end=end, bullets=bullets))
    return jobs


def _projects(
    rng: random.Random, track: Track, used: list[str], n: int, pending: set[str]
) -> list[Project]:
    names = {template: name for name, template in track.projects}
    out: list[Project] = []
    for template in rng.sample(list(names), len(names)):
        if len(out) == 3:
            break
        if (text := _fill(rng, template, used, "", pending, track.skills)) is None:
            continue
        name = names[template]
        skills = sorted(i for i in used if _skill(i).name in text)
        url = f"https://github.com/example-{n}/{name.lower().replace(' ', '-')}"
        out.append(Project(name=name, description=text, skills=skills, url=url))
    return out


def _summary(
    jobs: list[Job], years: float, used: list[str], track: Track, rng: random.Random
) -> str:
    industries = sorted({COMPANIES[j.company] for j in jobs})[:3]
    where = (
        industries[0]
        if len(industries) == 1
        else (f"{', '.join(industries[:-1])} and {industries[-1]}")
    )
    names = [_skill(s).name for s in used[:3]]
    strongest = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]
    return (
        f"{jobs[0].title} with {years:g} year{'' if years == 1 else 's'} of experience in "
        f"{where}. "
        f"{rng.choice(track.focus)} Strongest in {strongest}."
    )


def make_resume(rng: random.Random, n: int) -> NewResume:
    key = rng.choices(list(TRACKS), weights=[t.weight for t in TRACKS.values()])[0]
    track = TRACKS[key]
    skills, used = _skills(rng, key)
    pending = set(used)
    career = _career(rng, key)
    jobs = _jobs(rng, career, used, pending)
    projects = _projects(rng, track, used, n, pending)
    first_start = career[-1][1]
    years = round((TODAY - first_start).days / 365.25, 1)
    certs = [c for c, (_, skill) in CERTS.items() if skill in skills and rng.random() < 0.6]
    ancestors, categories = tags_for(skills)
    first, last = rng.choice(FIRST), rng.choice(LAST)
    resume = NewResume(
        external_id=f"SYN-{n:06d}",
        name=f"{first} {last}",
        headline=jobs[0].title,
        location=rng.choice(CITIES),
        years_experience=years,
        summary=_summary(jobs, years, used, track, rng),
        skills=skills,
        skill_categories=categories,
        skill_ancestors=ancestors,
        jobs=jobs,
        education=[
            Education(
                school=rng.choice(SCHOOLS),
                degree=rng.choice(DEGREES),
                field=rng.choice(FIELDS),
                year=first_start.year - rng.randint(0, 2),
            )
        ],
        # example.com and 555-01xx are reserved for fiction: no real person is reachable.
        contact=Contact(
            email=f"{first}.{last}{n}@example.com".lower(),
            phone=f"+1 214 555 {n % 100:04d}",
            links=[f"https://github.com/example-{n}"],
        ),
        certifications=[
            Certification(
                name=c,
                issuer=CERTS[c][0],
                year=rng.randint(first_start.year, 2026),
                skills=[CERTS[c][1]],
            )
            for c in certs
        ],
        projects=projects,
        languages=[SpokenLanguage(language="English", level="native")]
        + [SpokenLanguage(language=rng.choice(LANGUAGES), level=rng.choice(LEVELS))]
        * rng.randint(0, 1),
    )
    sections = split_sections(redact_contact(to_text(resume)))
    text = evidence_text((j.title for j in jobs), sections, resume.projects)
    project_skills = sorted({s for p in projects for s in p.skills})
    shown, shown_ancestors, strength = evidence(
        [_skill(i) for i in skills], text, always=[_skill(i) for i in project_skills]
    )
    titles = {j.title: ngram_keys(j.title) for j in jobs}
    return resume.model_copy(
        update={
            "titles": title_levels(jobs, categories_named(titles, _core_by_term())),
            "sections": sections,
            "evidenced_skills": shown,
            "evidenced_ancestors": shown_ancestors,
            "category_strength": strength,
        }
    )


def _core_by_term() -> dict[str, Skill]:
    return {k: s for s in core_skills().values() for k in skill_terms(s)}


def to_text(r: NewResume) -> str:
    """The resume as a plain-text document with headings, as a PDF would contain it. The
    lines follow the formats the rule-based extractor reads back."""
    contact = r.contact or Contact()
    lines = [r.name, r.headline or "", r.location or "", contact.email or "", contact.phone or ""]
    lines += contact.links
    lines += ["", "Summary", r.summary or "", "", "Experience"]
    for j in r.jobs:
        end = f"{j.end:%b %Y}" if j.end else "Present"
        lines.append(f"{j.title}, {j.company}, {j.start:%b %Y} - {end}")
        lines += [f"- {b}" for b in j.bullets]
    lines += ["", "Education"]
    lines += [f"{e.degree} {e.field}, {e.school}, {e.year}" for e in r.education]
    lines += ["", "Skills", ", ".join(_skill(s).name for s in r.skills)]
    if r.projects:
        lines += ["", "Projects"] + [f"{p.name}: {p.description}" for p in r.projects]
    if r.certifications:
        lines += ["", "Certifications"]
        lines += [f"{c.name}, {c.issuer} ({c.year})" for c in r.certifications]
    lines += ["", "Languages"] + [f"{lang.language} ({lang.level})" for lang in r.languages]
    return "\n".join(lines)


def generate(count: int, seed: int = 42) -> list[NewResume]:
    rng = random.Random(seed)  # noqa: S311  (test data, not security)
    return [make_resume(rng, n) for n in range(count)]
