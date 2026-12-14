"""Kontrakt dataLayer pmdata.pl: wykonywalna wersja tracking planu z `src/data/events.ts`.

Przepływ:

    strona: dataLayer.push() / gtag()
      → capture.js + capture.py   przechwytują push
    ┌ → validate_push()           ◀ TU JESTEŚ: wejście do contract.py
    │ → push_kind()               rozpoznaje rodzaj pusha
    │ → model tego rodzaju        sprawdza pola, typy i wartości
    └ → model albo ValidationError
      → checks.py, report.py      test i werdykt w raporcie

dataLayer dostaje dwa kształty pushy i kontrakt musi je rozróżnić, zanim cokolwiek zwaliduje:

1. Obiekty ze zdarzeniem - `dataLayer.push({event: 'email_reveal'})`. Typ rozpoznajemy
   po wartości pola `event`.
2. Komendy gtag - `gtag('consent', 'default', {...})` pushuje obiekt `arguments`, który
   po normalizacji w capture.js jest tablicą `['consent', 'default', {...}]`. Tu nie ma pola
   `event`; typ wyznaczają dwa pierwsze elementy tablicy.

Dlatego dyskryminator jest funkcją (`Discriminator(callable)`), a nie nazwą pola: zwykły
`Field(discriminator='event')` działa tylko dla modeli z tym polem, a tablica go nie ma.
Funkcja zwraca etykietę (`Tag`), a pydantic waliduje push wyłącznie względem wariantu
z tą etykietą. Zysk: przy błędzie dostajesz jeden konkretny komunikat zamiast listy
porażek ze wszystkich 12 wariantów unii.
"""

import os
import re
from collections.abc import Callable, Sequence
from typing import Annotated, Any, Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StrictBool,
    Tag,
    TypeAdapter,
    model_validator,
)

# Stan zgody w Consent Mode v2 - Google akceptuje dokładnie te dwie wartości.
ConsentState = Literal["granted", "denied"]

# Znaczniki z capture.js: JSON nie przenosi funkcji, undefined ani NaN, więc podsłuch podmienia
# je na te napisy. Pola Literal odrzucają je same, ale w zwykłym `str` wyglądałyby
# na poprawny tekst - `outbound_url: undefined` przeszedłby jako "[undefined]".
CAPTURE_MARKERS = frozenset({"[function]", "[undefined]", "[nan]"})


def _not_capture_marker(value: str) -> str:
    if value in CAPTURE_MARKERS:
        raise ValueError(f"strona wysłała {value[1:-1]} zamiast tekstu (znacznik {value!r})")
    return value


# Tekst z pusha - każde pole `str` kontraktu używa tego typu zamiast gołego `str`.
PushText = Annotated[str, AfterValidator(_not_capture_marker)]


def _https_on(domain: str) -> Callable[[str], str]:
    """Walidator adresu wychodzącego: https i host `domain` albo jego subdomena."""

    def check(value: str) -> str:
        # Sprawdzamy sparsowany host, nie podciąg: `"linkedin.com" in url` przepuściłoby
        # https://linkedin.com.evil.example i https://evil-linkedin.com.
        parts = urlsplit(value)
        host = parts.hostname or ""
        if parts.scheme != "https":
            raise ValueError(f"outbound_url musi używać https, jest {parts.scheme!r}")
        if host != domain and not host.endswith(f".{domain}"):
            raise ValueError(f"outbound_url musi wskazywać {domain}, wskazuje {host!r}")
        return value

    return check


LinkedinUrl = Annotated[PushText, AfterValidator(_https_on("linkedin.com"))]
GithubUrl = Annotated[PushText, AfterValidator(_https_on("github.com"))]

# Strona, z której audytujemy i z której przychodzi click_page_url. PYTEST_BASE_URL (np. staging)
# czyta też pytest-base-url; pusta wartość = produkcja.
SITE_ORIGIN = (os.environ.get("PYTEST_BASE_URL") or "https://pmdata.pl").rstrip("/")


