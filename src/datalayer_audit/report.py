"""Raport audytu: jeden model danych (JSON) i dwa widoki (Markdown, HTML).

Przepływ:

    tests/conftest.py            wyniki scenariuszy i pushe
    ┌ → ScenarioResult           ◀ TU JESTEŚ: wejście do report.py
    │ → AuditReport              problemy i werdykt
    └ → write_report()           JSON, Markdown, HTML
      → ci.yml                   artefakt i GitHub Pages

Zasada: liczby liczy wyłącznie AuditReport. Widoki je tylko formatują. Gdyby szablon
HTML sam sumował pushe, a Markdown robił to inaczej, dwa raporty z tego samego
przebiegu mogłyby pokazać różne wyniki - klasyczny rozjazd dashboardu z modelem.
"""

from collections.abc import Sequence
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, NamedTuple
from zoneinfo import ZoneInfo

from jinja2 import Environment, select_autoescape
from pydantic import BaseModel, ValidationError, computed_field

from datalayer_audit.capture import CapturedPush
from datalayer_audit.contract import TRACKING_PLAN_EVENTS, push_kind, validate_push

Outcome = Literal["passed", "failed", "not_run", "skipped"]
Severity = Literal["critical", "warning"]
Status = Literal["ok", "invalid", "missing", "unexpected", "unchecked"]


class EventSpec(NamedTuple):
    label: str
    owner: str
    severity: Severity


# Kolejność = kolejność wierszy w raporcie. critical: zgody (prawo) i główne konwersje.
EVENT_SPECS: dict[str, EventSpec] = {
    "cookie_consent_update": EventSpec("Decyzja o zgodach (każda)", "frontend: zgody", "critical"),
    # „udzielona”, a nie „tylko”: zdarzenie leci przy każdej decyzji zawierającej tę zgodę.
    "cookie_consent_analytics": EventSpec(
        "Zgoda analityczna udzielona (w dowolnej decyzji)", "frontend: zgody", "critical"
    ),
    "email_reveal": EventSpec("Odkrycie adresu e-mail", "frontend: kontakt", "warning"),
    "email_click": EventSpec("Kliknięcie w adres e-mail", "frontend: kontakt", "critical"),
    "linkedin_click": EventSpec("Przejście na LinkedIn", "frontend: kontakt", "critical"),
    "chat_open": EventSpec("Otwarcie czatu z bliźniakiem AI", "frontend: kontakt", "warning"),
    "mobile_menu_open": EventSpec("Otwarcie menu mobilnego", "frontend: nawigacja", "warning"),
    "github_click": EventSpec("Przejście na GitHub", "frontend: nawigacja", "warning"),
}
assert set(EVENT_SPECS) == TRACKING_PLAN_EVENTS, "rejestr zdarzeń rozjechał się z planem"
_UNPLANNED = EventSpec("Spoza planu", "frontend", "warning")

STATUS_LABELS: dict[Status, str] = {
    "ok": "zgodne",
    "invalid": "błąd kontraktu",
    "missing": "nie odpalone",
    "unexpected": "spoza planu",
    "unchecked": "nie sprawdzone",
}
OUTCOME_LABELS = {
    "passed": "zielony",
    "failed": "dataLayer niezgodny",
    "not_run": "scenariusz się nie wykonał",
    "skipped": "pominięty",
}
SEVERITY_LABELS: dict[Severity, str] = {"critical": "krytyczne", "warning": "ostrzeżenie"}
DocsState = Literal["ok", "bad", "incomplete"]
DOCS_STATES: dict[bool | None, DocsState] = {True: "ok", False: "bad", None: "incomplete"}
DOCS_LABELS: dict[DocsState, str] = {
    "ok": "Zgodne",
    "bad": "Niezgodne",
    "incomplete": "Nie sprawdzono",
}
DOCS_MEANINGS: dict[DocsState, str] = {
    "ok": "Zdarzenia i parametry z events.ts są takie same jak w kontrakcie, "
    "więc audyt sprawdza aktualny plan.",
    "bad": "Plan strony i kontrakt mają inne zdarzenia lub parametry, "
    "więc audyt może coś przeoczyć: trzeba zaktualizować kontrakt.",
    "incomplete": "Zabrakło pliku events.ts, więc nie wiadomo, czy kontrakt jest aktualny.",
}
SITE_MEANINGS: dict[Literal["ok", "bad", "incomplete"], str] = {
    "ok": "Robot przeklikał stronę i do dataLayer trafiło to, czego wymaga kontrakt, "
    "więc GTM dostaje poprawne dane.",
    "bad": "Strona wysłała coś innego niż wymaga kontrakt albo czegoś nie wysłała: "
    "lista problemów mówi co i kto to naprawia.",
    "incomplete": "Część scenariuszy utknęła, więc o części zdarzeń nic nie wiadomo: "
    "najpierw trzeba naprawić scenariusz.",
}


