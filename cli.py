#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse, datetime as dt, json, logging, time
from pathlib import Path
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from crypto_daily.config import (
    DEFAULT_CHANNELS, OUT_DIR
)
from crypto_daily.utils import ensure_dirs, logger
from crypto_daily.youtube_ingest import (
    preload_handle_overrides, resolve_channel_id, channel_rss_url, fetch_feed_entries,
    split_and_limit_entries, build_doc_for_entry, compose_daily_bundle, validate_channels, VideoDoc
)
from crypto_daily.orchestrator import run_daily_metrics_and_orders

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=5, help="Lookback window in days (ignored if --since is used)")
    parser.add_argument("--since", type=str, default=None, help="ISO date (YYYY-MM-DD) to include videos published on/after this date")
    parser.add_argument("--per-channel", type=int, default=10, help="Max LONG videos per channel (Shorts non-limités)")
    parser.add_argument("--channels-file", type=str, default=None, help="Optional JSON file with custom channels list")
    parser.add_argument("--outdir", type=str, default="out", help="Output directory")
    parser.add_argument("--workers", type=int, default=4, help="Threads pour sous-titres (I/O)")
    parser.add_argument("--timeout", type=int, default=20, help="Délai réseau (sec) pour RSS/HTTP")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG","INFO","WARNING","ERROR"], help="Niveau de logs")
    parser.add_argument("--handle-cache", type=str, default=None, help="JSON mapping {@handle: UC...} to preload the handle cache")
    args = parser.parse_args()

    # Réglages simples
    args.workers = max(2, min(args.workers, 6))
    logger.setLevel(getattr(logging, args.log_level))

    # Dossiers
    global OUT_DIR
    OUT_DIR = Path(args.outdir)
    ensure_dirs()

    # Chaînes
    channels = DEFAULT_CHANNELS
    if args.channels_file:
        channels = json.loads(Path(args.channels_file).read_text(encoding="utf-8"))
    if args.handle_cache:
        preload_handle_overrides(path=args.handle_cache)
    validate_channels(channels)

    # Fenêtre
    from dateutil import parser as dateparser
    since_dt = dateparser.parse(args.since).astimezone(dt.timezone.utc) if args.since else None
    all_docs: List[VideoDoc] = []
    today = dt.date.today()

    # Ingest
    for ch in channels:
        name = ch.get("name") or ch.get("handle_or_id")
        handle_or_id = ch.get("handle_or_id")
        try:
            cid = resolve_channel_id(handle_or_id)
            rss = channel_rss_url(handle_or_id)
            feed_entries = fetch_feed_entries(rss)
            shorts, longs_kept = split_and_limit_entries(feed_entries, args.per_channel, since_dt, args.days)
            total_planned = len(shorts) + len(longs_kept)
            logger.info("Processing channel: %s (%s) — shorts=%d, longs_kept=%d (planned=%d)", name, cid, len(shorts), len(longs_kept), total_planned)

            futures = []
            kept_count = 0
            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                for e in shorts + longs_kept:
                    futures.append(ex.submit(build_doc_for_entry, name, cid, e, since_dt, args.days))
                for fut in as_completed(futures):
                    doc = fut.result()
                    if doc:
                        all_docs.append(doc)
                        kept_count += 1
            logger.info("  %s: kept %d video(s) in %.2fs", name, kept_count, time.perf_counter() - t0)
        except Exception as ex:
            logger.error("Channel '%s' failed: %s", name, ex)

    # Récap par chaîne
    by_channel: Dict[str, Dict[str, int]] = {}
    for d in all_docs:
        if d.channel_name not in by_channel:
            by_channel[d.channel_name] = {"count": 0, "shorts": 0}
        by_channel[d.channel_name]["count"] += 1
        by_channel[d.channel_name]["shorts"] += int(d.is_short)
    for ch_name, stats in by_channel.items():
        logger.info("Summary %-20s | videos=%d, shorts=%d", ch_name, stats["count"], stats["shorts"])

    if not all_docs:
        logger.warning("No documents collected. Try increasing --days or check channel handles/IDs.")
        return


    paths = compose_daily_bundle(all_docs, today, Path(args.outdir))
    logger.info("[bundle] Wrote:")
    for k, p in paths.items():
        logger.info("  - %s: %s", k, p)

    # Concaténer le contenu de tous les fichiers de sortie dans un fichier global
    global_output_path = Path(args.outdir) / "all_outputs.txt"
    with open(global_output_path, "w", encoding="utf-8") as global_out:
        for k, p in paths.items():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    global_out.write(f"===== {k}: {p} =====\n")
                    global_out.write(f.read())
                    global_out.write("\n\n")
            except Exception as e:
                logger.error(f"Erreur lors de la lecture de {p}: {e}")
    logger.info(f"[global] Fichier concaténé: {global_output_path}")

    # Metrics + Orders
    try:
        run_daily_metrics_and_orders(all_docs, today)
    except Exception as e:
        logger.error("run_daily_metrics_and_orders failed: %s", e)

if __name__ == "__main__":
    main()
