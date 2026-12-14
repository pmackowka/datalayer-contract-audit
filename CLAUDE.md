# CLAUDE.md

## Czym jest ten projekt

Automatyczny audyt zdarzeń dataLayer pod GA4 na produkcyjnej stronie https://pmdata.pl/.
Playwright przechodzi ścieżki użytkownika, pydantic waliduje każdy push względem kontraktu.
Projekt edukacyjny i portfolio: kontrakt → przechwycenie → walidacja → raport → cykliczne
uruchamianie. Mechanizmy mają być wyjaśnione, nie tylko użyte.

## Strona docelowa (osobne repo, tylko do odczytu)

`../personal-page` (GitHub: pmackowka/personal-page). NIE edytuj.
- `src/data/events.ts` — EVENTS + EVENT_CATALOG, jedyne źródło prawdy taksonomii (8 zdarzeń).
- `src/layouts/BaseLayout.astro` — Consent Mode v2 (`gtag('consent','default')`,
  `gtag('set', …)`, `window.applyConsent`), first-party loader GTM — ścieżka tylko w `.env`/sekrecie `GTM_LOADER_GLOB`, nigdy w repo,
  delegowany listener `linkedin_click`, listener `github_click` na `a[data-github-profile]`.
- Komponenty: `ConsentBanner`, `EmailReveal`, `ChatWidget`, `Header` (hamburger < 960 px).
  Selektory z kodu albo z żywego DOM — nigdy zgadywane.

## Twarde zasady (strona jest produkcyjna)

1. Zero zanieczyszczenia GA4: każdy test blokuje loader GTM (`GTM_LOADER_GLOB`, abort). Raporty pokazują tylko kategorię i domenę zablokowanego żądania, nie ścieżkę.
2. Czat: wyłącznie otwarcie panelu (`chat_open`). NIGDY nie wysyłaj wiadomości.
3. Nawigacje wychodzące (linkedin.com, github.com, `mailto:`) przechwytuj i abortuj.
4. Sekwencyjnie, bez równoległych workerów i pętli obciążających stronę.

## Komendy

```bash
make setup      # Python 3.12, .venv, zależności, chromium-headless-shell
make check      # ruff + mypy strict + pytest (bez E2E) - ta sama bramka co CI
make e2e        # scenariusze na produkcji, bez raportu
make audit      # scenariusze + reports/audit-<data>.{json,md,html}
make audit-open # audyt + najnowszy raport w Chrome (macOS)
make help       # pełna lista celów
```

Pojedynczy test: `uv run pytest tests/test_smoke.py::test_package_is_importable -x`.

## Stan i decyzje

- Projekt gotowy (13 scenariuszy, CI zielone). Zmiany nadal małymi krokami, commit dopiero po „ok” albo „dalej” właściciela.
- Kontrakt: `contract.py` (`validate_push`); podsłuch: `capture.js` + `capture.py`; osłona: `guard.py`.
- Fixture `context` w `tests/conftest.py` zawsze instaluje osłonę; `datalayer` daje `DataLayerSpy`.
- Nawigacje wychodzące anulowane przez `preventDefault` na window — sam abort route niszczy dokument.
- Jeden pakiet zamiast workspace uv, bo kontrakt jest jeden.
- Raport: `report.py` (AuditReport liczy wszystko, widoki tylko formatują) + `report.html.j2` i `report.md.j2` (lustra; teksty tylko w `TEXT`, test symetrii pilnuje obu). Spięcie z pytest w `tests/conftest.py` przez StashKey + `pytest_sessionfinish`, włączane zmienną `AUDIT_REPORT_DIR` (`make audit`). pytest-html świadomie pominięty.
- Warstwa sieciowa (hity GA4) świadomie poza zakresem: audyt dotyczy wyłącznie dataLayer, GTM zawsze zablokowany.
- Drift: `drift.py` parsuje events.ts regexami i sprawdza sam siebie (EVENTS == klucze EVENT_CATALOG). Ścieżka z `TRACKING_PLAN_PATH`; w CI checkout personal-page fine-grained PAT (`PERSONAL_PAGE_TOKEN`), brak pliku przy `CI` = fail.
- CI: `.github/workflows/ci.yml` — `quality` (push/PR/cron), `audit` (cron 03:48 Europe/Warsaw, + dispatch, concurrency bez równoległości).

