"""מוזיקה במייל: שולחים קישור יוטיוב אחד או כמה (עד 20) ל־sf6908+music@gmail.com.
שיר אחד נשמר בתיקייה הראשית "🎵 מוזיקה"; כמה קישורים במייל אחד נשמרים בתת־תיקייה "🎵 ..." בתוכה.
עמידות: כל שיר מנסה 8 פעמים (נגן אחר + כתובת WARP חדשה, ובסוף גם בלי פרוקסי), עם מגבלת זמן לכל ניסיון.
מה שלא הצליח נשאר בתור ב־Apps Script ומנוסה שוב בריצות הבאות (עד 6 ריצות), ורק אז נשלח מייל כישלון."""
import base64, json, os, subprocess, time
from yt import new_warp_ip, drive_call, log, CLIENTS, CHUNK, DRIVE_URL, PROXY


def ytdlp(client, *args, proxy=True):
    """כמו ב־yt.py, אבל עם הגבלת 7 דקות לניסיון כדי שלעולם לא ייתקע."""
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--retries", "5", "--fragment-retries", "5",
           "--extractor-retries", "2", "--extractor-args", f"youtube:player_client={client}"]
    if proxy and PROXY:
        cmd += ["--proxy", PROXY]
    return subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=420)

# הגבלה לערוץ מסוים: שים כאן מזהה ערוץ (UC...). ריק = כל ערוץ.
ALLOWED_CHANNEL_ID = ""
TRIES = 8
DEADLINE = time.time() + 40 * 60     # אחרי 40 דקות לא מתחילים שיר חדש; השאר יחכה לריצה הבאה


def clean():
    for f in os.listdir("."):
        if f.startswith("music."):
            os.remove(f)


def download(url):
    for attempt in range(1, TRIES + 1):
        clean()
        client = CLIENTS[(attempt - 1) % len(CLIENTS)]
        no_proxy = attempt > TRIES - 2            # שני הניסיונות האחרונים - ישירות, בלי WARP
        args = ["--socket-timeout", "30", "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                "--audio-quality", "0", "--print", "after_move:%(title)s", "-o", "music.%(ext)s", "--embed-thumbnail", "--convert-thumbnails", "jpg", "--embed-metadata"]
        if ALLOWED_CHANNEL_ID:
            args += ["--match-filter", f"channel_id={ALLOWED_CHANNEL_ID}"]
        try:
            r = ytdlp(client, *args, url, proxy=not no_proxy)
            out, err = r.stdout, r.stderr
        except Exception as e:                    # כולל timeout - לא נתקעים
            out, err = "", str(e)
        if os.path.exists("music.mp3") and os.path.getsize("music.mp3") > 10000:
            return (out.strip().splitlines() or ["שיר"])[-1], None
        if "does not pass filter" in out + err:
            return None, "הקישור לא מהערוץ המורשה"
        if any(s in err for s in ("Video unavailable", "Private video", "This video has been removed")):
            return None, "הסרטון לא זמין ביוטיוב"
        log(f"  ניסיון {attempt}/{TRIES} ({client}{', ישיר' if no_proxy else ''}) נכשל:",
            (err.strip().splitlines() or ["?"])[-1][:200])
        new_warp_ip()
        time.sleep(min(20, 3 * attempt))
    return None, "ההורדה נכשלה אחרי 8 ניסיונות"


def to_drive(title, url, folder):
    size = os.path.getsize("music.mp3")
    base = {"kind": "music", "title": title, "url": url, "size": size, "mime": "audio/mpeg", "folder": folder}
    last = None
    for attempt in range(3):                      # אם העלאה נפתחה ונשברה - פותחים העלאה חדשה
        try:
            sess = drive_call({**base, "action": "start"})["session"]
            with open("music.mp3", "rb") as f:
                pos, j = 0, {}
                while pos < size:
                    data = f.read(CHUNK)
                    j = drive_call({**base, "action": "chunk", "session": sess, "start": pos,
                                    "data": base64.b64encode(data).decode()})
                    pos += len(data)
            return j.get("url", "")
        except Exception as e:
            last = e
            log("  העלאה לדרייב נכשלה, מנסה שוב:", str(e)[:200])
            time.sleep(10)
    raise RuntimeError(f"דרייב: {last}")


def main():
    jobs = json.load(open("queue.json", encoding="utf-8")).get("jobs", [])
    log(f"מיילים בתור: {len(jobs)}")
    for job in jobs:
        ok, failed = [], []
        log(f"✉ {job.get('subject', '')} | {len(job['urls'])} קישורים | ריצה {job.get('tries')}",
            f"→ {job.get('folder') or 'תיקייה ראשית'}")
        for url in job["urls"]:
            if time.time() > DEADLINE:
                log("  נגמר הזמן לריצה הזו, השאר בריצה הבאה"); break
            log("▶", url)
            title, err = download(url)
            if not err:
                try:
                    ok.append({"url": url, "title": title, "link": to_drive(title, url, job.get("folder", ""))})
                    log("  ✔", title)
                except Exception as e:
                    err = str(e)[:300]
            if err:
                failed.append({"url": url, "error": err}); log("  ✖", err)
            clean()
        try:
            drive_call({"action": "music_done", "mid": job["mid"], "ok": ok, "failed": failed})
        except Exception as e:
            log("  דיווח נכשל (יתוקן בריצה הבאה):", str(e)[:200])


if __name__ == "__main__":
    if DRIVE_URL:
        try:
            main()
        except Exception as e:
            log("שגיאה:", e)
