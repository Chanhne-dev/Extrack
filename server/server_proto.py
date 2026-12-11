# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
Giao thức + mã hóa dữ liệu game (KHÔNG chạy riêng - được server_live.py gọi).
Khung gói [2B tổng độ dài gồm 4B header][2B type][payload], big-endian; string = 3B độ dài + UTF-16BE; bytes = 3B độ dài + dữ liệu.
Gồm: Msg / read_msg, khối nhân vật (Player.fromBytes), khối thế giới (NPC, quái, nhóm quái, người chơi khác), đọc/sửa khối NPC.
"""
import gzip
import socket
import struct


class Msg:
    def __init__(self, type_=0, data=b""):
        self.type, self.buf, self.pos = type_, bytearray(data), 0
    # ---- ghi ----
    def put_byte(self, v):   self.buf.append(v & 255); return self
    def put_bool(self, v):   return self.put_byte(1 if v else 0)
    def put_short(self, v):  self.buf += struct.pack(">h", v); return self
    def put_int(self, v):    self.buf += struct.pack(">i", v); return self
    def put_long(self, v):   self.buf += struct.pack(">q", v); return self
    def put_len(self, v):    self.buf += v.to_bytes(3, "big"); return self
    def put_string(self, s):
        self.put_len(len(s)); self.buf += s.encode("utf-16-be"); return self
    def put_bytes(self, b):  self.put_len(len(b)); self.buf += b; return self
    def pack(self):
        total = len(self.buf) + 4
        return struct.pack(">HH", total, self.type) + bytes(self.buf)
    # ---- đọc ----
    def _take(self, n):
        v = self.buf[self.pos:self.pos + n]; self.pos += n; return bytes(v)
    def get_byte(self):   return self._take(1)[0]
    def get_bool(self):   return self.get_byte() == 1
    def get_short(self):  return struct.unpack(">h", self._take(2))[0]
    def get_int(self):    return struct.unpack(">i", self._take(4))[0]
    def get_long(self):   return struct.unpack(">q", self._take(8))[0]
    def get_len(self):    return int.from_bytes(self._take(3), "big")
    def get_string(self): return self._take(self.get_len() * 2).decode("utf-16-be", "replace")
    def get_bytes(self):  return self._take(self.get_len())

def recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk: raise ConnectionError("closed")
        data += chunk
    return data

def read_msg(sock):
    total, type_ = struct.unpack(">HH", recv_exact(sock, 4))
    return Msg(type_, recv_exact(sock, total - 4))


# ====================================================================== khối nhân vật
# (kiểu, tên) theo đúng thứ tự đọc trong Java
HEAD = [("int","id"),("str","name"),("str","info"),("str","title"),
        ("byte","sex"),("byte","race"),("byte","job"),("byte","level"),("byte","level2"),
        ("int","exp2"),("int","expMax2"),("int","icon1"),("int","icon2"),("int","icon3"),
        ("int","setting"),("int","status"),("byte","mode"),("int","countryID")]
# nếu countryID >= 0 thì thêm: str countryName, byte countryRank
BODY1 = [("int","exp"),("int","expMax"),("int","hp"),("int","mp"),("short","cp"),("int","sp"),
         ("short","str_"),("short","con"),("short","agi"),("short","ilt"),("short","wis"),
         ("int","money1"),("int","money2"),("int","money3"),("byte","numBag"),("byte","numStore"),
         ("int","countryHonor"),("int","cityId"),("int","killCount"),("int","pkWin"),("int","pkLose"),
         ("byte","masterFlag"),("int","partnerId")]
# nếu partnerId >= 0 thì thêm: str partnerName
BODY2 = [("str","helpCountry"),("str","lovePlayer"),
         ("int","integral"),("int","arenaPoint"),("int","skyarenaPoint"),("int","combatPoint"),
         ("int","ignore_back"),("int","ignore_magic_back"),("int","ignore_block"),
         ("int","ignore_insight"),("int","ignore_wil"),("int","ignore_touch"),
         ("byte","vipLevel"),("byte","vipLevel2"),("byte","superQqLevel")]
# rồi: byte n + n short (autoSkillID), short autoSkillInitiative, byte n + n short (itemSet)
TAIL = [("byte","power"),("short","powerValue"),("byte","titlePower1"),("short","titlePowerValue1"),
        ("byte","titlePower2"),("short","titlePowerValue2"),("byte","countrypowerValue"),("int","enchant")]

PLAYER_DEFAULTS = dict(info="", title="", level2=0, exp2=0, expMax2=0, setting=0, status=0, mode=0,
                countryID=-1, exp=0, expMax=100, hp=100, mp=50, cp=0, sp=0,
                str_=5, con=5, agi=5, ilt=5, wis=5, money1=0, money2=0, money3=0,
                numBag=30, numStore=30, countryHonor=0, cityId=-1, killCount=0, pkWin=0, pkLose=0,
                masterFlag=0, partnerId=-1, helpCountry="", lovePlayer="",
                integral=0, arenaPoint=0, skyarenaPoint=0, combatPoint=0,
                ignore_back=0, ignore_magic_back=0, ignore_block=0, ignore_insight=0,
                ignore_wil=0, ignore_touch=0, vipLevel=0, vipLevel2=0, superQqLevel=0,
                autoSkill=[], autoSkillInitiative=0, itemSet=[],
                power=0, powerValue=0, titlePower1=0, titlePowerValue1=0,
                titlePower2=0, titlePowerValue2=0, countrypowerValue=0, enchant=0)

def _put(r, kind, v):
    {"int": r.put_int, "str": r.put_string, "byte": r.put_byte, "short": r.put_short}[kind](v)

def put_player(r, actor):
    a = {**PLAYER_DEFAULTS, **actor}
    for k, n in HEAD: _put(r, k, a[n])
    if a["countryID"] >= 0:
        r.put_string(a.get("countryName", "")); r.put_byte(a.get("countryRank", 0))
    for k, n in BODY1: _put(r, k, a[n])
    if a["partnerId"] >= 0: r.put_string(a.get("partnerName", ""))
    for k, n in BODY2: _put(r, k, a[n])
    r.put_byte(len(a["autoSkill"]));  [r.put_short(x) for x in a["autoSkill"]]
    r.put_short(a["autoSkillInitiative"])
    r.put_byte(len(a["itemSet"]));    [r.put_short(x) for x in a["itemSet"]]
    for k, n in TAIL: _put(r, k, a[n])
    return r


# ====================================================================== khối thế giới

BLOCK_PLAYER_LIST, BLOCK_NPC, BLOCK_MGROUP, BLOCK_MONSTER, BLOCK_MAPIMG = 64, 1024, 2048, 4096, 8192


def s16(v):
    """Ép về short có dấu (client hay đọc rồi & 65535, nên cho phép giá trị 0..65535)."""
    return ((int(v) + 32768) & 0xFFFF) - 32768


# --------------------------------------------------------------------------- NPC (blob Java)
class JavaOut:
    def __init__(self):
        self.b = bytearray()

    def byte(self, v):
        self.b.append(int(v) & 255); return self

    def short(self, v):
        self.b += struct.pack(">h", s16(v)); return self

    def utf(self, s):                       # DataOutputStream.writeUTF
        d = (s or "").encode("utf-8")
        self.b += struct.pack(">H", len(d)) + d; return self


NPC_DEFAULTS = dict(
    sign=0, missionGroupID=0, npcType=9, icon1=0, businessIcon=0,
    name="", welcome="", talkDetail="",
    status=3,            # bit1 = hiện, bit2 = bật; bit 8 = có missionData; bit 128 = NPC hướng dẫn
    dir=0, gx=0, gy=0, rangeX=0, rangeY=0,
    missionData=(0, 0, 0, 0),            # (short, byte, short, byte) khi status & 8
    topic="",
    battleID=0, comeOutTime=0,           # npcType 1
    shopID=0,                            # npcType 2
    jumpMapID=0, jumpGx=0, jumpGy=0,     # npcType 3, 8
    teacherId=0,                         # npcType 7
    # npcType 5: các menu, mỗi mục là tuple
    jumpMenus=[],     # (tiêu đề, mapId, gx, gy, reqMission, reqState)
    battleMenus=[],   # (tiêu đề, battleId, reqMission, reqState)
    shopMenus=[],     # (tiêu đề, shopId, reqMission, reqState)
    teacherMenus=[],  # (tiêu đề, teacherId, reqMission, reqState)
)


def _write_npc(w, n):
    n = {**NPC_DEFAULTS, **n}
    w.byte(n["sign"]).byte(n["id"]).byte(n["missionGroupID"]).byte(n["npcType"])
    w.short(n["icon1"]).short(n["businessIcon"])
    w.utf(n["name"]).utf(n["welcome"]).utf(n["talkDetail"])
    w.byte(n["status"]).byte(n["dir"]).byte(n["gx"]).byte(n["gy"]).byte(n["rangeX"]).byte(n["rangeY"])
    if n["status"] & 8:
        a, b, c, d = n["missionData"]
        w.short(a).byte(b).short(c).byte(d)
    t = n["npcType"]
    if t == 0:
        pass                                          # readMissionNPCData: không đọc gì
    elif t == 1:
        w.short(n["battleID"]).byte(n["comeOutTime"])
    elif t == 2:
        w.utf(n["topic"]).short(n["shopID"])
    elif t in (3, 8):
        w.utf(n["topic"]).short(n["jumpMapID"]).byte(n["jumpGx"]).byte(n["jumpGy"])
    elif t == 5:
        w.byte(len(n["jumpMenus"]))
        for title, mid, gx, gy, rm, rs in n["jumpMenus"]:
            w.utf(title).short(mid).byte(gx).byte(gy).short(rm).byte(rs)
        for key in ("battleMenus", "shopMenus", "teacherMenus"):
            w.byte(len(n[key]))
            for title, xid, rm, rs in n[key]:
                w.utf(title).short(xid).short(rm).byte(rs)
    elif t == 7:
        w.utf(n["topic"]).short(n["teacherId"])
    elif t == 9:
        w.utf(n["topic"])


def npc_blob(npcs):
    """NPC.loadNPC: byte số lượng, rồi từng NPC."""
    w = JavaOut()
    w.byte(len(npcs))
    for n in npcs:
        _write_npc(w, n)
    return bytes(w.b)


def put_npc_block(r, npcs):
    """Bit 1024: bytes(gzip(blob)). Không có NPC -> bytes rỗng (client bỏ qua, không inflate)."""
    if not npcs:
        return r.put_bytes(b"")
    return r.put_bytes(gzip.compress(npc_blob(npcs), mtime=0))


# --------------------------------------------------------------------------- Quái
MONSTER_FIELDS = [
    ("int", "id"), ("str", "name"), ("int", "icon1"), ("byte", "level"), ("byte", "monstertype"),
    ("int", "hpMax"), ("int", "mpMax"), ("short", "speed"), ("byte", "atkType"),
    ("short", "atkMin"), ("short", "atkMax"), ("byte", "atk_time"), ("short", "dodge"),
    ("short", "atk_str"), ("short", "atk_agi"), ("short", "atk_magic"),
    ("short", "def_str"), ("short", "def_agi"), ("short", "def_magic"),
    ("short", "hitrate"), ("short", "hitMagic"), ("short", "critical"), ("short", "wil"),
    ("short", "tough"), ("short", "block"), ("short", "brkArmor"), ("short", "insight"),
    ("short", "def_field"), ("short", "back"), ("short", "magic_back"),
    ("short", "life_absorption"), ("short", "mana_absorption"), ("short", "magic_penetration"),
    ("int", "bornStatus"),
]
MONSTER_DEFAULTS = dict(name="", icon1=0, level=1, monstertype=0, hpMax=50, mpMax=0, speed=100,
                        atkType=0, atkMin=1, atkMax=3, atk_time=1, bornStatus=0)


def put_monster(r, mon):
    m = {**MONSTER_DEFAULTS, **mon}
    for kind, name in MONSTER_FIELDS:
        v = m.get(name, 0)
        if kind == "int":
            r.put_int(v)
        elif kind == "str":
            r.put_string(v)
        elif kind == "byte":
            r.put_byte(v)
        else:
            r.put_short(s16(v))
    return r


def put_monster_block(r, monsters):
    """Bit 4096: byte n, n quái; nếu n>0 thì theo sau là khối AI (ở đây: 0 skill, 0 AI)."""
    r.put_byte(len(monsters))
    for mon in monsters:
        put_monster(r, mon)
    if monsters:
        r.put_byte(0)       # số skill của AI
        r.put_byte(0)       # số MonsterAI
    return r


def put_group_block(r, groups):
    """Bit 2048: byte n + MonsterGroup.fromBytes.
    group = dict(groupId, type, nextBattleGroupID, flag, monsters=[10 hoặc 20 id], npcs=[4 id])"""
    r.put_byte(len(groups))
    for g in groups:
        flag = g.get("flag", 0)
        r.put_short(s16(g["groupId"])).put_byte(g.get("type", 0))
        r.put_short(s16(g.get("nextBattleGroupID", 0))).put_byte(flag)
        mons = list(g.get("monsters", []))
        need = 20 if flag & 1 else 10
        mons = (mons + [0] * need)[:need]
        for x in mons:
            r.put_short(s16(x))
        if flag & 2:
            npcs = (list(g.get("npcs", [])) + [0] * 4)[:4]
            for x in npcs:
                r.put_short(s16(x))
    return r


# --------------------------------------------------------------------------- Người chơi khác (bit 64)
def put_model(r, p):
    """Model.fromBytes + thú cưng + lính + ghi chú + enchant + iconpet1 (processDataPlayerListBase).
    Cũng chính là cấu trúc 1 phần tử của gói processSendEnterMap (có người vào map)."""
    d = dict(vipLevel2=0, info="", title="", level=1, level2=0, icon1=0, icon2=0, icon3=0,
             setting=0, status=0, mode=0, countryID=-1, gx=0, gy=0, vipLevel=0,
             remark="", enchant=0, iconpet1=0, pet=None)
    d.update(p)
    r.put_byte(d["vipLevel2"]).put_int(d["id"]).put_string(d["name"])
    r.put_string(d["info"]).put_string(d["title"])
    r.put_byte(d["level"]).put_byte(d["level2"])
    r.put_int(d["icon1"]).put_int(d["icon2"]).put_int(d["icon3"])
    r.put_int(d["setting"]).put_int(d["status"]).put_byte(d["mode"])
    # Nếu mode là "chế độ bán hàng" thì client đọc thêm string + byte; giữ mode=0 để khỏi phải ghi.
    r.put_int(d["countryID"])
    if d["countryID"] >= 0:
        r.put_string(d.get("countryName", "")).put_byte(d.get("countryRank", 0))
    r.put_byte(d["gx"]).put_byte(d["gy"]).put_byte(d["vipLevel"])
    pet = d["pet"]                               # MyPet.fromBytesOtherPlayer
    if pet is None:
        r.put_byte(-1)
    else:
        r.put_byte(pet["index"]).put_string(pet["name"]).put_int(pet["icon1"])
    r.put_byte(0)                                # số lính đánh thuê
    r.put_string(d["remark"]).put_int(d["enchant"]).put_short(d["iconpet1"])
    return r


def put_player_list_block(r, players):
    """Bit 64: short n + từng Model, rồi short số đội (0)."""
    r.put_short(len(players))
    for p in players:
        put_model(r, p)
    r.put_short(0)
    return r


# --------------------------------------------------------------------------- Gộp lại cho 10503
def write_world_blocks(r, flag, npcs=(), groups=(), monsters=(), map_images=(), players=(), npc_raw=None):
    """Ghi theo thứ tự bit tăng dần: 64, 1024, 2048, 4096, 8192 (chỉ khối nào bật trong flag)."""
    if flag & BLOCK_PLAYER_LIST:
        put_player_list_block(r, list(players))
    if flag & BLOCK_NPC:
        if npc_raw is not None:
            r.put_bytes(npc_raw)             # blob GZIP lấy nguyên từ server chính (npc/<mapId>.bin)
        else:
            put_npc_block(r, list(npcs))
    if flag & BLOCK_MGROUP:
        put_group_block(r, list(groups))
    if flag & BLOCK_MONSTER:
        put_monster_block(r, list(monsters))
    if flag & BLOCK_MAPIMG:
        r.put_byte(len(map_images))
        for i in map_images:
            r.put_short(s16(i))
    return r


# ====================================================================== đọc / sửa khối NPC


class _In:
    def __init__(self, b): self.b, self.p = b, 0
    def byte(self): v = self.b[self.p]; self.p += 1; return v
    def short(self): v = struct.unpack(">h", self.b[self.p:self.p + 2])[0]; self.p += 2; return v
    def utf(self):
        n = struct.unpack(">H", self.b[self.p:self.p + 2])[0]; self.p += 2
        s = self.b[self.p:self.p + n].decode("utf-8", "replace"); self.p += n; return s


def _read_npc(r):
    n = dict(sign=r.byte(), id=r.byte(), missionGroupID=r.byte(), npcType=r.byte())
    n.update(icon1=r.short(), businessIcon=r.short(), name=r.utf(), welcome=r.utf(), talkDetail=r.utf(),
             status=r.byte(), dir=r.byte(), gx=r.byte(), gy=r.byte(), rangeX=r.byte(), rangeY=r.byte())
    if n["status"] & 8:
        n["missionData"] = (r.short(), r.byte(), r.short(), r.byte())
    t = n["npcType"]
    if t == 1:   n.update(battleID=r.short(), comeOutTime=r.byte())
    elif t == 2: n.update(topic=r.utf(), shopID=r.short())
    elif t in (3, 8): n.update(topic=r.utf(), jumpMapID=r.short(), jumpGx=r.byte(), jumpGy=r.byte())
    elif t == 5:
        n["jumpMenus"] = [(r.utf(), r.short(), r.byte(), r.byte(), r.short(), r.byte()) for _ in range(r.byte())]
        for key in ("battleMenus", "shopMenus", "teacherMenus"):
            n[key] = [(r.utf(), r.short(), r.short(), r.byte()) for _ in range(r.byte())]
    elif t == 7: n.update(topic=r.utf(), teacherId=r.short())
    elif t == 9: n.update(topic=r.utf())
    return n


def decode_npcs(raw):
    r = _In(raw)
    npcs = [_read_npc(r) for _ in range(r.byte())]
    if r.p != len(raw): raise ValueError("blob NPC còn dư byte")
    return npcs


def patch_npc_blob(gz, ids=None, only_battle=True):
    """gz: blob GZIP như server thật gửi. ids: tập id NPC cần cho luôn hiện (None = mọi NPC có điều kiện nhiệm vụ,
    nếu only_battle thì chỉ NPC đánh nhau npcType=1). Trả về (blob GZIP mới, danh sách id đã sửa)."""
    npcs = decode_npcs(gzip.decompress(gz))
    changed = []
    for n in npcs:
        if not (n["status"] & 8): continue
        if ids is not None and n["id"] not in ids: continue
        if ids is None and only_battle and n["npcType"] != 1: continue
        n["status"] = (n["status"] & ~8) | 1        # bỏ missionData + bật bit 1 (hiện): NPC 7 gốc status 138 = ẩn cho tới khi có điều kiện
        n.pop("missionData", None)
        changed.append(n["id"])
    if not changed: return gz, []
    return gzip.compress(npc_blob(npcs), mtime=0), changed


if __name__ == "__main__":
    raise SystemExit("Không chạy file này riêng. Chạy: python server_live.py <lệnh>   (xem README.md)")
