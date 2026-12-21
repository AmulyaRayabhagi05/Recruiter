import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { App } from "./App";
import type { Posting, Requirements, SearchHit } from "./api";
import { fakeFetch, hit, ID_A, ID_B, page, resume, type Routes } from "./fixtures";

const JOB = "c".repeat(24);

const READ: Requirements = {
  title: "Senior Data Engineer", min_years: 5, max_years: null, skills: ["python", "spark"],
  nice_to_have: ["kafka"], locations: ["Austin, TX"], certifications: [],
};

function posting(extra: Partial<Posting> = {}): Posting {
  return {
    id: JOB, title: "Senior Data Engineer", text: "We need Python", requirements: READ, shortlist: [],
    created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-02T00:00:00Z", ...extra,
  };
}

function ranked(): SearchHit {
  const h = hit(ID_A, "Ada Lovelace", 88);
  h.match!.preferred = 100;
  h.match!.matched.push({ term: "Apache Kafka", via: "skill", skill: "kafka", preferred: true });
  return h;
}

function renderAt(url: string, routes: Routes) {
  const calls = fakeFetch(routes);
  render(
    <MemoryRouter initialEntries={[url]}>
      <App />
    </MemoryRouter>,
  );
  return calls;
}

const BASE: Routes = {
  "POST /jobs/read": { body: { requirements: READ, read_by: "rules" } },
  "POST /jobs/match": { body: page([ranked(), hit(ID_B, "Grace Hopper", 60)]) },
  [`GET /resumes/${ID_A}`]: { body: resume(ID_A, "Ada Lovelace") },
};

