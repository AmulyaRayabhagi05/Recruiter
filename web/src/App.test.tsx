import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { App } from "./App";
import { ApiError, fileUrl, getResume, looksLikeId } from "./api";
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
    renderAt("/?q=senior+python", SEARCH);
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
    renderAt("/?q=python", SEARCH);
    await userEvent.click(await screen.findByRole("button", { name: /Grace Hopper/ }));
    const preview = screen.getByRole("region", { name: "Preview" });
    expect(await within(preview).findByRole("heading", { name: "Grace Hopper" })).toBeInTheDocument();
    expect(within(preview).queryByRole("link", { name: /Download/ })).not.toBeInTheDocument();
    await userEvent.click(within(preview).getByRole("tab", { name: "Resume" }));
    expect(within(preview).getByText(/No original file/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open full profile" })).toHaveAttribute("href", `/resumes/${ID_B}`);
  });

  it("sends filters, ticks several from checklists and removes them from the chips", async () => {
    const calls = renderAt("/?q=python&skill=aws", SEARCH);
    await screen.findByText("2 results");
    expect(calls[0]).toMatchObject({ route: "POST /search/nlp", body: { q: "python", filters: { skills: ["aws"] } } });

    // The ticked skill stays listed and checked, and shows under the bar.
    await userEvent.click(screen.getByText("Skills · 1"));
    const skills = screen.getByRole("group", { name: "Skills" });
    expect(within(skills).getByRole("checkbox", { name: "AWS" })).toBeChecked();
    await userEvent.click(within(skills).getByRole("checkbox", { name: /machine learning/ }));
    await userEvent.click(screen.getByText(/^Categories/));
    await userEvent.click(within(screen.getByRole("group", { name: "Categories" })).getByRole("checkbox", { name: /cloud/ }));
    await userEvent.selectOptions(screen.getByLabelText("Minimum years"), "5");
    await userEvent.selectOptions(screen.getByLabelText("Minimum match"), "80");
    await waitFor(() =>
      expect(calls.at(-1)?.body).toMatchObject({
        filters: { skills: ["aws", "machine-learning"], categories: ["cloud"], min_years: 5 },
        min_match: 80,
      }),
    );
    const chips = screen.getByLabelText("Active filters");
    await userEvent.click(within(chips).getByRole("button", { name: "Remove AWS" }));
    await userEvent.selectOptions(screen.getByLabelText("Minimum years"), "");
    await waitFor(() =>
      expect(calls.at(-1)?.body).toMatchObject({ filters: { skills: ["machine-learning"], categories: ["cloud"] } }),
    );
    expect((calls.at(-1)?.body as { filters: object }).filters).not.toHaveProperty("min_years");

    // Unticking in the list works too; a click elsewhere closes the open list.
    await userEvent.click(screen.getByText(/^Skills/));
    await userEvent.click(within(screen.getByRole("group", { name: "Skills" })).getByRole("checkbox", { name: /machine learning/ }));
    await waitFor(() => expect(calls.at(-1)?.body).toMatchObject({ filters: { skills: [] } }));
    await userEvent.click(document.body);
    expect(document.querySelector("details.checklist[open]")).toBeNull();
  });

  it("hides a filter with nothing to choose from", async () => {
    const empty = page([hit(ID_A, "Ada Lovelace")]);
    empty.facets = { ...empty.facets!, skills: [], locations: [] };
    renderAt("/?q=python", { "POST /search/nlp": { body: empty } });
    await screen.findByText("1 result");
    expect(screen.getByText(/^Categories/)).toBeInTheDocument();
    expect(screen.queryByText(/^Skills/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Locations/)).not.toBeInTheDocument();
  });

  it("browses with filters only (no query)", async () => {
    const calls = renderAt("/?category=cloud", SEARCH);
    await screen.findByText("1 person");
    expect(calls[0].route).toBe("POST /search/keyword");
    expect(calls[0].body).toMatchObject({ filters: { categories: ["cloud"] } });
    expect(calls[0].body).not.toHaveProperty("q");
  });

  it("pages through results with numbers, Previous and Next", async () => {
    // As newer Chrome does: scrollIntoView returns a promise (it once crashed page 2).
    const scroll = vi.fn(() => Promise.resolve());
    Element.prototype.scrollIntoView = scroll as unknown as Element["scrollIntoView"];
    // Eight pages of one person each; page n's cursor is "c<n>". Page 6 fails once.
    let failed = false;
    const calls = renderAt("/?q=python", {
      ...SEARCH,
      "POST /search/nlp": (body) => {
        const n = Number((body as { cursor?: string }).cursor?.slice(1) ?? 1);
        if (n === 6 && !failed) {
          failed = true;
          return { status: 502, body: { detail: "Search is unavailable right now" } };
        }
        return { body: page([hit(`${n}`.repeat(24), `Person ${n}`)], { next_cursor: n < 8 ? `c${n + 1}` : null, total: 8 }) };
      },
    });
    const pages = await screen.findByRole("navigation", { name: "Pages" });
    expect(within(pages).getByText("Page 1 of 8")).toBeInTheDocument();
    expect(within(pages).getByRole("button", { name: "‹ Previous" })).toBeDisabled();
    // Only pages seen and the next one can be opened.
    expect(within(pages).getAllByRole("button", { name: /^Page \d/ }).map((b) => b.textContent)).toEqual(["1", "2"]);

    for (let n = 2; n <= 5; n++) {
      await userEvent.click(within(pages).getByRole("button", { name: "Next ›" }));
      expect(await screen.findByRole("button", { name: new RegExp(`Person ${n}`) })).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: /Person 4/ })).not.toBeInTheDocument();
    expect(within(pages).getByRole("button", { name: "Page 5" })).toHaveAttribute("aria-current", "page");
    expect(within(pages).queryByText("…")).not.toBeInTheDocument(); // 1 2 3 4 [5] 6

    await userEvent.click(within(pages).getByRole("button", { name: "Page 6" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Search is unavailable right now");
    await userEvent.click(within(pages).getByRole("button", { name: "Page 6" }));
    expect(await screen.findByRole("button", { name: /Person 6/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(within(pages).getByText("…")).toBeInTheDocument(); // 1 … 3 4 5 [6] 7

    // Back to a page already seen: no new request.
    const before = calls.length;
    await userEvent.click(within(pages).getByRole("button", { name: "Page 1" }));
    expect(await screen.findByRole("button", { name: /Person 1/ })).toBeInTheDocument();
    expect(calls.length).toBe(before);
    expect(calls.some((c) => (c.body as { cursor?: string } | undefined)?.cursor === "c2")).toBe(true);
    expect(scroll).toHaveBeenCalled();
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  });

  it("hides the match % for a keyword search without a skill", async () => {
    const plain = { skills: [], words: ["acme"], min_years: null, max_years: null, locations: [], certifications: [], seniority: null, meaning: false };
    renderAt("/?q=acme&mode=keyword", { ...SEARCH, "POST /search/keyword": { body: page([hit(ID_A, "Ada Lovelace")], { understood: plain }) } });
    await screen.findByText("1 result");
    expect(screen.queryByTitle("Match %")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Minimum match")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Ada Lovelace/ }));
    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    expect(screen.queryByText(/of what you asked for was found/)).not.toBeInTheDocument();
  });

  it("keeps the match % for a keyword search with a skill", async () => {
    renderAt("/?q=python&mode=keyword", SEARCH); // understood.skills = ["python"]
    await screen.findByText("1 result");
    expect(screen.getByTitle("Match %")).toHaveTextContent("71%");
    expect(screen.getByLabelText("Minimum match")).toBeInTheDocument();
  });

  it("shows no page numbers for a single page", async () => {
    renderAt("/?q=python", SEARCH);
    await screen.findByText("2 results");
    expect(screen.queryByRole("navigation", { name: "Pages" })).not.toBeInTheDocument();
  });

  it("finds one resume by id, without filters", async () => {
    renderAt(`/?q=${ID_A}&mode=id`, SEARCH);
    expect(await screen.findByText("1 result")).toBeInTheDocument();
    expect(screen.queryByLabelText("Minimum years")).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
  });

  it("reports an unknown id", async () => {
    renderAt(`/?q=REF-9&mode=id`, {});
    expect(await screen.findByRole("alert")).toHaveTextContent("Resume not found");
  });

  it("shows API errors", async () => {
    renderAt(`/?q=python`, {});
    expect(await screen.findByRole("alert")).toHaveTextContent("Resume not found");
  });

  it("says when nothing matches", async () => {
    renderAt("/?q=cobol", { "POST /search/nlp": { body: page([], { total: 0 }) } });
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

const SUGGESTED: Routes = {
  ...SEARCH,
  "GET /search/suggest?q=dat": {
    body: [
      { text: "data engineer", kind: "title", count: 12 },
      { text: "Databricks", kind: "skill", count: 1 },
    ],
  },
};

describe("search suggestions", () => {
  it("completes from the portal's terms and searches the one picked with the keys", async () => {
    const calls = renderAt("/", SUGGESTED);
    await screen.findByText("1 person");
    const box = screen.getByLabelText("Search resumes");
    await userEvent.type(box, "dat");
    const list = await screen.findByRole("listbox", { name: "Suggestions" });
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "data engineerJob title · 12 people",
      "DatabricksSkill · 1 person",
    ]);
    await userEvent.keyboard("{ArrowUp}{ArrowUp}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(within(list).getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
    expect(box).toHaveAttribute("aria-activedescendant", "suggestion-0");
    await userEvent.keyboard("{Enter}");
    await screen.findByText("2 results");
    expect(calls.at(-1)).toMatchObject({ route: "POST /search/nlp", body: { q: "data engineer" } });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("picks with a click, closes on Escape, and stays quiet for ids and finished words", async () => {
    const calls = renderAt("/", SUGGESTED);
    await screen.findByText("1 person");
    const box = screen.getByLabelText("Search resumes");
    await userEvent.type(box, "dat");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.type(box, "{Backspace}t");
    await userEvent.click(await screen.findByRole("option", { name: /Databricks/ }));
    await waitFor(() => expect(calls.at(-1)).toMatchObject({ body: { q: "Databricks" } }));
    await userEvent.clear(screen.getByLabelText("Search resumes"));
    await userEvent.type(screen.getByLabelText("Search resumes"), "SYN-000123");
    await userEvent.type(screen.getByLabelText("Search resumes"), "{selectall}python ");
    await new Promise((r) => setTimeout(r, 250));
    expect(calls.filter((c) => c.route.startsWith("GET /search/suggest") && !c.route.endsWith("q=dat"))).toEqual([]);
  });

  it("offers none in Resume ID mode", async () => {
    const calls = renderAt("/", SUGGESTED);
    await screen.findByText("1 person");
    await userEvent.selectOptions(screen.getByLabelText("Search mode"), "id");
    expect(screen.getByLabelText("Search resumes")).toHaveAttribute("placeholder", "Resume ID or your reference");
    await userEvent.type(screen.getByLabelText("Search resumes"), "dat");
    await new Promise((r) => setTimeout(r, 250));
    expect(calls.some((c) => c.route.startsWith("GET /search/suggest"))).toBe(false);
  });

  it("keeps the box working when suggestions fail", async () => {
    renderAt("/", SEARCH); // no suggest route: a 404
    await screen.findByText("1 person");
    await userEvent.type(screen.getByLabelText("Search resumes"), "dat");
    await new Promise((r) => setTimeout(r, 250));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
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

  it("tells ids from search words", () => {
    for (const id of [ID_A, "SYN-000123", "HR-42", "ref_9a"]) expect(looksLikeId(id)).toBe(true);
    for (const words of ["python", "c++", "ci-cd", "5+ years", "senior python engineer", "node-js", "aws s3"]) {
      expect(looksLikeId(words)).toBe(false);
    }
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
