"""Mechanika podsłuchu na stronie-atrapie - bez sieci, więc wchodzi do `make check`.

Przepływ:

    strona-atrapa z tego pliku (page.route, domena .test)
    ┌ → serve() i kliknięcia      ◀ TU JESTEŚ: wejście do test_capture.py
    │ → capture.js, guard.py      podsłuch i blokady działają naprawdę
    └ → assert                    co zapisano i co zablokowano
      → make check i CI           bez ruchu na pmdata.pl

Atrapa jest serwowana przez page.route().fulfill(): Playwright odpowiada na żądanie
sam, zanim cokolwiek wyjdzie do sieci. Domena `.test` jest zarezerwowana (RFC 2606),
więc nawet przy błędzie routingu nie trafimy w cudzy serwer.
"""

import pytest
from playwright.sync_api import BrowserContext, Page, Route

from datalayer_audit.capture import DataLayerSpy, HookLostError
from datalayer_audit.checks import assert_contract, contract_errors, kinds
from datalayer_audit.contract import validate_push
from datalayer_audit.guard import NetworkGuard

URL = "https://capture.test/"

# Odwzorowanie <head> z BaseLayout.astro: gtag pushuje `arguments`, snippet GTM pushuje
# gtm.js i doczepia first-party loader GTM. Uproszczenie: strona robi to dopiero po zgodzie
# analitycznej (window.loadGtm), tu od razu - test dotyczy podsłuchu, nie zgód.
HEAD = """
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag() { dataLayer.push(arguments); }
  gtag('consent', 'default', {ad_storage: 'denied', ad_user_data: 'denied',
    ad_personalization: 'denied', analytics_storage: 'denied',
    functionality_storage: 'denied', personalization_storage: 'denied',
    security_storage: 'granted', wait_for_update: 2000});
  gtag('set', 'ads_data_redaction', true);
  dataLayer.push({'gtm.start': new Date().getTime(), event: 'gtm.js'});
</script>
<script async src="https://capture.test/gtm-loader/loader.js"></script>
"""


def serve(page: Page, body: str = "") -> None:
    def handler(route: Route) -> None:
        route.fulfill(content_type="text/html", body=f"<html><head>{HEAD}</head>{body}</html>")

    page.route(URL, handler)
    page.goto(URL)


def test_gtag_arguments_are_normalised_to_arrays(page: Page, datalayer: DataLayerSpy) -> None:
    serve(page)
    payloads = [p.payload for p in datalayer.pushes()]
    # Bez Array.from pierwszy push byłby {"0": "consent", "1": "default", ...}.
    assert payloads[0][:2] == ["consent", "default"]
    assert payloads[1] == ["set", "ads_data_redaction", True]
    for payload in payloads:
        validate_push(payload)


def test_pushes_keep_order_and_timestamps(page: Page, datalayer: DataLayerSpy) -> None:
    serve(page, "<script>dataLayer.push({event: 'email_reveal'}, {event: 'email_click'});</script>")
    pushes = datalayer.pushes()
    # Jeden push z dwoma argumentami = dwa wpisy, w kolejności argumentów.
    assert [p.payload.get("event") for p in pushes[-2:]] == ["email_reveal", "email_click"]
    assert [p.index for p in pushes] == list(range(len(pushes)))
    assert [p.t_ms for p in pushes] == sorted(p.t_ms for p in pushes)


def test_gtm_start_survives_as_int(page: Page, datalayer: DataLayerSpy) -> None:
    # Kontrakt ma strict int; Date.getTime() to number w JS - sprawdzamy, co dociera.
    serve(page)
    pushes = datalayer.pushes()
    gtm_js = next(p.payload for p in pushes if isinstance(p.payload, dict))
    assert type(gtm_js["gtm.start"]) is int


def test_snapshot_is_taken_at_push_time(page: Page, datalayer: DataLayerSpy) -> None:
    serve(page, "<script>const e = {event: 'chat_open'}; dataLayer.push(e); e.extra = 1;</script>")
    assert datalayer.pushes()[-1].payload == {"event": "chat_open"}


def test_functions_are_visible_to_the_contract(page: Page, datalayer: DataLayerSpy) -> None:
    # eventCallback to typowy dodatek GTM; JSON by go zgubił, a kontrakt ma go zobaczyć.
    serve(page, "<script>dataLayer.push({event: 'chat_open', eventCallback() {}});</script>")
    payload = datalayer.pushes()[-1].payload
    assert payload == {"event": "chat_open", "eventCallback": "[function]"}
    with pytest.raises(ValueError, match=r"extra_forbidden|Extra inputs"):
        validate_push(payload)