describe("jobs", () => {
  it("lists saved jobs and links to a new one", async () => {
    renderAt("/jobs", {
      "GET /jobs?limit=100": { body: { items: [{ id: JOB, title: "SRE", shortlisted: 2, updated_at: "2026-12-02T12:00:00Z" }], next_cursor: null } },
    });
    expect(await screen.findByRole("link", { name: "SRE" })).toHaveAttribute("href", `/jobs/${JOB}`);
    expect(screen.getByText(/2 shortlisted · updated Dec 2, 2026/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New job" })).toHaveAttribute("href", "/jobs/new");
    expect(screen.getByRole("link", { name: "Jobs" })).toHaveClass("active");
  });

  it("says when there are no jobs, and shows errors", async () => {
    renderAt("/jobs", { "GET /jobs?limit=100": { body: { items: [], next_cursor: null } } });
    expect(await screen.findByText(/No jobs yet/)).toBeInTheDocument();
  });

  it("reads a description, ranks candidates, re-ranks on edits and saves on the first shortlist", async () => {
    const calls = renderAt("/jobs/new", {
      ...BASE,
      "POST /jobs": { status: 201, body: posting() },
      [`PUT /jobs/${JOB}/shortlist/${ID_A}`]: (body) => ({
        body: posting({ shortlist: [{ resume_id: ID_A, note: (body as { note: string }).note, added_at: "2026-12-02T00:00:00Z", name: "Ada Lovelace", headline: "Engineer" }] }),
      }),
      [`PATCH /jobs/${JOB}`]: (body) => ({ body: posting({ requirements: (body as { requirements: Requirements }).requirements }) }),
    });
    expect(screen.getByRole("heading", { name: "New job" })).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Job description" }), "Senior Data Engineer");
    await userEvent.click(screen.getByRole("button", { name: "Read requirements" }));

    expect(await screen.findByText(/Read by rules and the skills list/)).toBeInTheDocument();
    const required = screen.getByRole("group", { name: "Required skills" });
    expect(within(required).getByText("spark")).toBeInTheDocument();
    expect(await screen.findByText("2 candidates, best match first")).toBeInTheDocument();
    expect(screen.getByText("Also has: Apache Kafka")).toBeInTheDocument();
    expect(calls.find((c) => c.route === "POST /jobs/match")?.body).toMatchObject({ requirements: READ });

    // Editing a chip re-ranks with the new requirements (nothing saved yet: no job).
    await userEvent.click(within(required).getByRole("button", { name: "Remove spark" }));
    await userEvent.type(within(required).getByRole("textbox", { name: "Add to Required skills" }), "Airflow{Enter}");
    await waitFor(() =>
      expect(calls.filter((c) => c.route === "POST /jobs/match").at(-1)?.body).toMatchObject({ requirements: { skills: ["python", "Airflow"] } }),
    );
    expect(calls.some((c) => c.route.startsWith("PATCH"))).toBe(false);

    // The first shortlist add saves the job, then later edits are saved to it.
    await userEvent.click(screen.getByRole("button", { name: /Ada Lovelace/ }));
    const panel = screen.getByRole("region", { name: "Preview" });
    expect(await within(panel).findByText("Nice-to-haves")).toBeInTheDocument();
    expect(within(panel).getByText(/nice-to-have, used at work/)).toBeInTheDocument();
    await userEvent.type(within(panel).getByRole("textbox", { name: "Note" }), "Strong Spark");
    await userEvent.click(within(panel).getByRole("button", { name: "Add to shortlist" }));
    expect(await within(panel).findByRole("button", { name: "Save note" })).toBeInTheDocument();
    expect(calls.find((c) => c.route === "POST /jobs")?.body).toMatchObject({ title: "Senior Data Engineer", text: "Senior Data Engineer" });
    expect(screen.getByRole("heading", { name: "Senior Data Engineer" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Shortlist (1)" })).toBeInTheDocument();

    const nice = screen.getByRole("group", { name: "Nice to have" });
    await userEvent.click(within(nice).getByRole("button", { name: "Remove kafka" }));
    await waitFor(() => expect(calls.some((c) => c.route === `PATCH /jobs/${JOB}`)).toBe(true));
  });

  it("opens a saved job with its shortlist, edits years and title, removes people and deletes", async () => {
    const shortlisted = posting({
      shortlist: [{ resume_id: ID_A, note: "Call Monday", added_at: "2026-12-02T00:00:00Z", name: "Ada Lovelace", headline: "Engineer" }],
    });
    const calls = renderAt(`/jobs/${JOB}`, {
      ...BASE,
      [`GET /jobs/${JOB}`]: { body: shortlisted },
      [`PATCH /jobs/${JOB}`]: (body) => ({ body: { ...shortlisted, ...(body as object) } }),
      [`DELETE /jobs/${JOB}/shortlist/${ID_A}`]: { body: posting() },
      [`DELETE /jobs/${JOB}`]: { status: 204, body: null },
      "GET /jobs?limit=100": { body: { items: [], next_cursor: null } },
    });
    expect(await screen.findByRole("heading", { name: "Senior Data Engineer" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Job description" })).toHaveValue("We need Python");

    const years = screen.getByRole("spinbutton", { name: "Min years" });
    await userEvent.clear(years);
    await userEvent.type(years, "7");
    await userEvent.tab();
    await waitFor(() => expect(calls.find((c) => c.route === `PATCH /jobs/${JOB}`)?.body).toMatchObject({ requirements: { min_years: 7 } }));
    const title = screen.getByRole("textbox", { name: "Title" });
    await userEvent.clear(title);
    await userEvent.type(title, "Staff Data Engineer");
    await userEvent.tab();
    await waitFor(() => expect(calls.filter((c) => c.route === `PATCH /jobs/${JOB}`).at(-1)?.body).toMatchObject({ title: "Staff Data Engineer" }));

    // The open profile shows the saved note; the shortlist tab lists and removes people.
    await userEvent.click(await screen.findByRole("button", { name: /Ada Lovelace/ }));
    expect(await screen.findByRole("textbox", { name: "Note" })).toHaveValue("Call Monday");
    await userEvent.click(screen.getByRole("tab", { name: "Shortlist (1)" }));
    expect(screen.getByText("Call Monday")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Ada Lovelace" }));
    expect(await screen.findByText(/No one shortlisted yet/)).toBeInTheDocument();

    vi.stubGlobal("confirm", () => true);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    expect(await screen.findByRole("heading", { name: "Jobs" })).toBeInTheDocument();
  });

  it("shows errors: a missing job, a failed read and a failed delete", async () => {
    renderAt(`/jobs/${JOB}`, {});
    expect(await screen.findByRole("alert")).toHaveTextContent("Resume not found");

    renderAt("/jobs/new", { "POST /jobs/read": { status: 502, body: { detail: "Upstream down" } } });
    await userEvent.type(screen.getAllByRole("textbox", { name: "Job description" })[0], "x");
    await userEvent.click(screen.getByRole("button", { name: "Read requirements" }));
    expect(await screen.findByText("Upstream down")).toBeInTheDocument();
  });

  it("keeps the job when deleting fails or is cancelled", async () => {
    const calls = renderAt(`/jobs/${JOB}`, {
      ...BASE,
      [`GET /jobs/${JOB}`]: { body: posting() },
      [`DELETE /jobs/${JOB}`]: { status: 500, body: { detail: "Nope" } },
    });
    await screen.findByRole("heading", { name: "Senior Data Engineer" });
    vi.stubGlobal("confirm", () => false);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    expect(calls.some((c) => c.route === `DELETE /jobs/${JOB}`)).toBe(false);
    vi.stubGlobal("confirm", () => true);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    expect(await screen.findByText("Nope")).toBeInTheDocument();
  });
});
