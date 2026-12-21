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
  preferred?: number | null; // job matching: the nice-to-haves part
  matched: { term: string; via: MatchVia; skill: string | null; preferred?: boolean }[];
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
  // 204 No Content (a delete) has no body to parse.
  return (response.status === 204 ? undefined : response.json()) as Promise<T>;
}

function send<T>(method: string, path: string, body: unknown): Promise<T> {
  return call(path, { method, body: JSON.stringify(body) });
}

export type SearchMode = "nlp" | "keyword";

export function search(mode: SearchMode, request: SearchRequest): Promise<SearchPage> {
  return call(`/search/${mode}`, { method: "POST", body: JSON.stringify(request) });
}

export type Suggestion = { text: string; kind: "skill" | "title" | "location"; count: number };

/** Completions for the search box from terms the resumes hold (skills, titles, places). */
export function suggest(q: string): Promise<Suggestion[]> {
  return call(`/search/suggest?${new URLSearchParams({ q })}`);
}

export function similar(id: string): Promise<SearchPage> {
  return call(`/resumes/${id}/similar`, { method: "POST", body: "{}" });
}

const OBJECT_ID = /^[0-9a-f]{24}$/;
// A reference like "SYN-000123" or "HR-42": one word with letters, digits and a dash or
// underscore. Words people search with ("c++", "ci-cd", "5+") never have all three.
const REFERENCE = /^(?=.*\d)(?=.*[a-z])[a-z0-9]+(?:[-_][a-z0-9]+)+$/i;

/** Whether a search box entry is a resume id (ours or the caller's reference), not words. */
export function looksLikeId(q: string): boolean {
  const t = q.trim();
  return OBJECT_ID.test(t) || REFERENCE.test(t);
}

/** ID search: our 24-hex id, or else the caller's own external id. */
export function getResume(id: string): Promise<Resume> {
  const trimmed = id.trim();
  if (OBJECT_ID.test(trimmed)) return call(`/resumes/${trimmed}`);
  return call(`/resumes/by-external-id/${encodeURIComponent(trimmed)}`);
}

export function fileUrl(id: string): string {
  return `${BASE}/resumes/${id}/file`;
}

// Job matching (/jobs). Mirrors app/models/posting.py.

export interface Requirements {
  title: string | null;
  min_years: number | null;
  max_years: number | null;
  skills: string[];
  nice_to_have: string[];
  locations: string[];
  certifications: string[];
}

export interface ReadResult {
  requirements: Requirements;
  read_by: string;
}

export interface ShortlistEntry {
  resume_id: string;
  note: string;
  added_at: string;
  name: string | null;
  headline: string | null;
}

export interface Posting {
  id: string;
  title: string;
  text: string;
  requirements: Requirements;
  shortlist: ShortlistEntry[];
  created_at: string;
  updated_at: string;
}

export interface PostingSummary {
  id: string;
  title: string;
  shortlisted: number;
  updated_at: string;
}

export interface PostingPage {
  items: PostingSummary[];
  next_cursor: string | null;
}

export function readDescription(text: string): Promise<ReadResult> {
  return send("POST", "/jobs/read", { text });
}

export function matchJob(requirements: Requirements, cursor?: string): Promise<SearchPage> {
  return send("POST", "/jobs/match", { requirements, cursor });
}

export function listJobs(): Promise<PostingPage> {
  return call("/jobs?limit=100");
}

export function getJob(id: string): Promise<Posting> {
  return call(`/jobs/${id}`);
}

export function createJob(title: string, text: string, requirements: Requirements): Promise<Posting> {
  return send("POST", "/jobs", { title, text, requirements });
}

export function updateJob(id: string, change: { title?: string; requirements?: Requirements }): Promise<Posting> {
  return send("PATCH", `/jobs/${id}`, change);
}

export function deleteJob(id: string): Promise<void> {
  return call(`/jobs/${id}`, { method: "DELETE" });
}

export function shortlist(jobId: string, resumeId: string, note: string): Promise<Posting> {
  return send("PUT", `/jobs/${jobId}/shortlist/${resumeId}`, { note });
}

export function unshortlist(jobId: string, resumeId: string): Promise<Posting> {
  return call(`/jobs/${jobId}/shortlist/${resumeId}`, { method: "DELETE" });
}
