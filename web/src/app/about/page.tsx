import type { Metadata } from "next";
import Link from "next/link";

import { FlowDiagram } from "@/components/FlowDiagram";
import { AUTHOR, AUTHOR_GITHUB, LINKEDIN_URL, REPO_URL } from "@/lib/credits";
import { publicMode } from "@/lib/guard";
import { GUTTER } from "@/lib/gutter";
import results from "@/lib/results.json";
import { PROSE_LINK } from "@/lib/styles";

export const metadata: Metadata = { title: "About FairRent" };

// the agent graph (src/fairrent/agent/graph.py), in the order a check goes through it
const NODES = [
  ["understand_request", "Read the|request", "Takes the form as given, or reads a typed request and checks it is one this tool answers.", ""],
  ["gather_data", "Gather rents", "Asks the data tools for rents in the area and next to it.", ""],
  ["check_results", "Enough data?", "Decides whether there is enough data.", "Too little: back to gather_data with a wider search, or stop and say so."],
  ["draft_report", "Write the|draft", "Code writes the figures. Above the typical range, the model writes talking points, which are checked.", "A draft that fails the checks is written once more. If it fails again, it is not shown."],
  ["human_approval", "Your approval", "Pauses until a person decides.", "Changes asked for: back to draft_report. Rejected or expired: no report."],
  ["final_report", "Final report", "The approved draft becomes the report.", ""],
] as const;

const SECTIONS = [
  {
    title: "MCP tools",
    text: "The agent reaches rental data only through three read-only tools: rent_stats, compare_rent and nearby_areas. Each checks its input, returns errors as data and says whether a figure comes from individual records or published medians.",
    adrs: [["0006-rental-data-sources-per-state-adapters.md", "Rental data per state adapter"], ["0010-store-nsw-raw-dwelling-code.md", "Keeping the raw NSW dwelling code"], ["0014-abs-asgs-boundaries-postgis-overlap-adjacency.md", "Suburbs and neighbours from ABS boundaries"]],
  },
  {
    title: "Evals",
    text: "A set of made-up requests runs against made-up data and recorded model replies, so a change that breaks behaviour is caught without calling a model.",
    adrs: [["0015-eval-runner-on-synthetic-tool-fixtures.md", "Evals on made-up data"]],
  },
  {
    title: "Human approval",
    text: "The graph stops before any report is final. A person approves the draft, asks for changes or rejects it. A draft nobody decides expires after seven days.",
    adrs: [["0005-human-approval-placement.md", "Where a person approves"], ["0016-postgres-checkpoints-and-30-day-purge.md", "Saved runs, purged after 30 days"], ["0022-keep-reviewed-draft-when-redraft-fails.md", "A failed redraft keeps the reviewed draft"]],
  },
  {
    title: "Security",
    text: "The app and its API listen on this computer only. The browser never holds the API token. The model has no tools, code computes every figure, and text the model writes is checked before it is shown.",
    adrs: [["0017-local-http-api.md", "A local-only API"], ["0019-web-frontend-loopback-proxy.md", "The token stays on the server"], ["0020-model-text-allowlist-by-removal.md", "Cleaning what the model writes"]],
  },
] as const;

// what differs on the public site, which has no model (AC-134)
const PUBLIC_TEXT: Record<string, string> = {
  "Human approval":
    "The graph stops before any report is final. A person approves the draft or rejects it. On this site an undecided draft expires after 24 hours.",
  Security:
    "On this site only the web server can be reached; the API and database are not open to visitors. The browser never holds the API token, and code computes every figure.",
};

const file = (path: string) => `${REPO_URL}/blob/master/${path}`;

const STACK = ["LangGraph", "MCP", "FastAPI", "Postgres / PostGIS", "Next.js", "Playwright"];

