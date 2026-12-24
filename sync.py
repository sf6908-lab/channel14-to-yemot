"""Records finished Channel 14 programmes from the channel's own catch-up server (tv.c14.co.il)
and uploads their audio to Yemot HaMashiach: extension 2 cut into short parts at natural pauses,
extension 3 the whole programme."""
import gzip, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import requests

# The archive server the c14 website player uses (catch-up of the live channel)
CDN = "https://r.il.cdn-redge.media/livedash/oil/ch14/live/now14/live.livx"
EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)      # the server counts ms from 2001-01-01 UTC
EPG_URLS = ["https://www.open-epg.com/files/israel.xml.gz", "https://www.open-epg.com/files/israel.xml"]
EPG_CHANNEL = "channel14.il"
YEMOT_PATH = os.environ.get("YEMOT_PATH", "ivr2:2/")
FULL_PATH = os.environ.get("FULL_PATH", "ivr2:3/")     # שלוחה 3: התוכניות המלאות, בלי חיתוך
TOKEN = os.environ.get("YEMOT_TOKEN", "")
if not TOKEN and os.environ.get("YEMOT_SYSTEM") and os.environ.get("YEMOT_PASSWORD"):
    TOKEN = f'{os.environ["YEMOT_SYSTEM"].strip()}:{os.environ["YEMOT_PASSWORD"].strip()}'
STATE_FILE = "state.json"
ATTEMPTS = 10
FIRST_RUN_UPLOAD = 3          # בהרצה הראשונה: רק 3 התוכניות האחרונות
LOOKBACK_HOURS = 24
MIN_MINUTES = 8               # מדלגים על מבזקים קצרים
SKIP_WORDS = ["(ש.ח.)", "מבזק"]   # שידור חוזר של מה שכבר עלה, ומבזקים
PART_MIN, PART_TARGET, PART_MAX = 6, 10, 15   # אורך כל קטע בדקות
SPLIT_VERSION = 1
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
      "Referer": "https://tv.c14.co.il/", "Origin": "https://tv.c14.co.il"}
S = requests.Session(); S.headers.update(UA)


def log(*a):
    print(*a, flush=True)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            s = json.load(f)
        if "epg_done" in s:
            return s
    return {"epg_done": [], "failed": {}}


