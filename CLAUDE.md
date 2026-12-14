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
- Komponenty: `ConsentBanner`, `EmailReveal`, `ChatWidget`, `Header` (hamburger poniżej 68.75em = 1100 px).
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
- Raport daje dwa wyniki: dokumentacja ↔ kontrakt i strona ↔ kontrakt. `classify_failure` rozdziela `failed` (złe dane) od `not_run` (scenariusz utknął, werdykt „Audyt niepełny”). Właściciel, waga i etykieta zdarzenia w `EVENT_SPECS`.
- W `reports/` zostają trzy ostatnie przebiegi (`KEEP_REPORTS`).
- Po zgodzie scenariusz sprawdza, że loader GTM został zablokowany; inaczej przerywa sesję.
- Warstwa sieciowa (hity GA4) świadomie poza zakresem: audyt dotyczy wyłącznie dataLayer, GTM zawsze zablokowany.
- Drift: `drift.py` parsuje events.ts regexami i sprawdza sam siebie (EVENTS == klucze EVENT_CATALOG, nieczytelna linia = błąd parsera). Ścieżka z `TRACKING_PLAN_PATH`; w CI checkout personal-page fine-grained PAT (`PERSONAL_PAGE_TOKEN`), brak pliku przy `CI` = fail testu.
- CI: `.github/workflows/ci.yml`: `quality` (push, PR, cron, ręcznie) → `audit` (cron 03:48 Europe/Warsaw i ręcznie, rusza także po czerwonym `quality`, concurrency bez równoległości) → `pages`.
- Inny adres strony: `PYTEST_BASE_URL` (w CI wejście `base_url`); taki przebieg nie publikuje na Pages.

## Przejście po plikach

- Zakończone 2026-12-14 (27 z 27). Zasady z `WZORZEC-OUTPUTU.md` (lokalny plik poza gitem) wracają
  tylko, gdy właściciel zacznie przejście od nowa.
- Do plików nie dodajemy komentarzy objaśniających ani nagłówków z komendami, poza krótkim
  diagramem „Przepływ:” na górze pliku i opisami jobów w `ci.yml`.

## Backlog: użyteczność w dużym e-commerce

Założenie: nad dataLayer pracuje wiele zespołów frontendowych, a raport czyta analityk.
Punkty 1, 2, 3 i 6 są zrobione; numery zostają.

- `assert articles` w `test_scenarios.py`: pusta lista wpisów daje w raporcie „dataLayer niezgodny”,
  a to błąd scenariusza.
- Brak testu, że nowa karta z `context.new_page()` ma osłonę.
- Niesprawdzone na żywo: audyt pod innym adresem. Na localhost strona nie ładuje GTM, więc
  scenariusze ze zgodą tam nie przejdą.

4. E-commerce na lokalnej stronie-atrapie: `items`, `value` = suma `price * quantity`,
   `currency`, `transaction_id`, `{ecommerce: null}` (dziś kontrakt to odrzuca), dane osobowe
   w polach tekstowych. (`contract.py`, testy)
5. Warunkowo: eksport JSON Schema kontraktu, dopiero gdy zespół frontendowy chce walidować
   pushe we własnych testach.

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
- Bez commitów i pushy bez zgody właściciela („ok” albo „dalej”).
