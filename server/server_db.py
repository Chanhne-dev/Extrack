# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
Kho dữ liệu: đường dẫn thư mục + SQLite lưu dữ liệu người chơi THEO TÀI KHOẢN. KHÔNG chạy riêng - được server_live.py gọi.

Bảng:
  accounts : tên đăng nhập, email, mật khẩu (PBKDF2 + salt, không lưu mật khẩu thô), ukey (khóa phiên client dùng ở gói 1)
  actors   : nhân vật của từng tài khoản (tên duy nhất toàn server), map + vị trí đã lưu, chờ xóa, chỉ số (JSON)
  missions : tiến độ nhiệm vụ theo nhân vật ('active' = đang làm, 'done' = đã xong)
"""
import hashlib, hmac, json, os, secrets, sqlite3, sys, threading, time

# ---------------------------------------------------------------------- đường dẫn dự án
HERE = os.path.dirname(os.path.abspath(__file__))          # <gốc>/server
ROOT = os.path.dirname(HERE)                               # <gốc>
DATA_DIR = os.path.join(ROOT, "data")                      # apktool_3.0.3.jar, server/, decoded/
ASSET_DIR = os.path.join(DATA_DIR, "server")               # dữ liệu server: map/ npc/ mapimg/ sprite/ mission/ world/ battle/ replay/ anires/
DECODE_DIR = os.path.join(DATA_DIR, "decoded")             # APK giải nén
APK_DIR = os.path.join(ROOT, "apk")                        # APK gốc (server_1_Android_v37.apk), APK sau khi build + keystore
DB_PATH = os.path.join(HERE, "server.db")                  # CSDL người chơi

CLI_HELP = """Quản trị CSDL:
    python server_live.py db accounts                 # danh sách tài khoản
    python server_live.py db actors [tên_tài_khoản]   # danh sách nhân vật
    python server_live.py db passwd <tài khoản> <mật khẩu mới>
    python server_live.py db ban <tài khoản> | unban <tài khoản>
    python server_live.py db delete-actor <id>
    python server_live.py db reset-missions <id nhân vật>
    python server_live.py db backup <file đích.db>    # sao lưu an toàn, kể cả khi server đang chạy
    (thêm  --db đường_dẫn.db  để dùng file DB khác)"""


USERNAME_MAX = 32
PASSWORD_MAX = 64
PBKDF2_ITER = 100_000

SCHEMA_VERSION = 3          # 2: thêm cột bag, skills vào actors; 3: thêm cột email vào accounts (dữ liệu đăng ký từ web)
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  username   TEXT    NOT NULL UNIQUE COLLATE NOCASE,
  pw_salt    BLOB    NOT NULL,
  pw_hash    BLOB    NOT NULL,
  pw_iter    INTEGER NOT NULL,
  ukey       INTEGER NOT NULL UNIQUE,
  phone      TEXT    NOT NULL DEFAULT '',
  email      TEXT    NOT NULL DEFAULT '',
  banned     INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  last_login INTEGER
);
CREATE TABLE IF NOT EXISTS actors(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
  sex        INTEGER NOT NULL,
  race       INTEGER NOT NULL,
  job        INTEGER NOT NULL,
  icon1      INTEGER NOT NULL,
  icon2      INTEGER NOT NULL,
  icon3      INTEGER NOT NULL,
  level      INTEGER NOT NULL DEFAULT 1,
  map_id     INTEGER NOT NULL,
  map_name   TEXT    NOT NULL,
  gx         INTEGER NOT NULL,
  gy         INTEGER NOT NULL,
  stats      TEXT    NOT NULL DEFAULT '{}',
  bag        BLOB,
  skills     BLOB,
  delete_at  REAL,
  created_at INTEGER NOT NULL,
  last_enter INTEGER
);
CREATE INDEX IF NOT EXISTS actors_account ON actors(account_id);
CREATE TABLE IF NOT EXISTS missions(
  actor_id   INTEGER NOT NULL REFERENCES actors(id) ON DELETE CASCADE,
  mission_id INTEGER NOT NULL,
  state      TEXT    NOT NULL CHECK(state IN ('active','done')),
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(actor_id, mission_id)
);
"""