## Przejście po plikach

- Po słowie „dalej” ZAWSZE odpowiadaj zgodnie z `WZORZEC-OUTPUTU.md` (lokalny plik poza
  gitem). Przeczytaj go przed odpowiedzią, nie odtwarzaj formatu z pamięci.
- Jeden krok = jeden plik. „dalej” kończy krok: najpierw commit i push skończonego pliku,
  potem następny. Do plików nie dodajemy komentarzy objaśniających ani nagłówków z komendami,
  poza krótkim diagramem „Przepływ:” na górze pliku.

## Backlog: użyteczność w dużym e-commerce

Założenie: nad dataLayer pracuje wiele zespołów frontendowych, a raport czyta analityk.
Wdrażamy podczas przejścia po projekcie, przy pliku, w którym zmiana powstaje.

1. Raport rozróżnia „scenariusz się nie wykonał” (lokator, timeout) od „dataLayer niezgodny”.
   12.12.2026 zmiana napisu dała werdykt „Niezgodny z planem”, choć tracking tego nie uzasadniał.
   (`tests/conftest.py`, `report.py`, szablony)
2. Właściciel i waga (krytyczne / ostrzeżenie) przy zdarzeniu, w jednym rejestrze z etykietą
   (dziś `EVENT_LABELS` leży osobno w `report.py`). (`contract.py`, `report.py`)
3. Adres strony z konfiguracji (`SITE_ORIGIN`, `HOME_URL`, `base_url`): audyt na stagingu
   i po deployu, nie tylko w nocy. (`contract.py`, scenariusze, `ci.yml`)
4. E-commerce na lokalnej stronie-atrapie: `items`, `value` = suma `price * quantity`,
   `currency`, `transaction_id`, `{ecommerce: null}` (dziś kontrakt to odrzuca), dane osobowe
   w polach tekstowych. (`contract.py`, testy)
5. Warunkowo: eksport JSON Schema kontraktu, dopiero gdy zespół frontendowy chce walidować
   pushe we własnych testach.
6. Raport do przeczytania w minutę: na górze werdykt i tylko problemy; z tabeli zdarzeń znika
   kolumna „Wystąpiło w scenariuszach” (lista nazw rozpycha wiersz na cały ekran); scenariusze
   zwinięte, po rozwinięciu kroki robota i pushe (od 2026-12-14). Nowy wygląd HTML i MD.
   (`report.html.j2`, `report.md.j2`, `report.py`, `tests/test_report.py`)

Odrzucone na teraz: historia w BigQuery i dashboard (wróci przy wielu zespołach i przebiegach),
alerty Slack (mail wystarcza), równoległe workery (zasada 4), Airflow, hity sieciowe,
samonaprawiające się lokatory.

## Konwencje

- Python 3.12, uv, pydantic v2, pytest + pytest-playwright, ruff, mypy --strict.
- Kod i nazwy po angielsku, komentarze i docstringi po polsku.
- Scenariusze na żywej stronie oznaczone markerem `e2e`, poza `make check`.
- Rozbieżność żywej strony z repo (selektor, nazwa, kolejność) = ustalenie audytu, zgłaszaj, ale
  tylko gdy dotyczy elementu, od którego zależy zdarzenie (np. atrybut `data-*` z listenerem).
  Sama zmiana napisu lub struktury HTML bez wpływu na dataLayer to nie ustalenie.
- Bez commitów i pushy bez zgody właściciela (w przejściu po plikach zgodą jest „dalej”).
