# Diagram sekwencji UML: uruchomienie → audyt → raport

Cały przebieg: bramka jakości, scenariusze na produkcji z zablokowanym GTM, raport i publikacja. Opis projektu: [README](README.md).

Diagram pokazuje przebieg z włączonym workflow; harmonogram jest wstrzymany.

```mermaid
sequenceDiagram
    autonumber
    actor FE as Frontend
    actor A as Analityk
    participant GH as :GitHubActions
    participant PP as :RepoPersonalPage
    participant PT as :Pytest
    participant SC as :Scenariusz
    participant OS as :NetworkGuard
    participant BR as :Przegladarka
    participant WWW as :PmdataPl
    participant SPY as :DataLayerSpy
    participant CT as :Contract
    participant DR as :Drift
    participant R as :Report
    participant PG as :GitHubPages

    Note over FE,PG: Zmiany na stronie, nie uruchamiają audytu

    opt frontend zmienia stronę albo tracking plan
        FE-)PP: push zmian, w tym src/data/events.ts
        FE-)WWW: wdrożenie strony
    end

    Note over FE,PG: Etap 1: uruchomienie i bramka jakości

    opt GitHub Actions
        alt push do main albo pull request
            A-)GH: push albo pull request
        else uruchomienie ręczne
            A-)GH: gh workflow run CI, opcjonalnie base_url
        else harmonogram
            GH-)GH: 03:48 Europe/Warsaw
        end
        GH->>PP: job quality: pobierz src/data/events.ts
        PP--)GH: events.ts
    end

    opt job quality albo make check lokalnie
        alt GitHub Actions
            GH->>PT: make check: po ruff i mypy testy bez e2e
        else lokalnie
            A->>PT: make check: po ruff i mypy testy bez e2e
        end
        PT->>DR: test_drift.py: porównaj plan z kontraktem
        DR->>PP: odczytaj events.ts
        PP--)DR: nazwy zdarzeń i parametry
        DR->>CT: TRACKING_PLAN_EVENTS, event_params
        CT--)DR: zdarzenia i parametry z kontraktu
        DR--)PT: lista różnic
        alt GitHub Actions
            PT--)GH: zielony albo czerwony
        else lokalnie
            PT--)A: zielony albo czerwony
        end
    end

    Note over FE,PG: Etap 2: scenariusze na produkcji

    opt cron, ręcznie w Actions albo make e2e i make audit lokalnie
        alt GitHub Actions, także po czerwonym quality
            GH->>PP: job audit: pobierz src/data/events.ts
            alt plik pobrany
                PP--)GH: events.ts
            else błąd pobrania
                PP--)GH: błąd, job idzie dalej
            end
            GH->>PT: make audit
        else lokalnie
            A->>PT: make audit albo make e2e
        end

        loop 13 scenariuszy, po kolei
            PT->>OS: install(context): blokady i anulowanie wyjść
            OS--)PT: kontekst z osłoną
            PT->>SPY: DataLayerSpy(page): capture.js przed kodem strony
            SPY--)PT: podsłuch gotowy
            PT->>SC: uruchom test
            SC->>BR: goto, opcjonalnie zgoda w localStorage
            BR->>WWW: pobierz stronę
            WWW--)BR: HTML i skrypty
            WWW-)SPY: gtag consent default
            opt scenariusz klika
                SC->>BR: kliknij element strony
                BR-)WWW: zdarzenie click
            end
            opt decyzja o zgodach, z banera albo zapisana
                WWW-)SPY: gtag consent update, cookie_consent_update
            end
            opt zgoda analityczna udzielona
                WWW-)SPY: dataLayer.push zgody analitycznej i zdarzeń
                WWW->>OS: żądanie loadera GTM
                OS--)WWW: abort
            end
            opt link do LinkedIn, GitHuba albo mailto
                BR->>OS: kliknięcie w link wychodzący
                OS--)BR: preventDefault, bez nawigacji
            end
            SC->>SPY: pushes()
            SPY--)SC: lista pushy
            opt scenariusz waliduje kontrakt
                SC->>CT: assert_contract(pushy)
                CT--)SC: lista błędów
            end
            alt po zgodzie brak zablokowanego loadera GTM
                SC--)PT: not_run, przerwij sesję
            else osłona działa
                SC--)PT: passed, failed albo not_run
            end
            PT->>SPY: teardown: pushes()
            SPY--)PT: pushe do raportu
            PT->>OS: labels
            OS--)PT: kategoria i domena blokad
        end

        Note over FE,PG: Etap 3: raport

        opt ustawione AUDIT_REPORT_DIR, czyli make audit
            PT->>CT: push_records: validate_push każdego pusha
            CT--)PT: błąd kontraktu albo brak
            PT->>DR: plan_in_sync
            opt plik events.ts istnieje
                DR->>PP: odczytaj events.ts
                PP--)DR: tracking plan
            end
            DR--)PT: zgodny, niezgodny albo nie sprawdzono
            PT->>R: write_report(AuditReport)
            R->>R: problemy, wskaźniki, werdykt
            R->>R: zapisz JSON, MD, HTML i zostaw 3 ostatnie przebiegi
            R--)PT: ścieżki raportów
        end

        alt GitHub Actions
            PT--)GH: kod wyjścia
        else lokalnie
            PT--)A: wynik w terminalu
        end
    end

    Note over FE,PG: Etap 4: publikacja i reakcja

    opt po jobie audit
        GH->>R: odczytaj raport MD i HTML
        R--)GH: pliki z reports/
        GH->>GH: podsumowanie joba i artefakt na 30 dni
        opt puste base_url
            GH->>PG: job pages: opublikuj raport HTML
            PG--)GH: adres strony z raportem
        end
    end

    opt przebieg w Actions czerwony
        GH-)A: e-mail o porażce
    end

    alt po przebiegu w Actions
        A->>PG: otwórz raport
        PG--)A: raport HTML
    else po make audit lokalnie
        A->>R: make open-report albo make audit-open
        R--)A: raport HTML w Chrome
    end

    opt raport wskazuje frontend
        A-)FE: przekaż problem z raportu
    end
```