def classify_failure(error: BaseException) -> Literal["failed", "not_run"]:
    """`failed` = dane w dataLayer inne niż w planie. `not_run` = scenariusz utknął wcześniej
    (lokator, timeout, konfiguracja) i o dataLayer nic nie wiadomo."""
    if isinstance(error, AssertionError) and not str(error).startswith(("Locator ", "Page ")):
        return "failed"
    return "not_run"


class PushRecord(BaseModel):
    index: int
    t_ms: float
    kind: str | None
    payload: Any
    contract_error: str | None

    @classmethod
    def from_captured(cls, push: CapturedPush) -> "PushRecord":
        try:
            validate_push(push.payload)
            error = None
        except ValidationError as exc:
            # Bez nagłówka i linków do dokumentacji - w raporcie liczy się sam powód.
            error = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        return cls(
            index=push.index,
            t_ms=push.t_ms,
            kind=push_kind(push.payload),
            payload=push.payload,
            contract_error=error,
        )


class ScenarioResult(BaseModel):
    node_id: str
    title: str
    steps: str = ""
    outcome: Outcome
    failure: str | None = None
    duration_s: float
    pushes: list[PushRecord]
    # Kategorie z domeną (np. "loader GTM (pmdata.pl)"), nigdy pełne URL-e - raport jest publiczny.
    blocked_requests: list[str]

    @property
    def has_problem(self) -> bool:
        return self.outcome != "passed" or any(p.contract_error for p in self.pushes)


class EventSummary(BaseModel):
    event: str
    label: str
    owner: str
    severity: Severity
    in_plan: bool
    fired: int = 0
    valid: int = 0
    scenarios: list[str] = []
    errors: list[str] = []
    checked: bool = True

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> Status:
        if not self.in_plan:
            return "unexpected"
        if self.fired == 0:
            return "missing" if self.checked else "unchecked"
        return "ok" if self.valid == self.fired else "invalid"


class Problem(BaseModel):
    severity: Severity
    owner: str
    subject: str
    what: str
    detail: str


class Metric(BaseModel):
    key: str
    label: str
    hint: str
    numerator: int
    denominator: int
    if_full: str
    if_not: str

    @property
    def meaning(self) -> str:
        full = self.denominator > 0 and self.numerator == self.denominator
        return self.if_full if full else self.if_not

    @computed_field  # type: ignore[prop-decorator]
    @property
    def percent(self) -> float:
        # Pusty mianownik to brak danych, nie 100%: zero scenariuszy nie jest sukcesem.
        if self.denominator == 0:
            return 0.0
        return round(100 * self.numerator / self.denominator, 1)

    @property
    def percent_label(self) -> str:
        """Polski zapis dla czytelnika raportu: 87,5% zamiast 87.5%. Poza JSON-em -
        maszyna dostaje liczbę, człowiek tekst."""
        return f"{self.percent:g}".replace(".", ",") + "%"


