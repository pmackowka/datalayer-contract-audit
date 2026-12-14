"""Testy kontraktu bez przeglądarki: test pozytywny i negatywny na każdą regułę.

Przepływ:

    pushe przepisane ręcznie z kodu strony
    ┌ → przykład dobry i zepsuty   ◀ TU JESTEŚ: wejście do test_contract.py
    │ → validate_push()            woła contract.py
    └ → assert                     model albo oczekiwany typ błędu
      → make check i CI            zielone albo czerwone

Payloady pozytywne są przepisane 1:1 z BaseLayout.astro i komponentów strony. Jeśli
kontrakt odrzuci któryś z nich, to kontrakt rozjechał się z implementacją.
Negatywne sprawdzają `type` błędu pydantic, a nie treść komunikatu - typ jest stabilny,
tekst bywa zmieniany między wersjami biblioteki.
"""

from typing import Any, get_args

import pytest
from pydantic import BaseModel, ValidationError

from datalayer_audit.contract import (
    CAPTURE_MARKERS,
    TRACKING_PLAN_EVENTS,
    ConsentDefaultParams,
    ConsentUpdateParams,
    DataLayerPush,
    GithubClick,
    GtmJs,
    LinkedinClick,
    validate_push,
)

# Dokładnie to, co pushuje gtag('consent', 'default', ...) w BaseLayout.astro.
CONSENT_DEFAULT: dict[str, Any] = {
    "ad_storage": "denied",
    "ad_user_data": "denied",
    "ad_personalization": "denied",
    "analytics_storage": "denied",
    "functionality_storage": "denied",
    "personalization_storage": "denied",
    "security_storage": "granted",
    "wait_for_update": 2000,
}


def consent_update(*, analytics: bool) -> dict[str, str]:
    """Odtworzenie window.applyConsent(prefs) z BaseLayout.astro."""
    return {
        "analytics_storage": "granted" if analytics else "denied",
        "ad_storage": "denied",
        "ad_user_data": "denied",
        "ad_personalization": "denied",
        "functionality_storage": "granted",
        "personalization_storage": "granted",
        "security_storage": "granted",
    }


PAGE = "https://pmdata.pl/artykuly/jakis-wpis/"

LINKEDIN: dict[str, str] = {
    "event": "linkedin_click",
    "outbound_url": "https://www.linkedin.com/in/pmackowka/",
    "click_page_url": PAGE,
}
GITHUB: dict[str, str] = {
    "event": "github_click",
    "outbound_url": "https://github.com/pmackowka",
    "click_page_url": PAGE,
}
# Pushe z parametrami; reszta zdarzeń planu niesie tylko click_page_url albo nic (zgody).
PAYLOADS: dict[str, dict[str, str]] = {"linkedin_click": LINKEDIN, "github_click": GITHUB}
CONSENT_EVENTS = {"cookie_consent_update", "cookie_consent_analytics"}


def plan_payload(name: str) -> dict[str, str]:
    """Poprawny push zdarzenia planu - tak, jak wysyła go strona."""
    if name in PAYLOADS:
        return PAYLOADS[name]
    if name in CONSENT_EVENTS:
        return {"event": name}
    return {"event": name, "click_page_url": PAGE}


def error_types(raw: object) -> list[str]:
    """Typy wszystkich błędów walidacji - asercje nie zależą od treści komunikatu."""
    with pytest.raises(ValidationError) as exc:
        validate_push(raw)
    return [e["type"] for e in exc.value.errors()]


# --- spójność kontraktu z tracking planem -----------------------------------


@pytest.mark.parametrize("name", sorted(TRACKING_PLAN_EVENTS))
def test_every_tracking_plan_event_has_a_variant(name: str) -> None:
    # Zdarzenie z planu bez wariantu w unii dałoby union_tag_invalid na poprawnym pushu.
    result = validate_push(plan_payload(name))
    assert isinstance(result, BaseModel)
    assert result.model_dump()["event"] == name


def test_union_has_no_variant_outside_tracking_plan() -> None:
    # Odwrotny kierunek: model dodany tylko do unii ominąłby raport i test driftu.
    union, _discriminator = get_args(DataLayerPush)
    tags = {get_args(variant)[1].tag for variant in get_args(union)}
    technical = {
        "gtm.js",
        "gtag:consent:default",
        "gtag:consent:update",
        "gtag:set:ads_data_redaction",
    }
    assert tags == TRACKING_PLAN_EVENTS | technical


# --- rozpoznanie kształtu (dyskryminator) -----------------------------------


def test_unknown_event_is_rejected() -> None:
    # Literówka w nazwie zdarzenia to najczęstszy błąd trackingu.
    assert error_types({"event": "email_revealed"}) == ["union_tag_invalid"]


