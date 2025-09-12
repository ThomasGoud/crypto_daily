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
    parser.add_argument("--days", type=int, default=1, help="Lookback window in days (ignored if --since is used)")
    parser.add_argument("--since", type=str, default=None, help="ISO date (YYYY-MM-DD) to include videos published on/after this date")
    parser.add_argument("--per-channel", type=int, default=10, help="Max LONG videos per channel (Shorts non-limités)")
    parser.add_argument("--channels-file", type=str, default=None, help="Optional JSON file with custom channels list")
    parser.add_argument("--outdir", type=str, default="out", help="Output directory")
    parser.add_argument("--workers", type=int, default=2, help="Threads pour sous-titres (I/O)")
    parser.add_argument("--timeout", type=int, default=20, help="Délai réseau (sec) pour RSS/HTTP")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG","INFO","WARNING","ERROR"], help="Niveau de logs")
    parser.add_argument("--handle-cache", type=str, default=None, help="JSON mapping {@handle: UC...} to preload the handle cache")
    parser.add_argument("--sleep-subtitles", type=float, default=0.5, help="Pause (en secondes) entre chaque récupération de sous-titres pour éviter le rate limit YouTube (ex: 1.0)")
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
    # --- NOUVELLE LOGIQUE PAR JOUR ---
    all_docs: List[VideoDoc] = []
    if args.since:
        start_date = dateparser.parse(args.since).date()
        days_range = args.days
    else:
        start_date = dt.date.today() - dt.timedelta(days=args.days-1)
        days_range = args.days
    dates_to_process = [start_date + dt.timedelta(days=i) for i in range(days_range)]

    for day in dates_to_process:
        logger.info(f"Traitement du jour : {day}")
        day_docs: List[VideoDoc] = []
        # Convertir day (date) en datetime à minuit UTC
        day_dt = dt.datetime.combine(day, dt.time.min, tzinfo=dt.timezone.utc)
        # Ingest pour la journée
        for ch in channels:
            name = ch.get("name") or ch.get("handle_or_id")
            handle_or_id = ch.get("handle_or_id")
            try:
                cid = resolve_channel_id(handle_or_id)
                rss = channel_rss_url(handle_or_id)
                feed_entries = fetch_feed_entries(rss)
                shorts, longs_kept = split_and_limit_entries(feed_entries, args.per_channel, day_dt, 1)
                # Filtrage strict sur la journée
                day_dt_end = day_dt + dt.timedelta(days=1)
                def is_in_day(entry):
                    pub = entry.get("published_parsed") or entry.get("updated_parsed")
                    if pub:
                        published = dt.datetime(*pub[:6], tzinfo=dt.timezone.utc)
                    else:
                        published = None
                        try:
                            published = dateparser.parse(entry.get("published") or entry.get("updated")).astimezone(dt.timezone.utc)
                        except Exception:
                            pass
                    return published and (day_dt <= published < day_dt_end)
                shorts = [e for e in shorts if is_in_day(e)]
                longs_kept = [e for e in longs_kept if is_in_day(e)]
                total_planned = len(shorts) + len(longs_kept)
                logger.info("Processing channel: %s (%s) — shorts=%d, longs_kept=%d (planned=%d)", name, cid, len(shorts), len(longs_kept), total_planned)

                futures = []
                kept_count = 0
                t0 = time.perf_counter()
                # Si --sleep-subtitles > 0, on ne parallélise pas les sous-titres pour éviter le rate limit
                if args.sleep_subtitles > 0:
                    for e in shorts + longs_kept:
                        doc = build_doc_for_entry(name, cid, e, day_dt, 1)
                        if doc:
                            day_docs.append(doc)
                            kept_count += 1
                        if args.sleep_subtitles > 0:
                            time.sleep(args.sleep_subtitles)
                else:
                    with ThreadPoolExecutor(max_workers=args.workers) as ex:
                        for e in shorts + longs_kept:
                            futures.append(ex.submit(build_doc_for_entry, name, cid, e, day_dt, 1))
                        for fut in as_completed(futures):
                            doc = fut.result()
                            if doc:
                                day_docs.append(doc)
                                kept_count += 1
                logger.info("  %s: kept %d video(s) in %.2fs", name, kept_count, time.perf_counter() - t0)
            except Exception as ex:
                logger.error("Channel '%s' failed: %s", name, ex)

        # Récap par chaîne (par jour)
        by_channel: Dict[str, Dict[str, int]] = {}
        for d in day_docs:
            if d.channel_name not in by_channel:
                by_channel[d.channel_name] = {"count": 0, "shorts": 0}
            by_channel[d.channel_name]["count"] += 1
            by_channel[d.channel_name]["shorts"] += int(d.is_short)
        for ch_name, stats in by_channel.items():
            logger.info("Summary %-20s | videos=%d, shorts=%d", ch_name, stats["count"], stats["shorts"])

        if not day_docs:
            logger.warning(f"No documents collected for {day}. Try increasing --days or check channel handles/IDs.")
            continue

        # Dossier de sortie par jour
        day_outdir = Path(args.outdir) / str(day)
        day_outdir.mkdir(parents=True, exist_ok=True)
        paths = compose_daily_bundle(day_docs, day, day_outdir)
        logger.info("[bundle] Wrote:")
        for k, p in paths.items():
            logger.info("  - %s: %s", k, p)

        # Metrics + Orders (avant concat)
        try:
            run_daily_metrics_and_orders(day_docs, day)
        except Exception as e:
            logger.error("run_daily_metrics_and_orders failed: %s", e)

        # Concaténer tous les .csv (hors meta/) + daily_*.txt dans all_outputs.txt
        global_output_path = day_outdir / "all_outputs.txt"
        with open(global_output_path, "w", encoding="utf-8") as global_out:
            # Inclure tous les .csv sauf ceux dans meta/
            for f in sorted(day_outdir.glob("*.csv")):
                if f.parent.name == "meta":
                    continue
                try:
                    with open(f, "r", encoding="utf-8") as fin:
                        global_out.write(f"===== {f.name} =====\n")
                        global_out.write(fin.read())
                        global_out.write("\n\n")
                except Exception as e:
                    logger.error(f"Erreur lors de la lecture de {f}: {e}")
            # Inclure le daily_*.txt
            for f in sorted(day_outdir.glob("daily_*.txt")):
                try:
                    with open(f, "r", encoding="utf-8") as fin:
                        global_out.write(f"===== {f.name} =====\n")
                        global_out.write(fin.read())
                        global_out.write("\n\n")
                except Exception as e:
                    logger.error(f"Erreur lors de la lecture de {f}: {e}")
        logger.info(f"[global] Fichier concaténé: {global_output_path}")

        all_docs.extend(day_docs)

if __name__ == "__main__":
    main()