def _page_without_query(value: str) -> str:
    """click_page_url = location.origin + location.pathname (clickPageUrl() w events.ts).

    Query i fragment są wycięte celowo: query może nieść dane osobowe (np. e-mail
    z formularza), a fragment wartości wpisane w kalkulator. Ich obecność w pushu
    oznacza, że ktoś zbudował adres inaczej niż clickPageUrl() - to wyciek, nie styl.
    """
    if "?" in value or "#" in value:
        raise ValueError("click_page_url nie może zawierać query ani fragmentu")
    if not value.startswith(f"{SITE_ORIGIN}/"):
        raise ValueError(f"click_page_url musi zaczynać się od {SITE_ORIGIN}/, jest {value!r}")
    return value


ClickPageUrl = Annotated[PushText, AfterValidator(_page_without_query)]


class _Strict(BaseModel):
    """Wspólna konfiguracja wszystkich modeli kontraktu.

    strict=True: bez cichej koercji typów. Bez tego `"true"` przeszłoby jako bool,
    a `"1"` jako int - czyli kontrakt przepuściłby dokładnie te błędy implementacji,
    które ma łapać. extra="forbid": parametr spoza planu to błąd, nie ciekawostka.
    frozen=True: zwalidowany push jest faktem z przeszłości, nikt go nie poprawia.
    """

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


# ============================================================================
# Zdarzenia (obiekty z polem `event`)
# ============================================================================


class GtmJs(_Strict):
    """Push snippetu GTM: `{'gtm.start': <ms epoki>, event: 'gtm.js'}`.

    Nie należy do tracking planu, ale strona go wysyła, więc kontrakt musi go znać.
    Kropka w nazwie wyklucza zwykłe pole Pythona - stąd alias.
    """

    event: Literal["gtm.js"]
    gtm_start: int = Field(alias="gtm.start", gt=0)


class CookieConsentUpdate(_Strict):
    event: Literal["cookie_consent_update"]


class CookieConsentAnalytics(_Strict):
    event: Literal["cookie_consent_analytics"]


class _PageClick(_Strict):
    """Kliknięcie na stronie: każde zdarzenie poza zgodami niesie stronę, na której padło.

    Wymagane, a nie opcjonalne - bez niego GA4 nie powie, który wpis albo sekcja
    konwertuje (to zastąpiło link_text z poprzedniej wersji planu).
    """

    click_page_url: ClickPageUrl


class EmailReveal(_PageClick):
    event: Literal["email_reveal"]


class EmailClick(_PageClick):
    """Celowo bez outbound_url: href to mailto z adresem e-mail, który nie trafia do GA4."""

    event: Literal["email_click"]


class ChatOpen(_PageClick):
    event: Literal["chat_open"]


class MobileMenuOpen(_PageClick):
    event: Literal["mobile_menu_open"]


class LinkedinClick(_PageClick):
    event: Literal["linkedin_click"]
    outbound_url: LinkedinUrl


class GithubClick(_PageClick):
    event: Literal["github_click"]
    outbound_url: GithubUrl


# ============================================================================
# Komendy gtag (tablice po normalizacji `arguments`)
# ============================================================================


class ConsentDefaultParams(_Strict):
    """Stan zgód przed decyzją użytkownika.

    Reguła RODO zapisana w typach: wszystko poza security_storage startuje jako
    `denied`. Literal["denied"] zamiast ConsentState sprawia, że regresja typu
    `analytics_storage: 'granted'` w defaultzie wywali walidację.
    """

    ad_storage: Literal["denied"]
    ad_user_data: Literal["denied"]
    ad_personalization: Literal["denied"]
    analytics_storage: Literal["denied"]
    functionality_storage: Literal["denied"]
    personalization_storage: Literal["denied"]
    security_storage: Literal["granted"]
    # Ile ms tagi czekają na `consent update`, zanim odpalą się w stanie domyślnym.
    wait_for_update: int = Field(gt=0)


