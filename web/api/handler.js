// Lưu ý: nội dung chỉ chạy local không public ra web.
// API của dashboard, chạy chung với Vite (React): không cần Python.
// Đăng ký, đăng nhập, đổi mật khẩu ghi/đọc bảng `accounts` trong server.db, cùng bảng server game dùng.
// Mật khẩu băm PBKDF2-SHA256 giống server_db.py nên tài khoản dùng chung giữa web và game.
import crypto from "node:crypto";
import fs from "node:fs";
import { promisify } from "node:util";
import Database from "better-sqlite3";

const pbkdf2 = promisify(crypto.pbkdf2);
const SCHEMA_VERSION = 7, ITER = 100000, PW_MAX = 64, TTL = 7 * 86400;
const LIMITS = [[60, 3], [3600, 20], [86400, 50]];          // [số giây, số request lỗi tối đa]: 3/phút, 20/giờ, 50/ngày
const DEFAULTS = { cp: 0, str_: 5, con: 5, agi: 5, ilt: 5, wis: 5 };
const ATTRS = [["str_", "Sức mạnh"], ["con", "Thể lực"], ["agi", "Nhanh nhẹn"], ["ilt", "Trí tuệ"], ["wis", "Trí huệ"], ["cp", "Điểm thuộc tính chưa dùng"]];
const EMPTY = { "/api/events": [], "/api/news": [], "/api/items": [], "/api/faq": [], "/api/downloads": [], "/api/checkin/rewards": [], "/api/calc": {} };
const PENDING_POST = ["/api/checkin", "/api/redeem", "/api/tickets"];   // chưa có bảng dữ liệu: 501, không tính là lỗi

const OLD_NAME = new RegExp("pv" + "tk", "gi");   // chữ cũ còn sót trong dữ liệu DB
class HttpError extends Error { constructor(code, msg) { super(msg); this.code = code; } }
const fail = (code, msg) => { throw new HttpError(code, msg); };
const str = (v) => (typeof v === "string" ? v : "");
const now = () => Math.floor(Date.now() / 1000);
const dateOf = (t) => new Date(t * 1000).toLocaleDateString("vi-VN");
const cookie = (req, n) => ((req.headers.cookie || "").split(/;\s*/).map((s) => s.split("=")).find(([k]) => k === n) || [])[1] || "";

