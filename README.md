# datalayer-contract-audit

[![CI](https://github.com/pmackowka/datalayer-contract-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/pmackowka/datalayer-contract-audit/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/github/license/pmackowka/datalayer-contract-audit)](LICENSE)

Automatyczny audyt zdarzeń dataLayer pod GA4 na https://pmdata.pl/. Playwright przechodzi
ścieżki użytkownika z zablokowanym GTM, a pydantic waliduje każdy push względem kontraktu.
13 scenariuszy, codzienny audyt w GitHub Actions.

**[Raport z ostatniego audytu](https://pmackowka.github.io/datalayer-contract-audit/)**

## Problem

Tracking psuje się po cichu: ktoś zmienia komponent albo baner zgód, strona działa, a w GA4
znika konwersja. Wychodzi to po tygodniach, gdy danych nie da się odzyskać. Ten projekt
sprawdza to codziennie, bez klikania w GTM Preview.

## Jak wygląda wykryta regresja

Przykład syntetyczny: `linkedin_click` bez wymaganego `outbound_url`. Zdarzenie nadal jest
w dataLayer, więc samo liczenie wystąpień nie pokaże błędu.

> `{"event": "linkedin_click", "click_page_url": "https://pmdata.pl/"}`<br>
> ❌ linkedin_click.outbound_url: Field required

## Uruchomienie lokalne

Potrzebujesz `make` i [uv](https://docs.astral.sh/uv/).

```bash
make setup             # Python 3.12, .venv, biblioteki, Chromium bez okna
cp .env.example .env   # wpisz GTM_LOADER_GLOB: wzorzec ścieżki loadera GTM (e2e i audit)
```

| Komenda | Co robi | Wchodzi na pmdata.pl | Rusza z workflow | Kiedy |
|---|---|---|---|---|
| `make check` | lint, typy, testy kodu i kontrakt ↔ `events.ts` | nie | tak | po zmianie kodu tego projektu albo `events.ts` strony |
| `make e2e` | 13 scenariuszy, wynik w terminalu (`make e2e-headed`: w widocznym oknie) | tak | nie | po zmianie scenariusza w [`tests/e2e/test_scenarios.py`](tests/e2e/test_scenarios.py), np. `test_email_reveal_then_click` (odkrycie i kliknięcie adresu e-mail) |
| `make audit` | te same scenariusze, kontrakt ↔ `events.ts` i raport (`make audit-open`: otwiera go w Chrome) | tak | tak | gdy chcesz raport, np. po wdrożeniu strony |

## GitHub Actions

Ta komenda uruchamia w chmurze `make check`, potem `make audit` i publikuje raport. Komendy
lokalne publicznego raportu nie zmieniają.

```bash
gh workflow run CI -R pmackowka/datalayer-contract-audit
```

- **Automatycznie:** całość co noc o 3:48, a przy pushu tylko `make check`.
- **Deploy strony** niczego nie uruchamia; bez czekania na noc służy komenda wyżej.
- **Porażka:** mail od GitHuba, raport w summary i artefakcie (30 dni). Trace nie jest
  wysyłany, bo zawiera adres e-mail.
- **Sekrety:** `GTM_LOADER_GLOB` i `PERSONAL_PAGE_TOKEN` (ważny do 01.10.2027).
- **Cron:** GitHub wyłącza go po 60 dniach bez aktywności w repo.

## Z czego się składa

W nawiasach najbliższy odpowiednik w dbt.

| Element | Co robi |
|---|---|
| **pydantic** (model contracts, data tests) | Kontrakt jako kod; `strict` nie zamieni `"true"` na `true`. |
| **pytest** (`dbt test`) | Uruchamia testy i scenariusze z `tests/`. |
| **Playwright** | Klika po stronie; podsłuch rusza przed jej kodem. |
| `src/datalayer_audit/` (`models/`, `macros/`) | Kontrakt, podsłuch, osłona i raport. |

## Decyzje, które warto znać

- **Komendy `gtag` to tablice.** `gtag()` pushuje obiekt `arguments`; bez zamiany na tablicę
  sygnały Consent Mode znikają.
- **Nawigacje anuluje kliknięcie, nie tylko blokada sieci.** Zablokowane przejście w tej samej
  karcie pokazuje stronę błędu i podsłuch ginie razem z nią.

## Jak to działa

1. **Kontrakt:** tracking plan strony (`events.ts`) przepisany na modele pydantic.
2. **Podsłuch:** skrypt wstrzyknięty przed kodem strony zapisuje każdy `dataLayer.push`.
3. **Scenariusze:** testy klikają zgody, e-mail, LinkedIn, GitHuba, czat, menu i stopkę artykułu.
4. **Raport:** JSON, z którego powstają HTML i Markdown.

Porównanie z `events.ts` obejmuje tylko nazwy zdarzeń i parametrów.
Diagramy: [`uml-diagram.md`](uml-diagram.md).

### Czy takie testy da się prowadzić w sklepie?

Tak, z jednym wyjątkiem: samego zakupu nie testujemy na produkcji.

| | Ta strona (pmdata.pl) | Sklep: przeglądanie i koszyk | Sklep: zakup |
|---|---|---|---|
| **Gdzie testujemy** | na produkcji | na produkcji | w środowisku testowym, z testową płatnością |
| **Co robi robot** | zgody, kontakt, czat, menu | lista, karta produktu, koszyk | płatność i strona potwierdzenia |
| **Jak chronimy dane w analityce** | robot odcina GTM i Google, nie pisze na czacie i nie wychodzi ze strony | to samo, plus pozostałe piksele sklepu | to samo, plus osobna usługa GA4 |
| **Co trzeba sprawdzić przed startem** | nic: kliknięcia nie tworzą zapisów | rezerwacje towaru i zdarzenia wysyłane przez serwer | czy test nie trafia do magazynu, księgowości i maili |
| **Stan w tym projekcie** | działa codziennie | niewdrożone | reguły zakupu sprawdzone na atrapie sklepu |

Reguły zakupu: kwota zgadza się z produktami, w danych nie ma e-maili, koszyk w `dataLayer` jest
czyszczony przed zakupem, a transakcja nie liczy się dwa razy.

## Tak wygląda raport

[![Raport audytu: oba wyniki, lista problemów i trzy wskaźniki](docs/img/report.png)](https://pmackowka.github.io/datalayer-contract-audit/)

## Licencja

MIT — zobacz [LICENSE](LICENSE).
