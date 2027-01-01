// ערוץ 14 → דרייב + מייל. מקבל מ־GitHub סרטון בחלקים, שומר בתיקייה לפי תאריך ושולח מייל.
const ROOT_NAME = 'ערוץ 14 - שידורים חוזרים';
const MAIL_TO = 'sf6908+c14@gmail.com';
const TZ = 'Asia/Jerusalem';
const EMOJI = '📺';                                   // מופיע על התיקייה הראשית ועל כל קובץ ותיקייה בתוכה
const MUSIC_TO = 'sf6908+music@gmail.com';
const MUSIC_EMOJI = '🎵';
const MUSIC_DIR = '🎵 מוזיקה';                          // תיקייה בדרייב
const MUSIC_LABEL = '🎵 מוזיקה';                        // תווית בג׳ימייל
const SENSITIVE = '⚠️ קבצים רגישים - לא למחיקה';
const SENSITIVE_FILES = ['ערוץ 14 לדרייב ומייל', 'פרויקט ללא שם', 'סטטיסטיקה - שלוחת תרגום 6'];

function doPost(e) {
  try {
    const p = JSON.parse(e.postData.contents);
    if (p.action === 'start') return out_(start_(p));
    if (p.action === 'chunk') return out_(chunk_(p));
    if (p.action === 'music_done') return out_(musicDone_(p));
    if (p.action === 'music_fail') return out_(musicFail_(p));
    return out_({ ok: false, error: 'unknown action' });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  }
}

function doGet(e) {
  if (e && e.parameter && e.parameter.a === 'music') return out_(musicQueue_());
  return out_({ ok: true, service: 'c14-drive' });
}

function out_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

function tag_(name) {
  return name.indexOf(EMOJI) === 0 ? name : EMOJI + ' ' + name;
}

function root_() {
  const props = PropertiesService.getScriptProperties();
  let root;
  const rootId = props.getProperty('ROOT_ID');
  try { root = rootId ? DriveApp.getFolderById(rootId) : null; } catch (e) { root = null; }
  if (!root || root.isTrashed()) {
    let it = DriveApp.getRootFolder().getFoldersByName(tag_(ROOT_NAME));
    if (!it.hasNext()) it = DriveApp.getRootFolder().getFoldersByName(ROOT_NAME);
    root = it.hasNext() ? it.next() : DriveApp.createFolder(tag_(ROOT_NAME));
    props.setProperty('ROOT_ID', root.getId());
  }
  if (root.getName() !== tag_(root.getName())) root.setName(tag_(root.getName()));
  return root;
}

function folderFor_(published) {
  const root = root_();
  const d = published ? new Date(published) : new Date();
  const plain = Utilities.formatDate(d, TZ, 'yyyy-MM-dd') + ' (' + Utilities.formatDate(d, TZ, 'dd.MM.yyyy') + ')';
  const name = tag_(plain);
  let it = root.getFoldersByName(name);
  if (it.hasNext()) return it.next();
  it = root.getFoldersByName(plain);
  if (it.hasNext()) { const f = it.next(); f.setName(name); return f; }
  return root.createFolder(name);
}

