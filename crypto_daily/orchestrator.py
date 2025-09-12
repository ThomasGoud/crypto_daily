from typing import List, Dict, Any
import datetime as dt
from .config import ASSETS, OUT_DIR
from .utils import logger
from .market import market_metrics_for_symbol, derivs_metrics_for_symbol, write_market_daily, write_derivs_daily
from .flows_macro_news import (
    read_manual_etf_flows, stablecoin_supply_changes, macro_today, fetch_news_headlines,
    write_flows_daily, write_macro_daily, write_news_daily
)
from .levels import extract_levels_from_docs
from .orders import build_orders_for_symbol, write_orders

def run_daily_metrics_and_orders(all_docs, bundle_date: dt.date) -> None:
    # 1) Marché & dérivés
    mkt_rows, der_rows = [], []
    for sym, gid in ASSETS:
        mkt_rows.append(market_metrics_for_symbol(sym, gid))
        der_rows.append(derivs_metrics_for_symbol(sym))
    from pathlib import Path
    out_dir = Path(OUT_DIR) / str(bundle_date)
    write_market_daily(bundle_date, mkt_rows, out_dir)
    write_derivs_daily(bundle_date, der_rows, out_dir)

    # 2) Flows
    flows = {}
    flows.update(read_manual_etf_flows(bundle_date))
    flows.update(stablecoin_supply_changes())
    write_flows_daily(bundle_date, flows, out_dir)

    # 3) Macro & News
    macro = macro_today(bundle_date)
    news = fetch_news_headlines(max_items=30)
    write_macro_daily(bundle_date, macro)
    write_news_daily(bundle_date, news, out_dir)

    # 4) Niveaux depuis transcripts
    levels_map = extract_levels_from_docs(all_docs)

    # 5) Génération d’ordres
    orders = []
    mkt_by_sym = {r.get("symbol"): r for r in mkt_rows if r.get("symbol")}
    der_by_sym = {r.get("symbol"): r for r in der_rows if r.get("symbol")}
    for sym,_ in ASSETS:
        levels = levels_map.get(sym, [])
        orders += build_orders_for_symbol(sym, levels, mkt_by_sym.get(sym, {}), der_by_sym.get(sym, {}), macro)

    csv_path, delta_path = write_orders(bundle_date, orders, out_dir)
    logger.info("Orders written: %s", csv_path)
    logger.info("Orders delta: %s", delta_path)
