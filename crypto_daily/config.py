import threading
from pathlib import Path

# Dossiers
CACHE_DIR = Path("cache")
OUT_DIR = Path("out")
META_DIR = OUT_DIR / "meta"

# YouTube
YOUTUBE_FEED_BY_CHANNEL_ID = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
TIMEDTEXT_URL = "https://www.youtube.com/api/timedtext"
LEMNOS_API = "https://yt.lemnoslife.com/channels"
PREFERRED_SUB_LANGS = ["fr", "fr-FR", "en", "en-US", "en-GB"]
LANG_TRY_ORDER = PREFERRED_SUB_LANGS[:]
YT_CAPTION_SEM = threading.Semaphore(4)

# Réseau
REQUEST_TIMEOUT = 20  # sera overridé par les args

# Chaînes par défaut
DEFAULT_CHANNELS = [
    {"name": "Cryptolize",        "handle_or_id": "@Cryptolyze"},
    {"name": "Crypto Le Trone",   "handle_or_id": "@CryptoLeTrone"},
    {"name": "Lexa Moon Crypto",   "handle_or_id": "@lexa_moon_crypto"},
    {"name": "Julien Roman",   "handle_or_id": "@JulienRoman"},
    {"name": "Cryptoast Academy",   "handle_or_id": "@cryptoastacademy"},
    {"name": "Hasheur",           "handle_or_id": "@Hasheur"},
    {"name": "Journal du Coin",   "handle_or_id": "@JournalduCoinFR"},
    {"name": "Cryptoast",         "handle_or_id": "@cryptoastacademy"},
    {"name": "CTO Larsson",       "handle_or_id": "@CTOLARSSON"},
    {"name": "Coin Bureau",       "handle_or_id": "@CoinBureau"},
    {"name": "Benjamin Cowen",    "handle_or_id": "@intothecryptoverse"},
    {"name": "Credible Crypto",   "handle_or_id": "@CredibleCrypto"},
    {"name": "Crypto Banter",     "handle_or_id": "@CryptoBanterGroup"},
    {"name": "InvestAnswers",     "handle_or_id": "@InvestAnswers"},
    {"name": "The Defiant",       "handle_or_id": "@TheDefiant"},
]

# Marché / actifs couverts
ASSETS = [
    ("BTCUSDT", "bitcoin"),
    ("ETHUSDT", "ethereum"),
    ("SOLUSDT", "solana"),
    ("BNBUSDT", "binancecoin"),
]

# Paramètres d’ordres par actif (eps = pourcentages)
ASSET_PARAMS = {
    "BTCUSDT": {"trigger_eps": 0.0015, "sl_eps": 0.0025, "tp1": 0.005, "tp2": 0.012},
    "ETHUSDT": {"trigger_eps": 0.0020, "sl_eps": 0.0030, "tp1": 0.007, "tp2": 0.018},
    "SOLUSDT": {"trigger_eps": 0.0040, "sl_eps": 0.0060, "tp1": 0.015, "tp2": 0.035},
    "BNBUSDT": {"trigger_eps": 0.0030, "sl_eps": 0.0045, "tp1": 0.010, "tp2": 0.025},
}

# Gestion du risque (exemple)
RISK_PER_TRADE = 0.005    # 0.5% portefeuille
PORTFOLIO_USD = 10000.0   # à ajuster

# News RSS
NEWS_FEEDS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://www.theblock.co/rss",
    "https://decrypt.co/feed",
    "https://bitcoinmagazine.com/feed",
    "https://www.sec.gov/news/pressreleases.rss",
    "https://www.amf-france.org/fr/toutes-les-actualites/communiques?type=communique&format=xml",
]

# Fichiers manuels optionnels
MACRO_EVENTS_MANUAL = META_DIR / "macro_events.csv"          # calendrier macro manuel
# META_DIR / f"etf_flows_{YYYY-MM-DD}.csv"                   # flux ETF manuel
