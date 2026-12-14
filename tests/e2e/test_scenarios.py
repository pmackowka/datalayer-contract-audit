"""Scenariusze E2E na żywej stronie, domyślnie https://pmdata.pl/ (GTM zablokowany przez osłonę).

Przepływ:

    tests/e2e/conftest.py        loader GTM i zgody
    ┌ → wejście na stronę        ◀ TU JESTEŚ: wejście do test_scenarios.py
    │ → kliknięcie               jak użytkownik
    └ → asercje                  kolejność, parametry, blokada GTM
      → checks.py, report.py     kontrakt i werdykt

Wzorzec każdego scenariusza:
1. wejście na stronę (podsłuch i osłona są już zainstalowane przez fixture'y),
2. zapamiętanie liczby pushy przed akcją,
3. kliknięcie,
4. asercja na pushach PO akcji (sekwencja etykiet) + walidacja wszystkich kontraktem.

Czekanie nie jest potrzebne: listenery strony są synchroniczne, a click() wraca po
dispatchu zdarzenia, więc push jest w logu, zanim click() zwróci sterowanie. Wyjątek: żądanie
loadera GTM dochodzi do osłony asynchronicznie (assert_gtm_blocked).
"""

from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from datalayer_audit.capture import DataLayerSpy
from datalayer_audit.checks import assert_contract, kinds
from datalayer_audit.contract import SITE_ORIGIN
from datalayer_audit.guard import NetworkGuard

pytestmark = pytest.mark.e2e

BANNER = "[data-consent]"
# Dwa przyciski data-action="accept" (widok default i settings) - bez zakresu widoku
# Playwright rzuci strict mode violation. Ustalenie audytu, nie błąd strony.
ACCEPT = f"{BANNER} [data-view=default] [data-action=accept]"
REJECT = f"{BANNER} [data-view=default] [data-action=reject]"
CUSTOMIZE = f"{BANNER} [data-view=default] [data-action=customize]"
SAVE = f"{BANNER} [data-view=settings] [data-action=save]"
SETTINGS_ACCEPT = f"{BANNER} [data-view=settings] [data-action=accept]"
LINKEDIN_URL = "https://www.linkedin.com/in/pmackowka/"
GITHUB_URL = "https://github.com/pmackowka"
# click_page_url strony głównej: origin + pathname (clickPageUrl() w events.ts).
HOME_URL = f"{SITE_ORIGIN}/"


def require(condition: bool, message: str) -> None:
    """Warunek o robocie i osłonie, nie o dataLayer: porażka to „not_run”, nie „niezgodny”."""
    if not condition:
        pytest.fail(message)


def open_home(page: Page) -> None:
    # "load" czeka też na skrypty modułowe Astro, które podpinają listenery kliknięć.
    page.goto("/", wait_until="load")


@pytest.fixture
def assert_gtm_blocked(
    request: pytest.FixtureRequest, page: Page, network_guard: NetworkGuard
) -> Callable[[], None]:
    def check() -> None:
        for _ in range(50):
            if any(r.category == "loader GTM" for r in network_guard.requests):
                return
            page.wait_for_timeout(100)
        message = "osłona nie zatrzymała loadera GTM - sprawdź GTM_LOADER_GLOB"
        # Przerywa całą sesję: każdy następny scenariusz ze zgodą wysłałby hity do GA4.
        request.session.shouldfail = message
        pytest.fail(message)

    return check


# --- zgody --------------------------------------------------------------------


def test_no_gtm_before_consent(
    page: Page, datalayer: DataLayerSpy, network_guard: NetworkGuard
) -> None:
    """Wczytanie strony bez decyzji: consent default, GTM nie startuje.

    Wejście na stronę jako nowy użytkownik, bez dotykania banera.
    Sprawdzone: są tylko domyślne zgody, a strona nie próbuje pobrać GTM.
    """
    open_home(page)
    pushes = datalayer.pushes()
    # Loader GTM zapisuje dane w localStorage, a to wymaga zgody (art. 399 PKE) - przed
    # decyzją w dataLayer nie może być gtm.js.
    assert kinds(pushes) == ["gtag:consent:default", "gtag:set:ads_data_redaction"]
    assert not [r for r in network_guard.requests if r.category == "loader GTM"]
    assert_contract(pushes)


