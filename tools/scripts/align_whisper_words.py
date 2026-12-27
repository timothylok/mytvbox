"""Time a song's lyrics from what Whisper HEARS in the vocals (use when align_folder.py keeps most lines as estimates,
e.g. Cantonese singing, where Whisper's forced alignment rejects the lyric text).

  1. Demucs separates the vocals from the ORIGINAL mp3 (tools\\demucs-venv; skipped with --vocals)
  2. Whisper (default medium, zh) transcribes the vocals with per-character times (tools\\align-venv)
  3. the heard characters are matched (difflib) to the lyric characters you supply; matched characters take Whisper's
     time, the gaps inside a line are interpolated, a line's unmatched edges are extrapolated at CH s/character
  4. writes an enhanced LRC:  [mm:ss.xx]<mm:ss.xx>c<mm:ss.xx>c...<end>   (line time = first character - 1 s)

The lyrics must be the text actually sung (one line per row, no credits). Credit lines / timestamps are not written.
Heard and lyric characters are compared in Simplified Chinese (opencc t2s), since Whisper writes Simplified.
Lines with fewer than 30 % of their characters heard get estimated character times placed just BEFORE the next sung
line (not right after the previous one, which made the highlight run through instrumental breaks).
It does NOT run clean_aligned.py (that compares with the old lyric file's line times, which are the very thing that is
wrong); instead it reports the first-vocal onset so you can sanity-check line 1.

usage: align_whisper_words.py --mp3 SONG.mp3 --lyrics lyrics.txt --out new.lrc [--install DEST.lrc] [--model medium]
                              [--language zh] [--vocals vocals.wav] [--device cpu] [--keep-dir DIR]
   --install DEST.lrc  copies the old DEST.lrc to tools\\align_out\\orig\\<name> (prev aligned).lrc, then replaces it,
                       and logs the step in processed.csv
"""
import argparse, difflib, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.abspath(os.path.join(HERE, ".."))
DEMUCS_PY = os.path.join(TOOLS, "demucs-venv", "Scripts", "python.exe")
ALIGN_PY = os.path.join(TOOLS, "align-venv", "Scripts", "python.exe")
GPU_PY = os.path.join(TOOLS, "align-venv-gpu", "Scripts", "python.exe")     # same packages with CUDA PyTorch
CH = 0.35        # seconds per character for unmatched edges
LEAD = 1.0       # a line starts this long before its first sung character
MIN_SHARE = 0.3  # a line needs this share of its characters heard
MAX_CHAR = 2.0   # s: a heard word lasting longer than this per character starts late (Whisper put its start in the
                 # music before it: 小 heard 181.4-187.1 s stretched 小酒窩長睫毛 over 9 s); its start moves up to the end

STRIP = re.compile(r"[\s?？!！,，.。、;；:：~～\"'“”‘’…-]")
TURN = re.compile(r"[(（][^)）]*[)）]")


def clean(line):
    return STRIP.sub("", TURN.sub("", line))


_T2S = {}
try:
    import opencc
    _CC = opencc.OpenCC("t2s")
except Exception:                                # no opencc: compare characters as they are (old behaviour)
    _CC = None


def simp(c):
    """One character in Simplified Chinese (same length, so positions keep lining up); unchanged without opencc."""
    if _CC is None:
        return c
    r = _T2S.get(c)
    if r is None:
        r = _CC.convert(c)
        r = r if len(r) == 1 else c
        _T2S[c] = r
    return r


