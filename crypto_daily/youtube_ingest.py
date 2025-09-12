import datetime as dt
import xml.etree.ElementTree as ET
import json, re, time, logging
import threading
import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed

import feedparser
from dateutil import parser as dateparser

from .config import (
    CACHE_DIR, OUT_DIR, META_DIR,
    YOUTUBE_FEED_BY_CHANNEL_ID, TIMEDTEXT_URL, LEMNOS_API,
    PREFERRED_SUB_LANGS, LANG_TRY_ORDER, YT_CAPTION_SEM
)
from .utils import logger, request_with_backoff, http_session

try:
    from yt_dlp import YoutubeDL
except Exception as e:
    print("ERROR: yt-dlp is required. Install with: pip install yt-dlp", file=sys.stderr)  # noqa: F821
    raise

# ---------- Helpers time/urls ----------

def is_channel_id(s: str) -> bool:
    return s.startswith("UC") and len(s) >= 20

def is_short_url(url: str) -> bool:
    return "/shorts/" in url

def within_time_window(published: dt.datetime, since: Optional[dt.datetime], days: Optional[int]) -> bool:
    now = dt.datetime.now(dt.timezone.utc).astimezone(published.tzinfo)
    if since:
        return published >= since
    if days is not None:
        return (now - published).total_seconds() <= days * 86400
    return (now - published).total_seconds() <= 2 * 86400

# ---------- Handle cache ----------

HANDLE_CACHE_FILE = CACHE_DIR / "handles.json"
_handle_cache: Optional[Dict[str, str]] = None

def load_handle_cache():
    global _handle_cache
    if _handle_cache is None:
        _handle_cache = {}
        if HANDLE_CACHE_FILE.exists():
            try:
                _handle_cache.update(json.loads(HANDLE_CACHE_FILE.read_text(encoding="utf-8")))
            except Exception as e:
                logger.warning("Could not load handle cache: %s", e)
    return _handle_cache

