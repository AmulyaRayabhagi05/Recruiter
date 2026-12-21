import type { Job } from "./api";

export function years(value: number | null): string | null {
  if (value === null) return null;
  const rounded = Math.round(value * 10) / 10;
  return `${rounded} ${rounded === 1 ? "yr" : "yrs"} experience`;
}

const MONTH = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });

function month(date: string | null): string {
  return date ? MONTH.format(new Date(date)) : "";
}

export function jobDates(job: Job): string {
  const start = month(job.start);
  const end = job.end ? month(job.end) : "Present";
  return start ? `${start} – ${end}` : end;
}

/** Initials for the avatar circle: "Ada Lovelace" -> "AL". */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (parts[0]?.[0] ?? "?").concat(parts.length > 1 ? parts[parts.length - 1][0] : "").toUpperCase();
}

/** Band for the match % colour: strong >= 80, fair >= 60, else weak. */
export function band(total: number): "strong" | "fair" | "weak" {
  if (total >= 80) return "strong";
  return total >= 60 ? "fair" : "weak";
}

// KB ids that don't read as words once the dashes go.
const NAMES: Record<string, string> = {
  cplusplus: "C++", csharp: "C#", dotnet: ".NET", nodejs: "Node.js", "ci-cd": "CI/CD",
  "rest-api": "REST API", "aws-s3": "AWS S3", "aws-ec2": "AWS EC2", "aws-lambda": "AWS Lambda",
  "github-actions": "GitHub Actions", "power-bi": "Power BI", llm: "LLM", nlp: "NLP",
  sql: "SQL", aws: "AWS", gcp: "GCP", ios: "iOS", "sql-server": "SQL Server",
};

/** KB ids are lower-case with dashes ("machine-learning"): show them as words. */
export function label(id: string): string {
  return NAMES[id] ?? id.replace(/[-_]/g, " ");
}
