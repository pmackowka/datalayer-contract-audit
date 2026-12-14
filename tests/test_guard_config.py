"""Osłona sieci bez przeglądarki: konfiguracja loadera GTM, wzorce blokad i ich podpięcie.

Przepływ:

    wartości i adresy wpisane w tym pliku
    ┌ → przypadek testowy       ◀ TU JESTEŚ: wejście do test_guard_config.py
    │ → guard.py                zmienna środowiskowa, wzorce, blokady
    └ → assert                  błąd, dopasowanie albo etykieta
      → make check i CI         bez przeglądarki i sieci
"""

import re
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import BrowserContext

from datalayer_audit.guard import (
    GITHUB,
    GOOGLE,
    GTM_LOADER_ENV,
    LINKEDIN,
    TWIN_API,
    BlockedRequest,
    MissingGtmLoaderError,
    NetworkGuard,
    gtm_loader_glob,
)


@pytest.mark.parametrize("value", ["  **/loader/**  ", "'**/loader/**'", '"**/loader/**"'])
def test_glob_comes_from_environment(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(GTM_LOADER_ENV, value)
    assert gtm_loader_glob() == "**/loader/**"


@pytest.mark.parametrize("value", [None, "", "   ", "''"])
def test_missing_glob_fails_loudly(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv(GTM_LOADER_ENV, raising=False)
    else:
        monkeypatch.setenv(GTM_LOADER_ENV, value)
    with pytest.raises(MissingGtmLoaderError, match=GTM_LOADER_ENV):
        gtm_loader_glob()


def test_label_hides_path_and_query() -> None:
    blocked = BlockedRequest("loader GTM", "https://example.test/secret-path/x.js?id=abc")
    assert blocked.label == "loader GTM (example.test)"


@pytest.mark.parametrize(
    ("pattern", "url"),
    [
        (GOOGLE, "https://www.google-analytics.com/g/collect"),
        (GOOGLE, "https://region1.google-analytics.com/g/collect"),
        (GOOGLE, "https://analytics.google.com/g/collect"),
        (GOOGLE, "https://www.googletagmanager.com/gtm.js"),
        (LINKEDIN, "https://www.linkedin.com/in/x"),
        (GITHUB, "https://github.com/x"),
    ],
)
def test_pattern_matches_blocked_host(pattern: re.Pattern[str], url: str) -> None:
    assert pattern.match(url)


@pytest.mark.parametrize(
    ("pattern", "url"),
    [
        (GOOGLE, "https://fonts.googleapis.com/css"),
        (GOOGLE, "https://google-analytics.com.evil.example/"),
        (GOOGLE, "https://pmdata.pl/?u=https://google-analytics.com/"),
        (LINKEDIN, "https://evil-linkedin.com/"),
        (GITHUB, "https://github.com.evil.example/"),
    ],
)
def test_pattern_ignores_other_hosts(pattern: re.Pattern[str], url: str) -> None:
    assert not pattern.match(url)


def test_install_wires_every_block() -> None:
    context = MagicMock(spec=BrowserContext)
    NetworkGuard(gtm_glob="**/loader/**").install(context)
    routed = [call.args[0] for call in context.route.call_args_list]
    assert routed == ["**/loader/**", GOOGLE, LINKEDIN, GITHUB, TWIN_API]
