from typing import List, Dict, Any, Optional, Tuple
from .utils import request_with_backoff, logger
from .config import OUT_DIR, ASSETS

def binance_klines(symbol: str, interval: str = "1h", limit: int = 500) -> List[Dict[str, Any]]:
    url = "https://api.binance.com/api/v3/klines"
    r = request_with_backoff(url, params={"symbol": symbol, "interval": interval, "limit": limit})
    if r.status_code != 200:
        raise RuntimeError(f"Binance klines fail {symbol} {r.status_code}")
    out = []
    for row in r.json():
        out.append({
            "t_open": int(row[0]),
            "open": float(row[1]), "high": float(row[2]), "low": float(row[3]), "close": float(row[4]),
            "volume": float(row[5]), "t_close": int(row[6])
        })
    return out

def binance_price(symbol: str) -> float:
    r = request_with_backoff("https://api.binance.com/api/v3/ticker/price", params={"symbol": symbol})
    j = r.json(); return float(j["price"])

def binance_funding(symbol: str) -> Tuple[float, int]:
    r = request_with_backoff("https://fapi.binance.com/fapi/v1/premiumIndex", params={"symbol": symbol})
    j = r.json(); return float(j.get("lastFundingRate", 0.0)), int(j.get("time", 0))

def coingecko_supply(coin_id: str) -> Optional[float]:
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}"
    r = request_with_backoff(url, params={"localization":"false","tickers":"false","market_data":"true","community_data":"false","developer_data":"false","sparkline":"false"})
    if r.status_code != 200: return None
    j = r.json(); md = j.get("market_data") or {}
    return (md.get("circulating_supply") or None)

def true_range(h: float, l: float, prev_close: float) -> float:
    return max(h-l, abs(h - prev_close), abs(l - prev_close))

def atr_from_klines(kl: List[Dict[str, Any]], period: int = 14) -> Optional[float]:
    if len(kl) < period + 1: return None
    trs = []
    for i in range(1, len(kl)):
        trs.append(true_range(kl[i]["high"], kl[i]["low"], kl[i-1]["close"]))
    if len(trs) < period: return None
    return sum(trs[-period:]) / period

def day_change_from_klines(kl: List[Dict[str, Any]]) -> Optional[float]:
    if len(kl) < 25: return None
    close_now = kl[-1]["close"]; close_prev = kl[-25]["close"]
    return 100.0 * (close_now/close_prev - 1.0)

def range_ratio_last_24h(kl: List[Dict[str, Any]], atr: Optional[float]) -> Optional[float]:
    if not kl or not atr or atr == 0: return None
    last_24 = kl[-24:]
    hh = max(c["high"] for c in last_24); ll = min(c["low"] for c in last_24)
    return (hh - ll) / atr

def market_metrics_for_symbol(symbol: str, gecko_id: str) -> Dict[str, Any]:
    try:
        kl = binance_klines(symbol, interval="1h", limit=300)
        atr = atr_from_klines(kl, period=14)
        d1 = day_change_from_klines(kl)
        rr = range_ratio_last_24h(kl, atr)
        close = kl[-1]["close"]
        ma20 = sum(c["close"] for c in kl[-20:]) / 20 if len(kl) >= 20 else None
        ma50 = sum(c["close"] for c in kl[-50:]) / 50 if len(kl) >= 50 else None
        above_ma20 = int(close > (ma20 or close))
        above_ma50 = int(close > (ma50 or close))
        return {
            "symbol": symbol, "gecko_id": gecko_id, "close": close,
            "d1_pct": d1, "atr1h14": atr, "range_ratio": rr,
            "above_ma20": above_ma20, "above_ma50": above_ma50
        }
    except Exception as e:
        logger.warning("market_metrics_for_symbol %s failed: %s", symbol, e)
        return {"symbol": symbol, "gecko_id": gecko_id}

def derivs_metrics_for_symbol(symbol: str) -> Dict[str, Any]:
    try:
        funding, ts = binance_funding(symbol)
    except Exception as e:
        logger.warning("funding fail %s: %s", symbol, e); funding, ts = None, 0
    try:
        spot = binance_price(symbol); perp = binance_price(symbol)  # proxy
        basis = (perp - spot) / spot if spot else None
    except Exception as e:
        logger.warning("basis fail %s: %s", symbol, e); basis = None
    return {"symbol": symbol, "funding": funding, "funding_ts": ts, "perp_basis": basis}

# Writes
def write_market_daily(bundle_date, rows: List[Dict[str, Any]]):
    p = OUT_DIR / "market_daily.csv"
    header = ["date","symbol","close","d1_pct","atr1h14","range_ratio","above_ma20","above_ma50"]
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists(): p.write_text(";".join(header)+"\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(";".join([
                bundle_date.isoformat(), r.get("symbol",""),
                str(r.get("close","")), str(r.get("d1_pct","")), str(r.get("atr1h14","")),
                str(r.get("range_ratio","")), str(r.get("above_ma20","")), str(r.get("above_ma50","")),
            ]) + "\n")
    return p

def write_derivs_daily(bundle_date, rows: List[Dict[str, Any]]):
    p = OUT_DIR / "derivs_daily.csv"
    header = ["date","symbol","funding","perp_basis"]
    if not p.exists(): p.write_text(";".join(header)+"\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(";".join([
                bundle_date.isoformat(), r.get("symbol",""),
                str(r.get("funding","")), str(r.get("perp_basis","")),
            ]) + "\n")
    return p
