import sys, json, time, random, logging, re
from pathlib import Path
from typing import Optional, Dict, Any, List
import requests

from .config import CACHE_DIR, OUT_DIR, META_DIR, REQUEST_TIMEOUT

logger = logging.getLogger("crypto_ingest")
_handler = logging.StreamHandler(sys.stdout)
_formatter = logging.Formatter("[%(levelname)s] %(asctime)s %(message)s", "%H:%M:%S")
_handler.setFormatter(_formatter)
logger.addHandler(_handler)
logger.setLevel(logging.INFO)

# HTTP session with retries
_session = None
def http_session():
    global _session
    if _session is None:
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        s = requests.Session()
        retry = Retry(
            total=3, connect=3, read=3, backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "HEAD"])
        )
        s.headers.update({"User-Agent": "Mozilla/5.0"})
        s.mount("https://", HTTPAdapter(max_retries=retry))
        s.mount("http://", HTTPAdapter(max_retries=retry))
        _session = s
    return _session

def request_with_backoff(url: str, params: Optional[Dict[str, str]] = None, timeout: int = REQUEST_TIMEOUT, max_tries: int = 5) -> requests.Response:
    s = http_session()
    base = 0.6
    tries = 0
    while True:
        tries += 1
        r = s.get(url, params=params, timeout=timeout)
        if r.status_code != 429 and r.status_code < 500:
            return r
        if tries >= max_tries:
            return r
        sleep_s = base * (2.0 ** (tries - 1)) + random.uniform(0, 0.6)
        logger.debug("HTTP %s on %s (try %d/%d) -> sleeping %.2fs", r.status_code, url, tries, max_tries, sleep_s)
        time.sleep(sleep_s)

def ensure_dirs():
    for p in [CACHE_DIR, OUT_DIR, META_DIR]:
        p.mkdir(parents=True, exist_ok=True)
