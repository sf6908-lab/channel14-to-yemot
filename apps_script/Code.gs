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
  const folder = music ? musicFolder_() : folderFor_(p.published);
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
  if (p.kind === 'music') { musicMail_(p, url); return { ok: true, done: true, id: id, url: url }; }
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

function labelMusic_() {
  const threads = GmailApp.search('to:' + MUSIC_TO + ' newer_than:7d', 0, 50);
  if (threads.length) musicLabel_().addToThreads(threads);
  return threads;
}

// GitHub שואל כל 5 דקות: מחזיר קישורי יוטיוב חדשים שנשלחו ל־MUSIC_TO
function musicQueue_() {
  const props = PropertiesService.getScriptProperties();
  const seen = JSON.parse(props.getProperty('MUSIC_SEEN') || '[]');
  const items = [];
  labelMusic_().forEach(function (t) {
    t.getMessages().forEach(function (m) {
      const id = m.getId();
      if (seen.indexOf(id) >= 0) return;
      seen.push(id);
      if (m.getSubject().indexOf(MUSIC_EMOJI) === 0) return;   // המייל החוזר שלנו
      const text = m.getPlainBody() + ' ' + m.getSubject();
      const urls = text.match(/https?:\/\/(?:www\.|m\.|music\.)?(?:youtube\.com\/(?:watch\?[^\s<>"]*v=|shorts\/)[\w-]{11}|youtu\.be\/[\w-]{11})/g) || [];
      urls.filter(function (u, i) { return urls.indexOf(u) === i; }).forEach(function (u) { items.push({ url: u }); });
    });
  });
  props.setProperty('MUSIC_SEEN', JSON.stringify(seen.slice(-300)));
  return { ok: true, items: items };
}

function musicMail_(p, url) {
  MailApp.sendEmail({
    to: MUSIC_TO,
    subject: MUSIC_EMOJI + ' ' + p.title,
    htmlBody: '<div dir="rtl" style="font-family:Arial"><h3>' + MUSIC_EMOJI + ' ' + esc_(p.title) + '</h3>' +
      '<p><a href="' + url + '"><b>▶ להאזנה ולהורדה בדרייב</b></a></p>' +
      '<p><a href="' + musicFolder_().getUrl() + '">' + MUSIC_DIR + '</a></p></div>',
    name: MUSIC_EMOJI + ' מוזיקה'
  });
  Utilities.sleep(3000);
  labelMusic_();
}

function musicFail_(p) {
  MailApp.sendEmail({ to: MUSIC_TO, subject: MUSIC_EMOJI + ' לא הצלחתי להוריד',
    htmlBody: '<div dir="rtl" style="font-family:Arial">' + esc_(p.error) + '<br>' + esc_(p.url) + '</div>',
    name: MUSIC_EMOJI + ' מוזיקה' });
  labelMusic_();
  return { ok: true };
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
