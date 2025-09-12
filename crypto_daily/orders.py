from typing import List, Dict, Any, Tuple
from pathlib import Path
from .config import ASSET_PARAMS, OUT_DIR, RISK_PER_TRADE, PORTFOLIO_USD

def infer_regime(mkt_row: Dict[str, Any], macro: Dict[str, Any], deriv_row: Dict[str, Any]) -> str:
    rr = mkt_row.get("range_ratio") or 0
    d1 = mkt_row.get("d1_pct") or 0
    funding = deriv_row.get("funding") or 0
    has_macro = bool(macro.get("events"))
    if has_macro: return "NEWS"
    if rr >= 1.2 and d1 >= 1.0 and funding >= 0: return "TREND_UP"
    if rr >= 1.2 and d1 <= -1.0 and funding <= 0: return "TREND_DOWN"
    if rr < 0.8 and abs(d1) < 1.5: return "RANGE"
    return "NEUTRAL"

def position_size(entry: float, sl: float) -> float:
    risk_dollars = PORTFOLIO_USD * RISK_PER_TRADE
    per_unit_risk = abs(entry - sl)
    if per_unit_risk <= 0: return 0.0
    qty = risk_dollars / per_unit_risk
    return round(qty, 6)

def build_orders_for_symbol(symbol: str, levels: List[float], mkt: Dict[str, Any], derivs: Dict[str, Any], macro: Dict[str, Any]) -> List[Dict[str, Any]]:
    px = mkt.get("close")
    if not px or not levels: return []
    params = ASSET_PARAMS.get(symbol, ASSET_PARAMS["BTCUSDT"])
    eps_trig = params["trigger_eps"]; eps_sl = params["sl_eps"]
    tp1p = params["tp1"]; tp2p = params["tp2"]
    regime = infer_regime(mkt, macro, derivs)
    orders = []
    near = sorted(levels, key=lambda v: abs(v - px))[:2]
    for lv in near:
        if lv > px:  # breakout long
            trigger = lv * (1 + eps_trig); sl = lv * (1 - eps_sl)
            tp1 = trigger * (1 + tp1p); tp2 = trigger * (1 + tp2p)
            qty = position_size(trigger, sl)
            orders.append({
                "symbol": symbol, "side": "BUY", "type": "STOP_MARKET",
                "trigger": round(trigger, 2), "entry": round(trigger, 2),
                "sl": round(sl, 2), "tp1": round(tp1, 2), "tp2": round(tp2, 2),
                "size": qty, "reason": f"Breakout above {lv:.2f} [{regime}]"
            })
        else:        # breakdown short
            trigger = lv * (1 - eps_trig); sl = lv * (1 + eps_sl)
            tp1 = trigger * (1 - tp1p); tp2 = trigger * (1 - tp2p)
            qty = position_size(sl, trigger)
            orders.append({
                "symbol": symbol, "side": "SELL", "type": "STOP_MARKET",
                "trigger": round(trigger, 2), "entry": round(trigger, 2),
                "sl": round(sl, 2), "tp1": round(tp1, 2), "tp2": round(tp2, 2),
                "size": qty, "reason": f"Breakdown below {lv:.2f} [{regime}]"
            })
    if macro.get("events"):
        for o in orders:
            o["size"] = round(o["size"] * 0.6, 6)
            o["reason"] += " | Macro risk"
    return orders

def write_orders(bundle_date, orders: List[Dict[str, Any]], out_dir: Path) -> Tuple[Path, Path]:
    csv_path = out_dir / "orders_today.csv"
    delta_path = out_dir / "orders_delta.txt"
    header = ["date","symbol","side","type","trigger","entry","sl","tp1","tp2","size","reason","carry"]
    prev_lines = []
    if csv_path.exists():
        prev_lines = [ln.strip().split(";") for ln in csv_path.read_text(encoding="utf-8").splitlines()[1:]]
    if not csv_path.exists():
        csv_path.write_text(";".join(header)+"\n", encoding="utf-8")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(";".join(header)+"\n")
        for o in orders:
            f.write(";".join([
                bundle_date.isoformat(), o["symbol"], o["side"], o["type"],
                str(o["trigger"]), str(o["entry"]), str(o["sl"]), str(o["tp1"]), str(o["tp2"]),
                str(o["size"]), o.get("reason","").replace(";","/"), "0"
            ]) + "\n")
    msgs = []
    def near(a,b):
        try: return abs(float(a)/float(b)-1.0) < 0.003
        except: return False
    for o in orders:
        sym = o["symbol"]; trig = o["trigger"]
        matches = [pl for pl in prev_lines if len(pl)>4 and pl[1]==sym and near(pl[4], trig)]
        if matches: msgs.append(f"Carry {sym}: trigger ~={trig} (setup intact)")
        else: msgs.append(f"New {sym}: trigger {trig} ({o['reason']})")
    delta_path.write_text("\n".join(msgs), encoding="utf-8")
    return csv_path, delta_path
