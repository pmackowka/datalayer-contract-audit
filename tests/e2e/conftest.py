"""Pomocniki scenariuszy na produkcyjnym pmdata.pl.

Przepływ:

    tests/conftest.py            osłona sieci i podsłuch
    ┌ → gtm_glob                 ◀ TU JESTEŚ: wejście do tests/e2e/conftest.py
    │ → returning_user           zgoda w localStorage przed wejściem
    └ → test_scenarios.py        klika i sprawdza pushe
"""

import json
from collections.abc import Callable

import pytest
from playwright.sync_api import Page

from datalayer_audit.guard import MissingGtmLoaderError, gtm_loader_glob


@pytest.fixture
def gtm_glob() -> str:
    """Prawdziwa ścieżka loadera z GTM_LOADER_GLOB. Brak = porażka, nie pominięcie:
    scenariusz bez blokady GTM wysłałby hity do produkcyjnego GA4."""
    try:
        return gtm_loader_glob()
    except MissingGtmLoaderError as exc:
        pytest.fail(str(exc))


# Klucz i kształt jak w ConsentBanner.astro: {...prefs, ts, v: 1}.
CONSENT_KEY = "consent"


@pytest.fixture
def returning_user(page: Page) -> Callable[..., None]:
    """Symuluje powracającego użytkownika: zapisane zgody w localStorage przed wejściem.

    Init script, a nie page.evaluate po wejściu: BaseLayout czyta zgody synchronicznie
    w <head>, więc wpis musi istnieć, zanim wykona się pierwszy skrypt strony.
    """

    def apply(*, analytics: bool) -> None:
        prefs = {
            "analytics": analytics,
            "ts": "2026-01-01T00:00:00Z",
            "v": 1,
        }
        key, value = json.dumps(CONSENT_KEY), json.dumps(json.dumps(prefs))
        page.add_init_script(
            f"if (localStorage.getItem({key}) === null) localStorage.setItem({key}, {value});"
        )

    return apply
