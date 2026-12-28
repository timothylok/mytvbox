"""Download synced lyrics (.lrc) for library songs that have none, from LRCLIB (https://lrclib.net, free, no key).

For every <library>/<Language>/<Artist>/<name>.mp3 without <name>.lrc it searches LRCLIB by the cleaned title and keeps a result
only when (a) the track's duration is within --tol seconds of the mp3 (a different cut of the song would be mistimed, see
HANDOFF "BlackGuy"), (b) the title matches and the artist matches; if the two artist names are in different scripts and cannot be compared, the
lyrics must be in the script expected for the library folder (the search is by title only, so other songs are often returned), and (c) it has SYNCED lyrics (plain text without times is not used).
The file is written next to the mp3 (temp file + rename). Songs nothing was found for are listed in actions.csv
(project root) with the reason, so the user knows which .lrc files to supply; a song found later disappears from the list.
Only the track title / artist folder name are sent to LRCLIB, nothing else.

usage: fetch_lyrics.py [--dry-run] [--only TEXT] [--limit N] [--tol 4] [--recheck-days 7] [--library D:\\ai\\GetVideo]
Each found/missed song is logged in processed.csv (step "lyrics").
"""
import argparse, csv, difflib, io, json, os, re, subprocess, sys, time, unicodedata, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ACTIONS = os.path.join(ROOT, "actions.csv")
FIELDS = ["language", "artist", "file", "tried", "reason", "last_checked", "action"]
UA = "KaraokeKingApp-lyrics-fetch/1.0"
NOISE = re.compile(r"official\s*(music\s*|lyrics?\s*)?video|official|music\s*video|lyrics?\s*video|lyrics?|\bm/?v\b|\bhd\b|\b4k\b|audio|full\s*version|官方|完整版|高清|歌詞|歌词|字幕|"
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


# library folder -> writing system its lyrics must mostly be in when the artist name does not match; other folders: any
SCRIPTS = {"EnglishPop": ("latin",), "English": ("latin",), "TheWeeknd": ("latin",), "Cantopop": ("han",), "Mandarin": ("han",),
           "Beyond": ("han",), "EasonChan": ("han",), "KPop": ("hangul", "latin"), "JPop": ("kana", "han", "latin")}
UNITS = {"han": r"[\u3400-\u9fff]", "kana": r"[\u3040-\u30ff]", "hangul": r"[\uac00-\ud7a3]", "latin": r"[A-Za-z\u00c0-\u024f'\u2019]+"}
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]")
UNKNOWN_ARTIST = {"variousartists", "various", "va", "unknown", "unknownartist", "nobody", "topic"}


def name_tokens(s):
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return [w for w in re.split(r"[\W_]+", unicodedata.normalize("NFC", s).lower()) if w and w != "the"]


def name_in(name, text):
    """Is the Latin name in the text as whole words? "S.H.E" is not in "Ed Sheeran"; "aMEI" is in "A-Mei Chang"; word order is free."""
    n, t = name_tokens(name), [re.sub(r"(?<=..)(vevo|official)$", "", w) for w in name_tokens(text)]
    if not n:
        return False
    joined = "".join(n)
    return set(n) <= set(t) or any("".join(t[i:j]) == joined for i in range(len(t)) for j in range(i + 1, min(len(t), i + 6) + 1)) or "the" + joined in t


def artist_check(artist, stem, found, track=""):
    """True: the LRCLIB artist is this artist; False: clearly somebody else; None: cannot tell (names in different scripts)."""
    if name_in(artist, found) or name_in(artist, track) or (CJK.search(artist) and norm(artist) in norm(found)):
        return True
    parts = [x.strip() for x in re.split(r"[,&/;、]|\b(?:feat|ft|featuring|and|x)\b\.?|\s-\s", found, flags=re.I) if x.strip()]
    for part in parts:
        if norm(part) in UNKNOWN_ARTIST:
            continue
        if CJK.search(part):
            if len(norm(part)) >= 2 and norm(part) in norm(stem):
                return True
        elif name_in(part, artist) or (len(name_tokens(part)) >= 2 and name_in(part, stem)):
            return True
    if norm(artist) in UNKNOWN_ARTIST or norm(found) in UNKNOWN_ARTIST or CJK.search(artist) or CJK.search(found):
        return None
    return False


