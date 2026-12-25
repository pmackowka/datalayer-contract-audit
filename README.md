# datalayer-contract-audit

[![CI](https://github.com/pmackowka/datalayer-contract-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/pmackowka/datalayer-contract-audit/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/github/license/pmackowka/datalayer-contract-audit)](LICENSE)

Automatyczny audyt zdarzeń dataLayer pod GA4 na https://pmdata.pl/. Playwright przechodzi
ścieżki użytkownika z zablokowanym GTM, a pydantic waliduje każdy push względem kontraktu.
13 scenariuszy, codzienny audyt w GitHub Actions.

**[Raport z ostatniego audytu](https://pmackowka.github.io/datalayer-contract-audit/)**

[![Raport audytu: oba wyniki, lista problemów i trzy wskaźniki](docs/img/report.png)](https://pmackowka.github.io/datalayer-contract-audit/)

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
| `make check` | lint, typy, testy kodu i kontrakt ↔ `events.ts`, wynik w terminalu | nie | tak | po zmianie kodu tego projektu albo `events.ts` strony |
| `make e2e` | 13 scenariuszy, wynik w terminalu (`make e2e-headed`: w widocznym oknie) | tak | nie | po zmianie scenariusza w [`tests/e2e/test_scenarios.py`](tests/e2e/test_scenarios.py), np. `test_email_reveal_then_click` (odkrycie i kliknięcie adresu e-mail) |
| `make audit` | te same scenariusze, kontrakt ↔ `events.ts` i raport JSON, MD i HTML w `reports/` (`make audit-open`: otwiera go w Chrome) | tak | tak | gdy chcesz raport, np. po wdrożeniu strony |

## GitHub Actions

Ta komenda uruchamia w chmurze `make check`, potem `make audit` i publikuje raport. Komendy
lokalne publicznego raportu nie zmieniają.

```bash
gh workflow run CI -R pmackowka/datalayer-contract-audit
```

- **Automatycznie:** całość codziennie, a przy pushu tylko `make check`.
- **Deploy strony** niczego nie uruchamia; bez czekania na cron służy komenda wyżej.
- **Porażka:** mail od GitHuba, raport w summary i artefakcie (30 dni). Trace nie jest
  wysyłany, bo zawiera adres e-mail.
- **Sekrety:** `GTM_LOADER_GLOB` i `PERSONAL_PAGE_TOKEN` (ważny do 01.10.2027).
- **Cron:** ustawiony na 3:48 (`Europe/Warsaw`), ale GitHub potrafi opóźnić start o kilka godzin;
  wyłącza go po 60 dniach bez aktywności w repo.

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
Diagramy: [`uml-diagram.md`](uml-diagram.md) (sekwencja UML), [`bpmn-diagram.svg`](bpmn-diagram.svg) (proces, BPMN 2.0; źródło do otwarcia w [demo.bpmn.io](https://demo.bpmn.io): [`bpmn-diagram.bpmn`](bpmn-diagram.bpmn)), [schemat poglądowy dwóch etapów](#schemat-poglądowy-dwa-etapy-weryfikacji) na dole.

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

## Licencja

MIT — zobacz [LICENSE](LICENSE).

## Schemat poglądowy: dwa etapy weryfikacji

```mermaid
---
config:
  themeVariables:
    fontSize: 12px
  flowchart:
    nodeSpacing: 20
    rankSpacing: 25
    padding: 6
---
flowchart LR
    M1(["$ make check<br/>sprawdza kod, bez strony"]):::tool
    M2(["$ make e2e<br/>sprawdza stronę"]):::tool
    M3(["$ make audit<br/>oba etapy i raport"]):::tool

    subgraph E1["ETAP 1: dokumentacja ↔ kontrakt"]
        EV["events.ts<br/>repo personal-page"]:::site --> DR["drift.py<br/>porównuje nazwy i parametry"]:::own
        DR --> CMP["test_drift.py<br/>oblewa build przy różnicy"]:::own
    end

    C["contract.py<br/>wzorzec dla obu etapów"]:::own

    subgraph E2["ETAP 2: kontrakt ↔ strona"]
        SC["test_scenarios.py<br/>klika po stronie"]:::own --> S["pmdata.pl wysyła push<br/>guard.py blokuje GTM"]:::site
        S --> CAP["capture.py + capture.js<br/>zapisują każdy push"]:::own
        CAP --> AS["checks.py<br/>sprawdza pushe kontraktem"]:::own
    end

    M1 --> E1
    M2 --> E2
    M3 --> E1
    M3 --> E2
    DR -->|make audit| REP["report.py<br/>zapisuje oba wyniki w raporcie"]:::own
    AS -->|make audit| REP
    C -->|wzorzec do porównania| CMP
    C -->|pola, typy, wartości| AS

    classDef tool fill:#2196f340,stroke:#2196f3
    classDef own fill:#4caf5040,stroke:#4caf50
    classDef site fill:#f4433640,stroke:#f44336
```

Kolory: 🟦 komenda, 🟩 ten projekt, 🟥 strona (osobne repo i produkcja).

Push do repo strony nie uruchamia tego CI: zmianę w `events.ts` wyłapie najbliższy codzienny przebieg.

`make check` sprawdza kod, `make e2e` stronę, a `make audit` stronę i dokumentację z zapisem raportu.

### Elementy w diagramie sekwencji

Numery to kroki z [`uml-diagram.md`](uml-diagram.md).

| Element | Co to jest (w dbt) | Co robi | Jego kroki |
|---|---|---|---|
| **pytest** | biblioteka z komendą (`dbt test`) | Uruchamia scenariusze i zbiera wyniki. | 8–10, 15–17, 21–27, 44–52, 55–56, 59–61 |
| `tests/e2e/` | własny kod (data tests na produkcji) | Mówi, co kliknąć i czego oczekiwać. | 27–28, 32, 40–45 |
| **Playwright** | biblioteka i przeglądarka | Wykonuje polecenia na żywej stronie. | 28–30, 32–33, 38–39 |
| `src/datalayer_audit/` | własny kod (`models/` i `macros/`) | Blokuje GTM, przechwytuje pushe, porównuje je z planem, pisze raport. | 10–15, 23–26, 31, 34–41, 46–49, 52–59, 62–63, 70–71 |
| **pydantic** | biblioteka (model contracts i data tests) | Sprawdza, czy push wygląda poprawnie. | 13–14, 42–43, 50–51 |

### Do czego służą pliki Pythona

| Plik | Do czego służy |
|---|---|
| `tests/e2e/test_scenarios.py` | Klika po stronie i sprawdza, jakie pushe przyszły. |
| `tests/e2e/conftest.py` | Daje scenariuszom ścieżkę loadera GTM i zapisane zgody. |
| `tests/conftest.py` | Włącza blokady i podsłuch, a po teście zbiera dane do raportu. |
| `src/datalayer_audit/guard.py` | Blokuje GTM, domeny Google, LinkedIn, GitHuba i czat. |
| `src/datalayer_audit/capture.py` | Razem z `capture.js` zapisuje każdy push i oddaje go testowi. |
| `src/datalayer_audit/contract.py` | Wzorzec: dozwolone zdarzenia, pola, typy i wartości. |
| `src/datalayer_audit/checks.py` | Sprawdza listę pushy kontraktem i pokazuje wszystkie błędy naraz. |
| `src/datalayer_audit/drift.py` | Czyta `events.ts` i porównuje nazwy i parametry z kontraktem. |
| `src/datalayer_audit/report.py` | Liczy problemy i werdykt, zapisuje raport. |
| `tests/test_drift.py` | Testuje parser i oblewa build, gdy kontrakt różni się od `events.ts`. |