def save_state(s):
    s["epg_done"] = s["epg_done"][-3000:]
    if "full_done" in s:
        s["full_done"] = s["full_done"][-3000:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def parse_t(t):
    return datetime.strptime(t[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone(timedelta(
        hours=int(t[15:18]), minutes=int(t[15] + t[18:20]))))


def schedule():
    for u in EPG_URLS:
        try:
            r = S.get(u, timeout=90); r.raise_for_status()
            data = gzip.decompress(r.content) if u.endswith(".gz") else r.content
            root = ET.fromstring(data)
            out = []
            for p in root.iter("programme"):
                if p.get("channel") != EPG_CHANNEL:
                    continue
                out.append({"start": parse_t(p.get("start")), "stop": parse_t(p.get("stop")),
                            "title": (p.findtext("title") or "").strip()})
            if out:
                return out
        except Exception as e:
            log("EPG failed", u, e)
    return []


def ms(dt):
    return int((dt - EPOCH).total_seconds() * 1000)


def fetch(url, tries=6):
    for i in range(tries):
        try:
            r = S.get(url, timeout=60)
            if r.status_code == 200 and r.content:
                return r.content
            err = r.status_code
        except Exception as e:
            err = e
        time.sleep(2 + 3 * i)
    raise RuntimeError(f"segment failed {url[-80:]}: {err}")


def download(prog, out="audio.mp3"):
    """Downloads the audio track of [start, stop) from the catch-up server and converts to MP3."""
    r = S.get(f"{CDN}?indexMode&startTime={ms(prog['start'])}&stopTime={ms(prog['stop'])}", timeout=60)
    r.raise_for_status()
    base = r.url.split("?")[0]
    mpd = r.text
    aset = mpd[mpd.index('contentType="audio"'):]
    tmpl = re.search(r"<SegmentTemplate([^>]*)/>", aset).group(1)
    attr = dict(re.findall(r'(\w+)="([^"]*)"', tmpl))
    rep = re.search(r'<Representation id="([^"]+)"[^>]*bandwidth="(\d+)"', aset)
    rid, bw = rep.group(1), rep.group(2)
    dur = int(attr["duration"]) / int(attr["timescale"])
    total = re.search(r'mediaPresentationDuration="PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?"', mpd)
    secs = int(total.group(1) or 0) * 3600 + int(total.group(2) or 0) * 60 + float(total.group(3) or 0)
    n = int(-(-secs // dur))
    first = int(attr["startNumber"])
    fill = lambda s, extra={}: base + s.replace("&amp;", "&").replace("$RepresentationID$", rid).replace(
        "$Bandwidth$", bw).replace("$Number$", str(extra.get("n", "")))
    init = fetch(fill(attr["initialization"]))
    with ThreadPoolExecutor(12) as ex:
        segs = list(ex.map(lambda i: fetch(fill(attr["media"], {"n": first + i})), range(n)))
    with open("audio.mp4", "wb") as f:
        f.write(init)
        for s in segs:
            f.write(s)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", "audio.mp4", "-vn", "-ac", "1", "-ar", "22050",
                    "-b:a", "32k", out], check=True, timeout=1800)
    os.remove("audio.mp4")
    log(f"  downloaded {n} segments, {secs/60:.0f} min")
    return out


def silences(path):
    """Returns the pauses in the audio as (middle_second, length)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "silencedetect=noise=-32dB:d=0.35",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=1800)
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            start = float(m.group(1)); continue
        m = re.search(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", line)
        if m and start is not None:
            out.append(((start + float(m.group(1))) / 2, float(m.group(2)))); start = None
    return out


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def split(path):
    """Cuts the programme into parts of about PART_TARGET minutes, each cut at the longest pause nearby."""
    total = duration(path)
    sil = silences(path)
    cuts, pos = [], 0.0
    while total - pos > PART_MAX * 60:
        lo, hi = pos + PART_MIN * 60, pos + PART_MAX * 60
        cand = [s for s in sil if lo <= s[0] <= hi]
        if cand:
            # prefer long pauses, and among similar ones the one nearest the target length
            best = max(cand, key=lambda s: s[1] - abs(s[0] - (pos + PART_TARGET * 60)) / 600)
            cut = best[0]
        else:
            cut = pos + PART_TARGET * 60
        cuts.append(cut); pos = cut
    bounds = [0.0] + cuts + [total]
    parts = []
    for i in range(len(bounds) - 1):
        name = f"part{i+1:02d}.mp3"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{bounds[i]:.2f}", "-to", f"{bounds[i+1]:.2f}",
                        "-i", path, "-c", "copy", name], check=True, timeout=600)
        parts.append(name)
    log(f"  split into {len(parts)} parts")
    return parts


def yemot(method, **data):
    r = requests.post(f"https://www.call2all.co.il/ym/api/{method}", data={"token": TOKEN, **data}, timeout=120)
    return r.json()


def clear_extension():
    """One-time: removes the full-length programmes uploaded before splitting existed."""
    j = yemot("GetIVR2Dir", path=YEMOT_PATH.rstrip("/"))
    files = [f["what"] for f in j.get("files", []) if f.get("fileType") == "AUDIO" or
             str(f.get("what", "")).lower().endswith((".wav", ".mp3"))]
    log("removing old full programmes:", len(files))
    if files:
        log("  ", yemot("FileAction", action="delete", **{f"what{i}": w for i, w in enumerate(files)}).get("responseStatus"))


def upload(path, title, dest=None):
    with open(path, "rb") as f:
        r = requests.post("https://www.call2all.co.il/ym/api/UploadFile",
                          data={"token": TOKEN, "path": dest or YEMOT_PATH, "convertAudio": "1", "autoNumbering": "true"},
                          files={"file": ("audio.mp3", f, "audio/mpeg")}, timeout=900)
    j = r.json()
    if j.get("responseStatus") != "OK":
        raise RuntimeError(f"Yemot: {j}")
    return j


def process(prog, want_parts, want_full):
    """Downloads the programme once; uploads it whole to extension 4 and/or cut into parts to extension 2."""
    last = None
    for i in range(1, ATTEMPTS + 1):
        try:
            if not prog.get("_audio") or not os.path.exists(prog["_audio"]):
                prog["_audio"] = download(prog, "full.mp3")
            if want_full and not prog.get("_full_ok"):
                upload(prog["_audio"], prog["title"], FULL_PATH)
                prog["_full_ok"] = True
                log("  full programme uploaded to", FULL_PATH)
            if want_parts:
                if not prog.get("_parts"):
                    prog["_parts"] = split(prog["_audio"])
                    prog["_sent"] = 0
                while prog["_sent"] < len(prog["_parts"]):
                    upload(prog["_parts"][prog["_sent"]], prog["title"])
                    prog["_sent"] += 1
                for f in prog["_parts"]:
                    os.remove(f)
                prog["_parts"] = []
                prog["_parts_ok"] = True
            if os.path.exists(prog["_audio"]):
                os.remove(prog["_audio"])
            log("  done on attempt", i)
            return True
        except Exception as e:
            last = e
            log(f"  attempt {i}/{ATTEMPTS} failed:", str(e)[:300])
            time.sleep(min(15 * i, 60))
    log("  giving up for this run:", str(last)[:300])
    return False


def main():
    if not TOKEN:
        log("Yemot password secret (YEMOT_PASSWORD) is missing")
        return
    state = load_state()
    # כשיוטיוב העלה בהצלחה ב־3 השעות האחרונות, האתר לא מעלה (שלא יהיו כפילויות בשלוחה 2)
    yt_ok = os.path.exists("yt_last_ok.txt") and time.time() - int(open("yt_last_ok.txt").read() or 0) < 3 * 3600
    first_run = not state["epg_done"] and not state["failed"]
    if state.get("split_version") != SPLIT_VERSION:
        clear_extension()
        state["split_version"] = SPLIT_VERSION
        if not first_run:   # re-upload the latest programmes, now cut into parts
            state["epg_done"] = state["epg_done"][:-FIRST_RUN_UPLOAD]
        save_state(state)
    now = datetime.now(timezone.utc)
    progs = [p for p in schedule()
             if p["stop"] <= now - timedelta(minutes=3)
             and p["stop"] >= now - timedelta(hours=LOOKBACK_HOURS)
             and (p["stop"] - p["start"]) >= timedelta(minutes=MIN_MINUTES)
             and not any(w in p["title"] for w in SKIP_WORDS)]
    progs.sort(key=lambda p: p["start"])
    log("finished programmes in window:", len(progs))
    key = lambda p: p["start"].strftime("%Y%m%d%H%M")
    new = [p for p in progs if key(p) not in state["epg_done"]]
    if first_run:
        state["epg_done"].extend(key(p) for p in new[:-FIRST_RUN_UPLOAD])
        new = new[-FIRST_RUN_UPLOAD:]
    if "full_done" not in state:   # שלוחה 4 מתחילה מ־3 התוכניות האחרונות
        state["full_done"] = [key(p) for p in progs[:-FIRST_RUN_UPLOAD]]
        state["full_failed"] = {}
    if yt_ok:
        log("YouTube is working - site parts paused; marking", len(new), "programmes as done")
        state["epg_done"].extend(key(p) for p in new)
        new = []
    parts_keys = {key(p) for p in new}
    todo = [p for p in progs if key(p) in parts_keys or key(p) not in state["full_done"]]
    for p in todo:  # oldest first
        k = key(p)
        want_parts, want_full = k in parts_keys, k not in state["full_done"]
        log(p["start"].strftime("%d/%m %H:%M UTC"), p["title"], "| parts:", want_parts, "| full:", want_full)
        ok = process(p, want_parts, want_full)
        if want_full:
            if p.get("_full_ok"):
                state["full_done"].append(k); state["full_failed"].pop(k, None)
            else:
                state["full_failed"][k] = state["full_failed"].get(k, 0) + 1
                if state["full_failed"][k] >= 3:
                    state["full_done"].append(k)
        if want_parts:
            if ok or p.get("_parts_ok"):
                state["epg_done"].append(k); state["failed"].pop(k, None)
            else:
                state["failed"][k] = state["failed"].get(k, 0) + 1
                if state["failed"][k] >= 3:
                    state["epg_done"].append(k)
        save_state(state)
    save_state(state)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("error:", e)
    sys.exit(0)  # never fail the workflow, so GitHub sends no failure emails