function openDb(path) {
  if (!fs.existsSync(path)) throw new Error(`Không thấy ${path}. Đặt biến môi trường SERVER_DB cho đúng đường dẫn server.db.`);
  const db = new Database(path);
  db.pragma("journal_mode = WAL"); db.pragma("busy_timeout = 5000");
  if (!db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").get())
    throw new Error("server.db chưa có bảng accounts. Hãy chạy server game một lần để tạo bảng.");
  const ver = db.pragma("user_version", { simple: true });
  if (ver !== SCHEMA_VERSION) throw new Error(`server.db đang ở phiên bản ${ver}, dashboard cần phiên bản ${SCHEMA_VERSION}. Hãy chạy server game bản mới nhất một lần để nâng cấp.`);
  return db;
}

export function createApi(dbPath) {
  const db = openDb(dbPath), sessions = new Map(), errs = new Map();
  const acc = (id) => db.prepare("SELECT id,username,email,created_at,last_login,banned FROM accounts WHERE id=?").get(id);
  const userJson = (a) => {
    const u = { name: a.username, email: a.email || undefined, created: dateOf(a.created_at),
      logins: a.last_login ? [new Date(a.last_login * 1000).toLocaleString("vi-VN")] : undefined };
    return JSON.parse(JSON.stringify(u));
  };
  const start = (a) => {
    const t = crypto.randomBytes(32).toString("base64url"); sessions.set(t, { id: a.id, exp: Date.now() + TTL * 1000 });
    return { body: userJson(a), headers: { "Set-Cookie": `sid=${t}; HttpOnly; SameSite=Lax; Path=/; Max-Age=${TTL}` } };
  };
  const me = (req) => {
    const s = sessions.get(cookie(req, "sid")), a = s && s.exp > Date.now() ? acc(s.id) : null;
    if (!a || a.banned) fail(401, "Bạn cần đăng nhập.");
    return a;
  };
  /* Giới hạn request lỗi theo địa chỉ: trả số giây phải chờ (0 = được phép) */
  const waitFor = (ip) => {
    const t = now(), L = (errs.get(ip) || []).filter((x) => t - x < 86400); errs.set(ip, L);
    let w = 0;
    for (const [sec, max] of LIMITS) { const in_ = L.filter((x) => t - x < sec); if (in_.length >= max) w = Math.max(w, in_[in_.length - max] + sec - t); }
    return Math.ceil(w);
  };
  const readJson = (req) => new Promise((ok, no) => {
    let s = "", big = false;
    req.on("data", (c) => { if (s.length > 10000) big = true; else s += c; });
    req.on("end", () => { if (big) return no(new HttpError(413, "Dữ liệu quá lớn.")); try { ok(s ? JSON.parse(s) : {}); } catch { no(new HttpError(400, "Dữ liệu gửi lên không hợp lệ.")); } });
    req.on("error", no);
  });
  const hashPw = (pw, salt) => pbkdf2(pw, salt, ITER, 32, "sha256");
  const checkPw = (p) => { if (p.length < 6 || p.length > PW_MAX) fail(400, `Mật khẩu cần từ 6 đến ${PW_MAX} ký tự.`); };

  async function run(req, path) {
    if (req.method === "GET") {
      if (Object.hasOwn(EMPTY, path)) return { body: EMPTY[path] };     // chưa có dữ liệu: giao diện hiện "Chờ cập nhật"
      if (path === "/api/me") return { body: userJson(me(req)) };
      if (path === "/api/status") {
        const r = db.prepare("SELECT (SELECT COUNT(*) FROM accounts) a, COUNT(*) c, AVG(level) v FROM actors WHERE delete_at IS NULL").get();
        return { body: { totalAccounts: r.a, totalCharacters: r.c, ...(r.v != null && { avgLevel: Math.round(r.v) }) } };
      }
      if (path === "/api/rank") {
        const rows = db.prepare("SELECT name, level FROM actors WHERE delete_at IS NULL ORDER BY level DESC, id LIMIT 20").all();
        return { body: rows.length ? { lv: { label: "Cấp độ", rows: rows.map((r) => ({ name: r.name, value: r.level })) } } : {} };
      }
      if (path === "/api/characters") {
        const a = me(req), all = (sql, ...p) => db.prepare(sql).all(...p);
        const nm = (i) => (i.name || "Vật phẩm" + (i.id ? " " + i.id : "")).replace(OLD_NAME, "server") + (i.qty > 1 ? " x" + i.qty : "");   // tên vật phẩm trong DB còn chữ cũ thì hiện là "server"
        const rows = all("SELECT a.id,a.name,a.level,a.map_id,a.stats,a.bag,s.exp,s.exp_max,s.hp,s.mp,s.bac,s.la,s.knb FROM actors a LEFT JOIN actor_stats s ON s.actor_id=a.id WHERE a.account_id=? AND a.delete_at IS NULL ORDER BY a.id", a.id);
        return { body: rows.map((c) => {
          let st = {}; try { st = JSON.parse(c.stats || "{}"); } catch { /* bỏ qua */ }
          st = { ...DEFAULTS, ...st };
          let items; try { const j = c.bag ? JSON.parse(c.bag) : null; if (j && Array.isArray(j.items)) items = j.items; } catch { /* túi dạng khối: chưa đọc được */ }
          const pets = all("SELECT name FROM actor_pets WHERE actor_id=? ORDER BY pet_id", c.id);
          return {
            id: c.id, name: c.name, level: c.level, map: "Map " + c.map_id,
            stats: [
              ...(c.exp != null ? [{ label: "Kinh nghiệm", value: c.exp, max: c.exp_max }] : []),
              ...(c.hp != null ? [{ label: "HP", value: c.hp }, { label: "MP", value: c.mp }] : []),
              ...ATTRS.filter(([k]) => typeof st[k] === "number").map(([k, label]) => ({ label, value: st[k] })),
            ],
            ...(c.bac != null && { wallet: [{ label: "Bạc", value: c.bac }, { label: "Lá", value: c.la }, { label: "KNB", value: c.knb }] }),
            ...(items && { gear: items.filter((i) => i.in === "equip").map(nm), bag: items.filter((i) => i.in !== "equip").map(nm) }),
            quests: all("SELECT mission_id, done FROM missions WHERE actor_id=? ORDER BY mission_id", c.id).map((m) => `Nhiệm vụ ${m.mission_id} · ${m.done ? "đã hoàn thành" : "đang làm"}`),
            ...(pets.length && { pet: { name: pets[0].name } }),
          };
        }) };
      }
      fail(404, "Không tìm thấy.");
    }
    if (req.method !== "POST") fail(405, "Phương thức không được hỗ trợ.");
    if (PENDING_POST.includes(path)) fail(501, "Tính năng này đang chờ cập nhật.");
    try { if (req.headers.origin && new URL(req.headers.origin).host !== req.headers.host) throw 0; } catch { fail(403, "Yêu cầu không hợp lệ."); }
    if (!(req.headers["content-type"] || "").includes("application/json")) fail(415, "Yêu cầu không hợp lệ.");

    if (path === "/api/logout") { sessions.delete(cookie(req, "sid")); return { body: {}, headers: { "Set-Cookie": "sid=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0" } }; }
    const b = await readJson(req);
    if (path === "/api/register") {
      const u = str(b.u).trim(), em = str(b.e).trim(), p = str(b.p);
      if (!/^[A-Za-z0-9_]{4,16}$/.test(u)) fail(400, "Tên tài khoản gồm 4–16 ký tự: chữ không dấu, số hoặc dấu gạch dưới.");
      if (em.length > 254 || !/^\S+@\S+\.\S+$/.test(em)) fail(400, "Email chưa đúng định dạng.");
      checkPw(p);
      if (b.p2 != null && p !== b.p2) fail(400, "Hai mật khẩu chưa khớp.");
      const salt = crypto.randomBytes(16), pw = await hashPw(p, salt);
      for (let i = 0; i < 5; i++) {
        const ukey = (BigInt("0x" + crypto.randomBytes(8).toString("hex")) & ((1n << 62n) - 1n)) + 1n;   // giống secrets.randbits(62)+1
        try {   // ghi username, mật khẩu băm, email, created_at vào bảng accounts
          const r = db.prepare("INSERT INTO accounts(username,pw_salt,pw_hash,pw_iter,ukey,email,created_at) VALUES(?,?,?,?,?,?,?)").run(u, salt, pw, ITER, ukey, em, now());
          return start(acc(Number(r.lastInsertRowid)));
        } catch (e) { if (/accounts\.username/.test(e.message)) fail(409, "Tên tài khoản đã có người dùng. Hãy chọn tên khác."); if (!/accounts\.ukey/.test(e.message)) throw e; }
      }
      fail(500, "Không tạo được tài khoản, hãy thử lại.");
    }
    if (path === "/api/login") {
      const r = db.prepare("SELECT id,pw_salt,pw_hash,pw_iter,banned FROM accounts WHERE username=?").get(str(b.u).trim());
      const ok = r && crypto.timingSafeEqual(await pbkdf2(str(b.p), r.pw_salt, r.pw_iter, r.pw_hash.length, "sha256"), r.pw_hash);
      if (!ok) fail(401, "Sai tên tài khoản hoặc mật khẩu.");
      if (r.banned) fail(403, "Tài khoản đã bị khóa");
      db.prepare("UPDATE accounts SET last_login=? WHERE id=?").run(now(), r.id);
      return start(acc(r.id));
    }
    if (path === "/api/password") {
      const a = me(req), p = str(b.password); checkPw(p);
      const salt = crypto.randomBytes(16);
      db.prepare("UPDATE accounts SET pw_salt=?, pw_hash=?, pw_iter=? WHERE id=?").run(salt, await hashPw(p, salt), ITER, a.id);
      const cur = cookie(req, "sid");
      for (const [t, s] of sessions) if (s.id === a.id && t !== cur) sessions.delete(t);   // đăng xuất các phiên khác
      return { body: userJson(acc(a.id)) };
    }
    fail(404, "Không tìm thấy.");
  }

  return async (req, res, next) => {
    const path = (req.url || "").split("?")[0];
    if (!path.startsWith("/api/")) return next();
    const ip = req.socket.remoteAddress || "", headers = {};
    let code = 200, out;
    try {
      const w = req.method !== "GET" && path !== "/api/logout" ? waitFor(ip) : 0;
      if (w) { headers["Retry-After"] = String(w); fail(429, `Quá nhiều lỗi (tối đa 3 lần/phút, 20 lần/giờ, 50 lần/ngày). Hãy thử lại sau ${w < 90 ? w + " giây" : w < 5400 ? Math.ceil(w / 60) + " phút" : Math.ceil(w / 3600) + " giờ"}.`); }
      const r = await run(req, path); out = r.body; Object.assign(headers, r.headers);
    } catch (e) {
      code = e instanceof HttpError ? e.code : 500;
      if (code === 500) console.error(e);
      out = { message: code === 500 ? "Lỗi máy chủ, vui lòng thử lại." : e.message };
    }
    res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...headers });
    res.end(JSON.stringify(out));
    if (code >= 400 && ![429, 501].includes(code) && !(code === 401 && path === "/api/me")) { const L = errs.get(ip) || []; L.push(now()); errs.set(ip, L); }
  };
}
