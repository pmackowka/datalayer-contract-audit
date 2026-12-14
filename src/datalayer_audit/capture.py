"""Przechwytywanie pushy dataLayer z przeglądarki sterowanej przez Playwright.

Przepływ:

    tests/conftest.py             tworzy DataLayerSpy(page)
    ┌ → wstrzyknięcie capture.js  ◀ TU JESTEŚ: wejście do capture.py
    │ → pushes()                  odczytuje log i sprawdza podsłuch
    └ → lista CapturedPush        numer, czas, treść
      → checks.py, report.py      walidacja przez contract.py
"""

from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from playwright.sync_api import Page

# Skrypt leży obok jako plik .js, a nie string w Pythonie: edytor podświetla składnię,
# a uv_build pakuje go razem z modułem.
INIT_SCRIPT = files("datalayer_audit").joinpath("capture.js").read_text(encoding="utf-8")


class HookLostError(RuntimeError):
    """Podsłuch nie działa: strona podmieniła window.dataLayer albo nie było jeszcze goto()."""


@dataclass(frozen=True)
class CapturedPush:
    """Jeden push w kolejności wysłania. `t_ms` liczone od startu dokumentu."""

    index: int
    t_ms: float
    payload: Any


class DataLayerSpy:
    """Podsłuch dataLayer jednej strony. Instaluj PRZED page.goto()."""

    def __init__(self, page: Page) -> None:
        self._page = page
        # add_init_script działa na każdy kolejny dokument tej strony, także po nawigacji.
        # Każda nawigacja zaczyna więc log od zera - to log jednego dokumentu.
        page.add_init_script(INIT_SCRIPT)

    def pushes(self) -> list[CapturedPush]:
        state = self._page.evaluate("window.__dataLayerAudit?.read()")
        if not state or not state["hooked"]:
            raise HookLostError(
                f"podsłuch dataLayer nie działa na {self._page.url}: pushes() przed goto() "
                "albo strona nadpisała window.dataLayer"
            )
        return [
            CapturedPush(index=i, t_ms=entry["t"], payload=entry["payload"])
            for i, entry in enumerate(state["log"])
        ]