function safe_(s) {
  return String(s || 'video').replace(/[\\/:*?"<>|\n\r]+/g, ' ').trim().slice(0, 150);
}

function start_(p) {
  const music = p.kind === 'music';
  const folder = music ? musicSub_(p.folder) : folderFor_(p.published);
  const mime = p.mime || 'video/mp4';
  const meta = music
    ? { name: MUSIC_EMOJI + ' ' + safe_(p.title) + '.mp3', parents: [folder.getId()], mimeType: mime, description: p.url }
    : { name: tag_(safe_(p.title)) + '.mp4', parents: [folder.getId()], mimeType: mime,
        description: 'https://www.youtube.com/watch?v=' + p.video_id };
  const r = UrlFetchApp.fetch('https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id', {
    method: 'post', contentType: 'application/json; charset=UTF-8', payload: JSON.stringify(meta),
    headers: { Authorization: 'Bearer ' + ScriptApp.getOAuthToken(), 'X-Upload-Content-Type': mime,
               'X-Upload-Content-Length': String(p.size) },
    muteHttpExceptions: true
  });
  const h = r.getAllHeaders();
  const loc = h['Location'] || h['location'];
  if (!loc) throw new Error('no upload session: ' + r.getResponseCode() + ' ' + r.getContentText().slice(0, 300));
  return { ok: true, session: loc };
}

function chunk_(p) {
  const bytes = Utilities.base64Decode(p.data);
  const start = Number(p.start), total = Number(p.size), end = start + bytes.length - 1;
  const r = UrlFetchApp.fetch(p.session, {
    method: 'put', payload: bytes, contentType: p.mime || 'video/mp4',
    headers: { 'Content-Range': 'bytes ' + start + '-' + end + '/' + total },
    muteHttpExceptions: true
  });
  const code = r.getResponseCode();
  if (code === 308) return { ok: true, done: false };
  if (code !== 200 && code !== 201) throw new Error('upload ' + code + ': ' + r.getContentText().slice(0, 300));
  const id = JSON.parse(r.getContentText()).id;
  const url = 'https://drive.google.com/file/d/' + id + '/view';
  if (p.kind === 'music') return { ok: true, done: true, id: id, url: url };
  const folder = folderFor_(p.published);
  const when = Utilities.formatDate(new Date(p.published || Date.now()), TZ, 'dd.MM.yyyy HH:mm');
  const mb = Math.round(total / 1048576);
  MailApp.sendEmail({
    to: MAIL_TO,
    subject: EMOJI + ' ערוץ 14: ' + p.title,
    htmlBody: '<div dir="rtl" style="font-family:Arial">' +
      '<h3>' + esc_(p.title) + '</h3>' +
      '<p>פורסם: ' + when + ' · ' + mb + 'MB</p>' +
      '<p><a href="' + url + '"><b>▶ לצפייה בסרטון בדרייב</b></a></p>' +
      '<p><a href="' + folder.getUrl() + '">תיקיית היום</a> · ' +
      '<a href="https://www.youtube.com/watch?v=' + p.video_id + '">ביוטיוב</a></p></div>',
    name: 'ערוץ 14 - שידורים חוזרים'
  });
  return { ok: true, done: true, id: id, url: url };
}

// ===== 🎵 מוזיקה במייל =====
function musicFolder_() {
  const it = DriveApp.getRootFolder().getFoldersByName(MUSIC_DIR);
  return it.hasNext() ? it.next() : DriveApp.createFolder(MUSIC_DIR);
}

function musicLabel_() {
  return GmailApp.getUserLabelByName(MUSIC_LABEL) || GmailApp.createLabel(MUSIC_LABEL);
}

// רק מיילים שנשלחו באמת ל־+music (או התשובות שלנו) נכנסים לתווית
function isMusicMsg_(m) {
  const to = (m.getTo() + ' ' + m.getCc() + ' ' + (m.getHeader('Delivered-To') || '')).toLowerCase();
  return to.indexOf(MUSIC_TO) >= 0;
}

function labelMusic_() {
  const threads = GmailApp.search('to:' + MUSIC_TO + ' newer_than:7d', 0, 50).filter(function (t) {
    return t.getMessages().some(isMusicMsg_);
  });
  if (threads.length) musicLabel_().addToThreads(threads);
  return threads;
}

// הרצה ידנית: מוציא מהתווית מיילים שלא שייכים אליה
function cleanMusicLabel() {
  const label = musicLabel_();
  let n = 0;
  label.getThreads(0, 500).forEach(function (t) {
    if (!t.getMessages().some(isMusicMsg_)) { t.removeLabel(label); n++; }
  });
  Logger.log('הוסרו מהתווית: ' + n);
}

// הרצה ידנית: שומר עותק של קבצי הקוד החשובים בתיקיית הקבצים הרגישים
function backupCode() {
  const it = DriveApp.getRootFolder().getFoldersByName(SENSITIVE);
  const safeDir = it.hasNext() ? it.next() : DriveApp.createFolder(SENSITIVE);
  const name = '⚠️ קוד המערכת - ערוץ 14 ומוזיקה (גיבוי)';
  const di = safeDir.getFoldersByName(name);
  const dir = di.hasNext() ? di.next() : safeDir.createFolder(name);
  const base = 'https://raw.githubusercontent.com/sf6908-lab/channel14-to-yemot/main/';
  const files = {
    'apps_script/Code.gs': '⚠️ קוד Apps Script - דרייב, מייל ומוזיקה.gs.txt',
    'yt.py': '⚠️ yt.py - ערוץ 14 לשלוחה 2 ולדרייב.py.txt',
    'music.py': '⚠️ music.py - מוזיקה מהמייל לדרייב.py.txt',
    '.github/workflows/youtube.yml': '⚠️ youtube.yml - תזמון ערוץ 14.yml.txt',
    '.github/workflows/music.yml': '⚠️ music.yml - תזמון מוזיקה.yml.txt'
  };
  Object.keys(files).forEach(function (p) {
    const txt = UrlFetchApp.fetch(base + p + '?t=' + Date.now()).getContentText();
    const old = dir.getFilesByName(files[p]);
    while (old.hasNext()) old.next().setTrashed(true);
    dir.createFile(files[p], txt, MimeType.PLAIN_TEXT);
  });
  dir.createFile('⚠️ קרא אותי.txt', 'קוד המקור המלא נמצא ב־GitHub: https://github.com/sf6908-lab/channel14-to-yemot\n' +
    'Apps Script: פרויקט "ערוץ 14 לדרייב ומייל". כתובת ה־Web App שמורה ב־GitHub כ־secret בשם DRIVE_WEBAPP_URL - לא לשתף.\n' +
    'עודכן: ' + new Date());
  Logger.log('נשמר: ' + dir.getUrl());
}

function maintenance() { cleanMusicLabel(); backupCode(); }

const MUSIC_MAX_LINKS = 20, MUSIC_MAX_TRIES = 6;

// תת־תיקייה בתוך "🎵 מוזיקה" (למייל עם כמה קישורים); בלי שם = התיקייה הראשית
function musicSub_(name) {
  const root = musicFolder_();
  if (!name) return root;
  const it = root.getFoldersByName(name);
  return it.hasNext() ? it.next() : root.createFolder(name);
}

function jobs_() { return JSON.parse(PropertiesService.getScriptProperties().getProperty('MUSIC_JOBS') || '[]'); }
function saveJobs_(j) { PropertiesService.getScriptProperties().setProperty('MUSIC_JOBS', JSON.stringify(j)); }

// GitHub שואל כל 5 דקות: מייל חדש הופך ל"משימה" שנשארת בתור עד שכל השירים בה הצליחו (או עד 6 ריצות)
function musicQueue_() {
  const lock = LockService.getScriptLock(); lock.waitLock(30000);
  try {
    const props = PropertiesService.getScriptProperties();
    const seen = JSON.parse(props.getProperty('MUSIC_SEEN') || '[]');
    const jobs = jobs_();
    labelMusic_().forEach(function (t) {
      t.getMessages().forEach(function (m) {
        const id = m.getId();
        if (seen.indexOf(id) >= 0) return;
        seen.push(id);
        if (m.getSubject().indexOf(MUSIC_EMOJI) === 0) return;   // המייל החוזר שלנו
        const text = m.getPlainBody() + ' ' + m.getSubject() + ' ' + m.getBody();
        const re = /(?:youtube\.com\/(?:watch\?(?:[^\s<>"']*?&(?:amp;)?)?v=|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/g;
        const ids = []; let x;
        while ((x = re.exec(text))) if (ids.indexOf(x[1]) < 0) ids.push(x[1]);
        if (!ids.length) return;
        const urls = ids.slice(0, MUSIC_MAX_LINKS).map(function (v) { return 'https://www.youtube.com/watch?v=' + v; });
        const subj = safe_(m.getSubject()).slice(0, 60);
        const when = Utilities.formatDate(m.getDate(), TZ, 'dd.MM.yyyy HH.mm');
        jobs.push({ mid: id, subject: m.getSubject(), urls: urls, all: urls.length, tries: 0, done: [], errors: {},
                    skipped: Math.max(0, ids.length - MUSIC_MAX_LINKS),
                    folder: urls.length > 1 ? MUSIC_EMOJI + ' ' + (subj ? subj + ' - ' : '') + when : '' });
      });
    });
    props.setProperty('MUSIC_SEEN', JSON.stringify(seen.slice(-500)));
    const out = [];
    jobs.forEach(function (j) {
      if (j.tries >= MUSIC_MAX_TRIES) { finishJob_(j); j.closed = true; return; }   // GitHub לא דיווח - סוגרים
      j.tries++;
      out.push({ mid: j.mid, subject: j.subject, urls: j.urls, folder: j.folder, tries: j.tries });
    });
    saveJobs_(jobs.filter(function (j) { return !j.closed; }));
    return { ok: true, jobs: out };
  } finally { lock.releaseLock(); }
}

// GitHub מדווח מה הצליח ומה לא; מה שלא הצליח יחזור בריצה הבאה
function musicDone_(p) {
  const lock = LockService.getScriptLock(); lock.waitLock(30000);
  try {
    const jobs = jobs_();
    const j = jobs.filter(function (x) { return x.mid === p.mid; })[0];
    if (!j) return { ok: true, gone: true };
    const okUrls = (p.ok || []).map(function (o) { return o.url; });
    j.done = j.done.concat(p.ok || []);
    (p.failed || []).forEach(function (f) { j.errors[f.url] = f.error; });
    j.urls = j.urls.filter(function (u) { return okUrls.indexOf(u) < 0; });
    const final = !j.urls.length || j.tries >= MUSIC_MAX_TRIES;
    if (final) finishJob_(j);
    saveJobs_(jobs.filter(function (x) { return !(final && x.mid === p.mid); }));
    return { ok: true, final: final };
  } finally { lock.releaseLock(); }
}

function finishJob_(j) {
  const folder = musicSub_(j.folder);
  const one = j.all === 1;
  let subject;
  if (one && j.done.length) subject = MUSIC_EMOJI + ' ' + j.done[0].title;
  else if (one) subject = MUSIC_EMOJI + ' לא הצלחתי להוריד';
  else subject = MUSIC_EMOJI + ' ' + j.done.length + ' מתוך ' + j.all + ' שירים מוכנים';
  let html = '<div dir="rtl" style="font-family:Arial">';
  j.done.forEach(function (d) {
    html += '<p>' + MUSIC_EMOJI + ' <a href="' + d.link + '"><b>' + esc_(d.title) + '</b></a></p>';
  });
  j.urls.forEach(function (u) {
    html += '<p>✖ לא הצליח אחרי ' + j.tries + ' ריצות: ' + esc_(u) + '<br><small>' + esc_(j.errors[u] || '') + '</small></p>';
  });
  if (j.skipped) html += '<p>דילגתי על ' + j.skipped + ' קישורים (עד ' + MUSIC_MAX_LINKS + ' במייל אחד).</p>';
  html += '<p><a href="' + folder.getUrl() + '">📁 ' + esc_(folder.getName()) + '</a></p></div>';
  MailApp.sendEmail({ to: MUSIC_TO, subject: subject, htmlBody: html, name: MUSIC_EMOJI + ' מוזיקה' });
  Utilities.sleep(3000);
  labelMusic_();
}

// להרצה ידנית פעם אחת: יוצר תווית ותיקייה ומאשר הרשאת ג׳ימייל
function setupMusic() {
  Logger.log(musicLabel_().getName() + ' | ' + musicFolder_().getUrl());
  PropertiesService.getScriptProperties().setProperty('MUSIC_SEEN', JSON.stringify(
    GmailApp.search('to:' + MUSIC_TO).reduce(function (a, t) { return a.concat(t.getMessages().map(function (m) { return m.getId(); })); }, [])));
}

function esc_(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// להרצה ידנית פעם אחת מהעורך: מאשר הרשאות ובודק תיקייה + מייל
function setup() {
  const f = folderFor_(new Date().toISOString());
  Logger.log('folder: ' + f.getUrl());
  DriveApp.getRootFolder();
  MailApp.getRemainingDailyQuota();
  ScriptApp.getOAuthToken();
}

// הרצה ידנית: מוסיף אימוג׳י לכל מה שכבר קיים, ומעביר את קבצי הפרויקט לתיקיית "קבצים רגישים"
function organize() {
  const root = root_();
  (function walk(folder) {
    const fs = folder.getFiles();
    while (fs.hasNext()) { const f = fs.next(); if (f.getName() !== tag_(f.getName())) f.setName(tag_(f.getName())); }
    const ds = folder.getFolders();
    while (ds.hasNext()) { const d = ds.next(); if (d.getName() !== tag_(d.getName())) d.setName(tag_(d.getName())); walk(d); }
  })(root);
  const it = DriveApp.getRootFolder().getFoldersByName(SENSITIVE);
  const safeDir = it.hasNext() ? it.next() : DriveApp.createFolder(SENSITIVE);
  const moved = [];
  SENSITIVE_FILES.forEach(function (n) {
    const files = DriveApp.getRootFolder().getFilesByName(n);
    while (files.hasNext()) { const f = files.next(); f.moveTo(safeDir); moved.push(n); }
  });
  Logger.log('root: ' + root.getName() + ' | moved: ' + moved.join(', '));
}