def save_handle_cache():
    if _handle_cache is not None:
        try:
            HANDLE_CACHE_FILE.write_text(json.dumps(_handle_cache, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning("Could not save handle cache: %s", e)

def _extract_ucid_from_text(text: str) -> Optional[str]:
    patterns = (
        r'"channelId"\s*:\s*"(UC[0-9A-Za-z_-]+)"',
        r'"browseId"\s*:\s*"(UC[0-9A-Za-z_-]+)"',
        r'"externalId"\s*:\s*"(UC[0-9A-Za-z_-]+)"',
        r'"canonicalChannelId"\s*:\s*"(UC[0-9A-Za-z_-]+)"',
        r'data-channel-external-id="\s*(UC[0-9A-Za-z_-]+)\s*"',
    )
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1)
    return None

def _resolve_via_url(url: str) -> Optional[str]:
    candidates = [
        url,
        url.rstrip("/") + "/about",
        "https://m.youtube.com/" + url.split("youtube.com/", 1)[1] if "youtube.com/" in url else url,
        "https://r.jina.ai/http://" + url.split("https://", 1)[-1] if url.startswith("https://") else None,
        "https://r.jina.ai/https://" + url.split("https://", 1)[-1] if url.startswith("https://") else None,
    ]
    for u in [c for c in candidates if c]:
        try:
            t0 = time.perf_counter()
            resp = http_session().get(u, timeout=20)
            if not resp.ok:
                continue
            cid = _extract_ucid_from_text(resp.text)
            if cid:
                logger.debug("Resolved via %s -> %s in %.2fs", u, cid, time.perf_counter() - t0)
                return cid
        except Exception as e:
            logger.debug("Resolve miss %s: %s", u, e)
    return None

def _resolve_via_lemnos(handle: str) -> Optional[str]:
    try:
        t0 = time.perf_counter()
        r = http_session().get(LEMNOS_API, params={"handle": handle}, timeout=20)
        if r.ok:
            data = r.json()
            items = data.get("items") or []
            if items and "id" in items[0]:
                cid = items[0]["id"]
                if isinstance(cid, str) and cid.startswith("UC"):
                    logger.debug("Resolved via Lemnos %s -> %s in %.2fs", handle, cid, time.perf_counter() - t0)
                    return cid
    except Exception as e:
        logger.debug("Lemnos resolve miss for %s: %s", handle, e)
    return None

def resolve_channel_id(handle_or_id: str) -> str:
    key = handle_or_id.strip()
    cache = load_handle_cache()
    if key in cache:
        logger.debug("Handle cache HIT: %s -> %s", key, cache[key])
        return cache[key]

    s = key
    if is_channel_id(s):
        cache[key] = s; save_handle_cache(); return s

    if "youtube.com/channel/" in s:
        m = re.search(r"channel/([A-Za-z0-9_-]+)", s)
        if m:
            cid = m.group(1)
            cache[key] = cid; save_handle_cache(); return cid

    if s.startswith("@") or "youtube.com/@" in s:
        url = f"https://www.youtube.com/@{s[1:]}" if s.startswith("@") else s
        cid = _resolve_via_url(url) or _resolve_via_lemnos("@" + (s.split("@",1)[1] if s.startswith("@") else s.split("/@",1)[1]))
        if cid:
            cache[key] = cid; save_handle_cache(); return cid
        # yt-dlp fallback
        try:
            logger.debug("Falling back to yt-dlp for handle %s", s)
            ydl_opts = {"quiet": True, "dump_single_json": True, "extract_flat": True, "ignoreerrors": True}
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if not info:
                raise RuntimeError("yt-dlp returned no info")
            for candidate in ("channel_id", "uploader_id", "id"):
                v = info.get(candidate)
                if isinstance(v, str) and v.startswith("UC"):
                    cache[key] = v; save_handle_cache(); return v
            if "entries" in info and info.get("_type") == "playlist":
                for entry in info["entries"] or []:
                    cid = entry.get("channel_id") or entry.get("uploader_id")
                    if cid and cid.startswith("UC"):
                        cache[key] = cid; save_handle_cache(); return cid
        except Exception as e:
            logger.error("[error] yt-dlp fallback failed for '%s': %s", s, e)

    if s.startswith("http"):
        cid = _resolve_via_url(s)
        if cid:
            cache[key] = cid; save_handle_cache(); return cid

    raise ValueError(f"Could not resolve channel id from '{handle_or_id}'. Provide UC... id.")

def preload_handle_overrides(path: Optional[str] = None, mapping: Optional[Dict[str, str]] = None):
    cache = load_handle_cache()
    if path:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            cache.update(data)
        except Exception as e:
            logger.warning("Could not preload handles from %s: %s", path, e)
    if mapping:
        cache.update(mapping)
    save_handle_cache()

# ---------- Timedtext fast path ----------

def list_available_captions(video_id: str) -> List[Dict[str, str]]:
    try:
        with YT_CAPTION_SEM:
            r = request_with_backoff(TIMEDTEXT_URL, params={"type": "list", "v": video_id}, timeout=20)
            if not r.ok or not r.text.strip():
                return []
            root = ET.fromstring(r.text)
            tracks = []
            for t in root.findall("track"):
                tracks.append({
                    "lang_code": t.attrib.get("lang_code", ""),
                    "kind": t.attrib.get("kind", ""),
                    "name": t.attrib.get("name", ""),
                })
            return tracks
    except Exception as e:
        logger.debug("Caption list fail %s: %s", video_id, e)
        return []

def pick_best_track(tracks: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    for lang in LANG_TRY_ORDER:
        for t in tracks:
            if t["kind"] == "asr" and t["lang_code"].lower() == lang.lower():
                return t
    for lang in LANG_TRY_ORDER:
        for t in tracks:
            if t["kind"] != "asr" and t["lang_code"].lower() == lang.lower():
                return t
    return tracks[0] if tracks else None

def get_video_id_from_link(link: str) -> Optional[str]:
    if not link:
        return None
    m = re.search(r"(?:v=|/shorts/|/live/)([-_0-9A-Za-z]{6,})", link)
    return m.group(1) if m else None

def json3_to_text(data: str) -> str:
    try:
        js = json.loads(data)
    except Exception:
        return data
    out = []
    for ev in js.get("events", []):
        for seg in ev.get("segs", []) or []:
            txt = seg.get("utf8")
            if txt:
                out.append(txt)
    text = "".join(out)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

def vtt_to_text(vtt_data: str) -> str:
    lines = []
    for line in vtt_data.splitlines():
        s = line.strip()
        if not s or s.startswith("WEBVTT"): continue
        if re.match(r"^\d+$", s): continue
        if "-->" in line: continue
        if re.search(r"\d{2}:\d{2}:\d{2}\.\d{3}", line): continue
        s = re.sub(r"<[^>]+>", "", s)
        s = re.sub(r"\b(position|align|size|line):\S+", "", s).strip()
        if s: lines.append(s)
    deduped, prev = [], None
    for l in lines:
        if l != prev: deduped.append(l)
        prev = l
    return "\n".join(deduped)

_YDL = None
def get_ydl():
    global _YDL
    if _YDL is None:
        _YDL = YoutubeDL({
            "quiet": True, "no_warnings": True, "skip_download": True,
            "writesubtitles": True, "writeautomaticsub": True,
            "subtitleslangs": PREFERRED_SUB_LANGS, "subtitlesformat": "vtt",
            "noplaylist": True, "forcejson": True, "ignoreerrors": True,
            "extract_flat": False, "socket_timeout": 10, "retries": 1, "extractor_retries": 1,
        })
    return _YDL

def cached_sub_path(video_id: str) -> Path:
    return CACHE_DIR / f"{video_id}.txt"

_SUB_PAUSE_FILE = Path(CACHE_DIR) / ".sub_pause"
_SUB_PAUSE_LOCK = threading.Lock()
def get_sub_pause() -> float:
    if _SUB_PAUSE_FILE.exists():
        try:
            return float(_SUB_PAUSE_FILE.read_text().strip())
        except Exception:
            return 0.0
    return 0.0
def set_sub_pause(val: float):
    with _SUB_PAUSE_LOCK:
        _SUB_PAUSE_FILE.write_text(str(val))

def download_subtitle_text(video_url: str, video_id_hint: Optional[str] = None) -> Optional[str]:
    pause = get_sub_pause()
    if pause > 0:
        logger.info(f"[subtitles] Pause {pause:.2f}s avant récupération sous-titres pour {video_url}")
        time.sleep(pause)
    vid = video_id_hint or get_video_id_from_link(video_url)
    if vid:
        p = cached_sub_path(vid)
        if p.exists():
            try:
                logger.info(f"[subtitles] Cache utilisé pour {vid} ({video_url})")
                return p.read_text(encoding="utf-8")
            except Exception:
                logger.warning(f"[subtitles] Erreur lecture cache pour {vid}, tentative téléchargement...")
        t0 = time.perf_counter()
        text = fast_caption_text(vid)
        if text:
            try: p.write_text(text, encoding="utf-8")
            except Exception: pass
            logger.info(f"[subtitles] Sous-titres téléchargés pour {vid} en {time.perf_counter() - t0:.2f}s ({video_url})")
            return text
    try:
        ydl = get_ydl()
        info = ydl.extract_info(video_url, download=False)
        subs = info.get("subtitles") or {}
        autos = info.get("automatic_captions") or {}
        track_url = None
        for pref in PREFERRED_SUB_LANGS:
            if pref in subs and subs[pref]:
                track_url = subs[pref][0].get("url"); break
        if not track_url:
            for pref in PREFERRED_SUB_LANGS:
                if pref in autos and autos[pref]:
                    track_url = autos[pref][0].get("url"); break
        if not track_url: return None
        r = request_with_backoff(track_url, timeout=20)
        r.raise_for_status()
        text = r.text.strip()
        if text.startswith("WEBVTT"): text = vtt_to_text(text)
        elif text.startswith("{") and '"events"' in text: text = json3_to_text(text)
        if vid:
            try: cached_sub_path(vid).write_text(text, encoding="utf-8")
            except Exception: pass
        # Succès, on peut réduire la pause si elle était élevée
        if pause > 0.5:
            new_pause = max(0.5, pause * 0.7)
            set_sub_pause(new_pause)
            logger.info(f"[subtitles] Succès, pause sous-titres réduite à {new_pause:.2f}s")
        return text
    except Exception as e:
        msg = str(e)
        logger.warning("yt-dlp fallback failed for %s: %s", video_url, e)
        # Si 429 détecté, on augmente la pause
        if "429" in msg or "too many requests" in msg.lower():
            new_pause = min(30.0, get_sub_pause() * 2 + 1.0)
            set_sub_pause(new_pause)
            logger.warning(f"[subtitles] 429 détecté, pause sous-titres augmentée à {new_pause:.2f}s")
        return None

def fast_caption_text(video_id: str) -> Optional[str]:
    tracks = list_available_captions(video_id)
    if not tracks: return None
    chosen = pick_best_track(tracks)
    if not chosen: return None
    params = {"lang": chosen["lang_code"], "v": video_id, "fmt": "vtt"}
    if chosen["kind"] == "asr": params["kind"] = "asr"
    with YT_CAPTION_SEM:
        r = request_with_backoff(TIMEDTEXT_URL, params=params, timeout=20)
    if r.status_code == 200:
        body = r.text.strip()
        if body.startswith("WEBVTT"): return vtt_to_text(body)
        elif body.startswith("{") and '"events"' in body: return json3_to_text(body)
    return None

# ---------- RSS / entries ----------

def channel_rss_url(handle_or_id: str) -> str:
    cid = resolve_channel_id(handle_or_id)
    return YOUTUBE_FEED_BY_CHANNEL_ID.format(cid)

def fetch_feed_entries(rss_url: str) -> List[Dict[str, Any]]:
    r = http_session().get(rss_url, timeout=20)
    r.raise_for_status()
    fp = feedparser.parse(r.text)
    return fp.entries or []

@dataclass
class VideoDoc:
    channel_name: str
    channel_id: str
    title: str
    published: str
    video_url: str
    transcript: str
    language: Optional[str] = None
    is_short: bool = False
    video_id: Optional[str] = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

def compose_daily_bundle(docs: List[VideoDoc], bundle_date: dt.date, out_dir: Path) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / f"daily_{bundle_date.isoformat()}.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for d in docs: f.write(d.to_json() + "\n")

    meta_path = out_dir / "meta" / f"videos_{bundle_date.isoformat()}.csv"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    import csv
    with open(meta_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["channel_name", "channel_id", "published_iso", "title", "video_url", "is_short", "video_id", "chars"])
        for d in docs:
            writer.writerow([d.channel_name, d.channel_id, d.published, d.title, d.video_url, int(d.is_short), d.video_id or "", len(d.transcript or "")])

    txt_path = out_dir / f"daily_{bundle_date.isoformat()}.txt"
    global_name = out_dir / f"all_outputs_{bundle_date.isoformat()}.txt"
    header = f"""### GPT DAILY CRYPTO ANALYSIS PACK — {bundle_date.isoformat()}

INSTRUCTIONS FOR GPT (adapted for medium-term crypto trading, focus on BTC/ETH/SOL, low-risk):
1) Summarize the market and macro context (Fed, indices, flows, open interest, ETF inflows, etc.) for the day **{bundle_date.isoformat()}**.
2) Compare today's trend to previous days (if provided: list all files used for context, e.g. {global_name}).
3) Extract the 2–3 **key levels** per asset (BTC, ETH, SOL) and indicate if the trend is up, down, or neutral vs. previous days.
4) Generate **trade suggestions** (Binance, swing/mid-term):
   • When to open/close positions (long/short/hold) for each asset, with triggers and invalidation levels.
   • Take into account the user's current portfolio (ask for it if not provided).
5) Evaluate the **coherence** between YouTube creators and with market indicators (flows, open interest, ETF, macro). Is the consensus strong or are there divergences?
6) Assess the **reliability** of the signals: are YouTube opinions confirmed by market data? Are there red flags or hype?
7) Output a short **action plan**: what to watch, what would confirm/invalidate the trend, and what to do with open positions.

FORMAT:
- Start with a 6-line executive summary (trend, risk, consensus, reliability, action, warning).
- Then “Key Levels” table (BTC, ETH, SOL).
- Then “Trade Suggestions” (open/close/hold, triggers, invalidation, size suggestion if possible).
- Then “Coherence & Divergences” (YouTube vs. market, consensus score, reliability).
- Finish with “Action Plan (Today)” and a reminder to ask the user for their current portfolio if not provided.

CONTEXT:
- Date: {bundle_date.isoformat()}
- Fichier global: {global_name}
- Pour une analyse multi-jours, lister les fichiers utilisés et comparer la tendance.
- Si tu n’as pas le portefeuille de l’utilisateur, demande-le explicitement (BTC, ETH, SOL, stablecoins, etc.).

SOURCES INCLUDED BELOW (each block has metadata).

"""
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(header)
        for i, d in enumerate(docs, 1):
            title_line = d.title + (" [SHORTS]" if d.is_short else "")
            block = f"""
---
SOURCE #{i}
Channel: {d.channel_name}
Channel ID: {d.channel_id}
Published (ISO): {d.published}
Title: {title_line}
URL: {d.video_url}

TRANSCRIPT:
{d.transcript.strip() if d.transcript else "[NO SUBTITLES AVAILABLE]"}
"""
            f.write(block)

    return {"jsonl": jsonl_path, "csv": meta_path, "txt": txt_path}

# ---------- Timedtext fast path ----------


# Utility to remove the subtitle pause cache file
def remove_sub_pause_file():
    try:
        if _SUB_PAUSE_FILE.exists():
            _SUB_PAUSE_FILE.unlink()
    except Exception as e:
        logger.warning(f"Could not remove subtitle pause file: {e}")

def build_doc_for_entry(channel_name: str, channel_id: str, entry: Dict[str, Any], since_dt: Optional[dt.datetime], days: Optional[int]) -> Optional[VideoDoc]:
    pub_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if pub_parsed:
        published_dt = dt.datetime(*pub_parsed[:6], tzinfo=dt.timezone.utc)
    else:
        published_dt = dateparser.parse(entry.get("published") or entry.get("updated")).astimezone(dt.timezone.utc)
    if not within_time_window(published_dt, since_dt, days): return None

    link = entry.get("link")
    title = entry.get("title", "").strip()
    video_id = getattr(entry, "yt_videoid", None) or get_video_id_from_link(link)

    t0 = time.perf_counter()
    transcript_text = download_subtitle_text(link, video_id_hint=video_id) or ""
    logger.debug("Transcript %s (%s): %.2fs | len=%d", video_id or "?", "SHORT" if is_short_url(link) else "LONG", time.perf_counter() - t0, len(transcript_text))

    return VideoDoc(
        channel_name=channel_name, channel_id=channel_id, title=title,
        published=published_dt.isoformat(), video_url=link, transcript=transcript_text,
        is_short=is_short_url(link) or ("#shorts" in title.lower()), video_id=video_id
    )

def split_and_limit_entries(entries: List[Dict[str, Any]], per_channel: int, since_dt: Optional[dt.datetime], days: Optional[int]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    shorts, longs = [], []
    for e in entries:
        link = e.get("link", "") or ""
        title = (e.get("title") or "").strip()
        pub_parsed = e.get("published_parsed") or e.get("updated_parsed")
        if pub_parsed:
            published_dt = dt.datetime(*pub_parsed[:6], tzinfo=dt.timezone.utc)
        else:
            try:
                published_dt = dateparser.parse(e.get("published") or e.get("updated")).astimezone(dt.timezone.utc)
            except Exception:
                continue
        if not within_time_window(published_dt, since_dt, days):
            continue
        if is_short_url(link) or ("#shorts" in title.lower()): shorts.append(e)
        else: longs.append(e)
    longs_kept = longs[:per_channel]
    return shorts, longs_kept

def validate_channels(channels: List[Dict[str, Any]]) -> None:
    for ch in channels:
        h = ch.get("handle_or_id")
        try:
            cid = resolve_channel_id(h)
            logger.info("Channel OK: %-25s -> %s", h, cid)
        except Exception as e:
            logger.error("Channel FAIL: %-25s -> %s", h, e)