def script_fits(folder, lrc):
    want = SCRIPTS.get(folder)
    if not want:
        return True
    text = re.sub(r"\[[^\]]*\]|<[^>]*>", " ", lrc)
    n = {k: len(re.findall(rx, text)) for k, rx in UNITS.items()}
    total = sum(n.values())
    if not total or sum(n[k] for k in want) < 0.6 * total:
        return False
    return not ("han" in want and "kana" not in want and n["kana"] > 0.3 * total)      # Japanese is not Chinese (a few Japanese lines are fine)


def find(stem, artist, dur, tol, delay, folder=""):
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
            a_hit = artist_check(artist, stem, x.get("artistName") or "", x["trackName"])
            if a_hit is False or (a_hit is None and not script_fits(folder, x["syncedLyrics"])):
                why = "only another song with this title found (different artist or language)"
                continue
            score = (a_hit is True, sim, -abs((x.get("duration") or 0) - (dur or 0)))
            if best is None or score > best[0]:
                best = (score, x)
        if best and best[0][0] and best[0][1] >= 0.99:
            break
    if best:
        x = best[1]
        return x["syncedLyrics"], "%s - %s (%s s)" % (x["trackName"], x["artistName"], x.get("duration")), cands
    return None, why, cands


def read_actions():
    """The list is often opened and saved in Excel, so accept any shape: added, unnamed or repeated columns, rows longer or shorter
    than the header, a removed column, a non-UTF-8 save. Extra cells are kept; a row without language/artist/file is dropped."""
    if not os.path.isfile(ACTIONS):
        return {}
    with open(ACTIONS, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "mbcs" if os.name == "nt" else "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeError:
            text = raw.decode("utf-8", "replace")
    table = list(csv.reader(io.StringIO(text.replace("\0", ""), newline=""), delimiter="\t" if "\t" in text.split("\n", 1)[0] else ","))
    if not table:
        return {}
    head, out = table[0], {}
    for cells in table[1:]:
        r = {}
        for i in range(max(len(head), len(cells))):
            name, value = head[i] if i < len(head) else "", cells[i] if i < len(cells) else ""
            if name not in FIELDS or name in r:                 # an extra column: a unique key, written back under the same title
                if not value and not name:
                    continue
                name = (name, i)
            r[name] = value
        if all(r.get(k) for k in ("language", "artist", "file")):
            out[(r["language"], r["artist"], r["file"])] = r
    return out


def write_actions(rows):
    extra = sorted({k for r in rows.values() for k in r if isinstance(k, tuple)}, key=lambda k: k[1])
    tmp = ACTIONS + ".part"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS + [name for name, _ in extra])
        for key in sorted(rows):
            w.writerow([rows[key].get(k, "") for k in FIELDS + extra])
    try:
        os.replace(tmp, ACTIONS)
    except PermissionError:                                     # open in Excel: keep the old list, the next run rewrites it
        print("actions.csv is open in another program: not updated (the new list is in actions.csv.part)")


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
    todo, keys = [], set()      # keys: every song without .lrc, also those --only leaves out
    for lang in sorted(os.listdir(a.library)):
        lp = os.path.join(a.library, lang)
        if not os.path.isdir(lp):
            continue
        for artist in sorted(os.listdir(lp)):
            ap_ = os.path.join(lp, artist)
            if not os.path.isdir(ap_):
                continue
            skip = a.only and a.only.lower() not in artist.lower()
            for f in sorted(os.listdir(ap_)):
                if f.lower().endswith(".mp3") and not os.path.isfile(os.path.join(ap_, f[:-4] + ".lrc")):
                    keys.add((lang, artist, f))
                    if not skip:
                        todo.append((lang, artist, f, os.path.join(ap_, f)))
    # forget list entries that now have a .lrc or whose mp3 is gone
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
        lrc, info, cands = find(stem, artist, dur, a.tol, a.delay, lang)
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
            actions[key] = {**actions.get(key, {}), "language": lang, "artist": artist, "file": f, "tried": " | ".join(cands), "reason": info,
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
