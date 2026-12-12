# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
server_server.py - MODULE CON (không chạy riêng; chạy qua: python server_live.py serve | live).
Server game local: đăng nhập -> danh sách khu vực -> chọn line -> nhân vật -> vào game (map, NPC, nhóm quái, ảnh map),
nhiệm vụ, đánh quái, nạp nóng dữ liệu mới. Dữ liệu người chơi lưu trong server/server.db, dữ liệu game trong data/server/.
Cấu hình qua biến môi trường (server_live.py tự đặt từ --ip / --port): SERVER_IP, SERVER_PORT, SERVER_DATA,
SERVER_BOSS_HIEN, SERVER_LECH_DUONG.

Dữ liệu bắt từ server chính (python server_live.py live ...) nằm trong data/server/:
    map/<id>.m, map/<id>.json   bản đồ + thông tin (orgMapID, gx, gy, tên, lời nhắc, thời tiết)
    npc/<id>.bin                blob NPC (GZIP) của map
    mapimg/<id>.bin             ảnh map / bảng màu client xin qua gói 10536
    world/<id>.bin              nhóm quái + quái của map (gói 10503)     battle/<nhóm>.bin   kết quả trận đánh (gói 12502)
    sprite/…  mission/…  replay/…  anires/…                               tài nguyên, nhiệm vụ, trả lời phát lại
