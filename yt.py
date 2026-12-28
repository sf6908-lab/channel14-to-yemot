"""ערוץ 14 מיוטיוב לשלוחה 2: כל סרטון חדש בערוץ C14 (כולל ראיונות), אודיו ב־MP3 לימות, ווידאו עד 480p לדרייב + מייל.
בודק דרך פיד ה־RSS, מדלג על שידורים חיים, מוריד עם yt-dlp דרך WARP, ומעלה לימות."""
import json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import base64
import requests

CHANNEL_ID = "UCKEImtWikw9usC1pl_9m1nQ"          # C14 - דף היוטיוב הרשמי של ערוץ 14
RSS = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
YEMOT_PATH = os.environ.get("YEMOT_PATH", "ivr2:2/")
TOKEN = f'{os.environ.get("YEMOT_SYSTEM","").strip()}:{os.environ.get("YEMOT_PASSWORD","").strip()}'
PROXY = os.environ.get("YT_PROXY", "")            # socks5://127.0.0.1:40000 כש־WARP פועל
DONE, FAILED, LAST_OK = "done.txt", "yt_failed.json", "yt_last_ok.txt"
TRIES = 6                 # ניסיונות לסרטון בכל ריצה, עם WARP חדש וסוג נגן אחר בכל ניסיון
CLIENTS = ["default", "tv", "android_vr", "web_safari", "mweb", "web_embedded"]
MAX_PER_RUN = 8
FIRST_RUN = 3             # בהרצה הראשונה: רק 3 הסרטונים האחרונים
DRIVE_URL = os.environ.get("DRIVE_WEBAPP_URL", "").strip()   # Apps Script: וידאו לדרייב + מייל
CHUNK = 8 * 1024 * 1024   # כפולה של 256KB, כנדרש בהעלאה resumable של דרייב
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
    """קריאה אחת ל־yt-dlp (פחות בקשות = פחות חשד לבוט): וידאו עד 480p, וממנו אודיו לימות.
    מחזיר 'live', 'ok' או הודעת שגיאה."""
    url = f"https://www.youtube.com/watch?v={v['id']}"
    for f in os.listdir("."):
        if f.startswith(("yt_audio.", "yt_video.")):
            os.remove(f)
    client = CLIENTS[(attempt - 1) % len(CLIENTS)]
    r = ytdlp(client, "--match-filter", "live_status!=is_live & live_status!=is_upcoming & live_status!=post_live",
              "--print", "after_move:filepath", "--no-quiet",
              "-f", "bv*[height<=480]+ba/b[height<=480]/bv*+ba/b", "-S", "res:480,ext:mp4:m4a",
              "--merge-output-format", "mp4", "-o", "yt_video.%(ext)s", url)
    if os.path.exists("yt_video.mp4"):
        a = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "yt_video.mp4", "-vn", "-ac", "1", "-ar", "22050",
                            "-b:a", "48k", "yt_audio.mp3"], capture_output=True, text=True, timeout=900)
        if os.path.exists("yt_audio.mp3"):
            return "ok"
        return "error (ffmpeg): " + a.stderr.strip()[-200:]
    if r.returncode == 0 and "does not pass filter" in (r.stdout + r.stderr):
        return "live"
    return f"error ({client}): " + (r.stderr.strip().splitlines() or ["?"])[-1]


def drive_call(payload, tries=4):
    for i in range(tries):
        try:
            r = requests.post(DRIVE_URL, data=json.dumps(payload), timeout=300,
                              headers={"Content-Type": "text/plain;charset=utf-8"})
            j = r.json()
            if j.get("ok"):
                return j
            err = j.get("error")
        except Exception as e:
            err = str(e)
        log(f"  דרייב: ניסיון {i + 1} נכשל:", str(err)[:200])
        time.sleep(5 * (i + 1))
    raise RuntimeError(err)


def to_drive(v):
    """מעלה את הווידאו לתיקיית התאריך בדרייב; ה־Apps Script שולח מייל עם הקישור. כשל כאן לא עוצר את ימות."""
    if not DRIVE_URL or not os.path.exists("yt_video.mp4"):
        return
    try:
        size = os.path.getsize("yt_video.mp4")
        base = {"title": v["title"], "published": v["published"], "video_id": v["id"], "size": size}
        sess = drive_call({**base, "action": "start"})["session"]
        with open("yt_video.mp4", "rb") as f:
            pos = 0
            while pos < size:
                data = f.read(CHUNK)
                j = drive_call({**base, "action": "chunk", "session": sess, "start": pos,
                                "data": base64.b64encode(data).decode()})
                pos += len(data)
        log(f"  דרייב + מייל: {j.get('url', '')} ({size // 1048576}MB)")
    except Exception as e:
        log("  דרייב נכשל (ימות לא מושפע):", str(e)[:300])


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
            log("  שידור חי - מדלג"); add_done(v["id"]); continue
        if res == "ok":
            ok, j = upload(v["title"])
            if ok:
                log("  הועלה לימות:", j.get("path", "")); add_done(v["id"]); failed.pop(v["id"], None)
                to_drive(v)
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
