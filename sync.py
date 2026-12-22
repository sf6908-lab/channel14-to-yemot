"""Records finished Channel 14 programmes from the channel's own catch-up server (tv.c14.co.il)
and uploads their audio to Yemot HaMashiach extension 2."""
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
TOKEN = os.environ.get("YEMOT_TOKEN", "")
if not TOKEN and os.environ.get("YEMOT_SYSTEM") and os.environ.get("YEMOT_PASSWORD"):
    TOKEN = f'{os.environ["YEMOT_SYSTEM"].strip()}:{os.environ["YEMOT_PASSWORD"].strip()}'
STATE_FILE = "state.json"
ATTEMPTS = 10
FIRST_RUN_UPLOAD = 3          # בהרצה הראשונה: רק 3 התוכניות האחרונות
LOOKBACK_HOURS = 24
MIN_MINUTES = 8               # מדלגים על מבזקים קצרים
SKIP_WORDS = ["(ש.ח.)", "מבזק"]   # שידור חוזר של מה שכבר עלה, ומבזקים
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


def upload(path, title):
    with open(path, "rb") as f:
        r = requests.post("https://www.call2all.co.il/ym/api/UploadFile",
                          data={"token": TOKEN, "path": YEMOT_PATH, "convertAudio": "1", "autoNumbering": "true"},
                          files={"file": ("audio.mp3", f, "audio/mpeg")}, timeout=900)
    j = r.json()
    if j.get("responseStatus") != "OK":
        raise RuntimeError(f"Yemot: {j}")
    return j


def process(prog):
    last = None
    for i in range(1, ATTEMPTS + 1):
        try:
            p = download(prog)
            upload(p, prog["title"])
            log("  uploaded on attempt", i)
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
    first_run = not state["epg_done"] and not state["failed"]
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
    for p in new:  # oldest first
        log(p["start"].strftime("%d/%m %H:%M UTC"), p["title"])
        k = key(p)
        if process(p):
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