"""
if __name__ == "__main__":
    raise SystemExit("File này là module con, không chạy riêng. Chạy: python server_live.py <lệnh>   (xem README.md)")

import socket, threading, itertools, json, struct, hashlib

from server_proto import (Msg, read_msg, put_player, write_world_blocks, patch_npc_blob,
                          BLOCK_NPC, BLOCK_MGROUP, BLOCK_MONSTER, BLOCK_MAPIMG)
from server_game import (MissionStore, replay_lookup, status_bitmap, parse_mission_reward, load_mission_defs,
                         put_mission_list, BattleStore, parse_battle_reward, group_id_of_request, load_starter_inventory)
from server_db import Database, ERRORS, ATTRIBUTE_FIELDS

import os, re
HERE = os.path.dirname(os.path.abspath(__file__))           # thư mục server/ (mã nguồn + server.db)
ROOT = os.path.dirname(HERE)                                  # thư mục gốc dự án
# Dữ liệu game bắt từ server chính (map, npc, mapimg, sprite, mission, battle, world, replay, anires): data/server
ASSET_DIR = os.environ.get("SERVER_DATA") or os.path.join(ROOT, "data", "server")
START_MAP_ID = 31184      # Làng Diệu Kỳ (capture nhân vật mới tạo: gx=13, gy=7). 31178 là map của nhân vật cũ; None = map nhỏ nhất

def list_map_ids():
    d = os.path.join(ASSET_DIR, "map")
    if not os.path.isdir(d): return []
    return sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.fullmatch(r"(\d+)\.m", f)))

def load_map_bytes(map_id):
    path = os.path.join(ASSET_DIR, "map", f"{map_id}.m")
    if os.path.isfile(path):
        data = open(path, "rb").read()
        print(f"   [gửi] map/{map_id}.m sha256={hashlib.sha256(data).hexdigest()[:16]} ({len(data)}B)")
        return data
    print(f"   [!] không có file map {path} -> gửi bản đồ rỗng")
    return b""

def load_map_meta(map_id):
    """map/<id>.json do server_live.py tạo: mapId, orgMapID, gx, gy, name, tip, weather."""
    path = os.path.join(ASSET_DIR, "map", f"{map_id}.json")
    if os.path.isfile(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception as e:
            print(f"   [!] đọc {path} lỗi: {e}")
    return {}

# Boss / NPC đánh nhau luôn hiện (bỏ điều kiện "chỉ hiện khi nhiệm vụ ở trạng thái X" do client tự kiểm). MẶC ĐỊNH TẮT; bật: SERVER_BOSS_HIEN=1
BOSS_LUON_HIEN = os.environ.get("SERVER_BOSS_HIEN", "0") == "1"
_NPC_LOGGED = set()

def load_npc_raw(map_id):
    ov = _override().get("npc")
    if isinstance(ov, int):
        print(f"   [phát thử] dùng NPC của npc/{ov}.bin thay cho npc/{map_id}.bin")
        map_id = ov
    p = os.path.join(ASSET_DIR, "npc", f"{map_id}.bin")
    if not os.path.isfile(p): return None
    raw = open(p, "rb").read()
    print(f"   [gửi] npc/{map_id}.bin sha256={hashlib.sha256(raw).hexdigest()[:16]} ({len(raw)}B)")
    if BOSS_LUON_HIEN:
        try:
            raw, changed = patch_npc_blob(raw)
            if changed and map_id not in _NPC_LOGGED:
                _NPC_LOGGED.add(map_id); print(f"   [npc] map {map_id}: NPC đánh nhau {changed} luôn hiện (không phụ thuộc trạng thái nhiệm vụ)")
        except Exception as e:
            print(f"   [!] không sửa được khối NPC map {map_id}: {e}")
    return raw

def _detect_lan_ip():
    """IP LAN của máy này (IP mà điện thoại/giả lập kết nối tới). Không gửi gói nào ra ngoài."""
    try:
        t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        t.connect(("10.255.255.255", 1)); ip = t.getsockname()[0]; t.close()
        return ip
    except Exception:
        return "127.0.0.1"

# Thứ tự ưu tiên: SERVER_IP (server_live.py --ip) -> tự nhận IP LAN. KHÔNG có IP viết cứng:
# client được báo địa chỉ này để nối lại sau gói 5007, nếu sai thì client báo "mất kết nối".
SERVER_IP = os.environ.get("SERVER_IP") or _detect_lan_ip()
PORT = int(os.environ.get("SERVER_PORT") or 30000)
_session = itertools.count(1000)

# ---- Cơ sở dữ liệu (SQLite): tài khoản, nhân vật, vị trí, tiến độ nhiệm vụ -> xem server_db.py
import time, copy
DB_PATH = os.environ.get("SERVER_DB") or os.path.join(HERE, "server.db")      # SERVER_DB: dùng CSDL khác (kiểm chứng dùng CSDL tạm)
AUTO_REGISTER = True              # đăng nhập bằng tên CHƯA có = tự tạo tài khoản (tiện cho server riêng; đặt False để chỉ cho phép màn hình Đăng ký)
MAX_ACTORS_PER_ACCOUNT = 5        # 0 = không giới hạn. Con số này là mặc định của mình, chưa kiểm chứng với server thật
POSITION_SAVE_INTERVAL = 5.0      # giây: tối thiểu giữa hai lần ghi vị trí (client báo vị trí mỗi ~5 giây)
DB = Database(DB_PATH)
print(f"CSDL người chơi: {DB_PATH}")
ctx = threading.local()           # trạng thái RIÊNG của từng kết nối: account_id, actor_id, map, missions

def sock_url(): return f"socket://{SERVER_IP}:{PORT}"

def put_actor(r, a):              # theo MsgHandler.getMessagePlayer
    r.put_int(a["id"]).put_string(a["name"])
    r.put_byte(a["sex"]).put_byte(a["race"]).put_byte(a["job"])
    r.put_byte(a["level"]).put_byte(0)            # level, vipLevel2
    r.put_string(a["map"])
    r.put_int(a["i1"]).put_int(a["i2"]).put_int(a["i3"])
    status = a.get("status", 0)
    left = pending_delete_minutes(a)
    if left is not None: status |= 4               # bit 4: đang chờ xóa -> thêm short số phút còn lại (getMessagePlayer)
    r.put_int(status)
    if status & 4: r.put_short(left or 0)

import time
DELETE_WAIT_MINUTES = 4320                         # 72 giờ: server thật trả short 0x10e0 cho gói 10003

def pending_delete_minutes(a):
    t = a.get("delete_at")
    return None if t is None else max(1, int((t - time.time()) / 60) + 1)

def on_check_edition(m):                           # 5000
    r = Msg(5000)
    r.put_byte(0).put_byte(0)                      # isPass=0, flag=0
    r.put_byte(0)                                  # 0 thông báo
    r.put_string("")                               # newGameIP rỗng
    return r

def on_register(m):                                # 5001: client đăng ký xong sẽ tự gửi 5002 ngay (chỉ cần byte 0)
    username, password, phone = m.get_string(), m.get_string(), m.get_string()
    acc, err = DB.create_account(username, password, phone)
    if acc is None:
        print(f"   đăng ký thất bại {username!r}: {ERRORS.get(err, err)}")
        return Msg(5001).put_byte(-1).put_string(ERRORS.get(err, err))   # tránh -13 / -16 (client xử lý riêng)
    print(f"   đăng ký: tạo tài khoản {acc['username']!r} (id={acc['id']})")
    return Msg(5001).put_byte(0)

def on_user_login(m):                              # 5002
    username, password = m.get_string(), m.get_string()
    acc, err = DB.check_login(username, password)
    if acc is None and err == "no_account" and AUTO_REGISTER:
        acc, err = DB.create_account(username, password)
        if acc: print(f"   [csdl] tự tạo tài khoản mới {acc['username']!r}")
    if acc is None:
        print(f"   đăng nhập thất bại {username!r}: {ERRORS.get(err, err)}")
        return Msg(5002).put_byte(1).put_string(ERRORS.get(err, err))   # byte != 0 + string: client hiện thông báo
    ctx.account_id = acc["id"]
    print(f"   đăng nhập: {acc['username']} (id={acc['id']})")
    r = Msg(5002); r.put_byte(0).put_long(acc["ukey"]).put_int(next(_session))
    r.put_string("").put_int(0)
    return r

def on_area_list(m):                               # 5007
    r = Msg(5007); r.put_byte(1)                   # 1 khu vực
    r.put_short(1).put_string("Máy chủ 1").put_byte(0).put_byte(0)   # id,tên,actorCount,state
    r.put_string("Thông").put_string("").put_bool(False)             # stateStr, tag, needCode
    r.put_byte(1)                                  # 1 line
    r.put_short(1).put_string("Line 1")
    r.put_string(sock_url()).put_string(sock_url()).put_string(f"http://{SERVER_IP}:8079/A?")
    r.put_byte(0).put_string("Thông")              # state, stateStr
    print(f"   -> client sẽ nối lại tới {sock_url()} (nếu đây không phải IP của máy này, client báo mất kết nối)")
    return r

def account_id(): return getattr(ctx, "account_id", None)

def on_first_game(m):                              # 1: long ukey, int sessionID, ... (kết nối MỚI sang game server)
    ukey = m.get_long()
    acc = DB.account_by_ukey(ukey)
    if acc is None or acc["banned"]:
        print(f"   [!] ukey không hợp lệ: {ukey}")
        return Msg(1).put_byte(1).put_string("Phiên đăng nhập không hợp lệ, hãy đăng nhập lại")
    ctx.account_id, ctx.actor_id = acc["id"], None
    print(f"   GAME kết nối: tài khoản {acc['username']} (id={acc['id']})")
    return Msg(1).put_byte(0)

def on_actor_list(m):                              # 10001
    aid = account_id()
    lst = DB.list_actors(aid) if aid else []       # list_actors tự xóa hẳn nhân vật hết hạn chờ xóa
    r = Msg(10001).put_byte(len(lst))
    for a in lst: put_actor(r, a)
    return r

def on_create_actor(m):                            # 10002
    sex, race, job = m.get_byte(), m.get_byte(), m.get_byte()
    i1, i2, i3 = m.get_int(), m.get_int(), m.get_int()
    name = m.get_string()
    aid = account_id()
    if not aid:
        return Msg(10002).put_byte(-8).put_string("Tạo nhân vật thất bại:Chưa đăng nhập")
    mid = default_start_map(); meta = MAP_META_ALL.get(mid) or load_map_meta(mid)     # nhân vật mới đứng ở map khởi đầu
    # capture thật: tên 1 ký tự bị từ chối với mã -8 (ngưỡng chính xác chưa kiểm chứng). Các lỗi khác dùng chung -8: client chỉ hiện chuỗi.
    a, err = DB.create_actor(aid, name, sex, race, job, i1, i2, i3, mid, meta.get("name", "Tân Thủ Thôn"),
                             meta.get("gx", 10), meta.get("gy", 10), max_actors=MAX_ACTORS_PER_ACCOUNT)
    if a is None:
        print(f"   tạo nhân vật thất bại {name!r}: {ERRORS.get(err, err)}")
        return Msg(10002).put_byte(-8).put_string("Tạo nhân vật thất bại:" + ERRORS.get(err, err))
    bag0, skills0 = STARTER_INVENTORY                           # bộ đồ + kỹ năng ban đầu (bắt từ nhân vật mới của server chính)
    DB.set_inventory(a["id"], bag=bag0, skills=skills0)
    print(f"   [csdl] tạo nhân vật #{a['id']} {a['name']!r} cho tài khoản {aid} (túi đồ {len(bag0)}B, kỹ năng {len(skills0)}B)")
    r = Msg(10002).put_byte(0); put_actor(r, a)
    return r


# Các khối dữ liệu của processDataBlockFlagMsg (bit nào bật thì ghi khối đó, theo thứ tự bit tăng dần)
BLOCK_PLAYER_LIST, BLOCK_MAP_ONLY = 64, 256     # gói 10506: bit 256 = khối bản đồ (khớp capture thật)
BLOCK_PLAYER, BLOCK_MISSION_STATUS, BLOCK_MISSION, BLOCK_BAG, BLOCK_SKILL, BLOCK_MAP = 2, 4, 8, 16, 32, 512
_ids = list_map_ids()

def scan_map_meta():
    """mapId -> meta (map/<id>.json); dùng để đổi map theo orgMapID (gói 10506)."""
    return {i: load_map_meta(i) for i in _ids}
MAP_META_ALL = scan_map_meta()

def find_map_by_org(org_id):
    """Client xin nhảy tới map 'org_id' (vd 4); server thật trả về bản sao có mapId 30000..31999 và orgMapID = org_id."""
    if org_id in MAP_META_ALL: return org_id
    for mid, meta in MAP_META_ALL.items():
        if meta.get("orgMapID") == org_id: return mid
    return None

class MapState:
    """Map hiện tại của MỘT kết nối (mỗi người chơi một bản)."""
    __slots__ = ("id", "meta", "org_id", "gx", "gy", "name", "tip", "weather")
    def __init__(self):
        self.id, self.meta, self.org_id, self.gx, self.gy = 1, {}, 0, 10, 10
        self.name, self.tip, self.weather = "Tân Thủ Thôn", "", 0

def S():
    """Trạng thái map của kết nối đang xử lý."""
    st = getattr(ctx, "map", None)
    if st is None: st = ctx.map = MapState()
    return st

def use_map(map_id, gx=None, gy=None, st=None):
    st = st or S()
    st.id = map_id
    st.meta = MAP_META_ALL.get(map_id) or load_map_meta(map_id)
    st.org_id = st.meta.get("orgMapID", 0)             # chỉ dùng cho map sao chép 30000..31999
    st.gx = gx if gx is not None else st.meta.get("gx", 10)
    st.gy = gy if gy is not None else st.meta.get("gy", 10)
    st.name = st.meta.get("name", "Tân Thủ Thôn")
    st.tip = st.meta.get("tip", "")
    st.weather = st.meta.get("weather", 0)

_warned_start_map = False
OVERRIDE_PATH = os.environ.get("SERVER_OVERRIDE") or os.path.join(ASSET_DIR, ".override.json")

def _override():
    """Phát thử (ApkToolGui > Kiểm tra dữ liệu, hoặc server_live.py play): file JSON {"map": id, "npc": id, "world": id}.
    map = bản đồ nhân vật vào; npc / world = id file NPC / nhóm quái gửi thay cho mặc định. Đọc mỗi lần để áp dụng ngay."""
    try:
        with open(OVERRIDE_PATH, encoding="utf-8") as f:
            ov = json.load(f)
        return ov if isinstance(ov, dict) else {}
    except (OSError, ValueError):
        return {}

def default_start_map():
    global _warned_start_map
    ov = _override().get("map")
    if isinstance(ov, int) and os.path.isfile(os.path.join(ASSET_DIR, "map", f"{ov}.m")):
        print(f"   [phát thử] vào map {ov} (ghi đè map khởi đầu {START_MAP_ID})")
        return ov
    if START_MAP_ID is not None and START_MAP_ID in _ids: return START_MAP_ID
    if START_MAP_ID is not None and not _warned_start_map:      # chỉ cảnh báo MỘT lần
        _warned_start_map = True
        print(f"   [!] START_MAP_ID={START_MAP_ID} không có trong {ASSET_DIR}/map -> hãy chép map/{START_MAP_ID}.m + .json vào đó")
    return _ids[0] if _ids else 1

_DEFAULT = MapState(); use_map(default_start_map(), st=_DEFAULT)
print(f"ASSET_DIR={ASSET_DIR}  | tìm thấy {len(_ids)} file map, map khởi đầu = {_DEFAULT.id} '{_DEFAULT.name}'"
      f" (orgMapID={_DEFAULT.org_id}, gx={_DEFAULT.gx}, gy={_DEFAULT.gy}, meta={'có' if _DEFAULT.meta else 'không có'})")
if 30000 <= _DEFAULT.id <= 31999 and not _DEFAULT.meta:
    print("   [!] map sao chép nhưng thiếu map/<id>.json -> orgMapID = 0, hãy bắt lại dữ liệu: python server_live.py live ...")

def put_map_id(r):
    """processDataBlockFlagMsg: int mapId, rồi (nếu là map sao chép 30000..31999) short orgMapID."""
    st = S()
    r.put_int(st.id)
    if 30000 <= st.id <= 31999:
        r.put_short(st.org_id)
    return r

def write_blocks(r, actor, flag):
    """Ghi các khối theo đúng thứ tự bit. Hiện hỗ trợ: 2,4,8,16,32,512."""
    if flag & BLOCK_PLAYER:
        put_player(r, actor)                       # Player.fromBytes
        r.put_byte(-1)                             # thú cưng: byte -1 = không có
        r.put_byte(0)                              # số lính đánh thuê
        r.put_bool(False)                          # có thư mới?
    if flag & BLOCK_MISSION_STATUS:                # client dùng khối này để kiểm tra điều kiện nhận nhiệm vụ (từ CSDL: nhiệm vụ đã xong)
        r.put_bytes(status_bitmap(M().done))
    if flag & BLOCK_MISSION:                       # nhiệm vụ ĐANG LÀM (lấy từ CSDL qua M().active) để client có lại sau khi vào game
        missing = put_mission_list(r, M().active, MISSION_DEFS)
        if missing: print(f"   [!] thiếu định nghĩa nhiệm vụ {missing} (chưa bắt 14501 của chúng) -> client sẽ không thấy")
    if flag & (BLOCK_BAG | BLOCK_SKILL):
        bag, skills = DB.get_inventory(actor["id"])             # đã lưu trong CSDL; nhân vật cũ chưa có -> bộ đồ ban đầu
        if bag is None or skills is None:
            bag0, skills0 = STARTER_INVENTORY
            bag, skills = bag if bag is not None else bag0, skills if skills is not None else skills0
            DB.set_inventory(actor["id"], bag=bag, skills=skills)
        if flag & BLOCK_BAG:        r.buf += bag               # short n + n vật phẩm (khối nguyên xi như server chính gửi)
        if flag & BLOCK_SKILL:      r.buf += skills            # short n + n kỹ năng
    if flag & BLOCK_MAP:
        # bản đồ (GZIP nguyên xi), tên map, lời nhắc nhảy map, thời tiết
        st = S()
        r.put_bytes(load_map_bytes(st.id)).put_string(st.name).put_string(st.tip).put_byte(st.weather)

ENTER_FLAG = BLOCK_PLAYER | BLOCK_MISSION_STATUS | BLOCK_MISSION | BLOCK_BAG | BLOCK_SKILL | BLOCK_MAP

def on_enter(m):                                   # 2: vào game bằng nhân vật đã chọn
    actor_id, want_flag = m.get_int(), m.get_int()
    aid = account_id()
    row = DB.get_actor(actor_id, account_id=aid) if aid else None      # chỉ vào được nhân vật CỦA tài khoản này
    if row is None:
        print(f"   [!] VÀO GAME actor={actor_id}: không thuộc tài khoản {aid}")
        return Msg(2).put_byte(1).put_string("Nhân vật không tồn tại hoặc không thuộc tài khoản này")   # byte != 0 (khác -13) + string
    saved = row["map_id"]
    ov_map = _override().get("map")
    if isinstance(ov_map, int) and os.path.isfile(os.path.join(ASSET_DIR, "map", f"{ov_map}.m")):
        print(f"   [phát thử] vào map {ov_map} (ghi đè map đã lưu {saved})")
        use_map(ov_map)                            # phát thử: luôn vào map được chọn, ô vào mặc định của map đó
    elif saved in _ids or saved in MAP_META_ALL:     # map đã lưu còn dữ liệu -> về đúng chỗ cũ, ngược lại về map khởi đầu
        use_map(saved, row["gx"], row["gy"])
    else:
        print(f"   [!] map đã lưu {saved} không còn dữ liệu -> về map khởi đầu")
        use_map(default_start_map())
    ctx.actor_id = actor_id
    done, active = DB.load_missions(actor_id)
    M().load_state(done, active)                   # tiến độ nhiệm vụ đã lưu (thay cho reset)
    DB.touch_enter(actor_id)
    stats = row.pop("stats", {})
    actor = {**stats, **row, "icon1": row["i1"], "icon2": row["i2"], "icon3": row["i3"]}   # chỉ số đã lưu, rồi thông tin gốc đè lên
    print(f"   VÀO GAME actor={actor_id} '{row['name']}' map={S().id} ({S().gx},{S().gy}) "
          f"nhiệm vụ xong={sorted(done)} đang làm={sorted(active)} client xin={want_flag:#x} server gửi={ENTER_FLAG:#x}")
    r = Msg(2).put_byte(0)
    r.put_int(0)                                   # loginSetting
    r.put_byte(0).put_int(0)                       # DELETE_SKILL_MONEY
    r.put_byte(0).put_int(0).put_int(0)            # DEL_ARRTIBUTE
    r.put_byte(0).put_int(0)                       # ACTIVATE_MONEY
    r.put_byte(0).put_short(0)                     # PET_CHANGE_NAME_MONEY
    r.put_byte(0).put_int(0)                       # PARTNER_ADD_MONEY
    st = S(); put_map_id(r); r.put_byte(st.gx).put_byte(st.gy).put_int(ENTER_FLAG)
    write_blocks(r, actor, ENTER_FLAG)
    return r

# NPC viết tay (chỉ dùng khi không có npc/<id>.bin); icon1 phải là ID sprite thật
MAP_NPCS = {}

def on_world_data(m):                              # 10503: client xin dữ liệu thế giới
    map_id, check_battle, flag = m.get_short(), m.get_bool(), m.get_int()
    n = m.get_byte(); imgs = [m.get_short() for _ in range(max(n, 0))]
    send = flag & (BLOCK_NPC | BLOCK_MGROUP | BLOCK_MONSTER | BLOCK_MAPIMG)
    print(f"   DỮ LIỆU THẾ GIỚI map={map_id} client xin={flag:#x} server gửi={send:#x} ảnh map={imgs}")
    r = Msg(10503).put_byte(0)                     # result 0
    st = S(); put_map_id(r); r.put_byte(st.gx).put_byte(st.gy).put_int(send)
    wid = _override().get("world")
    if isinstance(wid, int): print(f"   [phát thử] dùng nhóm quái của world/{wid}.bin thay cho world/{st.id}.bin")
    mons = BATTLE.world.get(wid if isinstance(wid, int) else st.id)
    if mons: print(f"   [gửi] world/{wid if isinstance(wid, int) else st.id}.bin sha256={hashlib.sha256(mons).hexdigest()[:16]} ({len(mons)}B)")
    if mons and (send & BLOCK_MGROUP) and (send & BLOCK_MONSTER):
        # Nhóm quái + quái thật đã bắt: client cần chúng để tự mô phỏng trận đánh (GameWorld.toBattle). Thiếu thì không đánh được.
        write_world_blocks(r, send & ~(BLOCK_MGROUP | BLOCK_MONSTER | BLOCK_MAPIMG), npcs=MAP_NPCS.get(st.id, []),
                           map_images=[], npc_raw=load_npc_raw(st.id))
        r.buf += mons
        if send & BLOCK_MAPIMG:
            r.put_byte(len(imgs))
            for i in imgs: r.put_short(((int(i) + 32768) & 0xFFFF) - 32768)
        print(f"   [trận đánh] gửi nhóm quái + quái của map {st.id} ({len(mons)}B)")
    else:
        write_world_blocks(r, send, npcs=MAP_NPCS.get(st.id, []), map_images=imgs,
                           npc_raw=load_npc_raw(st.id))
        if (send & BLOCK_MGROUP) and not mons:
            print(f"   [!] map {st.id} chưa có dữ liệu nhóm quái (world/{st.id}.bin) -> không đánh quái được ở map này")
    return r

def on_get_image(m):                               # 10536: client chờ đồng bộ
    img_id = m.get_short() & 0xFFFF
    path = os.path.join(ASSET_DIR, "mapimg", f"{img_id}.bin")
    r = Msg(10536)
    if os.path.isfile(path):
        r.put_short(1).put_int(img_id).put_bytes(open(path, "rb").read())
    else:
        print("   [!] thiếu ảnh map", img_id); r.put_short(0)
    return r

# ---- Tài nguyên ani (.fr/.pl...) mà client tải về thư mục sjolani/ rồi dùng để vẽ skin NPC/người chơi.
# Dữ liệu bắt bằng server_live.py: anires/ids.json và anires/<resId>/<tên file>
ANIRES_DIR = os.path.join(ASSET_DIR, "anires")

def load_ani_ids():
    p = os.path.join(ANIRES_DIR, "ids.json")
    if os.path.isfile(p):
        try:
            return [int(x) for x in json.load(open(p, encoding="utf-8")).get("ids", [])]
        except Exception as e:
            print(f"   [!] đọc {p} lỗi: {e}")
    return []

def ani_server_version():
    """Số đầu tiên trong version.txt (định dạng 'N,...') của bộ tài nguyên đã bắt; None nếu không có."""
    best = None
    if os.path.isdir(ANIRES_DIR):
        for d in os.listdir(ANIRES_DIR):
            p = os.path.join(ANIRES_DIR, d, "version.txt")
            if os.path.isfile(p):
                mm = re.match(r"\s*(\d+)", open(p, "rb").read().decode("utf-8", "replace"))
                if mm: best = max(best or 0, int(mm.group(1)))
    return best

def on_pet_resource_id(m):                         # 10535: client báo version, hỏi danh sách tài nguyên cần tải
    client_version = m.get_int()
    ids, sv = load_ani_ids(), ani_server_version()
    # có version.txt: chỉ gửi khi client cũ hơn; không có: chỉ gửi cho client chưa có gì (version 0)
    need = ids if ids and ((client_version < sv) if sv is not None else (client_version == 0)) else []
    print(f"   PHIÊN BẢN TÀI NGUYÊN client={client_version} server={sv} -> {len(need)} tài nguyên")
    r = Msg(10535).put_byte(len(need))             # byte datasize (có dấu: tối đa 127)
    for i in need: r.put_int(i)
    return r

def on_get_ani_resource(m):                        # 10534: client xin 1 tài nguyên (int version, int resId)
    version, res_id = m.get_int(), m.get_int()
    d = os.path.join(ANIRES_DIR, str(res_id))
    files = sorted(os.listdir(d)) if os.path.isdir(d) else []
    r = Msg(10534)
    if not files:
        print(f"   [!] thiếu tài nguyên ani {res_id}")
        return r.put_bool(False)
    r.put_bool(True).put_short(len(files))
    for f in files:
        r.put_string(f).put_bytes(open(os.path.join(d, f), "rb").read())
    size = len(r.buf) + 4
    print(f"   TÀI NGUYÊN ANI resId={res_id}: {len(files)} file, gói {size}B")
    if size > 65535:                               # khung gói chỉ có 2 byte độ dài
        print(f"   [!] resId={res_id} quá lớn ({size}B > 65535): khung gói chỉ có 2 byte độ dài, cần xem lại class Message của client")
        return Msg(10534).put_bool(False)
    return r

def save_actor_position():
    """Ghi map + ô đang đứng của nhân vật vào CSDL (nếu đã vào game)."""
    aid = getattr(ctx, "actor_id", None)
    if aid:
        st = S(); DB.save_position(aid, st.id, st.name, st.gx, st.gy)
    ctx.pos_saved = time.time()

def on_player_move(m):                             # 10504: byte gx, byte gy. Server thật KHÔNG trả lời
    st = S(); st.gx, st.gy = m.get_byte(), m.get_byte()
    if getattr(ctx, "actor_id", None) and time.time() - getattr(ctx, "pos_saved", 0) >= POSITION_SAVE_INTERVAL:
        save_actor_position()
    return None

def on_other_move(m):                              # 10505: client hỏi vị trí người chơi khác
    return Msg(10505).put_short(0)                 # 0 người (processOtherMoveTo: short size + từng mục)

def on_change_map(m):                              # 10506: nhảy map. Client gửi: short orgMapID, byte gx, byte gy, int flag
    org, gx, gy, want = m.get_short(), m.get_byte(), m.get_byte(), m.get_int()
    mid = find_map_by_org(org)
    if mid is None:
        print(f"   [!] không có map đích {org}: cần map/<id>.m + .json (bắt thêm từ server chính)")
        return Msg(10506).put_byte(1)              # result != 0 (CHƯA kiểm chứng ý nghĩa mã lỗi)
    use_map(mid, gx, gy)
    save_actor_position()                          # đổi map: ghi ngay
    flag = BLOCK_PLAYER_LIST | BLOCK_MAP_ONLY      # capture thật: 0x140
    print(f"   ĐỔI MAP org={org} -> map {mid} ({gx},{gy}) client xin={want:#x} server gửi={flag:#x}")
    r = Msg(10506).put_byte(0)
    put_map_id(r); r.put_byte(gx).put_byte(gy).put_int(flag)
    r.put_short(0).put_short(0)                    # bit 64: 0 người chơi, 0 đội
    st = S(); r.put_bytes(load_map_bytes(mid)).put_string(st.name).put_string(st.tip).put_byte(st.weather)  # bit 256
    return r

def on_delete_actor(m):                            # 10003: int actorId -> byte 0, short số phút chờ (capture thật: 4320)
    actor_id = m.get_int(); aid = account_id()
    if not aid or not DB.request_delete(actor_id, aid, DELETE_WAIT_MINUTES):
        return Msg(10003).put_byte(1).put_string("Nhân vật không tồn tại")
    return Msg(10003).put_byte(0).put_short(DELETE_WAIT_MINUTES)

def on_cancel_delete_actor(m):                     # 10004: int actorId -> byte 0
    actor_id = m.get_int(); aid = account_id()
    if not aid or not DB.cancel_delete(actor_id, aid):
        return Msg(10004).put_byte(1).put_string("Nhân vật không đang chờ xóa")
    return Msg(10004).put_byte(0)

BATTLE = BattleStore(ASSET_DIR)                    # nhóm quái + kết quả trận đánh đã bắt (server_game.py)
MISSION_DEFS = load_mission_defs(os.path.join(ASSET_DIR, "mission"))   # định nghĩa nhiệm vụ cho khối bit 8
MISSIONS_BASE = MissionStore(os.path.join(ASSET_DIR, "mission"))   # dữ liệu trả lời nhiệm vụ (chỉ đọc): xem server_game.py

RELOAD_GEN = [0]                                   # tăng mỗi lần nạp nóng dữ liệu

def _new_missions():
    """Tiến độ nhiệm vụ RIÊNG của kết nối; mỗi lần nhận/giao/hủy được ghi vào CSDL cho nhân vật đang chơi."""
    ms = MISSIONS_BASE.clone()
    ms._gen = RELOAD_GEN[0]
    def persist(mid, state):
        aid = getattr(ctx, "actor_id", None)
        if aid: DB.set_mission(aid, mid, state)
    ms.on_change = persist
    return ms

def M():
    ms = getattr(ctx, "missions", None)
    if ms is None: ms = ctx.missions = _new_missions()
    elif getattr(ms, "_gen", 0) != RELOAD_GEN[0]:          # dữ liệu nhiệm vụ vừa được nạp nóng: dùng dữ liệu mới, giữ tiến độ
        ms.replies, ms.tagged, ms._gen = MISSIONS_BASE.replies, MISSIONS_BASE.tagged, RELOAD_GEN[0]
    return ms

SPRITE_DIR = os.path.join(ASSET_DIR, "sprite")

def _ids_key(v): return "-".join(str(i) for i in sorted(v))

def _load_sprite_lib():
    """Thư viện sprite: mỗi file sprite/<ids>__<skip>.bin là 1 gói 10520 thật (bool isMini + bytes GZIP).
    Trong gói: byte n + n * (short id, short độ dài, dữ liệu) rồi phần ảnh/khung dùng chung (bỏ các khung trong 'skip')."""
    import gzip
    lib = []
    if os.path.isdir(SPRITE_DIR):
        for f in sorted(os.listdir(SPRITE_DIR)):
            if not f.endswith(".bin"): continue
            try:
                payload = open(os.path.join(SPRITE_DIR, f), "rb").read()
                ln = int.from_bytes(payload[1:4], "big")
                raw = gzip.decompress(payload[4:4 + ln])
                ids, pos = [], 1
                for _ in range(raw[0]):
                    i, l = struct.unpack(">HH", raw[pos:pos + 4]); ids.append(i); pos += 4 + l
                skip = f[:-4].split("__", 1)[1] if "__" in f else ""
                lib.append(dict(name=f, ids=set(ids), nskip=len([x for x in skip.split("-") if x]), payload=payload))
            except Exception as e:
                print(f"   [!] không đọc được sprite {f}: {e}")
    print(f"   [sprite] {len(lib)} gói, {len(set().union(*[x['ids'] for x in lib])) if lib else 0} sprite khác nhau")
    return lib

SPRITE_LIB = _load_sprite_lib()

def on_get_sprite(m):                              # 10520: byte n + n short idSprite, byte k + k short idFrameBoQua
    ids = [m.get_short() & 0xFFFF for _ in range(m.get_byte())]
    skip = [m.get_short() & 0xFFFF for _ in range(m.get_byte())]
    # 1) đúng bộ id đã bắt: phát lại nguyên xi
    for name in (f"{_ids_key(ids)}__{_ids_key(skip)}.bin", f"{_ids_key(ids)}__.bin"):
        p = os.path.join(SPRITE_DIR, name)
        if os.path.isfile(p):
            print(f"   SPRITE {len(ids)} id, bỏ qua {len(skip)} -> {name}")
            return Msg(10520, open(p, "rb").read())
    # 2) bộ id khác (vd thêm sprite boss): client xử lý MỖI gói 10520 riêng (processGetSpriteMessage), nên gửi nhiều gói đã bắt
    #    sao cho phủ hết id xin; gói đầy đủ (ít khung bỏ qua nhất) gửi trước vì gói sau giả định client đã có khung đó
    need, chosen = set(ids), []
    while need:
        best = max(SPRITE_LIB, key=lambda x: (len(x["ids"] & need), -x["nskip"]), default=None)
        if best is None or not (best["ids"] & need): break
        chosen.append(best); need -= best["ids"]
    chosen.sort(key=lambda x: x["nskip"])
    if need: print(f"   [!] thiếu sprite {sorted(need)}: bắt thêm từ server chính (client sẽ thiếu skin của các sprite này)")
    if not chosen: return None
    print(f"   SPRITE ghép {len(chosen)} gói: " + ", ".join(x["name"][:40] for x in chosen))
    return [Msg(10520, x["payload"]) for x in chosen]

STARTER_INVENTORY = load_starter_inventory(ASSET_DIR)      # (túi đồ, kỹ năng) của nhân vật mới: data/server/player/bag.bin, skills.bin

def on_attribute_add(m):                           # 11003: cộng điểm thuộc tính. Yêu cầu: byte n + n * (short loại, int số điểm)
    aid = getattr(ctx, "actor_id", None)
    n = m.get_byte()
    changes = {}
    for _ in range(n):
        t, v = m.get_short(), m.get_int()
        changes[t] = changes.get(t, 0) + v
    if not aid: return Msg(11003).put_byte(1).put_string(ERRORS["no_actor"])
    ok, res = DB.add_attributes(aid, changes)
    if not ok:
        print(f"   [csdl] cộng điểm thuộc tính thất bại {changes}: {ERRORS.get(res, res)}")
        return Msg(11003).put_byte(1).put_string(ERRORS.get(res, res))
    st = res
    names = {6: "sức mạnh", 7: "thể lực", 8: "nhanh nhẹn", 9: "trí tuệ", 10: "trí huệ"}
    print("   [csdl] cộng điểm: " + ", ".join(f"{names.get(t, t)} +{v}" for t, v in changes.items()) + f" | còn {st['cp']} điểm")
    # Trả lời (MsgHandler.processAttributeAddMsg): byte 0, short điểm còn lại, int hp, int mp, 5 short thuộc tính, 3 int tiền, int điểm chiến đấu
    r = Msg(11003).put_byte(0).put_short(st["cp"]).put_int(st["hp"]).put_int(st["mp"])
    for f in ("str_", "con", "agi", "ilt", "wis"): r.put_short(st[f])
    r.put_int(st["money1"]).put_int(st["money2"]).put_int(st["money3"]).put_int(st["combatPoint"])
    return r

def on_battle_result(m):                           # 12502: kết quả trận đánh cục bộ (client tự mô phỏng) -> thưởng, lưu CSDL
    gid = group_id_of_request(bytes(m.buf))
    data = BATTLE.replies.get(gid)
    aid = getattr(ctx, "actor_id", None)
    if data is None:
        print(f"   [!] chưa có kết quả trận đánh cho nhóm quái {gid}: bắt thêm trận này từ server chính (battle/{gid}.bin)")
        return Msg(12502).put_byte(-1).put_string("Trận đánh này chưa có dữ liệu trên server")
    rw = parse_battle_reward(data)
    if rw and aid:
        res = DB.apply_reward(aid, rw)
        if res:
            st, level = res
            print(f"   [trận đánh] nhóm {gid}: +kinh nghiệm {rw['exp']} +tiền {rw['money3']} giết {rw['kills']}"
                  f"{' LÊN CẤP -> ' + str(level) if rw['gain_level'] else ''} | kinh nghiệm {st.get('exp', 0)}/{st.get('expMax', 100)}")
    return Msg(12502, data)

def on_mission_deliver(m):                         # 14503: trả nhiệm vụ -> nhận thưởng -> LƯU chỉ số vào CSDL
    r = M().on_deliver(m)
    aid = getattr(ctx, "actor_id", None)
    rw = parse_mission_reward(bytes(r.buf)) if aid else None   # lỗi (byte kết quả != 0) -> None -> không cộng gì
    if rw:
        res = DB.apply_reward(aid, rw)
        if res:
            st, level = res
            print(f"   [csdl] thưởng nhiệm vụ nhân vật {aid}: +kinh nghiệm {rw['exp']} +tiền2 {rw['money2']} +tiền3 {rw['money3']}"
                  f"{' LÊN CẤP -> ' + str(level) if rw['gain_level'] else ''} | kinh nghiệm {st.get('exp', 0)}/{st.get('expMax', 100)}")
    return r

HANDLERS = {14501: lambda m: M().on_get_data(m), 14502: lambda m: M().on_accept(m),
            12502: on_battle_result, 11003: on_attribute_add, 14503: on_mission_deliver, 14504: lambda m: M().on_abandon(m),
            5001: on_register, 10504: on_player_move,
            10520: on_get_sprite, 10506: on_change_map, 10003: on_delete_actor, 10004: on_cancel_delete_actor, 10534: on_get_ani_resource, 10536: on_get_image, 10505: on_other_move, 10535: on_pet_resource_id, 2: on_enter,
            10503: on_world_data, 5000: on_check_edition, 5002: on_user_login, 5007: on_area_list,
            1: on_first_game, 10001: on_actor_list, 10002: on_create_actor}

# ---- Phát lại trả lời đã bắt từ server chính cho các gói chưa có handler riêng.
# Dữ liệu do server_live.py tạo: <ASSET_DIR>/replay/<type>/<hex payload yêu cầu>.bin  (nội dung = payload trả lời)
REPLAY_DIR = os.path.join(ASSET_DIR, "replay")

# ---- NẠP NÓNG dữ liệu: server_live.py ghi file mới vào ASSET_DIR rồi chạm file ".reload"; server thấy thì nạp lại ngay (không cần khởi động lại)
RELOAD_FLAG = os.path.join(ASSET_DIR, ".reload")
_reload = {"t": 0.0, "m": None, "lock": threading.Lock()}
try: _reload["m"] = os.path.getmtime(RELOAD_FLAG)
except OSError: pass

def reload_assets():
    global _ids, MAP_META_ALL, BATTLE, MISSION_DEFS, MISSIONS_BASE, SPRITE_LIB, STARTER_INVENTORY
    before = (len(_ids), len(BATTLE.world), len(BATTLE.replies), len(SPRITE_LIB))
    _ids = list_map_ids(); MAP_META_ALL = scan_map_meta()
    BATTLE = BattleStore(ASSET_DIR)
    MISSION_DEFS = load_mission_defs(os.path.join(ASSET_DIR, "mission"))
    MISSIONS_BASE = MissionStore(os.path.join(ASSET_DIR, "mission"))
    SPRITE_LIB = _load_sprite_lib()
    STARTER_INVENTORY = load_starter_inventory(ASSET_DIR)
    RELOAD_GEN[0] += 1
    after = (len(_ids), len(BATTLE.world), len(BATTLE.replies), len(SPRITE_LIB))
    print(f"   [nạp nóng] đã nạp lại dữ liệu mới: map {before[0]}->{after[0]}, nhóm quái {before[1]}->{after[1]}, "
          f"kết quả trận {before[2]}->{after[2]}, sprite {before[3]}->{after[3]}")

def maybe_reload():
    now = time.time()
    if now - _reload["t"] < 1.0: return
    _reload["t"] = now
    try: m = os.path.getmtime(RELOAD_FLAG)
    except OSError: return
    if m == _reload["m"]: return
    with _reload["lock"]:
        if m == _reload["m"]: return
        _reload["m"] = m
        try: reload_assets()
        except Exception as e: print(f"   [!] nạp nóng lỗi: {e}")
NO_REPLY = {10504, 16001, 12501}   # server thật KHÔNG trả lời: 10504 = client báo vị trí (byte gx, byte gy), 16001 = heartbeat

# THỬ NGHIỆM (mặc định tắt): dịch ô đích của gói chỉ đường 10518. Trả lời gói 10518 = byte kết quả, byte n số lần nhảy map,
# n * (gx, gy, short mapId, nextX, nextY), rồi đích (gx, gy). Server thật trả đúng ô của NPC boss (26,10); client thật đi tới ô
# kề (25,10). Nếu client của bạn không bắt đầu đi, thử đặt SERVER_LECH_DUONG=-1,0 để trả luôn ô kề (25,10) -> kiểm tra giả thuyết
# "ô đích đang bị NPC chiếm nên không dò được đường". Dạng: dx,dy (ví dụ -1,0).
def _lech_duong(payload):
    cfg = os.environ.get("SERVER_LECH_DUONG", "").strip()
    if not cfg or len(payload) < 4: return payload
    try:
        dx, dy = (int(x) for x in cfg.split(","))
        n = payload[1]
        i = 2 + 6 * n                               # vị trí của đích cuối (gx, gy)
        if payload[0] != 0 or len(payload) != i + 2: return payload
        b = bytearray(payload); b[i] = (b[i] + dx) & 255; b[i + 1] = (b[i + 1] + dy) & 255
        print(f"   [thử nghiệm] dịch ô đích chỉ đường ({payload[i]},{payload[i+1]}) -> ({b[i]},{b[i+1]})")
        return bytes(b)
    except Exception as e:
        print(f"   [!] SERVER_LECH_DUONG sai ({cfg}): {e}")
        return payload

def on_replay(m):
    key = bytes(m.buf).hex() or "empty"
    p = replay_lookup(REPLAY_DIR, m.type, key, M().done, M().active)   # theo tiến độ nhiệm vụ hiện tại
    if p:
        print(f"   PHÁT LẠI type={m.type} yêu cầu={key} {os.path.basename(p)} -> {os.path.getsize(p)}B "
              f"(done={sorted(M().done)} active={sorted(M().active)})")
        data = open(p, "rb").read()
        if m.type == 10518: data = _lech_duong(data)
        return Msg(m.type, data)
    print(f"   [!] THIẾU trả lời type={m.type} yêu cầu={key}: bắt thêm từ server chính bằng "
          f"python server_live.py live ... (sẽ tạo replay/{m.type}/{key}.bin)")
    return None

def _send(conn, r):
    """r: None | Msg | danh sách Msg (vd gói sprite 10520: client xử lý từng gói riêng, không phải 1 phản hồi duy nhất)."""
    if r is None: return
    for x in (r if isinstance(r, (list, tuple)) else [r]):
        conn.sendall(x.pack())

def handle(conn, addr):
    print("[+]", addr, "kết nối mới")
    ctx.account_id = ctx.actor_id = None           # mỗi kết nối một luồng -> trạng thái riêng
    ctx.map = copy.copy(_DEFAULT); ctx.pos_saved = 0
    ctx.missions = _new_missions()
    try:
        while True:
            m = read_msg(conn)
            maybe_reload()
            print(f"[{addr[1]}] gói type={m.type} dữ liệu={bytes(m.buf).hex()}")
            fn = HANDLERS.get(m.type)
            if fn:
                try:
                    r = fn(m)
                    _send(conn, r)                              # handler trả None = không phản hồi; list = nhiều gói
                except (ConnectionError, OSError): raise
                except Exception as e:             # lỗi xử lý 1 gói không được làm rớt kết nối
                    import traceback; traceback.print_exc(); print(f"   [!] lỗi xử lý type={m.type}: {e}")
            elif m.type in NO_REPLY: pass
            else:
                _send(conn, on_replay(m))
    except ConnectionError:
        print("[-]", addr, "client đã ngắt kết nối")
    except Exception as e:
        print("[-]", addr, "lỗi:", e)
    finally:
        try: save_actor_position()                 # ngắt kết nối: ghi vị trí lần cuối
        except Exception as e: print("   [!] không lưu được vị trí:", e)

def serve(block=True):
    """Mở cổng và nhận kết nối. block=False: chạy nền (dùng khi vừa bắt gói vừa chạy server)."""
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT)); s.listen(5)
    print(f"server chạy ở cổng {PORT} - client được báo địa chỉ {sock_url()}")
    def loop():
        while True:
            c, a = s.accept(); threading.Thread(target=handle, args=(c, a), daemon=True).start()
    if block: loop()
    else: threading.Thread(target=loop, daemon=True, name="server-accept").start()
    return s

def handled_types():
    """Các loại gói server đã có xử lý riêng (không cần phát lại): dùng cho bộ bắt gói."""
    return set(HANDLERS) | set(NO_REPLY)


if __name__ == "__main__":
    raise SystemExit("File này là module con, không chạy riêng. Chạy: python server_live.py serve   (xem README.md)")
