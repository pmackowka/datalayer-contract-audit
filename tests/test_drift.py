"""Drift kontraktu względem events.ts: parser na atrapach + jeden test na prawdziwym pliku.

Przepływ:

    drift.py i contract.py
    ┌ → SAMPLE i zepsute kopie   ◀ TU JESTEŚ: wejście do test_drift.py
    │ → parser                   czyta plan albo głośno pada
    │ → drift_problems()         wypisuje każdą różnicę
    └ → prawdziwy events.ts      musi zgadzać się z kontraktem
      → make check i CI          zielono albo czerwono
"""

import os
from pathlib import Path

import pytest

from datalayer_audit.drift import (
    TrackingPlan,
    TrackingPlanParseError,
    drift_problems,
    load_tracking_plan,
    parse_tracking_plan,
    plan_in_sync,
    tracking_plan_path,
)

# Domyślnie repo strony leży obok tego repo; CI podaje ścieżkę do własnego checkoutu.
PLAN_PATH = tracking_plan_path()

# Wycinek o układzie identycznym z events.ts: komentarze sekcji, opis z cudzysłowami
# i dwukropkami, params na głębszym wcięciu.
SAMPLE = """
export const EVENTS = {
  // --- kontakt ---
  emailReveal: 'email_reveal',
  linkedinClick: 'linkedin_click',
} as const;

export const EVENT_CATALOG: Record<EventName, EventSpec> = {
  email_reveal: {
    category: 'kontakt',
    trigger: 'Kliknięcie „Pokaż adres e-mail": odkrycie.',
  },
  linkedin_click: {
    category: 'kontakt',
    params: {
      outbound_url: 'Docelowy URL (np. „linkedin.com/in/…"): profil.',
      click_page_url: 'Origin i ścieżka strony.',
    },
  },
};
"""


def test_parser_reads_events_and_params() -> None:
    plan = parse_tracking_plan(SAMPLE)
    assert plan.events == {"email_reveal", "linkedin_click"}
    assert plan.params == {
        "email_reveal": frozenset(),
        "linkedin_click": frozenset({"outbound_url", "click_page_url"}),
    }


def test_parser_reads_unusual_but_valid_entries() -> None:
    """Nazwy w całości (camelCase też), dowolny cudzysłów i komentarz za wpisem."""
    source = (
        SAMPLE.replace("'email_reveal',", "'emailReveal', // nowe")
        .replace("  email_reveal: {", "  emailReveal: {")
        .replace(
            "outbound_url: 'Docelowy", 'linkText: "CTA", // nowe\n      outbound_url: \'Docelowy'
        )
    )
    plan = parse_tracking_plan(source)
    assert plan.events == {"emailReveal", "linkedin_click"}
    assert plan.params["linkedin_click"] == {"linkText", "outbound_url", "click_page_url"}


_EMAIL = "    category: 'kontakt',\n    trigger"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("export const EVENTS", "export const OTHER", "nie znaleziono"),
        ("emailReveal: 'email_reveal',", "", "rozjechały"),
        ("linkedinClick: 'linkedin_click'", "linkedinClick: 'email_reveal'", "duplikatami"),
        ("} as const;", "  ...shopEvents,\n} as const;", "nieznana linia w EVENTS"),
        ("'Origin i ścieżka strony.',", "'Origin.', extra: 'x',", "nieznana linia w params"),
        (_EMAIL, f"    params: SHARED,\n{_EMAIL}", "nie umiem przeczytać params"),
        (_EMAIL, f"    ...SHARED,\n{_EMAIL}", "nie umiem przeczytać params"),
        ("    params: {", "    ...SHARED,\n    params: {", "nie umiem przeczytać params"),
    ],
    ids=[
        "no_blocks",
        "catalog_mismatch",
        "duplicate_name",
        "spread_in_events",
        "two_params_in_line",
        "params_from_constant",
        "spread_instead_of_params",
        "spread_next_to_params",
    ],
)
def test_parser_fails_loudly_on_unknown_layout(old: str, new: str, message: str) -> None:
    assert old in SAMPLE, "przypadek nie zmienia atrapy"
    with pytest.raises(TrackingPlanParseError, match=message):
        parse_tracking_plan(SAMPLE.replace(old, new, 1))


def test_drift_lists_every_difference() -> None:
    plan = TrackingPlan(
        events=frozenset({"email_reveal", "linkedin_click", "form_submit"}),
        params={
            "email_reveal": frozenset(),
            "linkedin_click": frozenset({"outbound_url"}),
            "form_submit": frozenset(),
        },
    )
    problems = drift_problems(plan)
    assert any("'form_submit' jest w planie" in p for p in problems)
    assert any("'chat_open' jest w kontrakcie" in p for p in problems)
    assert any(p.startswith("parametry 'linkedin_click'") for p in problems)


def test_plan_in_sync_answers_yes_no_or_unknown(tmp_path: Path) -> None:
    plan = tmp_path / "events.ts"
    assert plan_in_sync(plan) is None
    plan.write_text(SAMPLE, encoding="utf-8")
    assert plan_in_sync(plan) is False
    plan.write_text("export const OTHER = {};", encoding="utf-8")
    assert plan_in_sync(plan) is False


def test_contract_matches_site_tracking_plan() -> None:
    """Nowe zdarzenie na stronie bez modelu w kontrakcie = czerwony build."""
    if not PLAN_PATH.exists():
        # Lokalnie bez repo strony test nie ma czego porównać. W CI brak pliku to błąd
        # konfiguracji (checkout, token) - pominięcie dałoby fałszywie zielony build.
        if os.environ.get("CI"):
            pytest.fail(f"CI bez tracking planu: {PLAN_PATH} nie istnieje")
        pytest.skip(f"brak {PLAN_PATH} - ustaw TRACKING_PLAN_PATH")
    problems = drift_problems(load_tracking_plan(PLAN_PATH))
    assert not problems, "drift kontraktu względem events.ts:\n- " + "\n- ".join(problems)
