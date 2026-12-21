import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { App } from "./App";
import { ApiError, fileUrl, getResume } from "./api";
import { fakeFetch, hit, ID_A, ID_B, page, resume, type Routes } from "./fixtures";
import { band, initials, jobDates, label, years } from "./format";

function renderAt(url: string, routes: Routes) {
  const calls = fakeFetch(routes);
  render(
    <MemoryRouter initialEntries={[url]}>
      <App />
    </MemoryRouter>,
  );
  return calls;
}

const SEARCH: Routes = {
  "POST /search/nlp": { body: page([hit(ID_A, "Ada Lovelace"), hit(ID_B, "Grace Hopper", 55)]) },
  "POST /search/keyword": { body: page([hit(ID_A, "Ada Lovelace", 71)]) },
  [`GET /resumes/${ID_A}`]: { body: resume(ID_A, "Ada Lovelace") },
  [`GET /resumes/${ID_B}`]: { body: resume(ID_B, "Grace Hopper", { file: null, contact: null }) },
};

describe("search page", () => {
  it("lists everyone before any search, with no panel open", async () => {
    const calls = renderAt("/", SEARCH);
    expect(await screen.findByText("1 person")).toBeInTheDocument();
    expect(calls[0]).toMatchObject({ route: "POST /search/keyword", body: { filters: {} } });
    expect(calls[0].body).not.toHaveProperty("q");
    expect(screen.queryByRole("region", { name: "Preview" })).not.toBeInTheDocument();
  });

  it("lists results with match %, reading and missing terms, and opens a profile on click", async () => {
    renderAt("/?q=senior+python&mode=nlp", SEARCH);
    expect(await screen.findByText("2 results")).toBeInTheDocument();
    expect(screen.getByText(/Read as: python · engineer · 5\+ yrs · in austin · AWS certified · senior · \+ meaning/)).toBeInTheDocument();
    const results = screen.getByRole("region", { name: "Results" });
    expect(within(results).getByText("92%")).toHaveClass("strong");
    expect(within(results).getByText("55%")).toHaveClass("weak");
    expect(within(results).getAllByText("Missing: kubernetes")).toHaveLength(2);
    expect(within(results).getAllByText("AWS")).toHaveLength(2); // top skills on each card
    expect(screen.queryByRole("region", { name: "Preview" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Ada Lovelace/ }));
    const preview = screen.getByRole("region", { name: "Preview" });
    expect(await within(preview).findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    expect(within(preview).getByText(/docker/, { selector: ".chip.warn" })).toBeInTheDocument();
    expect(within(preview).getByRole("link", { name: "Download resume (PDF)" })).toHaveAttribute("href", fileUrl(ID_A));
    expect(within(preview).getByText("Built the billing API in Python.")).toBeInTheDocument();
    expect(within(preview).getByRole("link", { name: "github.com/ada" })).toHaveAttribute("href", "github.com/ada");
    expect(within(preview).getByRole("link", { name: "Rate limiter" })).toHaveAttribute("href", "https://github.com/ada/rl");
    expect(within(preview).getByRole("link", { name: "555-0100" })).toHaveAttribute("href", "tel:5550100");
    expect(within(preview).getByText("CI/CD")).toBeInTheDocument();

    // The original file, then closing the panel.
    await userEvent.click(within(preview).getByRole("tab", { name: "Resume" }));
    expect(within(preview).getByTitle("Resume of Ada Lovelace")).toHaveAttribute("src", `${fileUrl(ID_A)}?inline=true`);
    await userEvent.click(within(preview).getByRole("tab", { name: "Profile" }));
    expect(within(preview).getByText("Professional summary")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close preview" }));
    expect(screen.queryByRole("region", { name: "Preview" })).not.toBeInTheDocument();
  });

  it("previews the result clicked", async () => {
    renderAt("/?q=python&mode=nlp", SEARCH);
    await userEvent.click(await screen.findByRole("button", { name: /Grace Hopper/ }));
    const preview = screen.getByRole("region", { name: "Preview" });
    expect(await within(preview).findByRole("heading", { name: "Grace Hopper" })).toBeInTheDocument();
    expect(within(preview).queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    await userEvent.click(within(preview).getByRole("tab", { name: "Resume" }));
    expect(within(preview).getByText(/No original file/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open full profile" })).toHaveAttribute("href", `/resumes/${ID_B}`);
  });

  it("sends filters, and adds and removes them from the URL", async () => {
    const calls = renderAt("/?q=python&mode=keyword&skill=aws", SEARCH);
    await screen.findByText("1 result");
    expect(calls[0].body).toMatchObject({ q: "python", filters: { skills: ["aws"] } });

    await userEvent.selectOptions(screen.getByLabelText("Add category filter"), "cloud");
    await userEvent.selectOptions(screen.getByLabelText("Minimum years"), "5");
    await userEvent.selectOptions(screen.getByLabelText("Minimum match"), "80");
    await waitFor(() =>
      expect(calls.at(-1)?.body).toMatchObject({
        filters: { skills: ["aws"], categories: ["cloud"], min_years: 5 },
        min_match: 80,
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Remove AWS" }));
    await userEvent.selectOptions(screen.getByLabelText("Minimum years"), "");
    await waitFor(() => expect(calls.at(-1)?.body).toMatchObject({ filters: { skills: [], categories: ["cloud"] } }));
    expect((calls.at(-1)?.body as { filters: object }).filters).not.toHaveProperty("min_years");
  });

  it("browses with filters only (no query)", async () => {
    const calls = renderAt("/?category=cloud&mode=nlp", SEARCH);
    await screen.findByText("1 person");
    expect(calls[0].route).toBe("POST /search/keyword");
    expect(calls[0].body).toMatchObject({ filters: { categories: ["cloud"] } });
    expect(calls[0].body).not.toHaveProperty("q");
  });

  it("loads more results with the cursor", async () => {
    const calls = renderAt("/?q=python&mode=nlp", {
      ...SEARCH,
      "POST /search/nlp": (body) =>
        (body as { cursor?: string }).cursor
          ? { body: page([hit(ID_B, "Grace Hopper")]) }
          : { body: page([hit(ID_A, "Ada Lovelace")], { next_cursor: "c1", total: 2 }) },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("button", { name: /Grace Hopper/ })).toBeInTheDocument();
    expect(calls.find((c) => c.route === "POST /search/nlp" && c.body && (c.body as { cursor?: string }).cursor === "c1")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("finds one resume by id, without filters", async () => {
    renderAt(`/?q=${ID_A}&mode=id`, SEARCH);
    expect(await screen.findByText("1 result")).toBeInTheDocument();
    expect(screen.queryByLabelText("Minimum years")).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
  });

  it("shows API errors and empty results", async () => {
    renderAt(`/?q=REF-9&mode=id`, {});
    expect(await screen.findByRole("alert")).toHaveTextContent("Resume not found");
  });

  it("says when nothing matches", async () => {
    renderAt("/?q=cobol&mode=keyword", { "POST /search/keyword": { body: page([], { total: 0 }) } });
    expect(await screen.findByText(/No resumes match/)).toBeInTheDocument();
  });

  it("submits the header search with its mode", async () => {
    const calls = renderAt("/", SEARCH);
    await screen.findByText("1 person");
    await userEvent.selectOptions(screen.getByLabelText("Search mode"), "keyword");
    await userEvent.click(screen.getByRole("button", { name: "Search" })); // empty: ignored
    expect(calls).toHaveLength(1);
    await userEvent.type(screen.getByLabelText("Search resumes"), " python ");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await screen.findByText("1 result");
    expect(calls.at(-1)).toMatchObject({ route: "POST /search/keyword", body: { q: "python" } });
  });
});

describe("resume page", () => {
  it("shows the full resume and similar candidates", async () => {
    const calls = renderAt(`/resumes/${ID_A}`, {
      ...SEARCH,
      [`POST /resumes/${ID_A}/similar`]: { body: page([hit(ID_B, "Grace Hopper", 88), hit("c".repeat(24), "Alan Turing", null)]) },
    });
    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    for (const text of ["Acme", "UT Austin", "Pipeline", "AWS Solutions Architect", "English (native), Spanish", "555-0100", "github.com/ada"]) {
      expect(screen.getAllByText(text, { exact: false })[0]).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "ada@example.com" })).toHaveAttribute("href", "mailto:ada@example.com");
    const side = screen.getByRole("complementary", { name: "Similar resumes" });
    expect(await within(side).findByText("88%")).toBeInTheDocument();
    expect(within(side).getByRole("link", { name: /Alan Turing/ })).toBeInTheDocument();
    expect(calls.map((c) => c.route)).toContain(`POST /resumes/${ID_A}/similar`);
  });

  it("shows errors for a missing resume", async () => {
    renderAt(`/resumes/${ID_B}`, {});
    expect(await screen.findAllByRole("alert")).toHaveLength(1);
    expect(screen.getAllByText("Resume not found")).toHaveLength(2);
  });

  it("handles a sparse resume", async () => {
    const bare = resume(ID_A, "Solo", {
      headline: null, location: null, years_experience: null, summary: null, skills: [], jobs: [],
      education: [], contact: { email: null, phone: null, links: [] }, certifications: [], projects: [],
      languages: [], file: null, external_id: null,
    });
    renderAt(`/resumes/${ID_A}`, { [`GET /resumes/${ID_A}`]: { body: bare }, [`POST /resumes/${ID_A}/similar`]: { body: page([]) } });
    expect(await screen.findByRole("heading", { name: "Solo" })).toBeInTheDocument();
    expect(screen.queryByText("Experience")).not.toBeInTheDocument();
    expect(screen.queryByText(/Ref/)).not.toBeInTheDocument();
  });

  it("shows not found for unknown pages", () => {
    renderAt("/nope", {});
    expect(screen.getByText(/Page not found/)).toBeInTheDocument();
  });
});

describe("api and format", () => {
  it("looks up external ids and reports failures without a body", async () => {
    const calls = fakeFetch({ "GET /resumes/by-external-id/REF%201": { body: resume(ID_A, "Ada") } });
    expect((await getResume(" REF 1 ")).name).toBe("Ada");
    expect(calls[0].route).toBe("GET /resumes/by-external-id/REF%201");
    vi.stubGlobal("fetch", async () => ({ ok: false, status: 502, json: async () => Promise.reject(new Error("html")) }));
    await expect(getResume(ID_A)).rejects.toEqual(new ApiError(502, "Request failed (502)"));
  });

  it("formats years, dates, initials, bands and labels", () => {
    expect(years(null)).toBeNull();
    expect(years(1)).toBe("1 yr experience");
    expect(years(6.25)).toBe("6.3 yrs experience");
    expect(jobDates({ company: "", title: "", start: null, end: null, bullets: [] })).toBe("Present");
    expect(jobDates({ company: "", title: "", start: "2020-01-01", end: "2021-06-01", bullets: [] })).toBe("Jan 2020 – Jun 2021");
    expect(initials("Ada King Lovelace")).toBe("AL");
    expect(initials("Plato")).toBe("P");
    expect(initials(" ")).toBe("?");
    expect([band(80), band(60), band(59)]).toEqual(["strong", "fair", "weak"]);
    expect(label("machine-learning")).toBe("machine learning");
    expect(label("cplusplus")).toBe("C++");
  });
});
