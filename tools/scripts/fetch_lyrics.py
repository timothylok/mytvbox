"""Download synced lyrics (.lrc) for library songs that have none, from LRCLIB (https://lrclib.net, free, no key).

For every <library>/<Language>/<Artist>/<name>.mp3 without <name>.lrc it searches LRCLIB by the cleaned title and keeps a result
only when (a) the track's duration is within --tol seconds of the mp3 (a different cut of the song would be mistimed, see
HANDOFF "BlackGuy"), (b) the title matches, and (c) it has SYNCED lyrics (plain text without times is not used).
The file is written next to the mp3 (temp file + rename). Songs nothing was found for are listed in actions.csv
(project root) with the reason, so the user knows which .lrc files to supply; a song found later disappears from the list.
Only the track title / artist folder name are sent to LRCLIB, nothing else.

usage: fetch_lyrics.py [--dry-run] [--only TEXT] [--limit N] [--tol 4] [--recheck-days 7] [--library D:\\ai\\GetVideo]
Each found/missed song is logged in processed.csv (step "lyrics").
"""
import argparse, csv, difflib, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ACTIONS = os.path.join(ROOT, "actions.csv")
FIELDS = ["language", "artist", "file", "tried", "reason", "last_checked", "action"]
UA = "KaraokeKingApp-lyrics-fetch/1.0"
NOISE = re.compile(r"official|music\s*video|lyrics?\s*video|lyrics?|\bm/?v\b|\bhd\b|\b4k\b|audio|full\s*version|官方|完整版|高清|歌詞|歌词|字幕|"
                   r"電視劇|电视剧|主題曲|主题曲|插曲|片尾曲|片頭曲|主打|數位|数位|版mv|\bver\.?\b|\bfeat\.?|\bft\.?|合唱|"
                   r"粵語版|粤语版|國語版|国语版|粵語|國語|\bversion\b|remaster(ed)?|\blive\b", re.I)
BRACKET = re.compile(r"[《「『【\[(（{]([^》」』】\])）}]+)[》」』】\])）}]")
try:
    import opencc
    _CC = opencc.OpenCC("t2s")
except Exception:
    _CC = None


def norm(s):
    s = _CC.convert(s) if _CC else s
    return re.sub(r"[\W_]+", "", s.lower())


def clean_piece(p):
    p = NOISE.sub(" ", p)
    return re.sub(r"\s+", " ", p).strip(" -–—_|｜/~·:：,，")


def title_candidates(stem, artist):
    """Likely song titles in a messy file name, best first."""
    cands = []
    for m in BRACKET.findall(stem):
        c = clean_piece(m)
        if len(norm(c)) >= 2 and norm(c) != norm(artist):
            cands.append(c)
    rest = BRACKET.sub(" ", stem)
    rest = re.sub(re.escape(artist), " ", rest, flags=re.I)
    rest = clean_piece(rest)
    rest = re.sub(r"^\d{3,4}\s+", "", rest)                    # leading release number ("1988 大地")
    for part in re.split(r"\s+[-–—~|]\s+|\s*[｜|/／]\s*|\s{2,}", rest):
        c = clean_piece(part)
        if len(norm(c)) >= 2 and norm(c) != norm(artist):
            cands.append(c)
    for c in list(cands):                                      # "愛情廢柴 Failure at love" -> both halves too
        cjk = re.sub(r"[A-Za-z0-9 .'’!?,&-]+$", "", c).strip()
        lat = re.sub(r"^[^A-Za-z0-9]+", "", c).strip()
        for x in (cjk, lat):
            if x and x != c and len(norm(x)) >= 2:
                cands.append(x)
    seen, out = set(), []
    for c in cands:
        if norm(c) not in seen:
            seen.add(norm(c))
            out.append(c)
    return out[:6]


def duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return float(r.stdout.strip())
    except Exception:
        return None


def search(track, artist=None):
    qs = {"track_name": track}
    if artist:
        qs["artist_name"] = artist
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(qs)
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("lrclib unreachable: %s" % err)


def last_stamp(lrc):
    ts = [int(m.group(1)) * 60 + float(m.group(2)) for m in re.finditer(r"\[(\d+):(\d+(?:\.\d+)?)\]", lrc)]
    return max(ts) if ts else 0