@pytest.mark.parametrize(
    "raw",
    [
        {"click_page_url": PAGE},  # obiekt bez pola event
        {"event": 42},  # event nie jest stringiem
        ["consent"],  # komenda gtag za krótka, by ją rozpoznać
        [1, "default"],  # komenda gtag z nie-stringiem na pozycji 0
        "email_reveal",  # goły string zamiast obiektu
    ],
)
def test_unrecognised_shape_is_rejected(raw: object) -> None:
    assert error_types(raw) == ["union_tag_not_found"]


# --- zgody i click_page_url -------------------------------------------------


def test_extra_param_is_rejected() -> None:
    # extra="forbid": parametr spoza planu wyłapany, zamiast cicho trafić do GA4.
    raw = {**plan_payload("chat_open"), "source": "fab"}
    assert error_types(raw) == ["extra_forbidden"]


@pytest.mark.parametrize("name", sorted(CONSENT_EVENTS))
def test_consent_event_takes_no_params(name: str) -> None:
    assert error_types({"event": name, "click_page_url": PAGE}) == ["extra_forbidden"]


@pytest.mark.parametrize("name", sorted(TRACKING_PLAN_EVENTS - CONSENT_EVENTS))
def test_click_page_url_is_required(name: str) -> None:
    raw = {k: v for k, v in plan_payload(name).items() if k != "click_page_url"}
    assert error_types(raw) == ["missing"]


def test_email_click_rejects_outbound_url() -> None:
    # mailto niesie adres e-mail - ten parametr to wyciek danych osobowych do GA4.
    raw = {**plan_payload("email_click"), "outbound_url": "mailto:x@example.com"}
    assert error_types(raw) == ["extra_forbidden"]


@pytest.mark.parametrize(
    "url",
    [
        "https://pmdata.pl/?email=x@example.com",  # query może nieść dane osobowe
        "https://pmdata.pl/kalkulator/#kwota=1000",  # fragment z wartościami formularza
        "https://pmdata.pl/kalkulator/?",  # pusty query - i tak nie z clickPageUrl()
        "http://pmdata.pl/",  # bez TLS
        "https://pmdata.pl.evil.example/",  # obca domena z pmdata.pl na początku
        "https://pmdata.pl",  # origin bez pathname
        "/artykuly/",  # ścieżka bez origin
    ],
)
def test_click_page_url_rejects_other_shapes(url: str) -> None:
    assert error_types({**plan_payload("email_reveal"), "click_page_url": url}) == ["value_error"]


@pytest.mark.parametrize("marker", sorted(CAPTURE_MARKERS))
def test_click_page_url_rejects_capture_markers(marker: str) -> None:
    raw = {**plan_payload("chat_open"), "click_page_url": marker}
    assert error_types(raw) == ["value_error"]


# --- gtm.js -----------------------------------------------------------------


def test_gtm_js_push_is_valid() -> None:
    result = validate_push({"gtm.start": 1_759_312_345_678, "event": "gtm.js"})
    assert isinstance(result, GtmJs)
    assert result.gtm_start == 1_759_312_345_678


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"event": "gtm.js"}, "missing"),
        ({"event": "gtm.js", "gtm.start": 0}, "greater_than"),
        ({"event": "gtm.js", "gtm.start": "1759312345678"}, "int_type"),  # strict
    ],
)
def test_invalid_gtm_js_is_rejected(raw: object, expected: str) -> None:
    assert error_types(raw) == [expected]


# --- linkedin_click i github_click -------------------------------------------


def test_linkedin_click_is_valid() -> None:
    result = validate_push(LINKEDIN)
    assert isinstance(result, LinkedinClick)
    assert result.outbound_url == "https://www.linkedin.com/in/pmackowka/"


def test_github_click_is_valid() -> None:
    result = validate_push(GITHUB)
    assert isinstance(result, GithubClick)
    assert result.click_page_url == PAGE


@pytest.mark.parametrize("payload", [LINKEDIN, GITHUB], ids=["linkedin", "github"])
def test_outbound_click_requires_outbound_url(payload: dict[str, str]) -> None:
    raw = {k: v for k, v in payload.items() if k != "outbound_url"}
    assert error_types(raw) == ["missing"]


def test_linkedin_click_rejects_removed_params() -> None:
    # link_text i link_url usunięte z planu - powrót starego kodu na stronie to regresja.
    assert error_types({**LINKEDIN, "link_text": "Zaproś na LinkedIn"}) == ["extra_forbidden"]


