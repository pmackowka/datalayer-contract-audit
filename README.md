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

## Jak to działa

1. **Kontrakt:** tracking plan strony (`events.ts`) przepisany na modele pydantic.
2. **Podsłuch:** skrypt wstrzyknięty przed kodem strony zapisuje każdy `dataLayer.push`.
3. **Scenariusze:** testy klikają zgody, e-mail, LinkedIn, GitHuba, czat, menu i stopkę artykułu.
4. **Raport:** JSON, z którego powstają HTML i Markdown.

| | Audyt | Drift |
|---|---|---|
| Pytanie | Czy strona wysyła to, czego oczekuje kontrakt? | Czy kontrakt zgadza się z `events.ts`? |
| Wchodzi na pmdata.pl | tak | nie |
| Lokalnie | `make e2e` / `make audit` | `make check` |
| W CI | job `audit`: co noc i ręcznie | job `quality`: push, PR i co noc |

Drift porównuje tylko nazwy zdarzeń i parametrów. Diagramy: [`uml-diagram.md`](uml-diagram.md).

## Jak wygląda wykryta regresja

Przykład syntetyczny: `linkedin_click` bez wymaganego `outbound_url`. Zdarzenie nadal jest
w dataLayer, więc samo liczenie wystąpień nie pokaże błędu.

> `{"event": "linkedin_click", "click_page_url": "https://pmdata.pl/"}`<br>
> ❌ linkedin_click.outbound_url: Field required

## Szybki start

Potrzebujesz `make` i [uv](https://docs.astral.sh/uv/).

```bash
make setup   # Python 3.12, .venv, biblioteki, Chromium bez okna
make check   # lint, typy, testy bez wchodzenia na pmdata.pl
```

Bez `events.ts` (prywatne repo strony) test driftu na prawdziwym pliku jest pominięty.

## Audyt strony

Skopiuj konfigurację (`cp .env.example .env`) i wpisz `GTM_LOADER_GLOB`: wzorzec ścieżki
first-party loadera GTM, który testy blokują. Przy błędnym wzorcu GTM się załaduje.
Scenariusze są napisane pod pmdata.pl i odwiedzają produkcję.

```bash
make audit-open   # scenariusze + raport w reports/, otwiera Chrome
make audit        # to samo bez przeglądarki (tak działa CI)
make e2e          # same scenariusze, pushe w terminalu
make e2e-headed   # widoczne okno, pauza 500 ms
make help         # pełna lista
```

## GitHub Actions

- **Co noc o 3:48 i przez „Run workflow”:** `quality`, `audit` i publikacja raportu.
- **Push do tego repo:** tylko `quality`, bo zmiana kodu to nie powód, żeby odwiedzać produkcję.
- **Deploy strony** niczego nie uruchamia; bez czekania na noc: `gh workflow run CI`.
- **Porażka:** mail od GitHuba, raport w summary i w artefakcie (30 dni). Trace nie jest
  wysyłany, bo zawiera adres e-mail.
- **Sekrety:** `GTM_LOADER_GLOB` i `PERSONAL_PAGE_TOKEN` (tylko odczyt `personal-page`, ważny do
  01.10.2027; po wygaśnięciu `quality` pada).
- **Cron:** GitHub wyłącza go po 60 dniach bez aktywności w repo.

## Werdykt w raporcie

„Zgodny z planem” tylko przy 100% we wszystkich trzech wskaźnikach:

- **pokrycie planu:** każde z 8 zdarzeń odpaliło poprawnie choć raz,
- **zgodność z kontraktem:** każdy push, także `gtag`, przeszedł walidację,
- **scenariusze:** wszystkie zielone.

Trzy zamiast jednego procentu, bo 87,5% wygląda dobrze nawet bez zgody analitycznej.

## Bezpieczeństwo produkcji

Loader GTM, domeny Google i czat są blokowane, zanim żądanie opuści przeglądarkę. Kliknięcia
w LinkedIn, GitHuba i `mailto:` są anulowane. Scenariusze idą sekwencyjnie. Raport pokazuje
tylko kategorię i domenę zablokowanego żądania.

## Z czego się składa

W nawiasach najbliższy odpowiednik w dbt.

| Element | Co robi i dlaczego |
|---|---|
| **uv** (`dbt deps`) | Python i zależności; `uv.lock` daje te same wersje lokalnie i w CI. |
| `src/datalayer_audit/` (`models/`, `macros/`) | Kontrakt, podsłuch, osłona i raport. |
| **pydantic v2** (model contracts, data tests) | Kontrakt jako kod; `strict` nie zamieni `"true"` na `true`. |
| **pytest** (`dbt test`) | Uruchamia testy; każda przeglądarka dostaje osłonę sieci. |
| `tests/test_*.py` (unit testy) | Testy kodu bez wchodzenia na pmdata.pl. |
| `tests/e2e/` (data tests na produkcji) | 13 scenariuszy na żywej stronie. |
| **Playwright** | Podsłuch rusza przed kodem strony, a blokada przed wyjściem żądania. |
| **Jinja2** | Szablony raportu; tekst ze strony nie wykona się w HTML. |
| **ruff + mypy --strict** | Lint i typy w kodzie. |
| **Makefile** | `make check` to ta sama komenda lokalnie i w CI. |

## Decyzje, które warto znać

- **Komendy `gtag` to tablice.** `gtag()` pushuje obiekt `arguments`; bez zamiany na tablicę
  sygnały Consent Mode znikają.
- **Nawigacje anuluje kliknięcie, nie tylko blokada sieci.** Zablokowane przejście w tej samej
  karcie pokazuje stronę błędu i podsłuch ginie razem z nią.

## Licencja

MIT — zobacz [LICENSE](LICENSE).
