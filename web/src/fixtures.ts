// Test data and a fake fetch for the UI tests: answers like the real API, records calls.
import type { Resume, SearchHit, SearchPage } from "./api";

export const ID_A = "a".repeat(24);
export const ID_B = "b".repeat(24);

export function hit(id: string, name: string, total: number | null = 92): SearchHit {
  return {
    id,
    external_id: null,
    name,
    headline: "Senior Python Engineer",
    location: "Austin, TX",
    years_experience: 6,
    skills: ["python", "aws"],
    skill_categories: ["programming"],
    updated_at: "2026-12-01T00:00:00Z",
    match:
      total === null
        ? null
        : {
            total, coverage: 100, skills: 100, title: 80, experience: null, keywords: null,
            certifications: null, requirements: null, meaning: 70,
            matched: [{ term: "python", via: "skill", skill: "python" }, { term: "docker", via: "listed", skill: "docker" }],
            missing: ["kubernetes"],
          },
    highlights: [{ section: "experience", snippet: "Built Python services on AWS", hits: ["Python"] }],
  };
}

export function page(items: SearchHit[], extra: Partial<SearchPage> = {}): SearchPage {
  return {
    items,
    next_cursor: null,
    total: items.length,
    facets: {
      categories: [{ value: "cloud", count: 40 }], skills: [{ value: "machine-learning", count: 12 }],
      locations: [{ value: "austin, tx", count: 9 }], companies: [], certifications: [], languages: [],
    },
    understood: {
      skills: ["python"], words: ["engineer"], min_years: 5, max_years: null, locations: ["austin"],
      certifications: ["aws"], seniority: "senior", meaning: true,
    },
    ...extra,
  };
}

export function resume(id: string, name: string, extra: Partial<Resume> = {}): Resume {
  return {
    id,
    external_id: "REF-1",
    name,
    headline: "Senior Python Engineer",
    location: "Austin, TX",
    years_experience: 6,
    summary: "Builds data platforms.",
    skills: ["python", "docker"],
    evidenced_skills: ["python"],
    jobs: [{ company: "Acme", title: "Engineer", start: "2020-01-01", end: null, bullets: ["Built the billing API in Python."] }],
    education: [{ school: "UT Austin", degree: "BS", field: "CS", year: 2018 }],
    contact: { email: "ada@example.com", phone: "555-0100", links: ["github.com/ada"] },
    certifications: [{ name: "AWS Solutions Architect", issuer: "Amazon", year: 2022 }],
    projects: [
      { name: "Pipeline", description: "ETL in Python", skills: ["python"], url: null },
      { name: "Rate limiter", description: "Token bucket in Go", skills: ["go", "ci-cd"], url: "https://github.com/ada/rl" },
    ],
    languages: [{ language: "English", level: "native" }, { language: "Spanish", level: null }],
    file: { filename: "ada.pdf" },
    updated_at: "2026-12-01T00:00:00Z",
    ...extra,
  };
}

type Answer = { status?: number; body: unknown };
export type Routes = Record<string, Answer | ((body: unknown) => Answer)>;

/** Install a fetch that answers "METHOD /path" from `routes` (404 otherwise) and returns
 * the list of calls made, with their parsed JSON bodies. */
export function fakeFetch(routes: Routes) {
  const calls: { route: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const route = `${init?.method ?? "GET"} ${url.replace("/api/v1", "")}`;
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ route, body });
    const found = routes[route];
    const answer = typeof found === "function" ? found(body) : (found ?? { status: 404, body: { detail: "Resume not found" } });
    const status = answer.status ?? 200;
    return { ok: status < 400, status, json: async () => answer.body } as Response;
  });
  return calls;
}
