"""Checks the Channel 14 YouTube channel for new videos and uploads their audio to Yemot HaMashiach extension 2."""
import json, os, subprocess, sys, time, glob
import xml.etree.ElementTree as ET
import urllib.request
import requests

CHANNEL_ID = "UCKEImtWikw9usC1pl_9m1nQ"   # ערוץ 14 (C14)
YEMOT_PATH = os.environ.get("YEMOT_PATH", "ivr2:2/")
TOKEN = os.environ.get("YEMOT_TOKEN", "")
if not TOKEN and os.environ.get("YEMOT_SYSTEM") and os.environ.get("YEMOT_PASSWORD"):
    TOKEN = f'{os.environ["YEMOT_SYSTEM"].strip()}:{os.environ["YEMOT_PASSWORD"].strip()}'
STATE_FILE = "state.json"
ATTEMPTS = 10            # ניסיונות לכל קובץ
FIRST_RUN_UPLOAD = 3     # בהרצה הראשונה מעלים רק את 3 האחרונים
COOKIES = "cookies.txt" if os.path.exists("cookies.txt") else None


def log(*a):
    print(*a, flush=True)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"done": [], "failed": {}}


def save_state(s):
    s["done"] = s["done"][-3000:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def latest_videos():
    """Regular uploads from the channel's Videos tab (no Shorts, no live), newest first."""
    ids = []
    cmd = ["yt-dlp", "--flat-playlist", "--playlist-end", "15", "--print", "%(id)s|%(live_status)s",
           f"https://www.youtube.com/channel/{CHANNEL_ID}/videos"]
    if COOKIES:
        cmd[1:1] = ["--cookies", COOKIES]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout
        for line in out.splitlines():
            vid, _, live = line.partition("|")
            if vid and live not in ("is_live", "is_upcoming"):
                ids.append(vid)
    except Exception as e:
        log("videos tab failed:", e)
    if not ids:  # fallback: RSS feed
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
        xml = urllib.request.urlopen(url, timeout=30).read()
        ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        for e in ET.fromstring(xml).findall("a:entry", ns):
            link = e.find("a:link", ns).get("href", "")
            if "/shorts/" not in link:
                ids.append(e.find("yt:videoId", ns).text)
    return ids


def download(vid):
    for f in glob.glob("audio.*"):
        os.remove(f)
    cmd = ["yt-dlp", "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
           "--audio-quality", "32K", "--postprocessor-args", "ExtractAudio:-ac 1 -ar 22050",
           "--match-filter", "!is_live & duration>60",
           "-o", "audio.%(ext)s", f"https://www.youtube.com/watch?v={vid}"]
    if COOKIES:
        cmd[1:1] = ["--cookies", COOKIES]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if os.path.exists("audio.mp3"):
        return "audio.mp3"
    if "does not pass filter" in r.stdout:
        return "skip"
    raise RuntimeError((r.stderr or r.stdout)[-600:])


def upload(path):
    with open(path, "rb") as f:
        r = requests.post("https://www.call2all.co.il/ym/api/UploadFile",
                          data={"token": TOKEN, "path": YEMOT_PATH, "convertAudio": "1", "autoNumbering": "true"},
                          files={"file": ("audio.mp3", f, "audio/mpeg")}, timeout=600)
    j = r.json()
    if j.get("responseStatus") != "OK":
        raise RuntimeError(f"Yemot: {j}")
    return j


def process(vid):
    last = None
    for i in range(1, ATTEMPTS + 1):
        try:
            p = download(vid)
            if p == "skip":
                log(vid, "skipped (short/live)")
                return True
            upload(p)
            log(vid, "uploaded on attempt", i)
            return True
        except Exception as e:
            last = e
            log(vid, f"attempt {i}/{ATTEMPTS} failed:", str(e)[:300])
            time.sleep(min(20 * i, 60))
    log(vid, "giving up for this run:", str(last)[:300])
    return False


def main():
    if not TOKEN:
        log("Yemot password secret (YEMOT_PASSWORD) is missing")
        return
    state = load_state()
    first_run = not state["done"] and not state["failed"]
    vids = latest_videos()
    log("found", len(vids), "videos")
    new = [v for v in vids if v not in state["done"]]
    if first_run:
        state["done"].extend(new[FIRST_RUN_UPLOAD:])
        new = new[:FIRST_RUN_UPLOAD]
    for vid in reversed(new):  # oldest first, so numbering follows upload order
        if process(vid):
            state["done"].append(vid)
            state["failed"].pop(vid, None)
        else:
            n = state["failed"].get(vid, 0) + 1
            state["failed"][vid] = n
            if n >= 3:  # 3 runs x 10 attempts each, then stop trying this one
                state["done"].append(vid)
        save_state(state)
    save_state(state)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("error:", e)
    sys.exit(0)  # never fail the workflow, so GitHub sends no failure emails
