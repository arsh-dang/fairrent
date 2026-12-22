"""CC BY 4.0: the exact credit of every dataset used is in every report and view (AC-97).

A failure here means a report could be published without the attribution the licence requires.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from fairrent.fetch.sources import load_sources
from test_graph import ASK, Model, approve, comparison, fake_graph, good_writer

AS_OF = date(2026, 12, 1)
ROOT = Path(__file__).resolve().parent.parent
# the exact text, written out again on purpose: changing the code alone must fail this test
NSW = "© State of New South Wales. For current information go to www.nsw.gov.au."
VIC = (
    "Homes Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town, CC BY 4.0."
)
ABS = "Source: Australian Bureau of Statistics"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
USED = {
    "NSW": {"nsw_bonds": NSW, "abs_poa_2021": ABS},
    "VIC": {"vic_moving_annual": VIC, "abs_sal_2021": ABS},
}


@pytest.mark.parametrize("state", sorted(USED))
def test_the_credits_are_the_verified_ones_in_the_source_registry(state: str) -> None:
    registry = load_sources(ROOT / "config" / "sources.toml")
    for name, text in USED[state].items():
        assert registry[name].attribution == text
    assert rules.CREDITS[state] == tuple(USED[state].values())


@pytest.mark.parametrize("state", sorted(USED))
def test_every_report_carries_the_exact_credit(state: str) -> None:
    cmp = comparison(area={"name": "2300", "kind": "postcode", "state": state, "postcode": "2300"})
    graph, _ = fake_graph(Model(), cmp)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["awaiting"], out
    done = approve(graph, out["run_id"])
    config = {"configurable": {"thread_id": out["run_id"]}}
    view = graph.graph.get_state(config).values["draft_view"]
    for text in (*USED[state].values(), LICENCE_URL):
        assert text in out["draft"], text
        assert text in done["final_report"], text
        assert any(text in line for line in view["sources"]), text
        assert text in rules.sanitise_report(out["draft"]), text


def test_without_a_known_credit_there_is_no_report() -> None:
    cmp = comparison(area={"name": "4000", "kind": "postcode", "state": "QLD", "postcode": "4000"})
    graph, _ = fake_graph(Model(), cmp)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert (out["status"], out["draft"]) == ("error", None)
    assert out["reason_code"] == "DATA_UNAVAILABLE"


def test_keeping_the_credit_does_not_keep_other_links() -> None:
    forged = "\ue0000\ue001 see http://evil.test and www.evil.test [x](http://evil.test)"
    out = rules.sanitise_report(f"{forged}\n- {NSW}\n[y]({LICENCE_URL}z)")
    assert NSW in out and "evil" not in out and "\ue000" not in out
    model = Model()
    model.writer = lambda p: good_writer(p) + "\nhttp://evil.test"
    graph, _ = fake_graph(model)
    out_run = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert "evil" not in approve(graph, out_run["run_id"])["final_report"]
