# Crypto YouTube Daily — Ingest + Metrics + Orders

Pipeline rapide et robuste pour :
- **Ingestion YouTube crypto** (sous-titres via `timedtext` avec backoff, fallback `yt-dlp`)
- **Bundle quotidien** (JSONL/CSV/TXT) pour analyse
- **Métriques marché** (Δ1D, ATR, range ratio, MAs)
- **Dérivés** (funding, basis proxy)
- **Flows & Macro/News** (ETF manuel, Δ supply USDT/USDC, calendrier macro manuel, headlines RSS)
- **Extraction de niveaux** depuis les transcripts
- **Moteur d’ordres** (templates breakout/breakdown, sizing, réduction en mode macro)
- **Orchestrateur journalier** (produit `orders_today.csv` + `orders_delta.txt`)

## 🧠 Structure globale (comment ça s’emboîte)
```
config.py:
    Tous les réglages centralisés : dossiers, chaînes par défaut, actifs suivis, paramètres d’ordres, flux RSS, fichiers manuels.

utils.py:
    Infra générique : logging, HTTP session avec retries/backoff, création des dossiers.

youtube_ingest.py:
    Ingestion YouTube :
        résolution @handle -> UCID, RSS → entrées,
        récupération sous-titres (timedtext rapide avec semaphore, fallback yt_dlp),
        VideoDoc (dataclass), compose_daily_bundle(...) (JSONL/CSV/TXT),
        sélection Shorts/Longs, validation des chaînes.

market.py:
    Données marché & dérivés (Binance + CoinGecko) :
        OHLC/ATR/Δ1D/range_ratio/MA,
        funding et basis proxy,
        écriture market_daily.csv, derivs_daily.csv.
      flows_macro_news.py

Flows & calendrier/news (light) :
    flux ETF manuel par jour (CSV),
    Δ supply USDT/USDC (CoinGecko),
    macro manuel par jour (CSV),
    headlines RSS,
    écriture flows_daily.csv, macro_YYYY-MM-DD.json, news_daily.csv.

levels.py
    Extraction de niveaux (heuristique) depuis les transcripts/titres → niveaux par actif, filtrés autour du spot.

orders.py
    Moteur d’ordres :

détermination régime (TREND/RANGE/NEWS),
    génération templates breakout/breakdown, sizing par risque, réduction taille si macro,
    écriture orders_today.csv + orders_delta.txt (diff vs veille simple).

orchestrator.py
    Orchestration d’une journée : calcule marché/dérivés/flows/macro/news → niveaux → ordres.

cli.py
    Point d’entrée CLI : parse args, lance ingestion YouTube, compose le bundle, puis lance l’orchestrateur.
```

▶️ Lancer
```bash
pip install yt-dlp feedparser requests python-dateutil
python cli.py --days 2 --per-channel 3 --workers 6 --log-level INFO
# (optionnel)
python cli.py --since "2025-09-06" --per-channel 2
```

Fichiers produits (dans out/) :
```
daily_YYYY-MM-DD.jsonl, meta/videos_YYYY-MM-DD.csv, daily_YYYY-MM-DD.txt
market_daily.csv, derivs_daily.csv, flows_daily.csv
macro_YYYY-MM-DD.json, news_daily.csv
orders_today.csv, orders_delta.txt
```