def test_overwritten_datalayer_is_detected(page: Page, datalayer: DataLayerSpy) -> None:
    serve(page, "<script>window.dataLayer = [];</script>")
    with pytest.raises(HookLostError):
        datalayer.pushes()


def test_non_finite_numbers_are_marked_not_nulled(page: Page, datalayer: DataLayerSpy) -> None:
    # JSON.stringify zamienia NaN na null, a null przechodzi w polach opcjonalnych.
    serve(page, "<script>dataLayer.push({event: 'x', tax: NaN, shipping: Infinity});</script>")
    assert datalayer.pushes()[-1].payload == {"event": "x", "tax": "[nan]", "shipping": "[nan]"}


def test_unserialisable_push_carries_reason(page: Page, datalayer: DataLayerSpy) -> None:
    serve(page, "<script>const e = {event: 'chat_open'}; e.self = e; dataLayer.push(e);</script>")
    assert datalayer.pushes()[-1].payload.startswith("[unserializable] TypeError")


def test_reading_before_goto_is_detected(datalayer: DataLayerSpy) -> None:
    with pytest.raises(HookLostError, match="about:blank"):
        datalayer.pushes()


def test_gtm_loader_is_blocked(page: Page, network_guard: NetworkGuard) -> None:
    serve(page)
    assert network_guard.blocked == ["https://capture.test/gtm-loader/loader.js"]
    # Raport dostaje kategorię i domenę - ścieżka loadera nie wycieka do publicznego CI.
    assert network_guard.labels == ["loader GTM (capture.test)"]


LINKS = """
<a id="same-tab" href="https://www.linkedin.com/in/x">LinkedIn</a>
<a id="new-tab" href="https://www.linkedin.com/in/x" target="_blank">LinkedIn</a>
<a id="mailto" href="mailto:x@example.com" target="_blank">mailto</a>
<a id="github" href="https://github.com/x">GitHub</a>
<script>
  document.addEventListener('click', (e) => {
    if (e.target.closest('a')) dataLayer.push({event: 'chat_open'});
  });
</script>
"""


@pytest.mark.parametrize("link", ["same-tab", "new-tab", "mailto", "github"])
def test_outbound_click_keeps_page_and_push(page: Page, datalayer: DataLayerSpy, link: str) -> None:
    # Listener strony na document odpala push, a nasz na window (później w fazie
    # bubbling) anuluje nawigację. Strona zostaje, podsłuch żyje, push jest w logu.
    serve(page, LINKS)
    page.click(f"#{link}")
    assert page.url == URL
    assert len(page.context.pages) == 1
    assert datalayer.pushes()[-1].payload == {"event": "chat_open"}


@pytest.mark.parametrize(
    "url", ["https://www.linkedin.com/in/x", "https://github.com/x"], ids=["linkedin", "github"]
)
def test_new_tab_navigation_is_aborted(page: Page, network_guard: NetworkGuard, url: str) -> None:
    # Druga linia obrony: target=_blank. preventDefault też to łapie, ale gdyby link
    # otworzono inaczej (window.open), route na kontekście aborta żądanie popupu.
    serve(page, LINKS)
    with page.context.expect_page() as popup_info:
        page.evaluate("url => window.open(url)", url)
    popup_info.value.wait_for_load_state()
    assert network_guard.blocked[-1] == url


def test_twin_api_is_blocked(page: Page, network_guard: NetworkGuard) -> None:
    serve(page)
    page.evaluate("fetch('/api/twin', {method: 'POST'}).catch(() => null)")
    assert network_guard.blocked[-1] == "https://capture.test/api/twin"


def test_second_page_gets_the_same_guard(
    context: BrowserContext, network_guard: NetworkGuard
) -> None:
    second = context.new_page()
    serve(second, LINKS)
    second.click("#same-tab")
    assert second.url == URL
    assert network_guard.blocked == ["https://capture.test/gtm-loader/loader.js"]


def test_contract_errors_are_collected_not_short_circuited(
    page: Page, datalayer: DataLayerSpy
) -> None:
    serve(page, "<script>dataLayer.push({event: 'x'}, {event: 'chat_open', y: 1});</script>")
    errors = contract_errors(datalayer.pushes())
    assert len(errors) == 2
    with pytest.raises(AssertionError, match="niezgodne z kontraktem"):
        assert_contract(datalayer.pushes())
    assert kinds(datalayer.pushes())[-2:] == ["x", "chat_open"]
