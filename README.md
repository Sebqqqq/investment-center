# Sebastian · AI Investment Center

Osobisty system monitoringu portfela eToro i rynku. Zbiera dane, pilnuje progów, które sam ustawiasz, wysyła powiadomienia na iPhone'a i prowadzi zaszyfrowany panel w przeglądarce.

**Zakres:** system pokazuje dane, fakty i źródła. Nie wydaje rekomendacji kupna ani sprzedaży i nie dzieli budżetu. Nie ma też żadnej możliwości składania zleceń: klient eToro obsługuje wyłącznie odczyt (metoda GET), co sprawdza test.

## Jak to działa

```
GitHub Actions (co 15 min, działa przy wyłączonym komputerze)
  └─ src/monitor.py
       ├─ dane: eToro API (odczyt), CoinGecko, Yahoo Finance, NBP, FRED, alternative.me, CNN, DefiLlama, Google News
       ├─ wskaźniki: zmiana 24h/7d/30d, spadek od szczytu 90 dni, skok wolumenu, wynik pozycji
       ├─ alerty według progów z config/watchlist.json (bez powtórzeń, z eskalacją)
       ├─ raport miesięczny (pierwsze uruchomienie w nowym miesiącu)
       └─ zapis: data/dashboard.enc.json i data/state.enc.json (AES-256-GCM)
  └─ Telegram: powiadomienia na telefon
  └─ GitHub Pages: dashboard/index.html odszyfrowuje dane hasłem w przeglądarce
```

## Kategorie powiadomień

| | Kategoria | Kiedy |
|---|---|---|
| 🟢 | Twój próg zakupowy | cena spadła do poziomu `buy_below_pln`, który sam ustawiłeś |
| 🔵 | Do obserwacji | duży spadek, skok wolumenu lub skrajny Fear & Greed na aktywie, którego nie masz |
| 🟡 | Ostrzeżenie | spadek dzienny lub skok wolumenu na posiadanym aktywie; włamanie w obserwowanym projekcie; dźwignia/CFD w portfelu |
| 🔴 | Zagrożenie kapitału | pozycja na minusie powyżej progu; duży spadek od szczytu posiadanego aktywa; włamanie w posiadanym projekcie |
| 🟣 | Twój próg zysku | pozycja lub cena przekroczyła Twój próg |
| ⚪ | Raport | raz w miesiącu |
| ⚙️ | Awaria | źródło danych nie działa 3 razy z rzędu, błąd eToro, przerwany przebieg |

Alert zawiera: cenę w PLN, zmiany, wartość i udział pozycji, tło rynku, nagłówki z mediów jako *możliwe* przyczyny (z linkami), pytania kontrolne, źródła i przypomnienie o kosztach i podatku. Ten sam alert nie powtarza się, dopóki sytuacja się nie pogorszy albo nie minie 72 godziny.

## Status (9.12.2026)

| Funkcja | Stan |
|---|---|
| Dane rynkowe: CoinGecko, Yahoo, NBP, FRED, Fear & Greed (krypto i CNN), DefiLlama | ✅ przetestowane na żywo, ceny BTC/ETH zgodne z drugim źródłem (różnica < 0,1%) |
| Alerty, deduplikacja, scenariusze kryzysowe, alarm awarii | ✅ 31 testów offline (`python tests/test_system.py`) |
| Szyfrowanie danych i panel (komputer i iPhone) | ✅ przetestowane w przeglądarce na danych testowych |
| Raport miesięczny | ✅ generuje się (test), wysyłka czeka na Telegram |
| eToro (portfel, historia) | ✅ połączenie przetestowane na prawdziwym koncie 9.12.2026 (klucz Read; wymagany własny User-Agent, bo Cloudflare blokuje „Python-urllib”) |
| Powiadomienia Telegram | ✅ bot @Sebastian_invest_alerts_bot, wiadomość testowa dostarczona 9.12.2026 |
| Praca w chmurze co 15 min, panel online | ✅ repozytorium Sebqqqq/investment-center, przebieg z 9.12.2026 zakończony sukcesem (wszystkie źródła OK, 6 alertów); panel: https://sebqqqq.github.io/investment-center/ ; stan źródeł: data/status.json |
| Kalendarz makro | ⏳ opcjonalnie: darmowy klucz FRED |
| SEC EDGAR, Stooq | ❌ odrzucają zapytania automatyczne bez rejestracji; zastąpione Yahoo i Google News |
| Dywidendy | ❌ publiczne API eToro ich nie udostępnia |

## Konfiguracja: kroki dla Ciebie