export default function About() {
  const isPublic = publicMode();
  return (
    <main className={`w-full flex-1 py-section ${GUTTER}`}>
      <div className="mx-auto max-w-search">
        <div className="mx-auto max-w-report">
        <h1 className="text-display md:text-hero">About FairRent</h1>
        <p className="mt-md text-lead text-ink-muted">
          An agent that checks a weekly rent against recorded leases, and waits for you before it
          calls anything final.
        </p>
        {isPublic && (
          <p className="mt-md rounded-card bg-surface-soft p-md">
            This public demo runs without an AI model: you fill in the form and code writes the
            report. The rest of this page describes the full project, which also uses a model when
            run on your own computer. See a{" "}
            <Link href="/examples" prefetch={false} className={PROSE_LINK}>
              recorded example
            </Link>
            .
          </p>
        )}

        </div>

        <section id="how" aria-labelledby="graph" className="mt-section">
          <h2 id="graph" className="text-headline">
            How a check runs
          </h2>
          <div className="mt-lg">
            <FlowDiagram nodes={NODES.map(([name, label]) => [name, label] as const)} />
          </div>
          <ol aria-labelledby="graph" className="sr-only">
            {NODES.map(([name, label, does, loop]) => (
              <li key={name}>
                {label.replace("|", " ")} ({name}). {does} {loop}
              </li>
            ))}
          </ol>
        </section>

        <div className="mx-auto max-w-report">
        {SECTIONS.map((section) => (
          <section key={section.title} className="mt-section">
            <h2 className="text-headline">{section.title}</h2>
            <p className="mt-md">{(isPublic && PUBLIC_TEXT[section.title]) || section.text}</p>
            <ul aria-label={`Decisions about ${section.title}`} className="mt-md grid gap-sm">
              {section.adrs.map(([name, title]) => (
                <li key={name}>
                  <a href={file(`docs/adr/${name}`)} rel="noreferrer" className="block h-full rounded-card border border-hairline p-md hover:bg-surface-soft">
                    <span className="block text-label">{title}</span>
                    <span className="block text-caption text-ink-muted">ADR {name.slice(0, 4)}</span>
                  </a>
                </li>
              ))}
            </ul>
          </section>
        ))}

        <section aria-labelledby="results" className="mt-section">
          <h2 id="results" className="text-headline">
            Results
          </h2>
          <dl className="mt-md grid gap-md md:grid-cols-4">
            {[
              ["Evals passing", `${results.evals.passed}/${results.evals.total}`] as const,
              ["Python tests", results.tests.python] as const,
              ["Web tests", results.tests.web] as const,
              ["Browser tests", results.tests.browser] as const,
            ].map(([name, value]) => (
              <div key={name}>
                <dt className="text-caption text-ink-muted">{name}</dt>
                <dd className="text-display tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-sm text-caption text-ink-muted">
            Counted from the eval run and the test suites, and checked again by CI.{" "}
            {results.evals.skipped} eval tasks wait for the Victoria adapter.
          </p>
        </section>

        <section aria-labelledby="stack" className="mt-section">
          <h2 id="stack" className="text-headline">
            Tech stack
          </h2>
          <ul aria-labelledby="stack" className="mt-md flex flex-wrap gap-base">
            {STACK.map((name) => (
              <li key={name} className="rounded-pill bg-surface-soft px-md py-base text-label">
                {name}
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="built" className="mt-section">
          <h2 id="built" className="text-headline">
            How it was built
          </h2>
          <p className="mt-md">
            With Claude Code, kept in line by a{" "}
            <a href={file("CLAUDE.md")} rel="noreferrer" className={PROSE_LINK}>project instruction file (CLAUDE.md)</a>,{" "}
            <a href={file("docs/adr")} rel="noreferrer" className={PROSE_LINK}>architecture decision records</a>,{" "}
            <a href={file(".claude/agents")} rel="noreferrer" className={PROSE_LINK}>reviewer subagents</a> and{" "}
            <a href={file(".claude/settings.json")} rel="noreferrer" className={PROSE_LINK}>hooks</a>. The{" "}
            <a href={file("docs")} rel="noreferrer" className={PROSE_LINK}>docs</a> hold the spec and the history.
          </p>
          <p className="mt-lg text-label">
            Built by {AUTHOR}.{" "}
            {LINKEDIN_URL && (
              <>
                <a href={LINKEDIN_URL} rel="noreferrer" className={PROSE_LINK}>LinkedIn</a>{" · "}
              </>
            )}
            <a href={AUTHOR_GITHUB} rel="noreferrer" className={PROSE_LINK}>GitHub profile</a>
          </p>
        </section>
        </div>
      </div>
    </main>
  );
}
