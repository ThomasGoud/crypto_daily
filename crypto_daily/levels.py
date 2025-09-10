import re
from typing import Dict, List
from .config import ASSETS
from .market import binance_price
from .utils import logger

LEVEL_PAT = re.compile(r"\b(\d{3,6}(?:[.,]\d{1,2})?)\b")

def extract_levels_from_docs(docs, symbol_hint: str = "BTCUSDT") -> Dict[str, List[float]]:
    out: Dict[str, List[float]] = {s: [] for s,_ in ASSETS}
    for d in docs:
        text = d.transcript or ""
        title = (d.title or "").upper()
        syms = []
        for s,_ in ASSETS:
            base = s.replace("USDT","")
            if base in title:
                syms.append(s)
        if not syms: syms = [symbol_hint]
        nums = []
        for m in LEVEL_PAT.finditer(text.replace(",", "")):
            try:
                v = float(m.group(1))
                if v > 10: nums.append(v)
            except:  # noqa
                pass
        if not nums: continue
        for s in syms:
            existing = out[s]
            for v in nums:
                if not any(abs(v-e)/e < 0.001 for e in existing if e):
                    existing.append(v)
    for s,_ in ASSETS:
        try:
            px = binance_price(s)
            kept = sorted(sorted(out[s], key=lambda v: abs(v-px))[:6])
            out[s] = kept
        except Exception:
            out[s] = sorted(out[s])[:6]
    logger.info("Levels extracted: %s", {k: len(v) for k,v in out.items()})
    return out
