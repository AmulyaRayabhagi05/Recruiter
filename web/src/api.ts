// Typed client for /api/v1. The shapes mirror app/models/search.py and resume.py: only the
// fields the UI reads (the API only ever adds fields, so a smaller copy stays valid).

export type MatchVia = "skill" | "parent" | "certified" | "listed" | "text";

export interface MatchScore {
  total: number;
  coverage: number;
  skills: number | null;
  title: number | null;
  experience: number | null;
  keywords: number | null;
  certifications: number | null;
  requirements: number | null;
  meaning: number | null;
  matched: { term: string; via: MatchVia; skill: string | null }[];
  missing: string[];
}

export interface Highlight {
  section: string;
  snippet: string;
  hits: string[];
}

export interface SearchHit {
  id: string;
  external_id: string | null;
  name: string;
  headline: string | null;
  location: string | null;
  years_experience: number | null;
  skills: string[];
  skill_categories: string[];
  updated_at: string;
  match: MatchScore | null;
  highlights: Highlight[];
}

export interface FacetBucket {
  value: string;
  count: number;
}

export interface Facets {
  categories: FacetBucket[];
  skills: FacetBucket[];
  locations: FacetBucket[];
  companies: FacetBucket[];
  certifications: FacetBucket[];
  languages: FacetBucket[];
}

export interface QueryUnderstanding {
  skills: string[];
  words: string[];
  min_years: number | null;
  max_years: number | null;
  locations: string[];
  certifications: string[];
  seniority: string | null;
  meaning: boolean;
}

export interface SearchPage {
  items: SearchHit[];
  next_cursor: string | null;
  total: number | null;
  facets: Facets | null;
  understood: QueryUnderstanding;
}

export interface SearchFilters {
  skills?: string[];
  categories?: string[];
  locations?: string[];
  companies?: string[];
  min_years?: number;
  max_years?: number;
}

export interface SearchRequest {
  q?: string;
  filters?: SearchFilters;
  cursor?: string;
  min_match?: number;
}

export interface Job {
  company: string;
  title: string;
  start: string | null;
  end: string | null;
  bullets: string[];
}

export interface Resume {
  id: string;
  external_id: string | null;
  name: string;
  headline: string | null;
  location: string | null;
  years_experience: number | null;
  summary: string | null;
  skills: string[];
  evidenced_skills: string[];
  jobs: Job[];
  education: { school: string; degree: string | null; field: string | null; year: number | null }[];
  contact: { email: string | null; phone: string | null; links: string[] } | null;
  certifications: { name: string; issuer: string | null; year: number | null }[];
  projects: { name: string; description: string | null; skills: string[]; url: string | null }[];
  languages: { language: string; level: string | null }[];
  file: { filename: string } | null;
  updated_at: string;
}

/** An API error, carrying the problem+json `detail` so the UI can show it as is. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

const BASE = "/api/v1";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json" },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export type SearchMode = "nlp" | "keyword";

export function search(mode: SearchMode, request: SearchRequest): Promise<SearchPage> {
  return call(`/search/${mode}`, { method: "POST", body: JSON.stringify(request) });
}

export function similar(id: string): Promise<SearchPage> {
  return call(`/resumes/${id}/similar`, { method: "POST", body: "{}" });
}

const OBJECT_ID = /^[0-9a-f]{24}$/;

/** ID search: our 24-hex id, or else the caller's own external id. */
export function getResume(id: string): Promise<Resume> {
  const trimmed = id.trim();
  if (OBJECT_ID.test(trimmed)) return call(`/resumes/${trimmed}`);
  return call(`/resumes/by-external-id/${encodeURIComponent(trimmed)}`);
}

export function fileUrl(id: string): string {
  return `${BASE}/resumes/${id}/file`;
}
