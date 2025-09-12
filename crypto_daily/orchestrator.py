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
    logger.info("[metrics] Téléchargement des données de marché (spot)...")
    mkt_rows = []
    for sym, gid in ASSETS:
        row = market_metrics_for_symbol(sym, gid)
        logger.debug(f"[metrics] {sym} market: {row}")
        mkt_rows.append(row)
    logger.info(f"[metrics] {len(mkt_rows)} lignes marché spot récupérées.")

    logger.info("[metrics] Téléchargement des données de dérivés (open interest, funding, basis)...")
    der_rows = []
    for sym, gid in ASSETS:
        row = derivs_metrics_for_symbol(sym)
        logger.debug(f"[metrics] {sym} derivs: {row}")
        der_rows.append(row)
    logger.info(f"[metrics] {len(der_rows)} lignes dérivés récupérées.")

    from pathlib import Path
    out_dir = Path(OUT_DIR) / str(bundle_date)
    write_market_daily(bundle_date, mkt_rows, out_dir)
    write_derivs_daily(bundle_date, der_rows, out_dir)
    logger.info(f"[metrics] Fichiers marché/derivés écrits dans {out_dir}")

    # 2) Flows
    logger.info("[flows] Téléchargement des ETF/macro flows et stablecoins...")
    flows = {}
    flows_manual = read_manual_etf_flows(bundle_date)
    logger.debug(f"[flows] ETF flows: {flows_manual}")
    flows.update(flows_manual)
    flows_stable = stablecoin_supply_changes()
    logger.debug(f"[flows] Stablecoin flows: {flows_stable}")
    flows.update(flows_stable)
    write_flows_daily(bundle_date, flows, out_dir)
    logger.info(f"[flows] Fichier flows_daily.csv écrit dans {out_dir}")

    # 3) Macro & News
    logger.info("[macro] Récupération des événements macro...")
    macro = macro_today(bundle_date)
    logger.debug(f"[macro] {macro}")
    logger.info("[news] Récupération des headlines news...")
    news = fetch_news_headlines(max_items=30)
    logger.debug(f"[news] {len(news)} headlines récupérées.")
    write_macro_daily(bundle_date, macro)
    write_news_daily(bundle_date, news, out_dir)
    logger.info(f"[macro/news] Fichiers macro/news écrits dans {out_dir}")

    # 4) Niveaux depuis transcripts
    logger.info("[levels] Extraction des niveaux depuis les transcripts...")
    levels_map = extract_levels_from_docs(all_docs)
    logger.debug(f"[levels] Niveaux extraits: { {k: len(v) for k,v in levels_map.items()} }")

    # 5) Génération d’ordres
    logger.info("[orders] Génération des ordres à partir des niveaux et du marché...")
    orders = []
    mkt_by_sym = {r.get("symbol"): r for r in mkt_rows if r.get("symbol")}
    der_by_sym = {r.get("symbol"): r for r in der_rows if r.get("symbol")}
    for sym,_ in ASSETS:
        levels = levels_map.get(sym, [])
        logger.debug(f"[orders] {sym}: {len(levels)} niveaux, mkt={bool(mkt_by_sym.get(sym))}, derivs={bool(der_by_sym.get(sym))}")
        orders += build_orders_for_symbol(sym, levels, mkt_by_sym.get(sym, {}), der_by_sym.get(sym, {}), macro)

    logger.info(f"[orders] {len(orders)} ordres générés.")
    csv_path, delta_path = write_orders(bundle_date, orders, out_dir)
    logger.info("Orders written: %s", csv_path)
    logger.info("Orders delta: %s", delta_path)
