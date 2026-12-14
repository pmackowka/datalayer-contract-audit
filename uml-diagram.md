# Diagram sekwencji UML: jeden scenariusz audytu

Proces w GitHub Actions: [README](README.md).

## Dwa etapy weryfikacji

```mermaid
flowchart TD
    M1(["$ make check"]):::tool
    M2(["$ make e2e"]):::tool

    subgraph E1["ETAP 1: dokumentacja ↔ kontrakt"]
        EV["events.ts<br/>repo personal-page"]:::site --> DR["drift.py<br/>nazwy i parametry"]:::own
        DR --> CMP["test_drift.py<br/>zielony albo czerwony"]:::own
    end

    C["contract.py<br/>łącznik obu etapów"]:::own

    subgraph E2["ETAP 2: kontrakt ↔ strona"]
        SC["test_scenarios.py<br/>robot klika"]:::own --> S["pmdata.pl<br/>dataLayer.push"]:::site
        S --> CAP["capture.js + capture.py<br/>zapisują każdy push"]:::own
        CAP --> AS["asercje<br/>zielony albo czerwony"]:::own
    end

    M1 --> E1
    M2 --> E2
    C -->|wzorzec do porównania| CMP
    C -->|pola, typy, wartości| AS

    classDef tool fill:#2196f340,stroke:#2196f3
    classDef own fill:#4caf5040,stroke:#4caf50
    classDef site fill:#f4433640,stroke:#f44336
```

Kolory: 🟦 komenda, 🟩 ten projekt, 🟥 strona (osobne repo i produkcja).

Push do repo strony nie uruchamia tego CI: zmianę w `events.ts` wyłapie najbliższy nocny przebieg.

## Scenariusz audytu krok po kroku

Przykład: użytkownik akceptuje zgody i klika po stronie.

Druga linia przy strzałce: [plik · narzędzie], które wykonują ten krok.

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

    alt make e2e
        PT->>E: scenariusze, pushe w terminalu, bez raportu<br/>[Makefile · make]
    else make audit
        PT->>E: te same scenariusze, wyniki do raportu<br/>[Makefile · make]
    end
    E->>SRC: włącz blokadę GTM i podsłuch<br/>[tests/conftest.py · pytest fixtures]
    E->>PW: otwórz stronę<br/>[test_scenarios.py · Playwright]
    PW->>S: wczytuje pmdata.pl<br/>[Chromium · Playwright]
    E->>PW: zaakceptuj zgody i klikaj<br/>[test_scenarios.py · Playwright]
    PW->>S: kliknięcia<br/>[Chromium · Playwright]
    S->>SRC: dataLayer.push, podsłuch robi kopię<br/>[capture.js, capture.py · Playwright]
    rect rgba(244,67,54,0.25)
        SRC-->>S: STOP: blokuje GTM, zero ruchu do GA4<br/>[guard.py · Playwright]
    end
    E->>SRC: czy kolejność i kontrakt się zgadzają?<br/>[test_scenarios.py · pytest]
    SRC->>P: każdy push<br/>[checks.py, contract.py · pydantic]
    P-->>SRC: zgodny albo błąd<br/>[contract.py · pydantic]
    SRC-->>E: wynik<br/>[checks.py · assert]
    E-->>PT: scenariusz przeszedł albo nie<br/>[test_scenarios.py · pytest]
    PT->>SRC: tylko make audit: raport JSON, MD, HTML<br/>[tests/conftest.py, report.py · Jinja2]
```

Kolory: 🟦 biblioteka, 🟩 własny kod, 🟥 produkcja i zablokowany ruch.

**Różnica:** `make e2e` służy do sprawdzania na bieżąco i pokazuje pushe w terminalu, a `make audit` uruchamia te same scenariusze i dodatkowo zapisuje raport w `reports/`.

| Element | Co to jest (w dbt) | Co robi na diagramie | Jego kroki |
|---|---|---|---|
| 🟦 **pytest** | biblioteka z komendą (`dbt test`) | Uruchamia scenariusze i zbiera wyniki. | 1, 2, 15 |
| 🟩 `tests/e2e/` | własny kod (data tests na produkcji) | Mówi, co kliknąć i czego oczekiwać. | 3, 4, 6, 10, 14 |
| 🟦 **Playwright** | biblioteka i przeglądarka | Wykonuje polecenia na żywej stronie. | 5, 7 |
| 🟩 `src/datalayer_audit/` | własny kod (`models/` i `macros/`) | Blokuje GTM, przechwytuje pushe, porównuje je z planem, pisze raport. | 9, 11, 13 |
| 🟦 **pydantic** | biblioteka (model contracts i data tests) | Sprawdza, czy push wygląda poprawnie. | 12 |