@pytest.mark.parametrize(
    ("button", "expected", "analytics"),
    [
        (ACCEPT, ["cookie_consent_update", "cookie_consent_analytics", "gtm.js"], "granted"),
        (REJECT, ["cookie_consent_update"], "denied"),
    ],
    ids=["akceptacja wszystkich", "odrzucenie wszystkich"],
)
def test_banner_decision(
    page: Page,
    datalayer: DataLayerSpy,
    button: str,
    expected: list[str],
    analytics: str,
    assert_gtm_blocked: Callable[[], None],
) -> None:
    """Decyzja w banerze zgód.

    Wejście jako nowy użytkownik i jedno kliknięcie w banerze: akceptacja albo odrzucenie.
    Sprawdzone: zdarzenia zgód we właściwej kolejności, GTM tylko po akceptacji.
    """
    open_home(page)
    expect(page.locator(BANNER)).to_be_visible()
    before = len(datalayer.pushes())

    page.click(button)
    if "gtm.js" in expected:
        assert_gtm_blocked()

    pushes = datalayer.pushes()
    after = pushes[before:]
    # gtm.js PO zdarzeniach zgody: GTM odtwarza kolejkę, więc tagi widzą zgodę od startu.
    assert kinds(after) == ["gtag:consent:update", *expected]
    assert after[0].payload[2]["analytics_storage"] == analytics
    expect(page.locator(BANNER)).to_be_hidden()
    assert_contract(pushes)


def test_custom_settings_analytics_only(
    page: Page, datalayer: DataLayerSpy, assert_gtm_blocked: Callable[[], None]
) -> None:
    """Ustawienia własne: włączona analityka.

    Wejście jako nowy użytkownik, otwarcie ustawień w banerze, włączenie analityki, zapis.
    Sprawdzone: zgoda analityczna trafia do dataLayer przed startem GTM.
    """
    open_home(page)
    before = len(datalayer.pushes())

    page.click(CUSTOMIZE)
    page.click(f"{BANNER} .switch[data-toggle=analytics]")
    page.click(SAVE)
    assert_gtm_blocked()

    pushes = datalayer.pushes()
    after = pushes[before:]
    assert kinds(after) == [
        "gtag:consent:update",
        "cookie_consent_update",
        "cookie_consent_analytics",
        "gtm.js",
    ]
    assert after[0].payload[2]["analytics_storage"] == "granted"
    assert_contract(pushes)


def test_returning_user_replays_consent_before_gtm(
    page: Page,
    datalayer: DataLayerSpy,
    returning_user: Callable[..., None],
    assert_gtm_blocked: Callable[[], None],
) -> None:
    """Powracający użytkownik: zgody odtworzone przed GTM.

    Wejście z zapisaną wcześniej zgodą analityczną, bez kliknięć.
    Sprawdzone: zgody wracają przed startem GTM, a baner się nie pokazuje.
    """
    returning_user(analytics=True)
    open_home(page)
    assert_gtm_blocked()

    pushes = datalayer.pushes()
    assert kinds(pushes) == [
        "gtag:consent:default",
        "gtag:set:ads_data_redaction",
        "gtag:consent:update",
        "cookie_consent_update",
        "cookie_consent_analytics",
        # Zapisane zgody muszą trafić do dataLayer PRZED GTM - inaczej pierwsze tagi
        # odpaliłyby w stanie domyślnym mimo wcześniejszej zgody użytkownika.
        "gtm.js",
    ]
    expect(page.locator(BANNER)).to_be_hidden()
    assert_contract(pushes)


