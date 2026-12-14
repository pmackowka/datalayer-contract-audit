"""Raport bez przeglądarki: liczenie wskaźników, statusy zdarzeń i bezpieczeństwo widoków.

Przepływ:

    report.py i oba szablony
    ┌ → click(), scenario()      ◀ TU JESTEŚ: wejście do test_report.py
    │ → AuditReport              wymyślone wyniki, bez przeglądarki
    │ → render_html/markdown()   oba widoki
    └ → asercje                  liczby, werdykt, bezpieczeństwo
      → make check i CI          zielono albo czerwono
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from datalayer_audit.capture import CapturedPush
from datalayer_audit.checks import assert_contract
from datalayer_audit.report import (
    TEXT,
    AuditReport,
    Metric,
    Outcome,
    ScenarioResult,
    classify_failure,
    push_records,
    render_html,
    render_markdown,
    write_report,
)
from tests.e2e import test_scenarios as scenarios

WHEN = datetime(2026, 10, 1, 12, 30, 5, tzinfo=UTC)
PAGE = "https://pmdata.pl/"


def click(event: str, **params: str) -> dict[str, str]:
    """Poprawny push kliknięcia: każde zdarzenie poza zgodami niesie click_page_url."""
    return {"event": event, "click_page_url": PAGE, **params}


def scenario(title: str, payloads: list[Any], outcome: Outcome = "passed") -> ScenarioResult:
    pushes = [CapturedPush(index=i, t_ms=float(i), payload=p) for i, p in enumerate(payloads)]
    return ScenarioResult(
        node_id=f"tests/e2e/test_x.py::{title}",
        title=title,
        steps="Wejście na stronę.",
        outcome=outcome,
        failure=None if outcome == "passed" else "AssertionError: boom",
        duration_s=1.0,
        pushes=push_records(pushes),
        blocked_requests=["loader GTM (pmdata.pl)"],
    )


def report(*scenarios: ScenarioResult) -> AuditReport:
    return AuditReport(generated_at=WHEN, base_url="https://pmdata.pl", scenarios=list(scenarios))


FULL_PLAN = [
    {"event": "cookie_consent_update"},
    {"event": "cookie_consent_analytics"},
    click("email_reveal"),
    click("email_click"),
    click("chat_open"),
    click("mobile_menu_open"),
    click("linkedin_click", outbound_url="https://www.linkedin.com/in/x/"),
    click("github_click", outbound_url="https://github.com/x"),
]


def metric(r: AuditReport, key: str) -> Metric:
    return next(m for m in r.metrics if m.key == key)


def test_partial_run_reports_each_dimension_separately() -> None:
    r = report(
        scenario("e-mail", [click("email_reveal"), click("email_click")]),
        scenario("czat", [{**click("chat_open"), "extra": 1}], outcome="failed"),
        scenario("komenda", [["set", "ads_data_redaction", True]]),
    )
    # 2 z 8 zdarzeń planu odpalone poprawnie; chat_open odpalony, ale z błędem.
    assert (metric(r, "plan_coverage").numerator, metric(r, "plan_coverage").denominator) == (2, 8)
    assert metric(r, "plan_coverage").percent == 25.0
    assert metric(r, "contract").percent_label == "75%"
    assert metric(r, "scenarios").percent_label == "66,7%"
    # Komenda gtag liczy się do zgodności, choć nie ma jej w tabeli zdarzeń.
    assert (metric(r, "contract").numerator, metric(r, "contract").denominator) == (3, 4)
    assert (metric(r, "scenarios").numerator, metric(r, "scenarios").denominator) == (2, 3)
    assert r.verdict == "bad"

    status = {e.event: e.status for e in r.events}
    assert status["email_reveal"] == "ok"
    assert status["chat_open"] == "invalid"
    assert status["mobile_menu_open"] == "missing"


def test_unknown_event_gets_its_own_row() -> None:
    r = report(scenario("literówka", [{"event": "email_revealed"}, "goły string"]))
    rows = {e.event: e for e in r.events}
    assert rows["email_revealed"].status == "unexpected"
    assert rows["(nierozpoznany kształt)"].fired == 1


def test_time_label_shows_polish_time_and_utc() -> None:
    # WHEN = 12:30 UTC 1 października, czyli czas letni (UTC+2) -> 14:30 w Polsce.
    label = report().generated_at_label
    assert label == "2026-10-01 14:30 czasu polskiego (12:30 UTC)"
    assert label in render_markdown(report())


def test_empty_run_is_not_a_success() -> None:
    r = report()
    assert metric(r, "scenarios").percent == 0.0
    assert r.verdict == "incomplete"


def test_full_run_passes() -> None:
    r = report(scenario("wszystko", FULL_PLAN))
    assert r.verdict == "ok"
    assert r.problems == []
    assert "Strona ↔ kontrakt: ✅ **Zgodne**" in render_markdown(r)


@pytest.mark.parametrize(
    ("in_sync", "docs", "problems"),
    [(True, "✅ **Zgodne**", 0), (False, "❌ **Niezgodne**", 1), (None, "⚠️ **Nie sprawdzono**", 0)],
    ids=["zgodna", "rozjechana", "bez pliku"],
)
def test_docs_and_site_are_two_separate_results(
    in_sync: bool | None, docs: str, problems: int
) -> None:
    r = report(scenario("wszystko", FULL_PLAN)).model_copy(update={"plan_in_sync": in_sync})
    md = render_markdown(r)
    assert f"1. Dokumentacja (events.ts) ↔ kontrakt: {docs}" in md
    assert "2. Strona ↔ kontrakt: ✅ **Zgodne**" in md
    assert [p.subject for p in r.problems] == ["events.ts"] * problems


def test_every_result_says_what_it_means() -> None:
    good = report(scenario("wszystko", FULL_PLAN))
    stuck = report(scenario("czat", [], "not_run"))
    for r in (good, stuck):
        sentences = [r.docs_meaning, r.site_meaning, *(m.meaning for m in r.metrics)]
        for view in (render_markdown(r), render_html(r)):
            for sentence in sentences:
                assert sentence in view
    assert good.site_meaning != stuck.site_meaning
    assert [m.meaning for m in good.metrics] == [m.if_full for m in good.metrics]
    assert [m.meaning for m in stuck.metrics] == [m.if_not for m in stuck.metrics]


def test_one_broken_push_is_one_problem_not_two() -> None:
    broken = scenario("LinkedIn", [click("linkedin_click")], "failed")
    order = scenario("czat", [click("chat_open")], "failed")
    rows = {p.subject: p for p in report(broken, order).problems}
    assert "LinkedIn" not in rows
    assert rows["linkedin_click"].owner == "frontend: kontakt"
    assert "(scenariusz: LinkedIn)" in rows["linkedin_click"].detail
    assert rows["czat"].owner == "frontend"


def test_html_escapes_payload_from_the_page() -> None:
    # outbound_url pochodzi z href na stronie - może zawierać dowolny tekst, także HTML.
    evil = click("linkedin_click", outbound_url="<script>alert(1)</script>")
    html = render_html(report(scenario("xss", [evil])))
    assert "<script>alert(1)</script>" not in html
    assert "\\u003cscript\\u003e" in html  # tojson zamienia < i > na sekwencje unicode


def test_failed_scenario_is_expanded_in_both_views() -> None:
    r = report(scenario("czat", [{**click("chat_open"), "x": 1}], "failed"))
    for view in (render_markdown(r), render_html(r)):
        assert "<details open>" in view
        assert "AssertionError: boom" in view
        assert "Extra inputs are not permitted" in view


def test_views_share_every_label() -> None:
    # Symetria widoków: każdy tekst ze słownika TEXT występuje i w HTML, i w MD.
    # Gdyby ktoś dopisał sekcję tylko do jednego szablonu, ten test to wyłapie.
    runs = [
        report(scenario("e-mail", [click("email_reveal")])),
        report(scenario("czat", [], "not_run")),
        report(scenario("wszystko", FULL_PLAN)),
    ]
    for render in (render_html, render_markdown):
        views = "".join(render(r) for r in runs)
        for key, text in TEXT.items():
            assert text in views, f"{render.__name__} bez tekstu {key!r}"


def test_stuck_scenario_makes_audit_incomplete_not_noncompliant() -> None:
    r = report(
        scenario("zgody", [{"event": "cookie_consent_update"}]),
        scenario("LinkedIn", [], "not_run"),
    )
    assert r.verdict == "incomplete"
    status = {e.event: e.status for e in r.events}
    assert status["linkedin_click"] == "unchecked"
    assert [(p.subject, p.what, p.severity) for p in r.problems] == [
        ("LinkedIn", "scenariusz się nie wykonał", "warning")
    ]


def test_problems_start_with_critical_and_name_the_owner() -> None:
    r = report(
        scenario(
            "miks",
            [{**click("chat_open"), "x": 1}, ["consent", "update", {}]],
            outcome="failed",
        )
    )
    critical = [(p.subject, p.owner) for p in r.problems if p.severity == "critical"]
    assert ("gtag:consent:update", "frontend: zgody") in critical
    assert ("email_click", "frontend: kontakt") in critical
    assert [p.severity for p in r.problems] == sorted(p.severity for p in r.problems)
    assert r.verdict == "bad"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AssertionError("assert ['a'] == ['b']"), "failed"),
        (AssertionError("Locator expected to be visible"), "not_run"),
        (TimeoutError("Page.click: Timeout 30000ms exceeded."), "not_run"),
    ],
    ids=["asercja na danych", "expect na stronie", "timeout"],
)
def test_classify_failure(error: BaseException, expected: str) -> None:
    assert classify_failure(error) == expected


def test_empty_article_list_is_a_scenario_failure_not_bad_data() -> None:
    page = MagicMock()
    page.evaluate.return_value = []
    with pytest.raises(pytest.fail.Exception) as excinfo:
        scenarios.test_article_footer_cta(page, MagicMock(), MagicMock())
    assert classify_failure(excinfo.value) == "not_run"


def test_guard_breach_in_a_scenario_is_not_reported_as_bad_data() -> None:
    payload = {
        "event": "linkedin_click",
        "outbound_url": scenarios.LINKEDIN_URL,
        "click_page_url": scenarios.HOME_URL,
    }
    page, datalayer = MagicMock(), MagicMock()
    page.context.pages = [page, MagicMock()]
    datalayer.pushes.side_effect = [[], [CapturedPush(index=0, t_ms=0.0, payload=payload)]]
    with pytest.raises(pytest.fail.Exception) as excinfo:
        scenarios.test_linkedin_click_params(page, datalayer, MagicMock())
    assert classify_failure(excinfo.value) == "not_run"


def test_passed_scenario_is_collapsed_but_shows_what_happened() -> None:
    r = report(scenario("czat", [click("chat_open")]))
    for view in (render_markdown(r), render_html(r)):
        assert "Wejście na stronę." in view
        assert '"chat_open"' in view
        assert "<details open>" not in view


def test_write_report_creates_json_source_and_two_views(tmp_path: Path) -> None:
    paths = write_report(report(scenario("czat", [click("chat_open")])), tmp_path)
    assert [p.name for p in paths] == [
        "audit-2026-10-01-123005.json",
        "audit-2026-10-01-123005.md",
        "audit-2026-10-01-123005.html",
    ]
    data = json.loads(paths[0].read_text())
    # computed_field ląduje w JSON-ie: konsument nie musi liczyć wskaźników sam.
    assert {m["key"] for m in data["metrics"]} == {"plan_coverage", "contract", "scenarios"}


def test_write_report_keeps_only_three_newest_runs(tmp_path: Path) -> None:
    for day in (1, 2, 3):
        for ext in ("json", "md", "html"):
            (tmp_path / f"audit-2026-09-0{day}-000000.{ext}").touch()
    (tmp_path / "notatki.md").touch()

    write_report(report(scenario("czat", [click("chat_open")])), tmp_path)

    runs = ("2026-09-02-000000", "2026-09-03-000000", "2026-10-01-123005")
    kept = [f"audit-{run}.{ext}" for run in runs for ext in ("html", "json", "md")]
    assert sorted(p.name for p in tmp_path.iterdir()) == [*kept, "notatki.md"]


def test_green_scenario_with_invalid_push_is_still_a_problem() -> None:
    # Scenariusz może przejść (sekwencja się zgadza), a push i tak łamać kontrakt -
    # raport ma to pokazać, mimo że test jest zielony.
    s = scenario("czat", [click("chat_open"), {**click("chat_open"), "x": 1}])
    r = report(s)
    row = next(e for e in r.events if e.event == "chat_open")
    assert (row.fired, row.valid, row.scenarios) == (2, 1, ["czat"])
    md = render_markdown(r)
    assert md.count("Extra inputs are not permitted") == 2
    assert "<details open>" in md
    for view in (md, render_html(r)):
        header = view.split("<summary>")[1].split("</summary>")[0]
        assert "błąd kontraktu" in header
        assert "zielony" not in header


def test_markdown_survives_hostile_data_from_the_page() -> None:
    # Adres trafia do komunikatu błędu dosłownie, a push do fragmentu kodu w backtickach.
    evil = {"event": "chat_open", "click_page_url": "https://x.example/`<img src=x>![a](b)"}
    broken = scenario("menu", [], "failed").model_copy(update={"failure": "```\n# nagłówek"})
    md = render_markdown(report(scenario("xss", [evil]), broken))
    problems = md.split("## Wskaźniki")[0]
    push_error = md.split("<br>❌")[1].split("\n")[0]
    for text in (problems, push_error):
        assert "&lt;img" in text
        assert "<img" not in text
        assert "![" not in text
    assert "\\u0060" in md
    assert "~~~~~~text\n```\n# nagłówek\n~~~~~~" in md


def test_contract_check_refuses_an_empty_log() -> None:
    with pytest.raises(AssertionError, match="brak pushy"):
        assert_contract([])
