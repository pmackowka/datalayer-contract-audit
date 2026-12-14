# Diagram sekwencji UML: jeden scenariusz audytu

Proces w GitHub Actions: [README](README.md).

## Dwa etapy weryfikacji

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
flowchart TD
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

Push do repo strony nie uruchamia tego CI: zmianę w `events.ts` wyłapie najbliższy nocny przebieg.

## Scenariusz audytu krok po kroku

Przykład: `test_banner_decision`, czyli akceptacja wszystkich zgód w banerze.

Druga linia przy strzałce: [plik · narzędzie], które wykonują ten krok.

| Komenda | Co uruchamia | Wchodzi na pmdata.pl | Co dostajesz |
|---|---|---|---|
| `make check` | lint, typy i testy kodu, w tym porównanie z `events.ts` | nie | wynik w terminalu |
| `make e2e` | 13 scenariuszy | tak | wynik w terminalu |
| `make audit` | te same 13 scenariuszy i porównanie z `events.ts` | tak | raport JSON, MD i HTML w `reports/` |

`make check` sprawdza kod, `make e2e` stronę, a `make audit` stronę i dokumentację z zapisem raportu.

```mermaid
sequenceDiagram
    autonumber
    box rgba(33,150,243,0.25) biblioteka
        participant PT as pytest<br/>uruchamia testy
    end
    box rgba(76,175,80,0.25) własny kod
        participant E as tests/e2e/<br/>scenariusz
    end
    box rgba(33,150,243,0.25) biblioteka
        participant PW as Playwright<br/>steruje przeglądarką
    end
    box rgba(244,67,54,0.25) produkcja
        participant S as pmdata.pl<br/>produkcja
    end
    box rgba(76,175,80,0.25) własny kod
        participant SRC as src/datalayer_audit/<br/>własny kod
    end
    box rgba(33,150,243,0.25) biblioteka
        participant P as pydantic<br/>sprawdza push
    end

    Note over PT,E: make check pomija ten scenariusz
    alt make e2e
        PT->>E: scenariusze, wynik testów w terminalu, bez raportu<br/>[Makefile · make]
    else make audit
        PT->>E: te same scenariusze, wyniki do raportu<br/>[Makefile · make]
    end
    E->>SRC: włącz blokadę GTM i podsłuch<br/>[tests/conftest.py · pytest fixtures]
    E->>PW: otwórz stronę<br/>[test_scenarios.py · Playwright]
    PW->>S: wczytuje pmdata.pl<br/>[Chromium · Playwright]
    E->>PW: kliknij „akceptuj” w banerze<br/>[test_scenarios.py · Playwright]
    PW->>S: kliknięcie<br/>[Chromium · Playwright]
    S->>SRC: dataLayer.push, podsłuch robi kopię<br/>[capture.js, capture.py · Playwright]
    rect rgba(244,67,54,0.25)
        SRC-->>S: STOP: blokuje GTM, zero ruchu do GA4<br/>[guard.py · Playwright]
    end
    E->>SRC: GTM zablokowany, kolejność i kontrakt zgodne?<br/>[test_scenarios.py · pytest]
    SRC->>P: każdy push<br/>[checks.py, contract.py · pydantic]
    P-->>SRC: zgodny albo błąd<br/>[contract.py · pydantic]
    SRC-->>E: wynik<br/>[checks.py · assert]
    E-->>PT: przeszedł, niezgodny albo utknął<br/>[tests/conftest.py, report.py · pytest]
    PT->>SRC: tylko make audit: porównaj z events.ts, zapisz JSON, MD, HTML<br/>[drift.py, report.py · Jinja2]
```

Kolory: 🟦 biblioteka, 🟩 własny kod, 🟥 produkcja i zablokowany ruch.

| Element | Co to jest (w dbt) | Co robi na diagramie | Jego kroki |
|---|---|---|---|
| 🟦 **pytest** | biblioteka z komendą (`dbt test`) | Uruchamia scenariusze i zbiera wyniki. | 1, 2, 15 |
| 🟩 `tests/e2e/` | własny kod (data tests na produkcji) | Mówi, co kliknąć i czego oczekiwać. | 3, 4, 6, 10, 14 |
| 🟦 **Playwright** | biblioteka i przeglądarka | Wykonuje polecenia na żywej stronie. | 5, 7 |
| 🟩 `src/datalayer_audit/` | własny kod (`models/` i `macros/`) | Blokuje GTM, przechwytuje pushe, porównuje je z planem, pisze raport. | 9, 11, 13 |
| 🟦 **pydantic** | biblioteka (model contracts i data tests) | Sprawdza, czy push wygląda poprawnie. | 12 |

## Do czego służą pliki Pythona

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