class ConsentUpdateParams(_Strict):
    """Stan zgód po decyzji - wysyłany przez window.applyConsent.

    Strona nie ma kategorii marketingowej, więc sygnały ad_* zostają `denied` przy każdej
    decyzji - także dla starych zapisów w localStorage z `marketing: true`.
    """

    ad_storage: Literal["denied"]
    ad_user_data: Literal["denied"]
    ad_personalization: Literal["denied"]
    analytics_storage: ConsentState
    functionality_storage: Literal["granted"]
    personalization_storage: Literal["granted"]
    security_storage: Literal["granted"]


# Komendy jako krotki: pydantic sprawdza długość i typ każdej pozycji osobno, więc
# `['consent', 'default']` bez trzeciego elementu albo z czwartym nie przejdzie.
ConsentDefault = tuple[Literal["consent"], Literal["default"], ConsentDefaultParams]
ConsentUpdate = tuple[Literal["consent"], Literal["update"], ConsentUpdateParams]
SetAdsDataRedaction = tuple[Literal["set"], Literal["ads_data_redaction"], StrictBool]


# ============================================================================
# Unia wszystkich pushy
# ============================================================================


def push_kind(value: Any) -> str | None:
    """Wyznacza etykietę wariantu unii z surowego pusha.

    Publiczna, bo scenariusze E2E porównują sekwencje etykiet, np.
    ["gtag:consent:update", "cookie_consent_update"] - ta sama funkcja co w kontrakcie,
    więc test i walidacja nie mogą inaczej rozumieć, czym jest dany push.

    Zwrócenie None mówi pydantic „nie rozpoznaję kształtu” - wtedy błąd ma typ
    `union_tag_not_found` zamiast próbować każdego wariantu po kolei.
    """
    if isinstance(value, dict):
        event = value.get("event")
        return event if isinstance(event, str) else None
    if isinstance(value, list | tuple) and len(value) >= 2:
        command, action = value[0], value[1]
        if isinstance(command, str) and isinstance(action, str):
            return f"gtag:{command}:{action}"
    return None


DataLayerPush = Annotated[
    Annotated[GtmJs, Tag("gtm.js")]
    | Annotated[CookieConsentUpdate, Tag("cookie_consent_update")]
    | Annotated[CookieConsentAnalytics, Tag("cookie_consent_analytics")]
    | Annotated[EmailReveal, Tag("email_reveal")]
    | Annotated[EmailClick, Tag("email_click")]
    | Annotated[LinkedinClick, Tag("linkedin_click")]
    | Annotated[GithubClick, Tag("github_click")]
    | Annotated[ChatOpen, Tag("chat_open")]
    | Annotated[MobileMenuOpen, Tag("mobile_menu_open")]
    | Annotated[ConsentDefault, Tag("gtag:consent:default")]
    | Annotated[ConsentUpdate, Tag("gtag:consent:update")]
    | Annotated[SetAdsDataRedaction, Tag("gtag:set:ads_data_redaction")],
    Discriminator(push_kind),
]

# TypeAdapter waliduje typ, który nie jest modelem (tu: unię). Budowa schematu jest
# kosztowna, więc tworzymy go raz na moduł, a nie przy każdym pushu. Tytuł trafia do
# nagłówka ValidationError - bez niego nagłówkiem jest pełna sygnatura 12-elementowej unii.
PUSH_ADAPTER: TypeAdapter[DataLayerPush] = TypeAdapter(
    DataLayerPush, config=ConfigDict(title="DataLayerPush")
)

# Zdarzenia tracking planu -> model kontraktu. Test driftu (drift.py) porównuje z events.ts
# zarówno nazwy (klucze), jak i parametry (pola modelu poza `event`).
EVENT_MODELS: dict[str, type[BaseModel]] = {
    "cookie_consent_update": CookieConsentUpdate,
    "cookie_consent_analytics": CookieConsentAnalytics,
    "email_reveal": EmailReveal,
    "email_click": EmailClick,
    "linkedin_click": LinkedinClick,
    "chat_open": ChatOpen,
    "mobile_menu_open": MobileMenuOpen,
    "github_click": GithubClick,
}
TRACKING_PLAN_EVENTS: frozenset[str] = frozenset(EVENT_MODELS)