### 1. Klucz eToro (tylko odczyt)
1. W przeglądarce (nie w aplikacji) zaloguj się na eToro.
2. Ustawienia, Trading, API Key Management (lub przez https://api-portal.etoro.com).
3. Utwórz klucz dla środowiska **Real**, uprawnienie **Read**. Nie wybieraj Write.
4. Skopiuj Public API Key i User Key (User Key pokazuje się tylko raz). **Nie wklejaj ich do czatu.** Trafią tylko do GitHub Secrets.

### 2. Bot Telegram
1. Zainstaluj Telegram na iPhonie, napisz do `@BotFather`: `/newbot`, skopiuj token.
2. Napisz cokolwiek do swojego bota.
3. Na komputerze: `python tools/telegram_chat_id.py`, wklej token. Dostaniesz wiadomość testową i swój `TELEGRAM_CHAT_ID`.

### 3. GitHub (praca przy wyłączonym komputerze)
1. Załóż darmowe konto na github.com i repozytorium **publiczne** (np. `investment-center`).
   Publiczne, bo daje bez limitu minut Actions i darmowe GitHub Pages. Kod nie zawiera nic prywatnego, a dane portfela są w repozytorium wyłącznie zaszyfrowane.
2. Wgraj zawartość tego folderu (bez folderu `data/`).
3. Settings, Secrets and variables, Actions, New repository secret:

| Sekret | Wartość |
|---|---|
| `DASHBOARD_PASSWORD` | długie hasło do panelu (min. 16 znaków, najlepiej z menedżera haseł) |
| `ETORO_API_KEY`, `ETORO_USER_KEY` | z kroku 1 |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | z kroku 2 |
| `PRIVATE_CONFIG` | np. `{"deposits":[{"date":"2026-01-15","pln":300}],"emergency_fund_pln":10000,"debts_pln":0}` |
| `FRED_API_KEY` | opcjonalnie, darmowy: https://fred.stlouisfed.org/docs/api/api_key.html |

4. Settings, Pages: Source „Deploy from a branch”, gałąź `main`, folder `/ (root)`.
5. Actions, „Monitoring rynku”, Run workflow (zaznacz raport, żeby od razu go dostać).
6. Panel: `https://<login>.github.io/<repozytorium>/` . Na iPhonie: Safari, Udostępnij, Do ekranu początkowego.

## Ustawienia

- `config/watchlist.json`: obserwowane aktywa, Twoje progi cenowe (`buy_below_pln`, `take_profit_above_pln`), progi alertów, budżet. Pozycje z eToro dochodzą same.
- Kryptowaluty mają identyfikator CoinGecko (`id`), pozostałe symbol Yahoo (np. `AAPL`, `VWCE.DE`, `GC=F`).

## Bezpieczeństwo

- Klucze tylko w GitHub Secrets (szyfrowane przez GitHub, niewidoczne w logach). Żaden klucz nie jest zapisany w plikach.
- Klucz eToro z uprawnieniem Read; kod nie ma funkcji zapisu.
- Dane w repozytorium: AES-256-GCM, klucz z hasła przez PBKDF2-SHA256 (310 000 iteracji). Bez hasła są bezużyteczne.
- Hasło panelu zna tylko GitHub Secrets i Ty. Opcja „Zapamiętaj” trzyma je w pamięci przeglądarki tego urządzenia.
- Strona ma `noindex`, więc wyszukiwarki jej nie indeksują.

## Ograniczenia

- GitHub uruchamia harmonogram „w miarę możliwości”: realnie co 15 do 30 minut, przy dużym obciążeniu rzadziej.
- Yahoo Finance i CNN Fear & Greed to nieoficjalne endpointy: mogą przestać działać bez ostrzeżenia. System wtedy wyśle ⚙️ i działa dalej.
- Darmowe CoinGecko ma limity zapytań; historia cen pobierana jest raz na 12 godzin.
- Wiadomości to nagłówki z Google News: system nie ocenia ich wiarygodności, podaje je jako możliwe przyczyny.
- Nie ma tu analizy „czy kupić”: system ostrzega i dostarcza danych, decyzję podejmujesz Ty.

## Uruchomienie lokalne

```powershell
pip install -r requirements.txt
$env:DASHBOARD_PASSWORD = "twoje-haslo"
python src/monitor.py --dry-run     # bez wysyłki powiadomień
python tests/test_system.py         # testy
python tests/inspect_data.py        # podgląd danych i kontrola cen
```

## Dziennik prac

- **9.12.2026:** weryfikacja API eToro (oficjalne, klucz Read), test źródeł danych, monitor, alerty, raport, szyfrowany panel, workflow GitHub Actions, testy (31/31). Czeka na: klucz eToro, bota Telegram, konto GitHub.
- **9.12.2026:** klucz eToro (Read, „Odczyt wszystkich”) utworzony i przetestowany lokalnie: portfel, pozycje i historia odczytane. Poprawka: nagłówek User-Agent (Cloudflare 1010). Czeka na: bota Telegram, konto GitHub.
- **9.12.2026:** bot Telegram działa (wiadomość testowa dostarczona, token wymieniony przez /revoke). Czeka na: konto GitHub.
- **9.12.2026:** wdrożenie na GitHub (Sebqqqq/investment-center), sekrety i Pages ustawione. Pierwszy przebieg padł na zerwanym połączeniu; dodano ponawianie wysyłki, zapis stanu po alertach, zapas EBC, status.json. Drugi przebieg OK, ale pobieranie trwało 8 min: dodano równoległe Yahoo i pomiar czasu źródeł. Do sprawdzenia: czas kolejnych przebiegów w status.json.
