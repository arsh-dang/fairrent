# <picture><source media="(prefers-color-scheme: dark)" srcset="docs/brand/fairrent-logo-dark.svg"><img src="docs/brand/fairrent-logo.svg" alt="FairRent" height="40"></picture>

[![CI](https://github.com/arsh-dang/fairrent/actions/workflows/ci.yml/badge.svg)](https://github.com/arsh-dang/fairrent/actions/workflows/ci.yml)

Is this rent fair? An AI agent that answers without being allowed to invent a number.

<a href="https://fairrent.fly.dev"><img src="docs/brand/button-live-demo.svg" alt="Live demo" height="40"></a> <a href="src/fairrent"><img src="docs/brand/button-source.svg" alt="Source" height="40"></a>

<img src="docs/screenshots/live-report-2300.png" width="470" alt="Approved report for a 2-bedroom unit in postcode 2300 asking $900: above typical, median $740, 179 recent leases, 84th percentile, typical range $625 to $850, two cheaper areas nearby and three negotiation points.">

<sub>A report from a local run with a model, on real records and a made-up asking rent. © State of New South Wales. For current information go to www.nsw.gov.au.</sub>

- **Real records:** NSW rental bond lodgements, reached only through three read-only MCP tools.
- **Code does the maths:** every median, range and percentile is SQL and Python. A model never supplies a figure.
- **A person approves:** the agent stops before any report is final.

```mermaid
flowchart LR
    you([You]) --> web[Web app] --> api[API]
    api --> agent[Agent<br/>LangGraph]
    agent --> tools[Data tools<br/>MCP, read-only] --> db[(Postgres<br/>lease records)]
    agent -. reads a typed request,<br/>writes talking points .-> model[Model<br/>local runs only]
    agent --> approve{{You decide}} --> report[Report]
```

## Quickstart

No API key or database needed. Needs [uv](https://docs.astral.sh/uv/).

```
git clone https://github.com/arsh-dang/fairrent && cd fairrent
uv sync
uv run python evals/run_evals.py --provider gemini --model gemini-3.5-flash-lite
```

That replays recorded model replies through the real agent on made-up data. To run the app with real data, see [docs/RUNNING.md](docs/RUNNING.md). Using the free model tier? Type made-up input only ([why](docs/RUNNING.md#before-you-type-anything-real)).

<details>
<summary>Live demo: how it differs</summary>

<https://fairrent.fly.dev> runs the same calculations on the same data, with no AI model, so there are no negotiation points ([recorded example](https://fairrent.fly.dev/examples)).

- You use the form, code writes the report, and you approve or reject your own draft. Only you can read it.
- A check can't be read after 24 hours, then is deleted. The site and its database are in Singapore ([privacy note](https://fairrent.fly.dev/privacy)).
- One check at a time, and 20 checks an hour from one network address.
- The server sleeps when nobody is using it, so the first visit can be slow while it wakes.
- Decisions: [public mode](docs/adr/0025-public-demo-mode.md), [hosting](docs/adr/0027-public-demo-in-singapore.md). Deploy and rollback: [runbook](docs/runbooks/deploy.md).

</details>

## Eval results

The latest run, replaying recorded replies, so it measures no latency or tokens.

<!-- run-agent-evals updates this table -->
| Date | Provider | Model | Tier | Pass rate | E23-E30 | Avg LLM calls | Latency | Tokens | Cost | Run |
|------|----------|-------|------|-----|-----------|---------|---------------|---------|--------|------|
| 2026-12-25 | gemini | gemini-3.5-flash-lite | free | 34/34 passed, 15 skipped: Victoria pending | E23-E30 8/8 | 1.5 | 0.0s | not reported | $0 (free tier) | complete |

<details>
<summary>Roadmap</summary>

- **Victoria:** the adapter for moving annual medians. Medians give no percentile, so Victorian reports will use a range from adjacent suburbs, labelled as indicative.
- **Tracing** with Langfuse.
- **Paid models:** complete cost accounting before any paid tier is allowed (today they are refused).
- **Ambiguous areas:** show the candidate suburbs with postcodes to pick from.

</details>

<details>
<summary>Data attribution</summary>

All three data sources are licensed CC BY 4.0 and need the credit below. Reports carry the matching line in their "Data sources" section.

- **NSW rental bond lodgements** (NSW Fair Trading): "© State of New South Wales. For current information go to www.nsw.gov.au." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town** (Homes Victoria, via DataVic): "Homes Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town, CC BY 4.0." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Not loaded yet.
- **Australian Statistical Geography Standard boundaries**: "Source: Australian Bureau of Statistics". Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The software is MIT licensed (see `LICENSE`); the data keeps its own licence. Reports are general information, not advice.

</details>

<details>
<summary>Credits</summary>

Icon designed with Claude.

</details>

## Documents

[Running it](docs/RUNNING.md) · [Specification](docs/SPEC.md) · [Architecture](docs/ARCHITECTURE.md) · [Decision records](docs/adr/) · [Design system](docs/design/DESIGN.md) · [Build log](BUILD_LOG.md)