def event_params(name: str) -> frozenset[str]:
    """Parametry zdarzenia wg kontraktu - nazwy pól modelu bez dyskryminatora `event`."""
    return frozenset(EVENT_MODELS[name].model_fields) - {"event"}


def validate_push(raw: object) -> DataLayerPush:
    """Waliduje jeden push. Rzuca pydantic.ValidationError z powodem odrzucenia."""
    return PUSH_ADAPTER.validate_python(raw)


# ============================================================================
# E-commerce GA4 (poza tracking planem pmdata.pl, więc poza unią DataLayerPush)
# ============================================================================

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def _no_email(value: str) -> str:
    """Szuka tylko adresu e-mail (także zakodowanego %40), telefonu nie sprawdza."""
    if _EMAIL.search(unquote(value)):
        raise ValueError("pole tekstowe zawiera adres e-mail, a GA4 zabrania danych osobowych")
    return value


ShopText = Annotated[
    str, Field(min_length=1), AfterValidator(_not_capture_marker), AfterValidator(_no_email)
]
Money = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Item(_Strict):
    """Plan sklepu, węższy niż GA4: oba identyfikatory, price i quantity są wymagane."""

    item_id: ShopText
    item_name: ShopText
    price: Money
    quantity: int = Field(gt=0)
    item_brand: ShopText | None = None
    item_category: ShopText | None = None
    item_variant: ShopText | None = None
    coupon: ShopText | None = None
    discount: Money | None = None


class Order(_Strict):
    transaction_id: ShopText
    value: Money
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    tax: Money | None = None
    shipping: Money | None = None
    coupon: ShopText | None = None
    items: list[Item] = Field(min_length=1)

    @model_validator(mode="after")
    def _value_is_sum_of_items(self) -> Self:
        """GA4: value to suma price * quantity, bez dostawy i podatku."""
        total = sum(item.price * item.quantity for item in self.items)
        if abs(self.value - total) >= 0.005:
            raise ValueError(f"value={self.value}, a suma price * quantity={total:.2f}")
        return self


class Purchase(_Strict):
    """Błąd nie wypisuje wejścia: odrzucony e-mail nie może trafić do logów CI."""

    model_config = ConfigDict(hide_input_in_errors=True)

    event: Literal["purchase"]
    ecommerce: Order


class ClearEcommerce(_Strict):
    """`{ecommerce: null}` przed zdarzeniem: bez tego GTM scala je z poprzednim koszykiem."""

    model_config = ConfigDict(hide_input_in_errors=True)

    ecommerce: None


def validate_ecommerce_push(raw: object) -> Purchase | ClearEcommerce:
    """Waliduje push sklepowy. Obiekt bez `event` może być tylko czyszczeniem `ecommerce`."""
    if isinstance(raw, dict) and "event" not in raw:
        return ClearEcommerce.model_validate(raw)
    return Purchase.model_validate(raw)


def ecommerce_sequence_errors(payloads: Sequence[object]) -> list[str]:
    """Błędy niewidoczne w pojedynczym pushu: brak czyszczenia i zdublowany zakup.

    Po odświeżeniu strony log podsłuchu zaczyna się od zera, więc żeby wykryć zakup wysłany
    drugi raz, podaj pushe z obu odsłon razem. Komunikat nie cytuje transaction_id.
    """
    errors: list[str] = []
    bought: dict[str, int] = {}
    previous: object = None
    for index, raw in enumerate(payloads):
        if isinstance(raw, dict) and raw.get("event") == "purchase":
            if previous != {"ecommerce": None}:
                errors.append(f"push #{index}: purchase bez {{ecommerce: null}} tuż przed nim")
            order = raw.get("ecommerce")
            transaction = order.get("transaction_id") if isinstance(order, dict) else None
            if isinstance(transaction, str):
                if transaction in bought:
                    first = bought[transaction]
                    errors.append(f"push #{index}: ten sam transaction_id co push #{first}")
                bought.setdefault(transaction, index)
        previous = raw
    return errors