@pytest.mark.parametrize("payload", [LINKEDIN, GITHUB], ids=["linkedin", "github"])
@pytest.mark.parametrize("marker", sorted(CAPTURE_MARKERS))
def test_outbound_click_rejects_capture_markers(payload: dict[str, str], marker: str) -> None:
    # capture.js zamienia undefined i funkcje na napisy; bez tej reguły
    # `outbound_url: undefined` dałby komunikat o hoście zamiast o undefined.
    assert error_types({**payload, "outbound_url": marker}) == ["value_error"]


@pytest.mark.parametrize(
    "url",
    [
        "https://linkedin.com.evil.example/in/x",  # linkedin.com jako subdomena obcej
        "https://evil-linkedin.com/in/x",  # podobna nazwa, inna domena
        "http://www.linkedin.com/in/x",  # bez TLS
        "https://github.com/pmackowka",  # adres innego zdarzenia
        "/kontakt",  # ścieżka względna
    ],
)
def test_linkedin_click_rejects_foreign_url(url: str) -> None:
    assert error_types({**LINKEDIN, "outbound_url": url}) == ["value_error"]


@pytest.mark.parametrize("url", ["https://linkedin.com/in/x", "https://pl.linkedin.com/in/x"])
def test_linkedin_click_accepts_linkedin_hosts(url: str) -> None:
    assert isinstance(validate_push({**LINKEDIN, "outbound_url": url}), LinkedinClick)


@pytest.mark.parametrize(
    "url",
    ["https://www.linkedin.com/in/pmackowka/", "https://github.com.evil.example/x"],
)
def test_github_click_rejects_foreign_url(url: str) -> None:
    assert error_types({**GITHUB, "outbound_url": url}) == ["value_error"]


# --- gtag('consent', 'default') ---------------------------------------------


def test_consent_default_from_site_is_valid() -> None:
    result = validate_push(["consent", "default", CONSENT_DEFAULT])
    assert isinstance(result, tuple)
    assert result[:2] == ("consent", "default")
    assert isinstance(result[2], ConsentDefaultParams)
    assert result[2].wait_for_update == 2000


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"analytics_storage": "granted"}, "literal_error"),  # zgoda przed decyzją = RODO
        ({"security_storage": "denied"}, "literal_error"),
        ({"wait_for_update": 0}, "greater_than"),
        ({"region": ["PL"]}, "extra_forbidden"),
    ],
)
def test_invalid_consent_default_is_rejected(override: dict[str, Any], expected: str) -> None:
    assert error_types(["consent", "default", {**CONSENT_DEFAULT, **override}]) == [expected]


def test_consent_default_requires_params() -> None:
    # Krotka ma stałą długość: brak trzeciego elementu to błąd, nie pusty słownik.
    assert error_types(["consent", "default"]) == ["missing"]


# --- gtag('consent', 'update') ----------------------------------------------


@pytest.mark.parametrize("analytics", [True, False], ids=["accept", "reject"])
def test_consent_update_from_apply_consent_is_valid(analytics: bool) -> None:
    result = validate_push(["consent", "update", consent_update(analytics=analytics)])
    assert isinstance(result, tuple)
    assert isinstance(result[2], ConsentUpdateParams)


@pytest.mark.parametrize(
    ("key", "wrong"),
    [
        # Strona nie ma kategorii marketingowej - zgoda reklamowa to regresja, nie wybór usera.
        ("ad_storage", "granted"),
        ("ad_user_data", "granted"),
        ("ad_personalization", "granted"),
        # Te applyConsent wysyła jako granted przy każdej decyzji.
        ("functionality_storage", "denied"),
        ("personalization_storage", "denied"),
        ("security_storage", "denied"),
    ],
)
def test_consent_update_rejects_value_site_never_sends(key: str, wrong: str) -> None:
    params = {**consent_update(analytics=True), key: wrong}
    assert error_types(["consent", "update", params]) == ["literal_error"]


def test_consent_update_rejects_unknown_state() -> None:
    params = {**consent_update(analytics=True), "analytics_storage": "yes"}
    assert error_types(["consent", "update", params]) == ["literal_error"]


# --- gtag('set', ...) -------------------------------------------------------


def test_set_command_from_site_is_valid() -> None:
    assert validate_push(["set", "ads_data_redaction", True]) == ("set", "ads_data_redaction", True)


def test_set_command_rejects_string_bool() -> None:
    # strict: "true" jako string to błąd implementacji, nie wartość do koercji.
    assert error_types(["set", "ads_data_redaction", "true"]) == ["bool_type"]


def test_set_command_rejects_unknown_key() -> None:
    assert error_types(["set", "send_page_view", False]) == ["union_tag_invalid"]


def test_set_command_rejects_extra_argument() -> None:
    assert error_types(["set", "ads_data_redaction", True, {}]) == ["too_long"]