class AuditReport(BaseModel):
    """Wynik jednego przebiegu. computed_field trafia do JSON-a, więc konsument
    (CI, przyszły dashboard) nie musi powtarzać logiki liczenia."""

    generated_at: datetime
    base_url: str
    scenarios: list[ScenarioResult]
    plan_in_sync: bool | None = None

    @property
    def docs_state(self) -> DocsState:
        return DOCS_STATES[self.plan_in_sync]

    @property
    def docs_label(self) -> str:
        return DOCS_LABELS[self.docs_state]

    @property
    def docs_meaning(self) -> str:
        return DOCS_MEANINGS[self.docs_state]

    @property
    def site_meaning(self) -> str:
        return SITE_MEANINGS[self.verdict]

    @property
    def generated_at_label(self) -> str:
        """Czas dla czytelnika: polski (z uwzględnieniem czasu letniego) + UTC.

        JSON trzyma sam UTC - jednoznaczny dla maszyny. Człowiek porównujący raport
        z GitHubem (który pokazuje czas lokalny przeglądarki) potrzebuje obu.
        """
        local = self.generated_at.astimezone(ZoneInfo("Europe/Warsaw"))
        return f"{local:%Y-%m-%d %H:%M} czasu polskiego ({self.generated_at:%H:%M} UTC)"

    def _all_pushes(self) -> list[tuple[ScenarioResult, PushRecord]]:
        return [(s, p) for s in self.scenarios for p in s.pushes]

    def _incomplete(self) -> bool:
        return not self.scenarios or any(
            s.outcome in ("not_run", "skipped") for s in self.scenarios
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def events(self) -> list[EventSummary]:
        rows: dict[str, EventSummary] = {
            name: EventSummary(event=name, in_plan=True, **spec._asdict())
            for name, spec in EVENT_SPECS.items()
        }
        for scenario, push in self._all_pushes():
            name = push.kind or "(nierozpoznany kształt)"
            # Komendy gtag i gtm.js są infrastrukturą, nie zdarzeniami planu - liczymy
            # je w zgodności z kontraktem, ale nie w tabeli zdarzeń.
            if _is_technical(name):
                continue
            row = rows.setdefault(
                name, EventSummary(event=name, in_plan=False, **_UNPLANNED._asdict())
            )
            row.fired += 1
            row.valid += push.contract_error is None
            if scenario.title not in row.scenarios:
                row.scenarios.append(scenario.title)
            if push.contract_error and push.contract_error not in row.errors:
                row.errors.append(push.contract_error)
        if self._incomplete():
            for row in rows.values():
                row.checked = row.fired > 0
        return list(rows.values())

    def _event_detail(self, event: EventSummary) -> str:
        """Błędy kontraktu i scenariusze, w których zdarzenie przyszło zepsute."""
        titles = [
            s.title
            for s in self.scenarios
            if any(p.kind == event.event and p.contract_error for p in s.pushes)
        ]
        where = f" (scenariusz: {', '.join(titles)})" if titles else ""
        return "; ".join(event.errors) + where

    @computed_field  # type: ignore[prop-decorator]
    @property
    def problems(self) -> list[Problem]:
        """Wszystko, co wymaga reakcji, krytyczne na górze."""
        found = [
            Problem(
                severity=e.severity,
                owner=e.owner,
                subject=e.event,
                what=STATUS_LABELS[e.status],
                detail=self._event_detail(e),
            )
            for e in self.events
            if e.status not in ("ok", "unchecked")
        ]
        technical: dict[str, dict[str, None]] = {}
        for _, push in self._all_pushes():
            if push.contract_error and push.kind and _is_technical(push.kind):
                technical.setdefault(push.kind, {})[push.contract_error] = None
        found += [
            Problem(
                severity="critical",
                owner="frontend: zgody",
                subject=kind,
                what=STATUS_LABELS["invalid"],
                detail="; ".join(errors),
            )
            for kind, errors in technical.items()
        ]
        found += [
            Problem(
                severity="critical" if s.outcome == "failed" else "warning",
                owner="frontend" if s.outcome == "failed" else "analityka (audyt)",
                subject=s.title,
                what=OUTCOME_LABELS[s.outcome],
                detail=(s.failure or "")
                .partition("\n")[0]
                .removeprefix("playwright._impl._errors.")[:200],
            )
            for s in self.scenarios
            if s.outcome != "passed"
            and not (s.outcome == "failed" and any(p.contract_error for p in s.pushes))
        ]
        if self.plan_in_sync is False:
            found.append(
                Problem(
                    severity="warning",
                    owner="analityka (audyt)",
                    subject="events.ts",
                    what="kontrakt niezgodny z dokumentacją",
                    detail="",
                )
            )
        return sorted(found, key=lambda p: p.severity != "critical")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def metrics(self) -> list[Metric]:
        plan_rows = [e for e in self.events if e.in_plan]
        pushes = [p for _, p in self._all_pushes()]
        return [
            Metric(
                key="plan_coverage",
                label="Pokrycie planu",
                hint="zdarzenia z planu odpalone poprawnie co najmniej raz",
                if_full="Żadnego zdarzenia z planu nie brakuje.",
                if_not="Któreś zdarzenie nie przyszło, przyszło z błędem albo go nie "
                "sprawdzono: w GA4 grozi dziura w danych.",
                numerator=sum(e.status == "ok" for e in plan_rows),
                denominator=len(plan_rows),
            ),
            Metric(
                key="contract",
                label="Zgodność z kontraktem",
                hint="pushe przechodzące walidację, łącznie z komendami gtag",
                if_full="Każdy wpis w dataLayer ma dozwolone pola, typy i wartości.",
                if_not="Część wpisów ma złe pola albo wartości, więc GTM dostaje błędne dane.",
                numerator=sum(p.contract_error is None for p in pushes),
                denominator=len(pushes),
            ),
            Metric(
                key="scenarios",
                label="Scenariusze zielone",
                hint="scenariusze, w których kolejność i parametry są zgodne z planem",
                if_full="Każda ścieżka użytkownika dała oczekiwane zdarzenia we "
                "właściwej kolejności.",
                if_not="Któraś ścieżka działa inaczej niż powinna albo robot na niej utknął.",
                numerator=sum(s.outcome == "passed" for s in self.scenarios),
                denominator=len(self.scenarios),
            ),
        ]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def verdict(self) -> Literal["ok", "bad", "incomplete"]:
        """„Niezgodny” tylko, gdy dowodzą tego dane; scenariusz, który utknął, to „niepełny”."""
        bad_data = (
            any(p.contract_error for _, p in self._all_pushes())
            or any(s.outcome == "failed" for s in self.scenarios)
            or any(e.status in ("missing", "unexpected") for e in self.events)
        )
        if bad_data:
            return "bad"
        return "incomplete" if self._incomplete() else "ok"


def _is_technical(kind: str) -> bool:
    """Komendy gtag i gtm.js: infrastruktura, nie zdarzenia planu."""
    return kind.startswith("gtag:") or kind == "gtm.js"


def push_records(pushes: Sequence[CapturedPush]) -> list[PushRecord]:
    return [PushRecord.from_captured(p) for p in pushes]


# Wszystkie teksty widoczne dla czytelnika w JEDNYM miejscu. Oba szablony (HTML i MD)
# czytają ten słownik, więc nie mogą się rozjechać w nazwach sekcji ani kolumn.
TEXT: dict[str, str] = {
    "title": "Audyt dataLayer",
    "verdict_ok": "Zgodne",
    "verdict_bad": "Niezgodne",
    "verdict_incomplete": "Audyt niepełny",
    "docs_check": "Dokumentacja (events.ts) ↔ kontrakt",
    "site_check": "Strona ↔ kontrakt",
    "problems": "Problemy",
    "no_problems": "Brak problemów",
    "no_problems_hint": "Gdyby coś się nie zgadzało, byłaby tu lista z wagą i tym, kto naprawia.",
    "col_severity": "Waga",
    "col_owner": "Kto naprawia",
    "col_subject": "Czego dotyczy",
    "col_what": "Problem",
    "col_detail": "Szczegóły",
    "metrics": "Wskaźniki",
    "events": "Zdarzenia z planu",
    "scenarios": "Scenariusze",
    "col_event": "Zdarzenie",
    "col_label": "Opis",
    "col_fired": "Odpalone",
    "col_valid": "Zgodne",
    "col_status": "Status",
    "pushes": "pushy",
    "steps": "Co zrobił robot",
    "captured": "Co trafiło do dataLayer",
    "blocked": "Zablokowane żądania (GTM nie załadowany, więc nic nie trafia do GA4)",
}

# autoescape: payload pochodzi ze strony. `outbound_url` z <script> w środku bez escapowania
# wykonałby się w przeglądarce czytającej raport. Jinja escapuje każde {{ }} domyślnie.
_ENV = Environment(autoescape=select_autoescape(default=True), trim_blocks=True, lstrip_blocks=True)
_HTML = _ENV.from_string(
    files("datalayer_audit").joinpath("report.html.j2").read_text(encoding="utf-8")
)
# Markdown bez autoescape: encje HTML (&lt;) w blokach kodu wyświetliłyby się dosłownie.
# Bezpieczeństwo zapewnia renderer - GitHub sanityzuje HTML w Markdownie.
_MD_ENV = Environment(autoescape=False, trim_blocks=True, lstrip_blocks=True)
_MD_ENV.filters["cell"] = lambda text: " ".join(str(text).split()).replace("|", "\\|")
_MD = _MD_ENV.from_string(
    files("datalayer_audit").joinpath("report.md.j2").read_text(encoding="utf-8")
)


def _context(report: AuditReport) -> dict[str, Any]:
    return {
        "r": report,
        "t": TEXT,
        "status_labels": STATUS_LABELS,
        "outcome_labels": OUTCOME_LABELS,
        "severity_labels": SEVERITY_LABELS,
    }


def render_html(report: AuditReport) -> str:
    return _HTML.render(_context(report))


def render_markdown(report: AuditReport) -> str:
    """Ta sama treść i kolejność sekcji co HTML. Istnieje, bo podsumowanie joba w GitHub
    Actions przyjmuje wyłącznie Markdown, a MD da się wkleić do issue albo notatki."""
    return _MD.render(_context(report)).rstrip() + "\n"


KEEP_REPORTS = 3


def write_report(report: AuditReport, out_dir: Path) -> list[Path]:
    """Zapisuje JSON (źródło) i oba widoki. Zwraca ścieżki w kolejności: json, md, html.

    W katalogu zostają raporty z KEEP_REPORTS ostatnich przebiegów, starsze są kasowane.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    # Data z godziną: dwa przebiegi tego samego dnia nie nadpisują się nawzajem.
    stem = f"audit-{report.generated_at:%Y-%m-%d-%H%M%S}"
    paths = [out_dir / f"{stem}.{ext}" for ext in ("json", "md", "html")]
    paths[0].write_text(report.model_dump_json(indent=2), encoding="utf-8")
    paths[1].write_text(render_markdown(report), encoding="utf-8")
    paths[2].write_text(render_html(report), encoding="utf-8")
    for old in sorted(out_dir.glob("audit-*.html"))[:-KEEP_REPORTS]:
        for ext in ("json", "md", "html"):
            old.with_suffix(f".{ext}").unlink(missing_ok=True)
    return paths
