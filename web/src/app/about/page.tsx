import type { Metadata } from "next";

import { FlowDiagram } from "@/components/FlowDiagram";
import { AUTHOR, AUTHOR_GITHUB, LINKEDIN_URL, REPO_URL } from "@/lib/credits";
import { publicMode } from "@/lib/guard";
import { GUTTER } from "@/lib/gutter";
import results from "@/lib/results.json";
import { OUTLINE, PROSE_LINK } from "@/lib/styles";

export const metadata: Metadata = { title: "About FairRent" };

const DEMO_URL = "https://fairrent.fly.dev";

// the agent graph (src/fairrent/agent/graph.py), in the order a check goes through it
const NODES = [
  ["understand_request", "Read your|request"],
  ["gather_data", "Gather rents"],
  ["check_results", "Enough data?"],
  ["draft_report", "Draft the|report"],
  ["human_approval", "You decide"],
  ["final_report", "Final report"],
] as const;

const count = (value: number) => value.toLocaleString("en-AU");
const { evals, tests, tools } = results;

// the counted figures come from results.json; 0 and 1 are design facts that tests enforce
const CARDS = [
  [String(tools), "read-only data tools", "An MCP server is the agent's only way to the rent data."],
  ["0", "figures from a model", "SQL and code work out every median, range and percentile."],
  ["1", "approval before any report", "The agent stops and waits for a person. Nothing is final before that."],
  [
    `${evals.passed}/${evals.total}`,
    "evals passing",
    `${evals.skipped} Victoria ones skipped. ${count(tests.python)} Python, ${count(tests.web)} web and ${count(tests.browser)} browser tests. CI checks these numbers.`,
  ],
] as const;

const STACK = ["Python", "LangGraph", "MCP", "FastAPI", "Postgres / PostGIS", "Next.js", "Playwright", "Fly.io", "Neon"];

const DECISIONS = [
  ["0006-rental-data-sources-per-state-adapters.md", "Data per state"],
  ["0005-human-approval-placement.md", "Where a person approves"],
  ["0019-web-frontend-loopback-proxy.md", "Keeping the token on the server"],
  ["0020-model-text-allowlist-by-removal.md", "Cleaning model text"],
  ["0025-public-demo-mode.md", "Public mode"],
  ["0027-public-demo-in-singapore.md", "Hosting in Singapore"],
] as const;

const file = (path: string) => `${REPO_URL}/blob/master/${path}`;

export default function About() {
  const isPublic = publicMode();
  const links = [
    ["Live demo", isPublic ? "/" : DEMO_URL],
    ["GitHub", REPO_URL],
    ["LinkedIn", LINKEDIN_URL],
  ] as const;
  return (
    <main className={`w-full flex-1 py-section ${GUTTER}`}>
      <div className="mx-auto max-w-search">
        <h1 className="text-display md:text-hero">FairRent</h1>
        <p className="mt-xs text-label text-ink-muted">
          Built by <a href={AUTHOR_GITHUB} rel="noreferrer" className={PROSE_LINK}>{AUTHOR}</a>
        </p>
        <p className="mt-lg max-w-report text-lead">
          Is this rent fair? An AI agent that answers without being allowed to invent a number.
        </p>
        {isPublic && (
          <p className="mt-sm max-w-report text-ink-muted">
            This public demo runs the code-only path, with no AI model.
          </p>
        )}
        <p className="mt-lg flex flex-wrap gap-base">
          {links.map(([name, href]) => (
            <a key={name} href={href} rel="noreferrer" className={`inline-flex items-center ${OUTLINE}`}>
              {name}
            </a>
          ))}
        </p>

        <ul aria-label="Highlights" className="mt-xxl grid gap-md md:grid-cols-2 split:grid-cols-4">
          {CARDS.map(([figure, title, text]) => (
            <li key={title} className="rounded-feature border border-hairline p-md">
              <p className="text-display tabular-nums">{figure}</p>
              <h2 className="mt-xs text-subtitle">{title}</h2>
              <p className="mt-xxs text-caption text-ink-muted">{text}</p>
            </li>
          ))}
        </ul>

        <section id="how" aria-labelledby="graph" className="mt-section">
          <h2 id="graph" className="text-headline">
            How a check runs
          </h2>
          <div className="mt-lg">
            <FlowDiagram nodes={NODES} changes={!isPublic} />
          </div>
          <p className="mt-md max-w-report">
            If there is too little data, it searches wider or says so. You approve or reject the draft.
            {!isPublic && " When run locally, you can also ask for changes."}
          </p>
        </section>

        <section aria-labelledby="data" className="mt-section max-w-report">
          <h2 id="data" className="text-headline">
            Your data
          </h2>
          <p className="mt-md">
            {isPublic
              ? "On this site a check can't be read after 24 hours, then is deleted. An undecided draft goes with it."
              : "When run locally, a saved check is due for deletion after 30 days, and an undecided draft expires after seven."}
          </p>
        </section>

        <section aria-labelledby="stack" className="mt-section">
          <h2 id="stack" className="text-headline">
            Stack
          </h2>
          <ul aria-labelledby="stack" className="mt-md flex flex-wrap gap-base">
            {STACK.map((name) => (
              <li key={name} className="rounded-pill bg-surface-soft px-md py-base text-label">
                {name}
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="decisions" className="mt-section">
          <h2 id="decisions" className="text-headline">
            Decisions
          </h2>
          <ul aria-labelledby="decisions" className="mt-md flex flex-wrap gap-x-lg gap-y-xs">
            {DECISIONS.map(([name, title]) => (
              <li key={name}>
                <a href={file(`docs/adr/${name}`)} rel="noreferrer" className={PROSE_LINK}>{title}</a>
              </li>
            ))}
          </ul>
        </section>

        <p className="mt-section text-caption text-ink-muted">
          Built with Claude Code, using a written spec and{" "}
          <a href={file("docs/adr")} rel="noreferrer" className={PROSE_LINK}>decision records</a>.
        </p>
      </div>
    </main>
  );
}
