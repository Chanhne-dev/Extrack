# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
Logic gameplay: nhiệm vụ (nhận / trả / hủy, khối trạng thái, danh sách đang làm, thưởng) và đánh quái cục bộ (nhóm quái, kết quả 12502).
KHÔNG chạy riêng - được server_live.py gọi.
"""
import os
import re
import struct

from server_proto import Msg



# ---------------------------------------------------------------------------------------------
# Trả lời GẮN VỚI TIẾN ĐỘ. Cùng một yêu cầu (vd 14501 npc 1, 10518 "02 0457") cho trả lời KHÁC NHAU tùy
# bạn đã xong / đang làm nhiệm vụ nào. Mỗi trả lời được lưu cùng "tiến độ lúc bắt":
#     <type>_<npc>_<mission>__d<done>.a<active>.bin      vd 14501_1_0__d1111.a0.bin
#     (done / active = id nhiệm vụ nối bằng '+', 0 = không có)        d1111+1112.a1113
# Chọn trả lời khi chạy: đúng tiến độ -> cùng 'done' -> 'done' lớn nhất không vượt quá hiện tại.
# ---------------------------------------------------------------------------------------------
TOKEN = r"d(\d+(?:\+\d+)*)\.a(\d+(?:\+\d+)*)"
TAG_FILE_RE = re.compile(r"(\d+)_(-?\d+)_(-?\d+)__" + TOKEN + r"\.bin")


def make_token(done, active):
    j = lambda v: "+".join(str(i) for i in sorted(v)) or "0"
    return f"d{j(done)}.a{j(active)}"


def parse_token(done_s, active_s):
    f = lambda s: frozenset(int(x) for x in s.split("+") if int(x) != 0)
    return f(done_s), f(active_s)


def pick_by_state(cands, done, active):
    """cands = [(done_fs, active_fs, item)]. Trả item phù hợp nhất với tiến độ hiện tại, hoặc None."""
    done, active = frozenset(done), frozenset(active)
    for d, a, it in cands:                                   # 1) đúng tiến độ
        if d == done and a == active: return it
    same = [c for c in cands if c[0] == done]                # 2) cùng 'done', 'active' gần nhất
    if same: return min(same, key=lambda c: len(c[1] ^ active))[2]
    before = [c for c in cands if c[0] <= done]              # 3) tiến độ gần nhất không vượt quá hiện tại
    if before: return max(before, key=lambda c: (len(c[0]), -len(c[1] ^ active)))[2]
    return None


def replay_lookup(directory, type_, req_hex, done, active):
    """replay/<type>/<hex yêu cầu>__d..a...bin theo tiến độ; không có thì dùng <hex>.bin (mặc định). Trả đường dẫn."""
    d = os.path.join(directory, str(type_))
    if not os.path.isdir(d): return None
    cands = []
    for f in os.listdir(d):
        m = re.fullmatch(re.escape(req_hex) + r"__" + TOKEN + r"\.bin", f)
        if m: cands.append((*parse_token(m.group(1), m.group(2)), os.path.join(d, f)))
    p = pick_by_state(cands, done, active)
    if p: return p
    plain = os.path.join(d, req_hex + ".bin")
    return plain if os.path.isfile(plain) else None


# ---------------------------------------------------------------------------------------------
# Khối "trạng thái nhiệm vụ" (bit 4 của gói 2 -> player.missionStatus = msg.getBytes()).
# Client TỰ kiểm tra điều kiện nhận nhiệm vụ bằng khối này (Mission.checkPlayerMissionStatus). Server thật gửi 500 byte,
# mỗi nhiệm vụ 1 bit: byte = id >> 3, bit = id & 7 (bit thấp trước). Đã đối chiếu với 2 gói vào game thật:
# nhân vật đã xong 1111..1118 có byte 138 = 0x80, byte 139 = 0x7f; nhân vật mới toàn 0.
# Gửi khối rỗng thì client coi như chưa xong nhiệm vụ nào -> báo "chưa đạt điều kiện nhận".
# ---------------------------------------------------------------------------------------------
MISSION_STATUS_SIZE = 500


def status_bitmap(done, size=MISSION_STATUS_SIZE):
    arr = bytearray(size)
    for mid in done:
        if 0 <= mid < size * 8:
            arr[mid >> 3] |= 1 << (mid & 7)
    return bytes(arr)


def parse_mission_reward(payload):
    """Phân tích trả lời 14503 theo MsgHandler.processMissionReward + processUpLevelMsg. Trả dict hoặc None nếu không đọc được.
    Chỉ đọc phần ảnh hưởng chỉ số: tiền, kinh nghiệm, lên cấp. (Vật phẩm thưởng / thú cưng nằm phía sau, bỏ qua.)
    Khóa trả về: money1/2/3_cost, money2/3 (nhận), exp, gain_level, cur_exp, exp_max, gain_sp, gain_cp,
                 exp2, gain_level2, cur_exp2, exp_max2"""
    import struct
    try:
        if not payload or payload[0] != 0: return None
        pos = 2 + 2 * payload[1]                       # byte result, processMissionNPCStatus
        pos += 1                                       # bool isSetMissionState
        cost1, = struct.unpack(">h", payload[pos:pos + 2]); pos += 2
        cost2, cost3, money2, money3, exp = struct.unpack(">iiiii", payload[pos:pos + 20]); pos += 20
        r = dict(money1_cost=cost1, money2_cost=cost2, money3_cost=cost3, money2=money2, money3=money3, exp=exp)
        r["gain_level"] = payload[pos]; pos += 1
        if r["gain_level"] > 0:
            r["cur_exp"], r["exp_max"] = struct.unpack(">ii", payload[pos:pos + 8]); pos += 8
            r["gain_sp"], = struct.unpack(">h", payload[pos:pos + 2]); pos += 2
            r["gain_cp"] = payload[pos]; pos += 1
        r["exp2"], = struct.unpack(">i", payload[pos:pos + 4]); pos += 4
        r["gain_level2"] = payload[pos]; pos += 1
        if r["gain_level2"] > 0:
            r["cur_exp2"], r["exp_max2"] = struct.unpack(">ii", payload[pos:pos + 8]); pos += 8
        return r
    except Exception:
        return None


def load_mission_defs(directory):
    """Thư viện định nghĩa nhiệm vụ: missionId -> blob Mission (dữ liệu để client dựng đối tượng Mission).
    Lấy từ các trả lời 14501 đã bắt (mission/14501_*.bin). Trả lời 14501 = byte n + n * bytes(blob) + 2 byte đuôi, mỗi blob bắt
    đầu bằng short missionId; blob của cùng một nhiệm vụ giống hệt nhau giữa các lần bắt (đã đối chiếu 1119..1121 ở 2 capture).
    Gói vào game (bit 8) cũng là byte n + n * bytes(Mission.fromBytes) nên dùng lại đúng các blob này để khôi phục danh sách
    nhiệm vụ đang làm cho client. (Chưa kiểm chứng: blob trong danh sách vào game có thể mang thêm tiến độ.)"""
    import struct
    defs = {}
    if not os.path.isdir(directory): return defs
    for f in sorted(os.listdir(directory)):
        if not (f.startswith("14501_") and f.endswith(".bin")): continue
        try:
            p = open(os.path.join(directory, f), "rb").read()
            pos = 1
            for _ in range(p[0]):
                ln = int.from_bytes(p[pos:pos + 3], "big"); blob = p[pos + 3:pos + 3 + ln]; pos += 3 + ln
                if pos > len(p) or len(blob) != ln: raise ValueError("blob vượt quá gói")
                defs.setdefault(struct.unpack(">h", blob[:2])[0], blob)
        except Exception as e:
            print(f"   [!] không đọc được nhiệm vụ trong {f}: {e}")
    return defs


def put_mission_list(r, active_ids, defs):
    """Ghi khối bit 8: byte n + n * bytes(blob). Nhiệm vụ không có định nghĩa thì bỏ qua (trả về danh sách bị thiếu)."""
    have = [m for m in sorted(active_ids) if m in defs][:10]      # client giữ tối đa 10 nhiệm vụ (new Mission[10])
    r.put_byte(len(have))
    for m in have: r.put_bytes(defs[m])
    return [m for m in sorted(active_ids) if m not in defs]


class MissionStore:
    def __init__(self, directory):
        self.dir = directory
        self.on_change = None             # callback(mission_id, 'active'|'done'|None): server dùng để ghi DB
        self.replies = {}                 # (type, npc, mission) -> [payload, ...] theo thứ tự bắt được
        self.active, self.done = set(), set()
        self.seen = {}                    # (type, npc, mission) -> số lần đã phát (để duyệt tuần tự)
        self.tagged = {}                  # (type, npc, mission) -> [(done_fs, active_fs, payload)]  theo tiến độ
        if os.path.isdir(directory):
            for f in sorted(os.listdir(directory)):
                tg = TAG_FILE_RE.fullmatch(f)
                if tg:
                    k = (int(tg.group(1)), int(tg.group(2)), int(tg.group(3)))
                    d, a = parse_token(tg.group(4), tg.group(5))
                    self.tagged.setdefault(k, []).append((d, a, open(os.path.join(directory, f), "rb").read()))
                    continue
                m = re.fullmatch(r"(\d+)_(-?\d+)_(-?\d+)_(\d+)\.bin", f)
                if m:
                    t, npc, mis, seq = map(int, m.groups())
                    self.replies.setdefault((t, npc, mis), []).append((seq, open(os.path.join(directory, f), "rb").read()))
            for k in self.replies:
                self.replies[k] = [p for _, p in sorted(self.replies[k])]
        print(f"   [nhiệm vụ] {sum(len(v) for v in self.replies.values())} trả lời tuần tự (cũ) + "
              f"{sum(len(v) for v in self.tagged.values())} trả lời theo tiến độ trong {directory}")

    def reset(self):
        self.active.clear(); self.done.clear(); self.seen.clear()

    def clone(self):
        """Bản dùng cho MỘT kết nối: chia sẻ dữ liệu trả lời (chỉ đọc), nhưng có tiến độ nhiệm vụ riêng."""
        import copy
        c = copy.copy(self)
        c.active, c.done, c.seen, c.on_change = set(), set(), {}, None
        return c

    def load_state(self, done, active):
        """Nạp tiến độ đã lưu (từ DB) khi nhân vật vào game."""
        self.done, self.active, self.seen = set(done), set(active), {}

    def _changed(self, mid, state):
        if self.on_change:
            try: self.on_change(mid, state)
            except Exception as e: print(f"   [!] không lưu được tiến độ nhiệm vụ {mid}: {e}")

    def _get(self, key):
        tg = pick_by_state(self.tagged.get(key, []), self.done, self.active)   # ưu tiên trả lời theo tiến độ
        if tg is not None: return tg
        lst = self.replies.get(key)
        if not lst: return None
        i = min(self.seen.get(key, 0), len(lst) - 1)
        self.seen[key] = self.seen.get(key, 0) + 1
        return lst[i]

    @staticmethod
    def _error(type_, text, neg=False):
        return Msg(type_).put_byte(-1 if neg else 1).put_string(text)      # client: alertMessage(getString())

    # ---- 14501
    def on_get_data(self, m):
        npc = m.get_short()
        data = self._get((14501, npc, 0))
        print(f"   NHIỆM VỤ 14501 npc={npc} -> {'có' if data else 'KHÔNG có'} dữ liệu")
        if data is None:
            return Msg(14501).put_byte(0)       # result 0 + không có gì: đúng kiểu NPC không có nhiệm vụ (npc 22 trong capture)
        return Msg(14501, data)

    # ---- 14502
    def on_accept(self, m):
        npc, mid = m.get_short(), m.get_short()
        if mid in self.active or mid in self.done:
            return self._error(14502, "Nhiệm vụ đã nhận hoặc đã hoàn thành")
        data = self._get((14502, npc, mid))
        print(f"   NHIỆM VỤ 14502 npc={npc} nhiệm vụ={mid} -> {'OK' if data else 'KHÔNG có dữ liệu'}")
        if data is None:
            return self._error(14502, "Nhiệm vụ chưa có dữ liệu trên server")
        self.active.add(mid); self._changed(mid, "active")
        return Msg(14502, data)

    # ---- 14503
    def on_deliver(self, m):
        npc, mid, item = m.get_short(), m.get_short(), m.get_int()
        has_accept = any(t == 14502 and k_m == mid for (t, _n, k_m) in list(self.replies) + list(self.tagged))
        if mid in self.done:
            return self._error(14503, "Nhiệm vụ đã hoàn thành")
        if has_accept and mid not in self.active:   # nhiệm vụ không có bước "nhận" (vd 1112) được nhận tự động
            return self._error(14503, "Bạn chưa nhận nhiệm vụ này")
        data = self._get((14503, npc, mid))
        print(f"   NHIỆM VỤ 14503 npc={npc} nhiệm vụ={mid} vật phẩm={item} -> {'OK' if data else 'KHÔNG có dữ liệu'}")
        if data is None:
            return self._error(14503, "Nhiệm vụ chưa có phần thưởng trên server")
        self.active.discard(mid); self.done.add(mid); self._changed(mid, "done")
        return Msg(14503, data)

    # ---- 14504 (định dạng trả lời ngoài byte 0 + NPCStatus chưa kiểm chứng; không có mẫu trong capture)
    def on_abandon(self, m):
        mid = m.get_short()
        if mid not in self.active:
            return self._error(14504, "Bạn không có nhiệm vụ này")
        self.active.discard(mid); self._changed(mid, None)
        self.seen = {k: v for k, v in self.seen.items() if not (k[2] == mid)}
        return Msg(14504).put_byte(0).put_byte(0)


# ====================================================================== đánh quái


def group_id_of_request(req):
    """12502 (27 byte): 4 int, short, short groupId."""
    if len(req) < 20: return None
    return struct.unpack(">H", req[18:20])[0]


def parse_battle_reward(payload):
    """Đọc phần ảnh hưởng chỉ số của trả lời 12502. Trả dict cùng khóa với server_game.parse_mission_reward (dùng được cho
    DB.apply_reward) hoặc None (lỗi / không phải thắng có thưởng)."""
    try:
        if not payload or payload[0] != 2: return None
        pos = 1
        money, exp = struct.unpack(">ii", payload[pos:pos + 8]); pos += 8
        r = dict(money1_cost=0, money2_cost=0, money3_cost=0, money2=0, money3=money, exp=exp)
        r["gain_level"] = payload[pos]; pos += 1
        if r["gain_level"] > 0:
            r["cur_exp"], r["exp_max"] = struct.unpack(">ii", payload[pos:pos + 8]); pos += 8
            r["gain_sp"], = struct.unpack(">h", payload[pos:pos + 2]); pos += 2
            r["gain_cp"] = payload[pos]; pos += 1
        r["exp2"], = struct.unpack(">i", payload[pos:pos + 4]); pos += 4
        r["gain_level2"] = payload[pos]; pos += 1
        if r["gain_level2"] > 0:
            r["cur_exp2"], r["exp_max2"] = struct.unpack(">ii", payload[pos:pos + 8]); pos += 8
        pos += 2                                            # bool túi đầy, bool có thú cưng (thú cưng chưa hỗ trợ)
        k = payload[pos]; pos += 1
        r["kills"] = [(struct.unpack(">h", payload[pos + 3 * i:pos + 3 * i + 2])[0], payload[pos + 3 * i + 2]) for i in range(k)]
        return r
    except Exception:
        return None


def split_world_blocks(payload):
    """Từ 1 trả lời 10503 thật, tách khối nhóm quái + quái (+AI) thành 1 đoạn thô. Trả (mapId, bytes) hoặc None.
    Cấu trúc: header, [khối người chơi 64: bỏ qua nếu có], NPC (bit 1024), NHÓM QUÁI (bit 2048), QUÁI+AI (bit 4096), ảnh map (bit 8192)
    kết thúc bằng 'byte n + n short' (n nhỏ: server thật chỉ báo ảnh còn thiếu)."""
    try:
        mid = struct.unpack(">i", payload[1:5])[0]; off = 5
        if 30000 <= mid <= 31999: off += 2
        flag = struct.unpack(">i", payload[off + 2:off + 6])[0]; pos = off + 6
        if flag & 64 or not (flag & 2048 and flag & 4096): return None
        if flag & 1024: pos += 3 + int.from_bytes(payload[pos:pos + 3], "big")
        start = pos
        for k in range(0, 40):                              # k nhỏ nhất sao cho byte tại len-1-2k bằng k
            if len(payload) - 1 - 2 * k >= start and payload[len(payload) - 1 - 2 * k] == k:
                return mid, payload[start:len(payload) - 1 - 2 * k]
    except Exception:
        pass
    return None


def parse_groups(block):
    """Đọc khối nhóm quái ở đầu đoạn thô -> {groupId: [idQuái...]} và độ dài khối."""
    groups, pos = {}, 1
    for _ in range(block[0]):
        gid, _t, _nxt, fl = struct.unpack(">hbhb", block[pos:pos + 6]); pos += 6
        need = 20 if fl & 1 else 10
        mons = struct.unpack(">%dh" % need, block[pos:pos + 2 * need]); pos += 2 * need
        if fl & 2: pos += 8
        groups[gid & 0xFFFF] = [m for m in mons if m]
    return groups, pos


class BattleStore:
    """Dữ liệu trận đánh đã bắt: <dir>/world/<mapId>.bin và <dir>/battle/<groupId>.bin (trả lời 12502 nguyên xi)."""
    def __init__(self, directory):
        self.dir = directory
        self.world, self.replies = {}, {}
        w = os.path.join(directory, "world")
        if os.path.isdir(w):
            for f in os.listdir(w):
                if f.endswith(".bin") and f[:-4].isdigit():
                    self.world[int(f[:-4])] = open(os.path.join(w, f), "rb").read()
        b = os.path.join(directory, "battle")
        if os.path.isdir(b):
            for f in os.listdir(b):
                if f.endswith(".bin") and f[:-4].isdigit():
                    self.replies[int(f[:-4])] = open(os.path.join(b, f), "rb").read()
        print(f"   [trận đánh] {len(self.world)} map có nhóm quái, {len(self.replies)} nhóm có kết quả: {sorted(self.replies)}")


# ====================================================================== 3) TÚI ĐỒ + KỸ NĂNG (khối bit 16 và 32 của gói vào game)
def _rd_str(b, p):
    n = int.from_bytes(b[p:p + 3], "big")
    return b[p + 3:p + 3 + 2 * n].decode("utf-16-be", "replace"), p + 3 + 2 * n


def _skip_skill(b, p):
    """Skill.fromBaseBytes + byte addLevel của người chơi. Trả vị trí sau kỹ năng."""
    p += 2 + 1                                   # short id, byte level
    _, p = _rd_str(b, p)                         # tên
    t = b[p]; p += 1                             # loại
    _, p = _rd_str(b, p)                         # mô tả
    p += 1 + 3 * 3                               # skillWeapon, 3 x (byte power, short powerValue)
    if t != 1:
        p += 4 + 4 + (1 + 2 + 2 + 1 + 3)         # atkType/area/round/atk_time, useMP+useHP, anime1-3/position/statusBit1-3
    return p + 1 + 1                             # isLearnByBook, addLevel


def parse_skill_block(b, p, end):
    """Khối kỹ năng: short n + n kỹ năng. Trả vị trí cuối nếu khối kết thúc ĐÚNG tại end, ngược lại None."""
    try:
        n = struct.unpack(">h", b[p:p + 2])[0]; p += 2
        if not 0 <= n <= 300: return None
        for _ in range(n):
            p = _skip_skill(b, p)
            if p > end: return None
        return p if p == end else None
    except Exception:
        return None


def split_inventory(enter_payload):
    """Từ gói vào game thật (type 2): tách (bag, skills). Mỗi khối là bytes nguyên xi, gồm cả short số lượng ở đầu.
    Túi đồ: short n + n * Item.fromBytes (chưa có lớp Item nên chỉ giữ nguyên khối). Ranh giới túi / kỹ năng tìm bằng cách thử các
    vị trí sao cho khối kỹ năng (định dạng đã biết) kết thúc đúng ở đầu khối bản đồ. Trả None nếu không tách được."""
    pl = enter_payload
    i = pl.find(b"\x00\x01\xf4", 100, 700)                  # khối trạng thái nhiệm vụ 500 byte
    g = pl.find(b"\x1f\x8b\x08", i + 503) if i >= 0 else -1
    if i < 0 or g < 3: return None
    end = g - 3                                              # khối bản đồ bắt đầu bằng 3 byte độ dài rồi GZIP
    pos = i + 503
    try:
        for _ in range(pl[pos]):                             # danh sách nhiệm vụ đang làm
            pos += 1
            pos += 3 + int.from_bytes(pl[pos:pos + 3], "big")
        pos += 1
    except Exception:
        return None
    for q in range(pos + 2, end - 1):
        if parse_skill_block(pl, q, end) is not None:
            return pl[pos:q], pl[q:end]
    return None


def load_starter_inventory(asset_dir):
    """Bộ đồ ban đầu của nhân vật mới (bắt từ gói vào game của nhân vật mới): data/server/player/bag.bin, skills.bin."""
    out = []
    for name, default in (("bag.bin", b"\x00\x00"), ("skills.bin", b"\x00\x00")):
        p = os.path.join(asset_dir, "player", name)
        out.append(open(p, "rb").read() if os.path.isfile(p) else default)
    return tuple(out)


if __name__ == "__main__":
    raise SystemExit("Không chạy file này riêng. Chạy: python server_live.py <lệnh>   (xem README.md)")
