import json
from typing import Dict, Any, List
import feedparser
from .config import META_DIR, OUT_DIR, NEWS_FEEDS, MACRO_EVENTS_MANUAL
from .utils import logger
from .market import coingecko_supply

def read_manual_etf_flows(bundle_date) -> Dict[str, Any]:
    path = META_DIR / f"etf_flows_{bundle_date.isoformat()}.csv"
    if not path.exists():
        return {"btc_etf_flow": None, "eth_etf_flow": None}
    try:
        rows = path.read_text(encoding="utf-8").strip().splitlines()
        if len(rows) >= 2:
            parts = rows[1].split(";")
            return {"btc_etf_flow": float(parts[1] or 0.0), "eth_etf_flow": float(parts[2] or 0.0)}
    except Exception as e:
        logger.warning("read_manual_etf_flows failed: %s", e)
    return {"btc_etf_flow": None, "eth_etf_flow": None}

def stablecoin_supply_changes() -> Dict[str, Any]:
    out = {}
    for coin_id, key in [("tether", "usdt"), ("usd-coin", "usdc")]:
        try:
            now = coingecko_supply(coin_id)
            cache_file = META_DIR / f"supply_{coin_id}.json"
            prev = None
            if cache_file.exists():
                prev = json.loads(cache_file.read_text()).get("supply")
            out[f"{key}_supply"] = now
            out[f"{key}_supply_delta_pct"] = (100.0*(now/prev - 1.0)) if (prev and now) else None
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps({"supply": now}), encoding="utf-8")
            except Exception:
                pass
        except Exception as e:
            logger.warning("stablecoin_supply %s failed: %s", coin_id, e)
            out[f"{key}_supply"] = None
            out[f"{key}_supply_delta_pct"] = None
    return out

def macro_today(bundle_date):
    events = []
    if MACRO_EVENTS_MANUAL.exists():
        try:
            for line in MACRO_EVENTS_MANUAL.read_text(encoding="utf-8").splitlines()[1:]:
                d, ev, t, note, rw = (line.split(";") + ["","","",""])[:5]
                if d.strip() == bundle_date.isoformat():
                    events.append({"event": ev, "time": t, "note": note, "risk_window_min": int(rw or "0")})
        except Exception as e:
            logger.warning("macro_today read failed: %s", e)
    return {"date": bundle_date.isoformat(), "events": events}

def fetch_news_headlines(max_items: int = 30) -> List[Dict[str, Any]]:
    items = []
    for feed in NEWS_FEEDS:
        try:
            fp = feedparser.parse(feed)
            for e in fp.entries[:max_items//len(NEWS_FEEDS)+1]:
                items.append({
                    "title": e.get("title", "").strip(),
                    "source": fp.feed.get("title", "rss"),
                    "link": e.get("link"),
                    "published": e.get("published", "")
                })
        except Exception as ex:
            logger.debug("RSS fail %s: %s", feed, ex)
    return items[:max_items]

# Writers
def write_flows_daily(bundle_date, flows: Dict[str, Any]):
    p = OUT_DIR / "flows_daily.csv"
    header = ["date","btc_etf_flow","eth_etf_flow","usdt_supply","usdt_supply_delta_pct","usdc_supply","usdc_supply_delta_pct"]
    if not p.exists(): p.write_text(";".join(header)+"\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        f.write(";".join([
            bundle_date.isoformat(),
            str(flows.get("btc_etf_flow","")), str(flows.get("eth_etf_flow","")),
            str(flows.get("usdt_supply","")), str(flows.get("usdt_supply_delta_pct","")),
            str(flows.get("usdc_supply","")), str(flows.get("usdc_supply_delta_pct","")),
        ]) + "\n")
    return p

def write_macro_daily(bundle_date, data: Dict[str, Any]):
    p = OUT_DIR / f"macro_{bundle_date.isoformat()}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p

def write_news_daily(bundle_date, items: List[Dict[str, Any]]):
    p = OUT_DIR / "news_daily.csv"
    header = ["date","time","source","title","link"]
    if not p.exists(): p.write_text(";".join(header)+"\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        for it in items:
            f.write(";".join([
                bundle_date.isoformat(),
                it.get("published",""),
                (it.get("source") or "").replace(";","/"),
                (it.get("title") or "").replace(";","/"),
                it.get("link","") or "",
            ]) + "\n")
    return p