# Thông báo lỗi hiển thị trên client (UTF-16 nên có dấu được)
ERRORS = {
    "no_account":   "Tài khoản không tồn tại",
    "bad_password": "Mật khẩu không đúng",
    "banned":       "Tài khoản đã bị khóa",
    "exists":       "Tài khoản đã tồn tại",
    "bad_username": f"Tên tài khoản phải từ 1 đến {USERNAME_MAX} ký tự",
    "bad_password_len": f"Mật khẩu phải từ 1 đến {PASSWORD_MAX} ký tự",
    "name_taken":   "Tên nhân vật đã có người dùng",
    "name_short":   "Tên quá ngắn",
    "too_many":     "Tài khoản đã đủ số nhân vật tối đa",
    "no_points":    "Không đủ điểm thuộc tính",
    "bad_attr":     "Thuộc tính không hợp lệ",
    "no_actor":     "Nhân vật không tồn tại",
}

# Loại thuộc tính trong gói cộng điểm 11003 (theo Player.addValue): 6 sức mạnh, 7 thể lực, 8 nhanh nhẹn, 9 trí tuệ, 10 trí huệ.
# Điểm chưa dùng nằm ở thuộc tính 4 (cp). Tên khóa là tên trong PLAYER_DEFAULTS / JSON stats.
ATTRIBUTE_FIELDS = {6: "str_", 7: "con", 8: "agi", 9: "ilt", 10: "wis"}


def _hash(password, salt, iters):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)


