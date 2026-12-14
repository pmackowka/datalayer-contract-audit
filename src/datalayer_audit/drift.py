"""Drift: porównanie kontraktu z tracking planem strony (`src/data/events.ts`).

Przepływ:

    events.ts strony             tracking plan
    ┌ → parse_tracking_plan()    ◀ TU JESTEŚ: wejście do drift.py
    │ → TrackingPlan             nazwy zdarzeń i ich parametry
    └ → drift_problems()         różnice względem contract.py
      → test_drift.py            czerwony build przy różnicy

events.ts to TypeScript, a nie JSON, więc czytamy go regexami. To kruche z założenia -
dlatego parser sprawdza sam siebie: każda linia EVENTS i params musi być znanym wpisem,
a nazwy z EVENTS muszą się zgadzać z kluczami EVENT_CATALOG. Czego nie umie przeczytać,
to TrackingPlanParseError, a nie cichy brak, który dałby fałszywie zielony test.

Alternatywa - uruchomienie Node i import modułu - dałaby pewny wynik, ale dokłada
drugi runtime do CI tylko po to, żeby przeczytać osiem stringów.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from datalayer_audit.contract import TRACKING_PLAN_EVENTS, event_params

_EVENTS_BLOCK = re.compile(r"export const EVENTS = \{(?P<body>.*?)\} as const;", re.DOTALL)
# Wartość w dowolnym cudzysłowie; `.*` połknęłoby drugi wpis z tej samej linii.
_STRING = r"""(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`(?:[^`\\]|\\.)*`)"""
_TAIL = r",?(?:\s*//.*)?"
# camelCaseKey: 'nazwa_zdarzenia' - nazwę bierzemy w całości, ocenia ją drift_problems().
_EVENT_ENTRY = re.compile(rf"\w+:\s*'(?P<name>[^']+)'{_TAIL}")
_CATALOG_BLOCK = re.compile(r"export const EVENT_CATALOG[^=]*=\s*\{(?P<body>.*?)\n\};", re.DOTALL)
# Wpis katalogu zaczyna się od nazwy zdarzenia na wcięciu 2 spacji: `  email_reveal: {`.
_CATALOG_ENTRY = re.compile(r"^  '?(?P<name>[^\s':/]+)'?: \{$", re.MULTILINE)
_PARAMS_BLOCK = re.compile(r"^\s*params: \{(?P<body>.*?)^\s*\},?$", re.DOTALL | re.MULTILINE)
_PARAM_ENTRY = re.compile(rf"'?(?P<name>[\w-]+)'?:\s*{_STRING}{_TAIL}")
# `params` albo spread w treści wpisu katalogu - coś, co może nieść parametry.
_PARAMS_HINT = re.compile(r"^\s*(?:params\b|\.\.\.)", re.MULTILINE)
_SPREAD = re.compile(r"^\s*\.\.\.", re.MULTILINE)


class TrackingPlanParseError(ValueError):
    """Układ events.ts zmienił się tak, że parser nie umie go już wiarygodnie przeczytać."""


@dataclass(frozen=True)
class TrackingPlan:
    events: frozenset[str]
    params: dict[str, frozenset[str]]


def _names(body: str, entry: re.Pattern[str], block: str) -> list[str]:
    """Nazwy z bloku. Linia inna niż wpis albo komentarz to błąd, a nie pominięcie."""
    names = []
    for line in map(str.strip, body.splitlines()):
        if not line or line.startswith("//"):
            continue
        match = entry.fullmatch(line)
        if not match:
            raise TrackingPlanParseError(f"nieznana linia w {block}: {line!r}")
        names.append(match["name"])
    return names


def parse_tracking_plan(source: str) -> TrackingPlan:
    events_match = _EVENTS_BLOCK.search(source)
    catalog_match = _CATALOG_BLOCK.search(source)
    if not events_match or not catalog_match:
        raise TrackingPlanParseError("nie znaleziono bloku EVENTS albo EVENT_CATALOG")

    events = _names(events_match["body"], _EVENT_ENTRY, "EVENTS")
    if not events or len(events) != len(set(events)):
        raise TrackingPlanParseError(f"EVENTS puste albo z duplikatami: {events}")

    body = catalog_match["body"]
    starts = list(_CATALOG_ENTRY.finditer(body))
    params: dict[str, frozenset[str]] = {}
    for i, entry in enumerate(starts):
        # Wpis kończy się tam, gdzie zaczyna się następny - prościej niż liczyć klamry.
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        params_match = _PARAMS_BLOCK.search(body, entry.end(), end)
        segment = body[entry.end() : end]
        unread = _SPREAD if params_match else _PARAMS_HINT
        if unread.search(segment):
            raise TrackingPlanParseError(f"nie umiem przeczytać params zdarzenia {entry['name']}")
        keys = _names(params_match["body"], _PARAM_ENTRY, "params") if params_match else []
        params[entry["name"]] = frozenset(keys)

    if set(params) != set(events):
        raise TrackingPlanParseError(
            f"EVENTS i EVENT_CATALOG się rozjechały: EVENTS={sorted(events)}, "
            f"EVENT_CATALOG={sorted(params)}"
        )
    return TrackingPlan(events=frozenset(events), params=params)


def drift_problems(plan: TrackingPlan) -> list[str]:
    """Różnice plan ↔ kontrakt jako zdania do komunikatu testu. Pusta lista = brak driftu."""
    problems = [
        f"zdarzenie '{name}' jest w planie strony, a kontrakt go nie zna - dodaj model"
        for name in sorted(plan.events - TRACKING_PLAN_EVENTS)
    ]
    problems += [
        f"zdarzenie '{name}' jest w kontrakcie, a strona go już nie ma - usuń model"
        for name in sorted(TRACKING_PLAN_EVENTS - plan.events)
    ]
    for name in sorted(plan.events & TRACKING_PLAN_EVENTS):
        expected, actual = plan.params[name], event_params(name)
        if expected != actual:
            problems.append(
                f"parametry '{name}': plan {sorted(expected)}, kontrakt {sorted(actual)}"
            )
    return problems


def load_tracking_plan(path: Path) -> TrackingPlan:
    return parse_tracking_plan(path.read_text(encoding="utf-8"))


def tracking_plan_path() -> Path:
    """TRACKING_PLAN_PATH (CI) albo repo strony leżące obok tego repo."""
    default = Path(__file__).parents[3] / "personal-page/src/data/events.ts"
    return Path(os.environ.get("TRACKING_PLAN_PATH") or default).resolve()


def plan_in_sync(path: Path) -> bool | None:
    """None = nie ma czego porównać. Plan, którego parser nie umie przeczytać, to False."""
    if not path.is_file():
        return None
    try:
        return not drift_problems(load_tracking_plan(path))
    except TrackingPlanParseError:
        return False
