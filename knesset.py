"""ערוץ הכנסת מיוטיוב לשלוחה 4 > 2: כל סרטון חדש בערוץ "ערוץ כנסת 99", אודיו בלבד, ב־MP3.
זהה ל־yt.py של ערוץ 14; ההבדלים: הערוץ, השלוחה, קבצי המעקב, ושידור חי לא נזנח אלא נבדק שוב עד שיסתיים.
בודק דרך פיד ה־RSS, מדלג על שידורים חיים, מוריד עם yt-dlp דרך WARP, ומעלה לימות."""
import json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import requests

CHANNEL_ID = "UCpjNXONNE-JUz7QACB1Cgcw"          # ערוץ כנסת 99 - דף היוטיוב הרשמי של ערוץ הכנסת
RSS = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
YEMOT_PATH = os.environ.get("YEMOT_PATH", "ivr2:4/2/")
TOKEN = f'{os.environ.get("YEMOT_SYSTEM","").strip()}:{os.environ.get("YEMOT_PASSWORD","").strip()}'
PROXY = os.environ.get("YT_PROXY", "")            # socks5://127.0.0.1:40000 כש־WARP פועל
DONE, FAILED, LAST_OK = "knesset_done.txt", "knesset_failed.json", "knesset_last_ok.txt"
TRIES = 6                 # ניסיונות לסרטון בכל ריצה, עם WARP חדש וסוג נגן אחר בכל ניסיון
CLIENTS = ["default", "tv", "android_vr", "web_safari", "mweb", "web_embedded"]
MAX_PER_RUN = 8
FIRST_RUN = 3             # בהרצה הראשונה: רק 3 הסרטונים האחרונים
GIVE_UP_HOURS = 24        # סרטון שנחסם יותר מיממה - מוותרים עליו
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def log(*a):
    print(*a, flush=True)


def read_done():
    return set(open(DONE, encoding="utf-8").read().split()) if os.path.exists(DONE) else None


def add_done(vid):
    with open(DONE, "a", encoding="utf-8") as f:
        f.write(vid + "\n")


def feed():
    r = requests.get(RSS, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for e in root.findall("a:entry", NS):
        out.append({"id": e.findtext("yt:videoId", namespaces=NS), "title": e.findtext("a:title", namespaces=NS),
                    "published": e.findtext("a:published", namespaces=NS)})
    return sorted(out, key=lambda v: v["published"])   # oldest first


def new_warp_ip():
    if not PROXY:
        return
    log("  WARP: מתחבר מחדש לכתובת חדשה")
    for c in (["disconnect"], ["registration", "delete"], ["registration", "new"], ["mode", "proxy"], ["connect"]):
        subprocess.run(["warp-cli", "--accept-tos", *c], capture_output=True, timeout=60)
    time.sleep(6)
    r = subprocess.run(["curl", "-s", "-m", "15", "--socks5-hostname", PROXY.split("//")[1],
                        "https://www.cloudflare.com/cdn-cgi/trace"], capture_output=True, text=True)
    log("  ", " ".join(l for l in r.stdout.splitlines() if l.startswith(("ip=", "warp="))))


def ytdlp(client, *args):
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--retries", "5", "--fragment-retries", "5",
           "--extractor-retries", "2", "--sleep-requests", "1", "--extractor-args", f"youtube:player_client={client}"]
    if PROXY:
        cmd += ["--proxy", PROXY]
    return subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=1500)


def get(v, attempt=1):
    """קריאה אחת ל־yt-dlp (פחות בקשות = פחות חשד לבוט). מחזיר 'live', 'ok' או הודעת שגיאה."""
    url = f"https://www.youtube.com/watch?v={v['id']}"
    for f in os.listdir("."):
        if f.startswith("yt_audio."):
            os.remove(f)
    client = CLIENTS[(attempt - 1) % len(CLIENTS)]
    r = ytdlp(client, "--match-filter", "live_status!=is_live & live_status!=is_upcoming & live_status!=post_live",
              "--print", "after_move:filepath", "--no-quiet", "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
              "--postprocessor-args", "ffmpeg:-ac 1 -ar 22050 -b:a 48k", "-o", "yt_audio.%(ext)s", url)
    if os.path.exists("yt_audio.mp3"):
        return "ok"
    if r.returncode == 0 and "does not pass filter" in (r.stdout + r.stderr):
        return "live"
    return f"error ({client}): " + (r.stderr.strip().splitlines() or ["?"])[-1]


def upload(title):
    with open("yt_audio.mp3", "rb") as f:
        r = requests.post("https://www.call2all.co.il/ym/api/UploadFile",
                          data={"token": TOKEN, "path": YEMOT_PATH, "convertAudio": "1", "autoNumbering": "true"},
                          files={"file": ("audio.mp3", f, "audio/mpeg")}, timeout=900)
    j = r.json()
    return j.get("responseStatus") == "OK", j


def main():
    if TOKEN == ":" or TOKEN.endswith(":"):
        log("חסרה סיסמת ימות (YEMOT_PASSWORD)"); return
    videos = feed()
    log("סרטונים בפיד:", len(videos))
    done = read_done()
    if done is None:   # הרצה ראשונה - לא מציפים את השלוחה
        for v in videos[:-FIRST_RUN]:
            add_done(v["id"])
        done = read_done() or set()
    failed = json.load(open(FAILED)) if os.path.exists(FAILED) else {}
    todo = [v for v in videos if v["id"] not in done][:MAX_PER_RUN]
    log("חדשים:", len(todo))
    now = time.time()
    for v in todo:
        log(v["published"][:16], v["title"])
        res = "?"
        for i in range(1, TRIES + 1):
            res = get(v, i)
            if res in ("ok", "live"):
                break
            log(f"  ניסיון {i}/{TRIES} נכשל:", res[:200])
            new_warp_ip()
            time.sleep(3 * i)
        if res == "live":
            log("  שידור חי - ייבדק שוב בריצה הבאה"); continue   # ועדות ומליאה משודרות בלייב ועולות אחרי שמסתיימות
        if res == "ok":
            ok, j = upload(v["title"])
            if ok:
                log("  הועלה לימות:", j.get("path", "")); add_done(v["id"]); failed.pop(v["id"], None)
                open(LAST_OK, "w").write(str(int(now)))
                continue
            log("  ימות לא ענתה OK:", j)
        first = failed.setdefault(v["id"], now)
        if now - first > GIVE_UP_HOURS * 3600:
            log("  מוותר על הסרטון"); add_done(v["id"]); failed.pop(v["id"], None)
    json.dump(failed, open(FAILED, "w"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("שגיאה:", e)
    sys.exit(0)