def stamp(t, bracket):
    t = max(0.0, t)
    m = int(t // 60)
    return ("[%02d:%05.2f]" if bracket else "<%02d:%05.2f>") % (m, t - 60 * m)


# ---- stage 2 (runs inside align-venv) -------------------------------------------------------------------------------
def transcribe(vocals, out_json, model_name, language, device):
    import stable_whisper
    m = stable_whisper.load_model(model_name, device=device)
    r = m.transcribe(vocals, language=language, vad=False, regroup=False,
                     condition_on_previous_text=False, word_timestamps=True)
    words = [(w.start, w.end, w.word) for w in r.all_words()]
    json.dump(words, open(out_json, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"{len(words)} words heard", file=sys.stderr)


# ---- stage 3/4 (plain python) ---------------------------------------------------------------------------------------
def build(words, lyric_lines):
    heard = []                                   # (char, start, end); multi-char words are split evenly
    for s, e, t in words:
        t = t.strip()
        if not t:
            continue
        s = max(s, e - MAX_CHAR * len(t))
        for k, c in enumerate(t):
            heard.append((c, s + (e - s) * k / len(t), s + (e - s) * (k + 1) / len(t)))
    lines = [clean(l) for l in lyric_lines]
    flat = [(i, c) for i, l in enumerate(lines) for c in l]
    # Whisper writes Simplified (后, 还) while lyric files are often Traditional (後, 還): compare both in Simplified,
    # otherwise whole lines go unmatched (如果雨之後 heard as 与之后 matched 1 of 5 characters)
    a = "".join(simp(h[0]) for h in heard)
    b = "".join(simp(c) for _, c in flat)
    anchor = {}
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            anchor[blk.b + k] = heard[blk.a + k][1:]
    used = {v[0] for v in anchor.values()}       # start times of the heard characters that matched a lyric character
    print(f"matched {len(anchor)} of {len(b)} lyric characters ({len(heard)} heard)", file=sys.stderr)

    timed, base = [], 0                          # per line: (st list) or None when not heard
    for i, line in enumerate(lines):
        n = len(line)
        an = {k - base: anchor[k] for k in range(base, base + n) if k in anchor}
        base += n
        if not n:
            timed.append(None)
            continue
        if len(an) < max(2, MIN_SHARE * n):
            timed.append(None)
            print(f"  line {i + 1} not heard ({len(an)}/{n}), placed just before the next sung line: {lyric_lines[i].strip()}", file=sys.stderr)
            continue
        ks = sorted(an)
        st = [0.0] * (n + 1)
        for k in ks:
            st[k] = an[k][0]
        for k in range(ks[0] - 1, -1, -1):
            st[k] = st[k + 1] - CH
        for p, q in zip(ks, ks[1:]):
            for k in range(p + 1, q):
                st[k] = st[p] + (st[q] - st[p]) * (k - p) / (q - p)
        for k in range(ks[-1] + 1, n):
            st[k] = st[k - 1] + CH
        st[n] = an[ks[-1]][1] if ks[-1] == n - 1 else st[n - 1] + CH
        for k in range(1, n + 1):
            st[k] = max(st[k], st[k - 1] + 0.02)
        timed.append(st)

    # Lines Whisper did not hear used to start at the previous line's end, so the highlight swept them through
    # the silence that follows (instrumental break). Place each run of unheard lines at the END of the gap,
    # right before the next sung line, CH s per character (squeezed if the gap is short).
    est = {}
    i = 0
    while i < len(lines):
        if timed[i] is not None or not lines[i]:
            i += 1
            continue
        j = i
        while j < len(lines) and (timed[j] is None):
            j += 1
        run = [r for r in range(i, j) if lines[r]]
        prev_end = next((timed[p][-1] for p in range(i - 1, -1, -1) if timed[p] is not None), 0.0)
        nxt = timed[j][0] - 0.3 if j < len(lines) else None
        total = sum(len(lines[r]) for r in run)
        # Whisper often HEARS the line but writes other words (等着你重頭再來過 heard as 我跟著你悄悄在難過): those
        # characters match nothing, yet their times show when the line is sung. Use them when they fall in the gap.
        gap_hi = (nxt + 0.3 - LEAD) if nxt is not None else float("inf")
        extra = [h for h in heard if h[1] not in used and prev_end - 0.2 <= h[1] < gap_hi - 0.3]
        if total and len(extra) >= max(2, 0.3 * total):
            lo, hi = extra[0][1], min(extra[-1][2], gap_hi - 0.3)
            if hi - lo >= 0.1 * total:
                ch = (hi - lo) / total
                t0 = lo
                for r in run:
                    n = len(lines[r])
                    est[r] = [t0 + ch * k for k in range(n + 1)]
                    t0 += ch * n
                i = j
                continue
        if nxt is None:                          # nothing sung after: start right after the previous line
            t0, ch = prev_end + 0.5, CH
        else:
            span = max(0.0, nxt - prev_end - 0.2)
            ch = min(CH, span / total) if total else CH
            t0 = nxt - ch * total
        for r in run:
            n = len(lines[r])
            if ch < 0.05:                        # no room at all: plain line at the previous end
                est[r] = None
                continue
            est[r] = [t0 + ch * k for k in range(n + 1)]
            t0 += ch * n
        i = j

    out, plain = [], 0
    for i, line in enumerate(lines):
        if not line:
            continue
        st = timed[i]
        if st is None:
            plain += 1
            st = est.get(i)
            if st is None:
                prev_end = next((timed[p][-1] for p in range(i - 1, -1, -1) if timed[p] is not None), 0.0)
                out.append(stamp(prev_end, True) + lyric_lines[i].strip())
                continue
        n = len(line)
        out.append(stamp(st[0] - LEAD, True) + "".join(stamp(st[k], False) + line[k] for k in range(n)) + stamp(st[n], False))
    return out, plain


def vocal_onset(vocals):
    try:
        import numpy as np
        x = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-i", vocals, "-ac", "1", "-ar", "8000",
                                          "-f", "f32le", "-"], stdout=subprocess.PIPE).stdout, np.float32)
        for k in range(0, len(x) - 4000, 2000):
            if (x[k:k + 4000] ** 2).mean() ** 0.5 > 0.02:
                return k / 8000
    except Exception:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mp3")
    ap.add_argument("--lyrics", required=True, help="text file, one sung line per row (UTF-8)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--install", help="replace this .lrc with the result (old one is backed up, step logged)")
    ap.add_argument("--vocals", help="existing vocals.wav (skips Demucs)")
    ap.add_argument("--words", help="existing whisper words .json (skips Demucs + Whisper)")
    ap.add_argument("--model", default="medium")
    ap.add_argument("--language", default="zh")
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"],
                    help="Demucs + Whisper device; auto = the GPU when align-venv-gpu works, else cpu (a failed GPU step is retried on cpu)")
    ap.add_argument("--min-timed", type=float, default=0.0,
                    help="with --install: only install when at least this share of lines was timed (e.g. 0.7)")
    ap.add_argument("--keep-dir", help="keep vocals.wav and words.json here")
    ap.add_argument("--stage", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.stage == "transcribe":                  # re-entered inside align-venv
        transcribe(a.vocals, a.out, a.model, a.language, a.device)
        return

    if a.device == "auto":
        a.device = "cpu"
        if os.path.isfile(GPU_PY):
            try:
                a.device = "cuda" if subprocess.run([GPU_PY, "-c", "import torch;print(torch.cuda.is_available())"], capture_output=True,
                                                    text=True, timeout=120).stdout.strip().endswith("True") else "cpu"
            except Exception:
                pass
    print("device:", a.device, file=sys.stderr)
    lyric_lines = [l for l in open(a.lyrics, encoding="utf-8-sig").read().splitlines() if clean(l)]
    work = a.keep_dir or tempfile.mkdtemp(prefix="wwords_")
    os.makedirs(work, exist_ok=True)
    try:
        words_json = a.words
        vocals = a.vocals
        if not words_json:
            if not vocals:
                if not a.mp3:
                    sys.exit("need --mp3 (or --vocals / --words)")
                src = os.path.join(work, "song.mp3")             # ASCII path: Demucs fails silently on some names
                shutil.copy2(a.mp3, src)
                for dev in ([a.device, "cpu"] if a.device == "cuda" else ["cpu"]):
                    r = subprocess.run([DEMUCS_PY, "-X", "utf8", "-m", "demucs", "--two-stems=vocals", "-d", dev,
                                        "--segment", "7", "-o", work, src], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding="utf-8", errors="replace")
                    if os.path.isfile(os.path.join(work, "htdemucs", "song", "vocals.wav")):
                        break
                vocals = os.path.join(work, "htdemucs", "song", "vocals.wav")
                if not os.path.isfile(vocals):
                    sys.exit("demucs failed:\n" + r.stdout[-500:])
            words_json = os.path.join(work, "words.json")
            for dev in ([a.device, "cpu"] if a.device == "cuda" else ["cpu"]):
                r = subprocess.run([GPU_PY if dev == "cuda" else ALIGN_PY, "-X", "utf8", os.path.abspath(__file__), "--stage", "transcribe",
                                    "--vocals", vocals, "--out", words_json, "--lyrics", a.lyrics, "--model", a.model,
                                    "--language", a.language, "--device", dev],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                if os.path.isfile(words_json):
                    break
            if not os.path.isfile(words_json):
                sys.exit("whisper failed:\n" + r.stdout[-500:])
        words = json.load(open(words_json, encoding="utf-8"))
        out, plain = build(words, lyric_lines)
        open(a.out, "w", encoding="utf-8").write("\n".join(out) + "\n")
        if vocals and os.path.isfile(vocals):
            on = vocal_onset(vocals)
            first = re.search(r"<(\d+):(\d+\.\d+)>", out[0]) if out else None
            if on is not None and first:
                ft = int(first.group(1)) * 60 + float(first.group(2))
                if a.install and abs(ft - on) > 3.0:
                    print(f"NOT installed: first timed character {ft:.1f}s vs first vocal {on:.1f}s (Whisper missed the opening: lines would be mistimed)", file=sys.stderr)
                    sys.exit(4)
                print(f"first vocal energy at {on:.2f}s, first timed character at {ft:.2f}s"
                      + ("  <-- CHECK line 1 (>1.5 s apart)" if abs(ft - on) > 1.5 else ""), file=sys.stderr)
        print(f"{len(out) - plain}/{len(out)} lines timed from heard characters -> {a.out}", file=sys.stderr)
        if a.install and (len(out) - plain) < a.min_timed * len(out):
            print(f"NOT installed: only {len(out) - plain}/{len(out)} lines timed (< {a.min_timed:.0%})", file=sys.stderr)
            sys.exit(3)
        if a.install:
            sys.path.insert(0, HERE)
            from ledger import log
            if os.path.isfile(a.install):
                bdir = os.path.join(TOOLS, "align_out", "orig")
                os.makedirs(bdir, exist_ok=True)
                stem = os.path.splitext(os.path.basename(a.install))[0]
                shutil.copy2(a.install, os.path.join(bdir, stem + " (prev aligned).lrc"))
            shutil.copy2(a.out, a.install)
            log("align", a.mp3 or "", a.install, "ok",
                f"whisper-words method: {len(out) - plain} lines timed, {plain} plain; previous in tools/align_out/orig")
            print("installed", a.install, file=sys.stderr)
    finally:
        if not a.keep_dir:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
