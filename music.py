"""מוזיקה במייל: שולחים קישור יוטיוב ל־sf6908+music@gmail.com, והשיר (MP3) נשמר בתיקיית "🎵 מוזיקה" בדרייב + מייל חוזר.
התור מגיע מה־Apps Script (queue.json), וההעלאה לדרייב באותו מנגנון של yt.py."""
import base64, json, os, re
from yt import ytdlp, new_warp_ip, drive_call, log, CLIENTS, CHUNK, DRIVE_URL

# הגבלה לערוץ מסוים: שים כאן מזהה ערוץ (UC...). ריק = כל ערוץ.
ALLOWED_CHANNEL_ID = ""
TRIES = 4


def download(url):
    for f in os.listdir("."):
        if f.startswith("music."):
            os.remove(f)
    for attempt in range(1, TRIES + 1):
        client = CLIENTS[(attempt - 1) % len(CLIENTS)]
        args = ["-x", "--audio-format", "mp3", "--audio-quality", "0", "--print", "after_move:%(title)s",
                "-o", "music.%(ext)s"]
        if ALLOWED_CHANNEL_ID:
            args += ["--match-filter", f"channel_id={ALLOWED_CHANNEL_ID}"]
        r = ytdlp(client, *args, url)
        if os.path.exists("music.mp3"):
            title = (r.stdout.strip().splitlines() or ["שיר"])[-1]
            return title, None
        if "does not pass filter" in (r.stdout + r.stderr):
            return None, "הקישור לא מהערוץ המורשה"
        log(f"  ניסיון {attempt} ({client}) נכשל:", (r.stderr.strip().splitlines() or ["?"])[-1][:200])
        new_warp_ip()
    return None, "ההורדה נכשלה"


def to_drive(title, url):
    size = os.path.getsize("music.mp3")
    base = {"kind": "music", "title": title, "url": url, "size": size, "mime": "audio/mpeg"}
    sess = drive_call({**base, "action": "start"})["session"]
    with open("music.mp3", "rb") as f:
        pos = 0
        while pos < size:
            data = f.read(CHUNK)
            j = drive_call({**base, "action": "chunk", "session": sess, "start": pos,
                            "data": base64.b64encode(data).decode()})
            pos += len(data)
    return j.get("url", "")


def main():
    q = json.load(open("queue.json", encoding="utf-8")).get("items", [])
    log(f"בתור: {len(q)}")
    for it in q:
        url = it["url"]
        log("▶", url)
        title, err = download(url)
        try:
            if err:
                drive_call({"action": "music_fail", "url": url, "error": err})
                log("  ", err)
                continue
            log("  ✔", title, to_drive(title, url))
        except Exception as e:
            log("  שגיאה:", str(e)[:300])


if __name__ == "__main__":
    if DRIVE_URL:
        main()