def find(stem, artist, dur, tol, delay):
    """-> (lrc text, description) or (None, reason)."""
    cands = title_candidates(stem, artist)
    if not cands:
        return None, "no title could be read from the file name", []
    seen, best, why = set(), None, "no LRCLIB result"
    for c in cands:
        time.sleep(delay)
        try:
            res = search(c)
        except RuntimeError as e:
            return None, str(e), cands
        for x in res:
            if x["id"] in seen:
                continue
            seen.add(x["id"])
            if x.get("instrumental"):
                continue
            a_, b_ = norm(x["trackName"]), norm(c)
            short, long_ = sorted((a_, b_), key=len)
            contain = 1.0 if len(short) >= 2 and short in long_ and len(short) >= 0.6 * len(long_) else 0.0
            sim = max(difflib.SequenceMatcher(None, a_, b_).ratio(), contain)
            if sim < 0.7:
                continue
            if not x.get("syncedLyrics"):
                why = "only plain (untimed) lyrics found"
                continue
            if dur is not None and abs((x.get("duration") or 0) - dur) > tol:
                why = "lyrics found but for a different cut (%.0f s vs %.0f s)" % (x.get("duration") or 0, dur)
                continue
            if dur is not None and last_stamp(x["syncedLyrics"]) > dur + 2:
                why = "lyric times run past the end of the song"
                continue
            a_hit = norm(artist) in norm(x.get("artistName", "")) or any(norm(w) in norm(x.get("artistName", "")) for w in re.split(r"\W+", artist) if len(w) > 2)
            score = (sim, a_hit, -abs((x.get("duration") or 0) - (dur or 0)))
            if best is None or score > best[0]:
                best = (score, x)
        if best and best[0][0] >= 0.99:
            break
    if best:
        x = best[1]
        return x["syncedLyrics"], "%s - %s (%s s)" % (x["trackName"], x["artistName"], x.get("duration")), cands
    return None, why, cands


def read_actions():
    if not os.path.isfile(ACTIONS):
        return {}
    with open(ACTIONS, encoding="utf-8-sig", newline="") as f:
        return {(r["language"], r["artist"], r["file"]): r for r in csv.DictReader(f)}


def write_actions(rows):
    tmp = ACTIONS + ".part"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for k in sorted(rows):
            w.writerow(rows[k])
    os.replace(tmp, ACTIONS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", default=r"D:\ai\GetVideo")
    ap.add_argument("--only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--tol", type=float, default=4.0)
    ap.add_argument("--recheck-days", type=float, default=7.0)
    ap.add_argument("--delay", type=float, default=0.7)
    ap.add_argument("--max-seconds", type=float, default=1800)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, HERE)
    from ledger import log

    actions = read_actions()
    todo = []
    for lang in sorted(os.listdir(a.library)):
        lp = os.path.join(a.library, lang)
        if not os.path.isdir(lp):
            continue
        for artist in sorted(os.listdir(lp)):
            ap_ = os.path.join(lp, artist)
            if not os.path.isdir(ap_) or (a.only and a.only.lower() not in artist.lower()):
                continue
            for f in sorted(os.listdir(ap_)):
                if f.lower().endswith(".mp3") and not os.path.isfile(os.path.join(ap_, f[:-4] + ".lrc")):
                    todo.append((lang, artist, f, os.path.join(ap_, f)))
    # forget list entries that now have a .lrc or whose mp3 is gone
    keys = {(l, ar, f) for l, ar, f, _ in todo}
    for k in [k for k in actions if k not in keys]:
        del actions[k]
    now = time.time()
    due = []
    for l, ar, f, p in todo:
        r = actions.get((l, ar, f))
        if r and r.get("last_checked"):
            try:
                if now - time.mktime(time.strptime(r["last_checked"], "%Y-%m-%d %H:%M")) < a.recheck_days * 86400:
                    continue
            except ValueError:
                pass
        due.append((l, ar, f, p))
    if a.limit:
        due = due[:a.limit]
    print(f"{len(todo)} songs without .lrc, {len(due)} to look up")
    found = missed = 0
    t0 = time.time()
    for n, (lang, artist, f, p) in enumerate(due, 1):
        if time.time() - t0 > a.max_seconds:
            print("time limit reached; the rest next run")
            break
        stem = f[:-4]
        dur = duration(p)
        lrc, info, cands = find(stem, artist, dur, a.tol, a.delay)
        key = (lang, artist, f)
        if lrc:
            found += 1
            print(f"[{n}/{len(due)}] FOUND {lang}/{artist}/{stem}  <-  {info}")
            if not a.dry_run:
                dest = os.path.join(os.path.dirname(p), stem + ".lrc")
                with open(dest + ".part", "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(lrc.strip() + "\n")
                os.replace(dest + ".part", dest)
                actions.pop(key, None)
                log("lyrics", "lrclib", dest, "ok", info)
        else:
            missed += 1
            print(f"[{n}/{len(due)}] none  {lang}/{artist}/{stem}  ({info}) tried: {cands}")
            actions[key] = {"language": lang, "artist": artist, "file": f, "tried": " | ".join(cands), "reason": info,
                            "last_checked": time.strftime("%Y-%m-%d %H:%M"),
                            "action": "put a matching %s.lrc next to the mp3 in GetVideo" % stem}
            if not a.dry_run:
                log("lyrics", "lrclib", p, "missing", info)
        if not a.dry_run and n % 20 == 0:
            write_actions(actions)
    if not a.dry_run:
        write_actions(actions)
    print(f"done: {found} found, {missed} not found, {len(actions)} in actions.csv")


if __name__ == "__main__":
    main()