class Database:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)   # autocommit
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self._migrate()

    def _migrate(self):
        ver = self.db.execute("PRAGMA user_version").fetchone()[0]
        if ver == 0:
            self.db.executescript(SCHEMA)
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        elif ver > SCHEMA_VERSION:
            raise RuntimeError(f"{self.path} do phiên bản mới hơn tạo ra (user_version={ver})")
        if 0 < ver < 2:                                     # nâng cấp 1 -> 2: thêm chỗ lưu túi đồ và kỹ năng
            self.db.execute("ALTER TABLE actors ADD COLUMN bag BLOB")
            self.db.execute("ALTER TABLE actors ADD COLUMN skills BLOB")
        if 0 < ver < 3:                                     # nâng cấp 2 -> 3: thêm email cho tài khoản đăng ký qua web
            self.db.execute("ALTER TABLE accounts ADD COLUMN email TEXT NOT NULL DEFAULT ''")
        if ver != SCHEMA_VERSION:
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def close(self):
        with self.lock: self.db.close()

    # ------------------------------------------------------------------ tài khoản
    @staticmethod
    def _acc(row):
        return None if row is None else {k: row[k] for k in ("id", "username", "ukey", "phone", "banned", "email", "created_at", "last_login")}

    def create_account(self, username, password, phone="", email=""):
        """Trả (tài_khoản, None) hoặc (None, mã_lỗi)."""
        username = (username or "").strip()
        if not 1 <= len(username) <= USERNAME_MAX: return None, "bad_username"
        if not 1 <= len(password or "") <= PASSWORD_MAX: return None, "bad_password_len"
        salt = secrets.token_bytes(16)
        pw = _hash(password, salt, PBKDF2_ITER)
        with self.lock:
            for _ in range(5):                       # ukey ngẫu nhiên 62 bit, trùng thì thử lại
                ukey = secrets.randbits(62) + 1
                try:
                    cur = self.db.execute(
                        "INSERT INTO accounts(username,pw_salt,pw_hash,pw_iter,ukey,phone,email,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (username, salt, pw, PBKDF2_ITER, ukey, phone or "", email or "", int(time.time())))
                    return self.account_by_id(cur.lastrowid), None
                except sqlite3.IntegrityError as e:
                    if "username" in str(e): return None, "exists"
            return None, "exists"

    def check_login(self, username, password):
        """Trả (tài_khoản, None) hoặc (None, 'no_account' | 'bad_password' | 'banned')."""
        username = (username or "").strip()
        with self.lock:
            row = self.db.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
            if row is None: return None, "no_account"
            if not hmac.compare_digest(_hash(password or "", row["pw_salt"], row["pw_iter"]), row["pw_hash"]):
                return None, "bad_password"
            if row["banned"]: return None, "banned"
            self.db.execute("UPDATE accounts SET last_login=? WHERE id=?", (int(time.time()), row["id"]))
            return self._acc(row), None

    def account_by_id(self, account_id):
        with self.lock:
            return self._acc(self.db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())

    def account_by_ukey(self, ukey):
        with self.lock:
            return self._acc(self.db.execute("SELECT * FROM accounts WHERE ukey=?", (ukey,)).fetchone())

    def set_password(self, username, new_password):
        if not 1 <= len(new_password) <= PASSWORD_MAX: return False
        salt = secrets.token_bytes(16)
        with self.lock:
            cur = self.db.execute("UPDATE accounts SET pw_salt=?, pw_hash=?, pw_iter=? WHERE username=?",
                                  (salt, _hash(new_password, salt, PBKDF2_ITER), PBKDF2_ITER, username))
            return cur.rowcount > 0

    def set_banned(self, username, banned):
        with self.lock:
            return self.db.execute("UPDATE accounts SET banned=? WHERE username=?", (1 if banned else 0, username)).rowcount > 0

    # ------------------------------------------------------------------ nhân vật
    @staticmethod
    def _actor(row):
        if row is None: return None
        a = dict(id=row["id"], account_id=row["account_id"], name=row["name"], sex=row["sex"], race=row["race"],
                 job=row["job"], i1=row["icon1"], i2=row["icon2"], i3=row["icon3"], level=row["level"],
                 map_id=row["map_id"], map=row["map_name"], gx=row["gx"], gy=row["gy"], delete_at=row["delete_at"])
        try: a["stats"] = json.loads(row["stats"] or "{}")
        except ValueError: a["stats"] = {}
        return a

    def purge_expired(self):
        """Xóa hẳn nhân vật đã hết hạn chờ xóa (kéo theo nhiệm vụ của nó)."""
        with self.lock:
            return self.db.execute("DELETE FROM actors WHERE delete_at IS NOT NULL AND delete_at<=?", (time.time(),)).rowcount

    def list_actors(self, account_id):
        with self.lock:
            self.purge_expired()
            rows = self.db.execute("SELECT * FROM actors WHERE account_id=? ORDER BY id", (account_id,)).fetchall()
            return [self._actor(r) for r in rows]

    def create_actor(self, account_id, name, sex, race, job, i1, i2, i3, map_id, map_name, gx, gy, max_actors=0):
        """Trả (nhân_vật, None) hoặc (None, mã_lỗi)."""
        name = (name or "").strip()
        if len(name) < 2: return None, "name_short"
        with self.lock:
            self.purge_expired()
            if max_actors and self.db.execute("SELECT COUNT(*) FROM actors WHERE account_id=?", (account_id,)).fetchone()[0] >= max_actors:
                return None, "too_many"
            try:
                cur = self.db.execute(
                    "INSERT INTO actors(account_id,name,sex,race,job,icon1,icon2,icon3,map_id,map_name,gx,gy,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (account_id, name, sex, race, job, i1, i2, i3, map_id, map_name, gx, gy, int(time.time())))
            except sqlite3.IntegrityError:
                return None, "name_taken"
            return self.get_actor(cur.lastrowid), None

    def get_actor(self, actor_id, account_id=None):
        """account_id != None: chỉ trả nhân vật thuộc tài khoản đó (chặn vào nhân vật của người khác)."""
        with self.lock:
            if account_id is None:
                row = self.db.execute("SELECT * FROM actors WHERE id=?", (actor_id,)).fetchone()
            else:
                row = self.db.execute("SELECT * FROM actors WHERE id=? AND account_id=?", (actor_id, account_id)).fetchone()
            return self._actor(row)

    def request_delete(self, actor_id, account_id, minutes):
        with self.lock:
            return self.db.execute("UPDATE actors SET delete_at=? WHERE id=? AND account_id=?",
                                   (time.time() + minutes * 60, actor_id, account_id)).rowcount > 0

    def cancel_delete(self, actor_id, account_id):
        with self.lock:
            return self.db.execute("UPDATE actors SET delete_at=NULL WHERE id=? AND account_id=? AND delete_at IS NOT NULL",
                                   (actor_id, account_id)).rowcount > 0

    def delete_actor(self, actor_id):
        with self.lock:
            return self.db.execute("DELETE FROM actors WHERE id=?", (actor_id,)).rowcount > 0

    def touch_enter(self, actor_id):
        with self.lock:
            self.db.execute("UPDATE actors SET last_enter=? WHERE id=?", (int(time.time()), actor_id))

    def save_position(self, actor_id, map_id, map_name, gx, gy):
        with self.lock:
            self.db.execute("UPDATE actors SET map_id=?, map_name=?, gx=?, gy=? WHERE id=?", (map_id, map_name, gx, gy, actor_id))

    def save_stats(self, actor_id, stats, level=None):
        """stats: dict các trường của server_proto.PLAYER_DEFAULTS (exp, hp, money1, ...) -> gộp vào JSON đã lưu."""
        with self.lock:
            row = self.db.execute("SELECT stats FROM actors WHERE id=?", (actor_id,)).fetchone()
            if row is None: return False
            cur = json.loads(row["stats"] or "{}"); cur.update(stats)
            self.db.execute("UPDATE actors SET stats=? WHERE id=?", (json.dumps(cur, ensure_ascii=False), actor_id))
            if level is not None: self.db.execute("UPDATE actors SET level=? WHERE id=?", (level, actor_id))
            return True

    def add_attributes(self, actor_id, changes):
        """Cộng điểm thuộc tính (gói 11003). changes: {loại thuộc tính (6..10): số điểm > 0}. NGUYÊN TỬ: đủ điểm mới trừ + cộng.
        Trả (True, stats đầy đủ đã gộp mặc định) hoặc (False, mã_lỗi trong ERRORS)."""
        from server_proto import PLAYER_DEFAULTS
        with self.lock:
            row = self.db.execute("SELECT stats FROM actors WHERE id=?", (actor_id,)).fetchone()
            if row is None: return False, "no_actor"
            st = json.loads(row["stats"] or "{}")
            cur = {**PLAYER_DEFAULTS, **st}
            total = 0
            for t, v in changes.items():
                if t not in ATTRIBUTE_FIELDS or v <= 0: return False, "bad_attr"
                total += v
            if total <= 0: return False, "bad_attr"
            if total > cur["cp"]: return False, "no_points"
            for t, v in changes.items():
                f = ATTRIBUTE_FIELDS[t]
                st[f] = min(32767, cur[f] + v)
            st["cp"] = cur["cp"] - total
            self.db.execute("UPDATE actors SET stats=? WHERE id=?", (json.dumps(st, ensure_ascii=False), actor_id))
            return True, {**PLAYER_DEFAULTS, **st}

    def get_inventory(self, actor_id):
        """(bag, skills): mỗi khối là bytes nguyên xi như gói vào game gửi (gồm cả short số lượng ở đầu), hoặc None nếu chưa lưu."""
        with self.lock:
            row = self.db.execute("SELECT bag, skills FROM actors WHERE id=?", (actor_id,)).fetchone()
            return (None, None) if row is None else (row["bag"], row["skills"])

    def set_inventory(self, actor_id, bag=None, skills=None):
        with self.lock:
            if bag is not None: self.db.execute("UPDATE actors SET bag=? WHERE id=?", (sqlite3.Binary(bag), actor_id))
            if skills is not None: self.db.execute("UPDATE actors SET skills=? WHERE id=?", (sqlite3.Binary(skills), actor_id))

    def apply_reward(self, actor_id, rw):
        """Cộng phần thưởng nhiệm vụ (kết quả của server_game.parse_mission_reward) vào chỉ số đã lưu, NGUYÊN TỬ.
        Lên cấp: lấy exp / expMax mới do server gửi cho client (client cũng đặt đúng các giá trị đó). Trả (stats, level) mới."""
        with self.lock:
            row = self.db.execute("SELECT stats, level FROM actors WHERE id=?", (actor_id,)).fetchone()
            if row is None: return None
            st = json.loads(row["stats"] or "{}"); level = row["level"]
            g = lambda k, default=0: st.get(k, default)
            st["money1"] = max(0, g("money1") - rw.get("money1_cost", 0))
            st["money2"] = max(0, g("money2") - rw.get("money2_cost", 0) + rw.get("money2", 0))
            st["money3"] = max(0, g("money3") - rw.get("money3_cost", 0) + rw.get("money3", 0))
            st["exp"] = g("exp") + rw.get("exp", 0)
            if rw.get("gain_level", 0) > 0:
                level += rw["gain_level"]
                st["exp"], st["expMax"] = rw["cur_exp"], rw["exp_max"]
                st["sp"] = g("sp") + rw.get("gain_sp", 0)
                st["cp"] = g("cp") + rw.get("gain_cp", 0)
            st["exp2"] = g("exp2") + rw.get("exp2", 0)
            if rw.get("gain_level2", 0) > 0:
                st["level2"] = g("level2") + rw["gain_level2"]
                st["exp2"], st["expMax2"] = rw["cur_exp2"], rw["exp_max2"]
            self.db.execute("UPDATE actors SET stats=?, level=? WHERE id=?", (json.dumps(st, ensure_ascii=False), level, actor_id))
            return st, level

    # ------------------------------------------------------------------ nhiệm vụ
    def load_missions(self, actor_id):
        """Trả (tập 'done', tập 'active')."""
        with self.lock:
            rows = self.db.execute("SELECT mission_id, state FROM missions WHERE actor_id=?", (actor_id,)).fetchall()
        return ({r["mission_id"] for r in rows if r["state"] == "done"},
                {r["mission_id"] for r in rows if r["state"] == "active"})

    def set_mission(self, actor_id, mission_id, state):
        """state: 'active' | 'done' | None (xóa)."""
        with self.lock:
            if state is None:
                self.db.execute("DELETE FROM missions WHERE actor_id=? AND mission_id=?", (actor_id, mission_id))
            else:
                self.db.execute("INSERT INTO missions(actor_id,mission_id,state,updated_at) VALUES(?,?,?,?) "
                                "ON CONFLICT(actor_id,mission_id) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                                (actor_id, mission_id, state, int(time.time())))

    def reset_missions(self, actor_id):
        with self.lock:
            return self.db.execute("DELETE FROM missions WHERE actor_id=?", (actor_id,)).rowcount


# ---------------------------------------------------------------------- dòng lệnh
def cli(argv, default_db=None):
    """Lệnh quản trị DB (gọi từ server_live.py db ...)."""
    path = default_db or DB_PATH
    if "--db" in argv:
        i = argv.index("--db"); path = argv[i + 1]; del argv[i:i + 2]
    if not argv or argv[0] in ("-h", "--help"): sys.exit(CLI_HELP)
    if not os.path.isfile(path): sys.exit(f"không thấy {path} (chạy server ít nhất 1 lần, hoặc dùng --db đường_dẫn)")
    db = Database(path); cmd, args = argv[0], argv[1:]
    fmt = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "-"
    if cmd == "accounts":
        for r in db.db.execute("SELECT a.*, (SELECT COUNT(*) FROM actors c WHERE c.account_id=a.id) n FROM accounts a ORDER BY a.id"):
            print(f"#{r['id']:<3} {r['username']:<20} nhân vật={r['n']}  {'KHÓA ' if r['banned'] else ''}tạo {fmt(r['created_at'])}  đăng nhập cuối {fmt(r['last_login'])}")
    elif cmd == "actors":
        q, p = "SELECT c.*, a.username FROM actors c JOIN accounts a ON a.id=c.account_id", ()
        if args: q, p = q + " WHERE a.username=?", (args[0],)
        for r in db.db.execute(q + " ORDER BY c.id", p):
            ms = db.load_missions(r["id"])
            sj = json.loads(r["stats"] or "{}")
            print(f"#{r['id']:<3} {r['name']:<18} (tk {r['username']}) cấp {r['level']} kinh nghiệm {sj.get('exp', 0)}/{sj.get('expMax', 100)} "
                  f"tiền2={sj.get('money2', 0)} tiền3={sj.get('money3', 0)} map {r['map_id']} ({r['gx']},{r['gy']}) "
                  f"nhiệm vụ xong={sorted(ms[0])} đang làm={sorted(ms[1])}" + ("  CHỜ XÓA" if r["delete_at"] else ""))
    elif cmd == "passwd" and len(args) == 2: print("OK" if db.set_password(*args) else "thất bại (không có tài khoản / mật khẩu sai độ dài)")
    elif cmd in ("ban", "unban") and len(args) == 1: print("OK" if db.set_banned(args[0], cmd == "ban") else "không có tài khoản")
    elif cmd == "delete-actor" and len(args) == 1: print("OK" if db.delete_actor(int(args[0])) else "không có nhân vật")
    elif cmd == "backup" and len(args) == 1:
        dst = sqlite3.connect(args[0]); db.db.backup(dst); dst.close(); print("đã sao lưu ->", args[0])
    elif cmd == "reset-missions" and len(args) == 1: print(f"đã xóa {db.reset_missions(int(args[0]))} bản ghi nhiệm vụ")
    else: sys.exit(CLI_HELP)


if __name__ == "__main__":
    raise SystemExit("Không chạy file này riêng. Chạy: python server_live.py <lệnh>   (xem README.md)")