def test_footer_reaccept_does_not_repeat_analytics(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Ponowna akceptacja ze stopki: bez drugiej zgody analitycznej i drugiego GTM.

    Wejście z zapisaną zgodą, otwarcie ustawień ze stopki i ponowna akceptacja.
    Sprawdzone: odsłona nie zostanie policzona dwa razy.
    """
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    # Stopka otwiera baner od razu w widoku ustawień (window.openConsentSettings).
    page.click("[data-open-consent]")
    page.click(SETTINGS_ACCEPT)

    pushes = datalayer.pushes()
    after = pushes[before:]
    # Tag GA4 odpala na cookie_consent_analytics - drugi push to zdublowana odsłona.
    # Drugiego gtm.js nie ma, bo window.gtmLoaded blokuje ponowne wstrzyknięcie loadera.
    assert kinds(after) == ["gtag:consent:update", "cookie_consent_update"]
    assert after[0].payload[2]["analytics_storage"] == "granted"
    expect(page.locator(BANNER)).to_be_hidden()
    assert_contract(pushes)


def test_no_events_without_analytics_consent(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Odmowa zgody: kliknięcia nie trafiają do dataLayer.

    Wejście z zapisaną odmową i kliknięcie odkrycia adresu e-mail.
    Sprawdzone: bez zgody kliknięcie nie zostawia śladu w dataLayer.
    """
    returning_user(analytics=False)
    open_home(page)
    before = len(datalayer.pushes())

    page.click("[data-email-trigger]")

    # pushEvent czeka na zgodę: zdarzenie sprzed zgody GTM odtworzyłby z kolejki po
    # późniejszej akceptacji i wysłał do GA4.
    assert datalayer.pushes()[before:] == []


# --- kontakt ------------------------------------------------------------------
# Poniższe scenariusze startują jako powracający użytkownik ze zgodą analityczną: baner
# jest modalem z backdropem i zasłoniłby przyciski, a bez zgody strona nie pushuje zdarzeń.
# Zgoda wstrzykuje loader GTM, ale osłona i tak go blokuje - do GA4 nic nie trafia.


def test_email_reveal_then_click(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """E-mail: odkrycie adresu, potem kliknięcie.

    Wejście ze zgodą, odkrycie adresu e-mail i kliknięcie w niego (poczta zablokowana).
    Sprawdzone: dwa zdarzenia, a adres e-mail nie trafia do danych.
    """
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    page.click("[data-email-trigger]")
    # Link mailto: powstaje dopiero po odkryciu adresu (createElement w EmailReveal.astro).
    page.click("[data-analytics=email-click]")

    pushes = datalayer.pushes()
    # email_click bez adresu: mailto niesie e-mail, który nie może trafić do GA4.
    assert [p.payload for p in pushes[before:]] == [
        {"event": "email_reveal", "click_page_url": HOME_URL},
        {"event": "email_click", "click_page_url": HOME_URL},
    ]
    require(page.url.startswith(HOME_URL), "kliknięcie mailto: opuściło stronę")
    # target=_blank anulowany przez osłonę - żadna nowa karta nie powstała.
    require(len(page.context.pages) == 1, "kliknięcie otworzyło nową kartę mimo osłony")
    assert_contract(pushes)


def test_linkedin_click_params(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Przejście na LinkedIn (sekcja O mnie).

    Wejście ze zgodą i kliknięcie przycisku LinkedIn (wyjście ze strony zablokowane).
    Sprawdzone: jedno zdarzenie z adresem profilu i stroną kliknięcia.
    """
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    # Jedyny link LinkedIn na stronie: #kontakt i stopka wpisu mają już tylko e-mail.
    # Ten sam selektor co listener strony: zmiana napisu na przycisku nie psuje audytu.
    page.click('#o-mnie a[href*="linkedin.com"]')

    pushes = datalayer.pushes()
    after = pushes[before:]
    assert [p.payload for p in after] == [
        {"event": "linkedin_click", "outbound_url": LINKEDIN_URL, "click_page_url": HOME_URL}
    ]
    # target=_blank anulowany przez osłonę - żadna nowa karta nie powstała.
    require(len(page.context.pages) == 1, "kliknięcie otworzyło nową kartę mimo osłony")
    assert_contract(pushes)


def test_github_click_from_hero(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Przejście na GitHub (przycisk w Hero).

    Wejście ze zgodą i kliknięcie przycisku GitHub na górze strony (wyjście zablokowane).
    Sprawdzone: jedno zdarzenie z adresem profilu i stroną kliknięcia.
    """
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    # Atrybut, na którym wisi listener, zamiast napisu na przycisku: zmiana copy nie psuje audytu.
    page.click(".hero-actions [data-github-profile]")

    pushes = datalayer.pushes()
    assert [p.payload for p in pushes[before:]] == [
        {"event": "github_click", "outbound_url": GITHUB_URL, "click_page_url": HOME_URL}
    ]
    require(len(page.context.pages) == 1, "kliknięcie otworzyło nową kartę mimo osłony")
    assert_contract(pushes)


def test_chat_open_fires_on_every_open(
    page: Page,
    datalayer: DataLayerSpy,
    network_guard: NetworkGuard,
    returning_user: Callable[..., None],
) -> None:
    """Czat: otwarcie dwa razy w jednej wizycie.

    Wejście ze zgodą, otwarcie czatu, zamknięcie i ponowne otwarcie, bez wiadomości.
    Sprawdzone: zdarzenie przy każdym otwarciu, nic przy zamknięciu.
    """
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    page.click("[data-twin-toggle]")
    expect(page.locator("[data-twin-panel]")).to_be_visible()
    page.click("[data-twin-close]")
    page.click("[data-twin-toggle]")

    pushes = datalayer.pushes()
    # Zamknięcie nie wysyła nic; drugie otwarcie w tej samej wizycie - tak (EVENT_CATALOG).
    assert kinds(pushes[before:]) == ["chat_open", "chat_open"]
    # Twarda zasada 2: zero wiadomości do czatu.
    sent = [url for url in network_guard.blocked if "/api/twin" in url]
    require(not sent, "otwarcie czatu próbowało wysłać żądanie do /api/twin")
    assert_contract(pushes)


# --- artykuł -----------------------------------------------------------------

# Odnośniki do wpisów na liście /artykuly/. Tagi (/artykuly/tag/...) to listy, nie wpisy.
ARTICLE_LINKS = """[...new Set([...document.querySelectorAll('main a[href^="/artykuly/"]')]
  .map((a) => a.getAttribute('href'))
  .filter((h) => h !== '/artykuly/' && !h.startsWith('/artykuly/tag/')))]"""


def test_article_footer_cta(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Artykuł: e-mail w stopce wpisu i GitHub w stopce strony.

    Wejście ze zgodą na listę artykułów, otwarcie pierwszego wpisu, odkrycie adresu
    pod wpisem i kliknięcie ikony GitHub w stopce.
    Sprawdzone: oba zdarzenia wskazują stronę tego artykułu.
    """
    returning_user(analytics=True)
    # Najnowszy wpis z listy zamiast zaszytego adresu: usunięcie albo zmiana nazwy
    # konkretnego artykułu nie wywróci scenariusza.
    page.goto("/artykuly/", wait_until="load")
    articles = page.evaluate(ARTICLE_LINKS)
    require(bool(articles), "lista /artykuly/ nie zawiera żadnego wpisu")
    page.goto(articles[0], wait_until="load")
    # Adres wpisu bez query i fragmentu - tak samo jak clickPageUrl() na stronie.
    article_url = page.url
    before = len(datalayer.pushes())

    # Stopka wpisu (PostLayout.astro) ma własną kopię EmailReveal ze strony głównej -
    # ten sam kod zdarzeń, ale inny kontekst, który może się rozjechać niezależnie.
    page.click(".post-foot [data-email-trigger]")
    # Ikona GitHub w stopce strony (Footer.astro) jest na każdej podstronie.
    page.click(".site-footer [data-github-profile]")

    pushes = datalayer.pushes()
    assert [p.payload for p in pushes[before:]] == [
        {"event": "email_reveal", "click_page_url": article_url},
        {"event": "github_click", "outbound_url": GITHUB_URL, "click_page_url": article_url},
    ]
    require(len(page.context.pages) == 1, "kliknięcie otworzyło nową kartę mimo osłony")
    assert_contract(pushes)


# --- nawigacja ----------------------------------------------------------------


def test_mobile_menu_open(
    page: Page, datalayer: DataLayerSpy, returning_user: Callable[..., None]
) -> None:
    """Menu mobilne (390×844).

    Wejście ze zgodą na ekranie wielkości telefonu i kliknięcie przycisku menu.
    Sprawdzone: jedno zdarzenie otwarcia menu.
    """
    # Hamburger jest widoczny tylko poniżej 68.75em, czyli 1100 px (Header.astro).
    page.set_viewport_size({"width": 390, "height": 844})
    returning_user(analytics=True)
    open_home(page)
    before = len(datalayer.pushes())

    # Klasa, po której listener szuka przycisku; aria-label to tekst, który może się zmienić.
    page.click(".site-header .nav-toggle")

    pushes = datalayer.pushes()
    assert kinds(pushes[before:]) == ["mobile_menu_open"]
    assert_contract(pushes)
