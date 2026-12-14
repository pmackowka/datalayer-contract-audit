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

Porównanie z `events.ts` obejmuje tylko nazwy zdarzeń i parametrów.
Diagramy: [`uml-diagram.md`](uml-diagram.md).

## Jak wygląda wykryta regresja

Przykład syntetyczny: `linkedin_click` bez wymaganego `outbound_url`. Zdarzenie nadal jest
w dataLayer, więc samo liczenie wystąpień nie pokaże błędu.

> `{"event": "linkedin_click", "click_page_url": "https://pmdata.pl/"}`<br>
> ❌ linkedin_click.outbound_url: Field required

## Uruchomienie lokalne

Potrzebujesz `make` i [uv](https://docs.astral.sh/uv/).

```bash
make setup             # Python 3.12, .venv, biblioteki, Chromium bez okna
cp .env.example .env   # wpisz GTM_LOADER_GLOB (potrzebne dla e2e i audit)
```

| Komenda | Co robi | Wchodzi na pmdata.pl | Kiedy |
|---|---|---|---|
| `make check` | lint, typy, testy kodu i kontrakt ↔ `events.ts` | nie | po zmianie kodu tego projektu albo `events.ts` strony |
| `make e2e` | 13 scenariuszy, wynik w terminalu (`make e2e-headed`: w widocznym oknie) | tak | po zmianie scenariusza |
| `make audit` | te same scenariusze, kontrakt ↔ `events.ts` i raport (`make audit-open`: otwiera go w Chrome) | tak | gdy chcesz raport, np. po wdrożeniu strony |

Scenariusze leżą w [`tests/e2e/test_scenarios.py`](tests/e2e/test_scenarios.py); np.
`test_email_reveal_then_click` odkrywa adres e-mail i klika w niego.

`make audit` nie zawiera `make check`. W `reports/` zostają raporty z trzech ostatnich
przebiegów. Bez `events.ts` (prywatne repo strony) test driftu jest pominięty.

`GTM_LOADER_GLOB` to wzorzec ścieżki first-party loadera GTM, który testy blokują. Przy błędnym
wzorcu GTM się załaduje, a audyt przerwie się na pierwszym scenariuszu ze zgodą. Inny adres tej
samej strony (np. staging) podaje zmienna `PYTEST_BASE_URL`.

## GitHub Actions

Ta komenda uruchamia w chmurze `make check` (job `quality`), potem `make audit` (job `audit`)
i publikuje nowy raport (job `pages`), na kodzie z gałęzi `main`. Komendy lokalne publicznego
raportu nie zmieniają.

```bash
gh workflow run CI -R pmackowka/datalayer-contract-audit
```

- **Co noc o 3:48 i przez „Run workflow”:** wszystkie trzy joby.
- **Push do tego repo:** tylko `quality`, bo zmiana kodu to nie powód, żeby odwiedzać produkcję.
- **Deploy strony** niczego nie uruchamia; bez czekania na noc służy komenda wyżej.
- **Porażka:** mail od GitHuba, raport w summary i w artefakcie (30 dni). Trace nie jest
  wysyłany, bo zawiera adres e-mail.
- **Sekrety:** `GTM_LOADER_GLOB` i `PERSONAL_PAGE_TOKEN` (tylko odczyt `personal-page`, ważny do
  01.10.2027; po wygaśnięciu `quality` pada, a raport pokazuje „Nie sprawdzono”).
- **Cron:** GitHub wyłącza go po 60 dniach bez aktywności w repo.

## Werdykty w raporcie

1. **Dokumentacja (`events.ts`) ↔ kontrakt:** Zgodne, Niezgodne albo Nie sprawdzono (brak pliku).
2. **Strona ↔ kontrakt:**
   - **Zgodne:** wszystkie 8 zdarzeń, każdy push (także `gtag`) i każdy scenariusz bez błędu.
   - **Niezgodne:** dane w dataLayer odbiegają od kontraktu.
   - **Audyt niepełny:** scenariusz utknął (np. timeout), więc o jego zdarzeniach nic nie wiadomo.

Niżej są problemy z wagą i tym, kto naprawia, krytyczne pierwsze, a pod nimi trzy wskaźniki:
pokrycie planu, zgodność z kontraktem i scenariusze.

## Bezpieczeństwo produkcji

Loader GTM, domeny Google i czat są blokowane, zanim żądanie opuści przeglądarkę. Kliknięcia
w LinkedIn, GitHuba i `mailto:` są anulowane. Scenariusze idą sekwencyjnie. Raport pokazuje
tylko kategorię i domenę zablokowanego żądania.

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

## Licencja

MIT — zobacz [LICENSE](LICENSE).
