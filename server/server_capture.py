# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
server_capture.py - MODULE CON (không chạy riêng; chạy qua: python server_live.py live | dump).
Bắt gói TCP (tshark / file pcapng / Wireshark đang ghi / stdin), ghép luồng, tách khung gói PVTK, tự nhận server game,
rồi áp dụng dữ liệu vào data/server (map, npc, ảnh, sprite, ani, nhiệm vụ, nhóm quái, trận đánh, phát lại) và chạm file .reload
để server local nạp nóng. Cũng có dump toàn bộ gói ra thư mục và báo cáo cuối.
"""
if __name__ == "__main__":
    raise SystemExit("File này là module con, không chạy riêng. Chạy: python server_live.py <lệnh>   (xem README.md)")

import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque

from server_game import (split_world_blocks, parse_groups, group_id_of_request, parse_battle_reward, make_token, split_inventory)

DEFAULT_SERVER_IPS = ()                              # để trống: TỰ NHẬN server từ gói đầu của kết nối (type 5000 hoặc 1)
FIRST_TYPES = (5000, 1)                              # gói đầu tiên client gửi: kiểm tra phiên bản (đăng nhập) / vào server game
MISSION_TYPES = (14501, 14502, 14503, 14504)
PLAIN_REPLAY = re.compile(r"replay/\d+/[0-9a-f]+(_[0-9a-f]{16})?\.bin|replay/\d+/empty\.bin")


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# ====================================================================== tách dữ liệu trong gói
def gzip_blobs(payload):
    """Tìm các put_bytes chứa GZIP: 3B độ dài đứng ngay trước magic 1f 8b 08."""
    i = 3
    while True:
        i = payload.find(b"\x1f\x8b\x08", i)
        if i < 0:
            return
        length = int.from_bytes(payload[i - 3:i], "big")
        raw = payload[i:i + length]
        if 18 < length <= len(payload) - i:
            try:
                yield i, raw, gzip.decompress(raw)
            except Exception:
                pass
        i += 1


def classify(dec):
    """Bản đồ bắt đầu bằng writeUTF(tên) (2B độ dài < 64); blob NPC bắt đầu bằng byte số lượng >= 1."""
    if len(dec) < 6:
        return "other"
    n = struct.unpack(">H", dec[:2])[0]
    if n < 64 and len(dec) > 4 + n:
        try:
            dec[2:2 + n].decode("utf-8")
            if dec[2 + n] > 0 and dec[3 + n] > 0:
                return "map"
        except Exception:
            pass
    return "npc" if dec[0] >= 1 else "other"


def map_id_of(typ, payload):
    off = 32 if typ == 2 else 1
    if len(payload) >= off + 4:
        return struct.unpack(">i", payload[off:off + 4])[0]
    return None


def read_str(b, pos):
    n = int.from_bytes(b[pos:pos + 3], "big")
    return b[pos + 3:pos + 3 + 2 * n].decode("utf-16-be", "replace"), pos + 3 + 2 * n


def header_of(typ, payload, blob_end):
    """Đầu của processDataBlockFlagMsg: mapId, [orgMapID nếu map sao chép 30000..31999], gx, gy, flag;
    sau blob bản đồ: tên map, lời nhắc nhảy map, thời tiết."""
    off = 32 if typ == 2 else 1
    h = {}
    try:
        mid = struct.unpack(">i", payload[off:off + 4])[0]
        p = off + 4
        h["mapId"] = mid
        if 30000 <= mid <= 31999:
            h["orgMapID"] = struct.unpack(">h", payload[p:p + 2])[0]; p += 2
        h["gx"], h["gy"] = payload[p], payload[p + 1]
        h["flag"] = struct.unpack(">i", payload[p + 2:p + 6])[0]
        h["name"], q = read_str(payload, blob_end)
        h["tip"], q = read_str(payload, q)
        h["weather"] = payload[q]
    except Exception:
        pass
    return h


def parse_images(payload):
    """Phản hồi 10536: short n, n * (int name, bytes data). Trả None nếu không khớp (đó là gói yêu cầu)."""
    try:
        n = struct.unpack(">h", payload[:2])[0]
        pos, out = 2, []
        for _ in range(n):
            name = struct.unpack(">i", payload[pos:pos + 4])[0] & 0xFFFF
            ln = int.from_bytes(payload[pos + 4:pos + 7], "big")
            data = payload[pos + 7:pos + 7 + ln]
            if len(data) != ln:
                return None
            out.append((name, data)); pos += 7 + ln
        return out if pos == len(payload) and n > 0 else None
    except Exception:
        return None


def parse_res_reply(payload):
    """10534 phản hồi: bool có tài nguyên; nếu có: short n, n * (string tên file, bytes dữ liệu)."""
    if payload == b"\x00":
        return []
    if len(payload) < 3 or payload[0] != 1:
        return None
    try:
        n = struct.unpack(">h", payload[1:3])[0]
        pos, out = 3, []
        for _ in range(n):
            name, pos = read_str(payload, pos)
            ln = int.from_bytes(payload[pos:pos + 3], "big")
            data = payload[pos + 3:pos + 3 + ln]
            if len(data) != ln:
                return None
            out.append((name, data)); pos += 3 + ln
        return out if n > 0 and pos == len(payload) else None
    except Exception:
        return None


# ====================================================================== đọc luồng pcap / pcapng
class PacketStream:
    """Đọc pcapng/pcap tăng dần từ 1 luồng nhị phân (ống tshark, stdin, hoặc file đang được ghi)."""

    def __init__(self, f, follow=False, stop=None):
        self.f, self.follow, self.stop = f, follow, stop or (lambda: False)

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.f.read(n - len(buf))
            if not chunk:
                if not self.follow or self.stop(): return None
                time.sleep(0.2); continue
            buf += chunk
        return buf

    def packets(self):
        head = self._read(12)
        if head is None: return
        if head[:4] == b"\x0a\x0d\x0d\x0a":                       # pcapng
            e = "<" if head[8:12] == b"\x4d\x3c\x2b\x1a" else ">"
            blen = struct.unpack(e + "I", head[4:8])[0]
            if self._read(blen - 12) is None: return
            links = []
            while True:
                h = self._read(8)
                if h is None: return
                btype, blen = struct.unpack(e + "II", h)
                body = self._read(blen - 8) if blen > 8 else b""
                if body is None: return
                if btype == 0x0A0D0D0A:
                    e = "<" if body[:4] == b"\x4d\x3c\x2b\x1a" else ">"; links = []
                elif btype == 1:
                    links.append(struct.unpack(e + "H", body[:2])[0])
                elif btype == 6:
                    iface, _, _, cap, _ = struct.unpack(e + "IIIII", body[:20])
                    yield (links[iface] if iface < len(links) else 1), body[20:20 + cap]
                elif btype == 3:
                    yield (links[0] if links else 1), body[4:-4]
        else:                                                      # pcap cổ điển
            rest = self._read(12)
            if rest is None: return
            gh = head + rest
            e = "<" if gh[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
            link = struct.unpack(e + "I", gh[20:24])[0]
            while True:
                h = self._read(16)
                if h is None: return
                incl = struct.unpack(e + "IIII", h)[2]
                data = self._read(incl)
                if data is None: return
                yield link, data


def parse_tcp(linktype, pkt):
    """-> (src, sport, dst, dport, seq, flags, payload) hoặc None (chỉ IPv4/TCP)."""
    try:
        if linktype == 1:
            et = struct.unpack(">H", pkt[12:14])[0]; off = 14
            if et == 0x8100: et = struct.unpack(">H", pkt[16:18])[0]; off = 18
            if et != 0x0800: return None
            ip = pkt[off:]
        elif linktype == 113:
            if struct.unpack(">H", pkt[14:16])[0] != 0x0800: return None
            ip = pkt[16:]
        elif linktype == 276:
            ip = pkt[20:]
        elif linktype == 0:
            ip = pkt[4:]
        elif linktype in (101, 12, 228):
            ip = pkt
        else:
            return None
        if ip[0] >> 4 != 4 or ip[9] != 6: return None
        ihl = (ip[0] & 15) * 4
        tcp = ip[ihl:struct.unpack(">H", ip[2:4])[0]]
        sport, dport, seq = struct.unpack(">HHI", tcp[:8])
        flags = tcp[13]
        return ip[12:16], sport, ip[16:20], dport, seq, flags, bytes(tcp[(tcp[12] >> 4) * 4:])
    except Exception:
        return None


def ipstr(b): return ".".join(str(x) for x in b)


class Flow:
    """1 chiều của 1 kết nối TCP: ghép lại theo thứ tự rồi tách khung [2B tổng][2B type][payload]."""
    MAX_OOO = 2_000_000

    def __init__(self, assume_aligned=False):
        self.assume = assume_aligned                       # luồng bắt giữa chừng: coi gói đầu tiên là đầu 1 khung (dùng cho file pcapng)
        self.next, self.ooo, self.buf, self.dead, self.ooo_bytes = None, {}, bytearray(), False, 0

    def feed(self, seq, flags, payload):
        out = []
        if flags & 0x02:                                   # SYN: đầu luồng chuẩn
            self.next, self.ooo, self.buf, self.dead, self.ooo_bytes = (seq + 1) & 0xFFFFFFFF, {}, bytearray(), False, 0
        if not payload or self.dead: return out
        if self.next is None:
            if not self.assume: return out                 # bắt giữa chừng: bỏ qua
            self.next = seq
        diff = ((seq - self.next + 2**31) & 0xFFFFFFFF) - 2**31
        if diff > 0:
            if seq not in self.ooo:
                self.ooo[seq] = payload; self.ooo_bytes += len(payload)
            if self.ooo_bytes > self.MAX_OOO: self.dead = True
            return out
        if diff < 0:
            payload = payload[-diff:]
            if not payload: return out
        self.buf += payload; self.next = (self.next + len(payload)) & 0xFFFFFFFF
        while self.next in self.ooo:                       # nối các đoạn đến sớm
            p = self.ooo.pop(self.next); self.ooo_bytes -= len(p)
            self.buf += p; self.next = (self.next + len(p)) & 0xFFFFFFFF
        while len(self.buf) >= 4:
            total, typ = struct.unpack(">HH", bytes(self.buf[:4]))
            if total < 4: self.dead = True; break
            if len(self.buf) < total: break
            out.append((typ, bytes(self.buf[4:total]))); del self.buf[:total]
        return out


# ====================================================================== áp dụng dữ liệu vào ASSET_DIR
def req_name(req, limit=80):                               # giống server_live.py
    hx = req.hex() or "empty"
    return hx if len(hx) <= limit else hx[:limit] + "_" + hashlib.sha1(req).hexdigest()[:16]


def _h(b): return struct.unpack(">h", b)[0]


def mission_key(t, req):
    try:
        if t == 14501: return _h(req[:2]), 0
        if t in (14502, 14503): return _h(req[:2]), _h(req[2:4])
        if t == 14504: return 0, _h(req[:2])
    except Exception:
        pass
    return None


def ids_key(v): return "-".join(str(i) for i in sorted(v))


def server_handlers(server_py):
    """Các type mà server local đã có handler riêng (không cần phát lại)."""
    if not server_py or not os.path.isfile(server_py): return set()
    src = open(server_py, encoding="utf-8").read()
    m = re.search(r"HANDLERS\s*=\s*\{(.*?)\n\}\s*\n", src, re.S) or re.search(r"HANDLERS\s*=\s*\{(.*?)\}\s*\n", src, re.S)
    return {int(x) for x in re.findall(r"\b(\d{1,5})\s*:", m.group(1))} if m else set()


class Applier:
    def __init__(self, asset_dir, handled, dry=False, done0=(), active0=(), overwrite=False):
        self.dir, self.handled, self.dry, self.overwrite = asset_dir, handled, dry, overwrite
        self.done, self.active = set(done0), set(active0)
        self.pending = defaultdict(deque)                   # (kết nối, type) -> các yêu cầu đang chờ trả lời
        self.new_files, self.conflicts, self.changed = [], [], False
        self.c2s, self.s2c, self.pushes = defaultdict(int), defaultdict(int), defaultdict(int)   # thống kê loại gói
        self.timeline = []                                  # diễn biến tiến độ nhiệm vụ

    @staticmethod
    def _content(rel, data):
        """Nội dung 'thật' để so sánh: file chứa khối GZIP so sánh theo dữ liệu đã giải nén, vì server khác nhau có thể nén khác nhau
        (cùng nội dung nhưng khác byte)."""
        import gzip
        try:
            if rel.startswith("sprite/"):                       # bool isMini + bytes(GZIP)
                return gzip.decompress(data[4:4 + int.from_bytes(data[1:4], "big")])
            if rel.endswith(".m") or rel.startswith("npc/"):    # GZIP nguyên khối
                return gzip.decompress(data)
        except Exception:
            pass
        return data

    # ---- ghi file: chỉ thêm mới; khác nội dung -> ghi cạnh .new (hoặc --overwrite: thay luôn, giữ bản cũ thành .old)
    def write(self, rel, data):
        path = os.path.join(self.dir, rel)
        if os.path.exists(path):
            old = open(path, "rb").read()
            if old == data or self._content(rel, old) == self._content(rel, data): return False
            if PLAIN_REPLAY.fullmatch(rel): return False    # bản trả lời mặc định (không theo tiến độ) đã có: giữ nguyên
            if self.overwrite:
                self.conflicts.append(rel)
                print(f"   [thay] {rel}: nội dung khác -> ghi đè bằng dữ liệu mới (bản cũ giữ thành {os.path.basename(path)}.old)")
                if not self.dry:
                    if not os.path.exists(path + ".old"): shutil.copyfile(path, path + ".old")
                    open(path, "wb").write(data)
                self.changed = True
                return True
            alt = path + ".new"
            if os.path.exists(alt) and open(alt, "rb").read() == data: return False
            self.conflicts.append(rel)
            print(f"   [khác] {rel} đã có nhưng nội dung khác -> ghi cạnh thành {os.path.basename(alt)}")
            path = alt
        else:
            self.new_files.append(rel)
            print(f"   [mới] {rel} ({len(data)}B)")
        if not self.dry:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "wb").write(data)
        self.changed = True
        return True

    def report(self):
        """Báo cáo cuối: tiến độ, giao thức, dữ liệu mới / khác so với data/server, việc cần làm."""
        print("\n=== A. DIỄN BIẾN TIẾN ĐỘ NHIỆM VỤ (suy ra từ gói) ===")
        for what, d, a in self.timeline: print(f"  {what} -> xong={d} đang làm={a}")
        if not self.timeline: print("  (không có gói nhận / trả / hủy nhiệm vụ thành công)")
        print("\n=== B. GIAO THỨC ===")
        no_reply = sorted(t for t in self.c2s if t not in self.s2c)
        print("Không cần trả lời (server thật cũng im lặng):", ", ".join(f"{t} (x{self.c2s[t]})" for t in no_reply) or "-")
        if self.pushes: print("Server tự đẩy xuống (không ai hỏi):", ", ".join(f"{t} (x{c})" for t, c in sorted(self.pushes.items())))
        unhandled = sorted(t for t in self.s2c if t not in self.handled and t in self.c2s and t not in MISSION_TYPES)
        print("Loại gói có hỏi-đáp nhưng server local chưa có handler riêng (dùng phát lại):", ", ".join(map(str, unhandled)) or "-")
        print("\n=== C. DỮ LIỆU SO VỚI " + self.dir + " ===")
        for rel in self.new_files: print(f"  [MỚI] {rel}")
        for rel in self.conflicts: print(f"  [KHÁC] {rel}")
        print(f"  tổng: mới={len(self.new_files)}, khác nội dung={len(self.conflicts)}")
        print("\n=== D. VIỆC CẦN LÀM ===")
        if self.dry and self.new_files: print(f"  - {len(self.new_files)} mục mới: chạy lại không có --dry để ghi.")
        if self.conflicts and not self.overwrite: print(f"  - {len(self.conflicts)} file cùng tên nhưng khác nội dung đã ghi cạnh .new: so sánh rồi đổi tên, hoặc chạy lại với --overwrite.")
        if not (self.new_files or self.conflicts): print("  - không có gì mới trong lần bắt này")

    def touch_reload(self):
        if self.changed and not self.dry:
            try: open(os.path.join(self.dir, ".reload"), "w").write(str(time.time_ns()))
            except OSError as e: print(f"   [!] không ghi được .reload: {e}")
        self.changed = False

    # ---- nhận 1 khung
    def on_frame(self, conn, direction, typ, payload):
        (self.c2s if direction == "C2S" else self.s2c)[typ] += 1
        if direction == "C2S":
            self.pending[(conn, typ)].append((payload, make_token(self.done, self.active), frozenset(self.done), frozenset(self.active)))
            return
        q = self.pending.get((conn, typ))
        req, tok = (None, None)
        if q:
            req, tok, _dn, _ac = q.popleft()
        else:
            self.pushes[typ] += 1                           # server tự đẩy xuống (không ai hỏi)
        try:
            self.on_reply(typ, req, tok, payload)
        except Exception as e:
            print(f"   [!] lỗi xử lý gói {typ}: {e}")

    def on_reply(self, typ, req, tok, pl):
        if typ in (2, 10503):
            self.blobs(typ, pl)
            if typ == 10503:
                r = split_world_blocks(pl)
                if r:
                    self.write(f"world/{r[0]}.bin", r[1])
            else:
                self.sync_progress(pl)
                self.starter_kit(pl)
        elif typ == 10506 and len(pl) > 12:
            self.map_change(pl)
        elif typ == 10536:
            for name, data in (parse_images(pl) or []):
                self.write(f"mapimg/{name}.bin", data)
        elif typ == 10535:
            if len(pl) > 1 and len(pl) == 1 + 4 * pl[0]:
                ids = list(struct.unpack(">%di" % pl[0], pl[1:]))
                self.merge_ani_ids(ids, struct.unpack(">i", req[:4])[0] if req and len(req) >= 4 else 0)
        elif typ == 10534 and req and len(req) == 8:
            rid = struct.unpack(">ii", req)[1]
            for name, data in (parse_res_reply(pl) or []):
                self.write(f"anires/{rid}/{os.path.basename(name.replace(chr(92), '/')) or 'unnamed'}", data)
        elif typ == 10520 and req:
            try:
                c = req[0]; ids = struct.unpack(">%dH" % c, req[1:1 + 2 * c])
                k = req[1 + 2 * c]; skip = struct.unpack(">%dH" % k, req[2 + 2 * c:2 + 2 * c + 2 * k])
                self.write(f"sprite/{ids_key(ids)}__{ids_key(skip)}.bin", pl)
            except Exception:
                pass
        elif typ == 12502 and req:
            gid = group_id_of_request(req)
            if gid is not None:
                self.write(f"battle/{gid}.bin", pl)
                rw = parse_battle_reward(pl)
                if rw: print(f"   [trận đánh] nhóm {gid}: thưởng {rw['exp']} kinh nghiệm, giết {rw['kills']}")
        elif typ in MISSION_TYPES and req is not None:
            self.mission(typ, req, tok, pl)
        elif req is not None and typ not in self.handled and tok:
            hx = req_name(req)
            self.write(f"replay/{typ}/{hx}.bin", pl)
            self.write(f"replay/{typ}/{hx}__{tok}.bin", pl)

    def blobs(self, typ, pl):
        for pos, raw, dec in gzip_blobs(pl):
            kind, mid = classify(dec), map_id_of(typ, pl)
            if kind == "map" and mid is not None:
                self.write(f"map/{mid}.m", raw)
                meta = header_of(typ, pl, pos + len(raw))
                self.write(f"map/{mid}.json", json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
            elif kind == "npc" and mid is not None:
                self.write(f"npc/{mid}.bin", raw)

    def map_change(self, pl):
        mid = struct.unpack(">i", pl[1:5])[0]
        for p, raw, dec in gzip_blobs(pl):
            self.write(f"map/{mid}.m", raw)
            meta = dict(mapId=mid, source="10506")
            if 30000 <= mid <= 31999:
                meta["orgMapID"] = struct.unpack(">h", pl[5:7])[0]; meta["gx"], meta["gy"] = pl[7], pl[8]
            else:
                meta["gx"], meta["gy"] = pl[5], pl[6]
            try:
                name, q = read_str(pl, p + len(raw)); tip, q = read_str(pl, q)
                meta.update(name=name, tip=tip, weather=pl[q])
            except Exception:
                pass
            self.write(f"map/{mid}.json", json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
            break

    def merge_ani_ids(self, ids, client_version):
        path = os.path.join(self.dir, "anires", "ids.json")
        old = []
        if os.path.isfile(path):
            try: old = json.load(open(path, encoding="utf-8")).get("ids", [])
            except Exception: pass
        union = list(old) + [i for i in ids if i not in old]
        if union != old:
            print(f"   [mới] anires/ids.json (+{len(union) - len(old)} id)")
            if not self.dry:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                json.dump(dict(clientVersion=client_version, ids=union), open(path, "w", encoding="utf-8"))
            self.changed = True

    # ---- nhiệm vụ
    def mission(self, typ, req, tok, pl):
        mk = mission_key(typ, req)
        if not mk: return
        npc, mid = mk
        self.write(f"mission/{typ}_{npc}_{mid}__{tok}.bin", pl)
        ok = bool(pl) and pl[0] == 0
        if ok and typ == 14502: self.active.add(mid); self.report_progress(f"nhận nhiệm vụ {mid}")
        elif ok and typ == 14503: self.active.discard(mid); self.done.add(mid); self.report_progress(f"trả xong nhiệm vụ {mid}")
        elif ok and typ == 14504: self.active.discard(mid); self.report_progress(f"hủy nhiệm vụ {mid}")

    def starter_kit(self, pl):
        """Túi đồ + kỹ năng trong gói vào game -> player/bag.bin, skills.bin. Chỉ nhân vật CHƯA hoàn thành nhiệm vụ nào mới được coi là bộ đồ
        ban đầu của nhân vật mới (server local gán cho nhân vật tạo mới); nhân vật khác ghi tham khảo vào player/bag_<số nhiệm vụ xong>.bin."""
        inv = split_inventory(pl)
        if not inv: return
        bag, skills = inv
        tag = "" if not self.done and not self.active else f"_{len(self.done)}xong"
        self.write(f"player/bag{tag}.bin", bag)
        self.write(f"player/skills{tag}.bin", skills)

    def report_progress(self, what):
        self.timeline.append((what, sorted(self.done), sorted(self.active)))
        print(f"   [tiến độ] {what} -> xong={sorted(self.done)} đang làm={sorted(self.active)}")

    def sync_progress(self, pl):
        """Gói vào game: khối trạng thái nhiệm vụ (500 byte, 1 bit/nhiệm vụ, bit thấp trước) + danh sách nhiệm vụ đang làm."""
        i = pl.find(b"\x00\x01\xf4", 100, 700)
        if i < 0: return
        bm = pl[i + 3:i + 503]
        done = {b * 8 + k for b, v in enumerate(bm) for k in range(8) if v >> k & 1}
        pos = i + 503; active = set()
        try:
            for _ in range(pl[pos]):
                pos += 1
                ln = int.from_bytes(pl[pos:pos + 3], "big"); active.add(_h(pl[pos + 3:pos + 5])); pos += 3 + ln
        except Exception:
            active = set()
        self.done, self.active = done, active
        self.timeline.append(("đồng bộ từ gói vào game", sorted(done), sorted(active)))
        print(f"   [tiến độ] đồng bộ từ gói vào game: xong={sorted(done)} đang làm={sorted(active)}")


# ====================================================================== chạy
def find_tshark():
    for name in ("tshark", "tshark.exe"):
        p = shutil.which(name)
        if p: return p
    for p in (r"C:\Program Files\Wireshark\tshark.exe", r"C:\Program Files (x86)\Wireshark\tshark.exe", "/usr/bin/tshark", "/usr/local/bin/tshark"):
        if os.path.isfile(p): return p
    return None


class Router:
    """Nhận từng gói TCP (src, sport, dst, dport, seq, flags, payload), tự nhận ra server game, ghép luồng, đưa khung cho Applier."""

    def __init__(self, applier, ips, ports, extra=(), assume_aligned=False):
        self.applier, self.ips, self.ports, self.extra = applier, set(ips), set(ports), list(extra)
        self.assume_aligned = assume_aligned
        self.flows, self.syn, self.synack = {}, {}, {}
        self.seen = self.frames = 0
        self.talk = defaultdict(int)                        # (ip, cổng) đích chưa nhận ra -> số byte
        self.t0 = self.t_last = time.time(); self.last_touch = 0.0

    def _is_first_frame(self, payload):
        if len(payload) < 4: return False
        total, typ = struct.unpack(">HH", payload[:4])
        return typ in FIRST_TYPES and total == len(payload)

    @staticmethod
    def _midstream_frame(payload):
        """Gói đầu của luồng bắt giữa chừng có bắt đầu bằng khung PVTK hợp lệ không (loại TLS: type 769/771... không hợp lệ)."""
        if len(payload) < 4: return False
        total, typ = struct.unpack(">HH", payload[:4])
        return total >= 4 and (typ < 100 or 5000 <= typ < 20000)

    def packet(self, s_ip, sp, d_ip, dp, seq, flags, payload):
        self.seen += 1
        if d_ip in self.ips or dp in self.ports:
            direction, conn = "C2S", (s_ip, sp, d_ip, dp)
        elif s_ip in self.ips or sp in self.ports:
            direction, conn = "S2C", (d_ip, dp, s_ip, sp)
        else:
            if flags & 0x02:
                (self.synack if flags & 0x10 else self.syn)[(s_ip, sp, d_ip, dp)] = seq
                for d in (self.syn, self.synack):
                    if len(d) > 5000: d.clear()
            elif payload:
                key = (s_ip, sp, d_ip, dp)
                if key in self.syn and self._is_first_frame(payload):          # kết nối mới tới server game -> nhận ra
                    self.ips.add(d_ip)
                    print(f"   [tự nhận] server game {d_ip}:{dp} (client {s_ip}:{sp}) - gói đầu type "
                          f"{struct.unpack('>H', payload[2:4])[0]}")
                    c = (s_ip, sp, d_ip, dp)
                    self.flows.setdefault((c, "C2S"), Flow()).feed(self.syn.pop(key), 0x02, b"")
                    rk = (d_ip, dp, s_ip, sp)
                    if rk in self.synack: self.flows.setdefault((c, "S2C"), Flow()).feed(self.synack.pop(rk), 0x02, b"")
                    return self.packet(s_ip, sp, d_ip, dp, seq, flags, payload)
                elif (self.assume_aligned and min(sp, dp) < 32768 <= max(sp, dp) and min(sp, dp) not in (53, 80, 443)
                      and self._midstream_frame(payload)):
                    srv_ip, srv_port = (d_ip, dp) if dp < sp else (s_ip, sp)
                    self.ips.add(srv_ip)
                    print(f"   [tự nhận] server game {srv_ip}:{srv_port} (luồng bắt giữa chừng, coi gói đầu là đầu khung)")
                    return self.packet(s_ip, sp, d_ip, dp, seq, flags, payload)
                self.talk[(d_ip, dp)] += len(payload)
            self.status()
            return
        flow = self.flows.setdefault((conn, direction), Flow(self.assume_aligned))
        for typ, pl in flow.feed(seq, flags, payload):
            self.frames += 1
            for sink in self.extra: sink.on_frame(conn, direction, typ, pl)
            self.applier.on_frame(conn, direction, typ, pl)
        if self.applier.changed and time.time() - self.last_touch > 0.3:
            self.applier.touch_reload(); self.last_touch = time.time()
        self.status()

    def status(self):
        now = time.time()
        if now - self.t_last < 8: return
        self.t_last = now
        if self.frames == 0:
            top = ", ".join(f"{ip}:{p} ({n}B)" for (ip, p), n in sorted(self.talk.items(), key=lambda kv: -kv[1])[:5])
            print(f"   [chờ] đã thấy {self.seen} gói TCP, chưa nhận ra gói của game." +
                  (f" Địa chỉ nhiều dữ liệu nhất: {top}." if top else "") +
                  " Hãy ĐĂNG NHẬP MỚI sau khi bắt đã chạy (cần thấy gói SYN); nếu không thấy gói nào hãy thử card mạng khác (python server_live.py live --list).")

    def finish(self):
        self.applier.touch_reload()
        for sink in self.extra: sink.close()


def tshark_text_packets(proc):
    """tshark -T fields -l: mỗi gói 1 dòng (tshark xả ngay sau mỗi gói nên không bị trễ như khi ghi pcapng qua ống)."""
    for line in proc.stdout:
        parts = line.rstrip("\r\n").split("|")
        if len(parts) < 8: continue
        first = lambda x: x.split(",")[0].strip()
        try:
            hexs = re.sub(r"[^0-9a-fA-F]", "", parts[7])
            if len(hexs) % 2: hexs = hexs[:-1]
            fl = first(parts[6])
            yield (first(parts[0]), int(first(parts[2])), first(parts[1]), int(first(parts[3])),
                   int(first(parts[4]) or first(parts[5])), int(fl, 16) if fl.lower().startswith("0x") else int(fl), bytes.fromhex(hexs))
        except (ValueError, IndexError):
            continue


def pcap_packets(stream):
    for linktype, pkt in stream.packets():
        r = parse_tcp(linktype, pkt)
        if r:
            src, sp, dst, dp, seq, flags, payload = r
            yield ipstr(src), sp, ipstr(dst), dp, seq, flags, payload


# ====================================================================== dump toàn bộ gói (thay cho công cụ dump cũ)
class RawDumper:
    """Ghi MỌI gói ra thư mục: packets/NNNNN_<C2S|S2C>_<type>.bin, index.jsonl, blobs/ (khối GZIP đã giải nén), summary.txt."""

    def __init__(self, out_dir):
        self.dir, self.n = out_dir, 0
        os.makedirs(out_dir, exist_ok=True)
        self.idx = open(os.path.join(out_dir, "index.jsonl"), "w", encoding="utf-8")
        self.stats = defaultdict(lambda: [0, 0, 10 ** 9, 0])

    def on_frame(self, conn, direction, typ, payload):
        flow = f"{conn[0]}:{conn[1]}<->{conn[2]}:{conn[3]}"
        self.idx.write(json.dumps(dict(n=self.n, flow=flow, dir=direction, type=typ, len=len(payload), head=payload[:48].hex()),
                                  ensure_ascii=False) + "\n")
        save(os.path.join(self.dir, "packets", f"{self.n:05d}_{direction}_{typ}.bin"), payload)
        s = self.stats[(direction, typ)]
        s[0] += 1; s[1] += len(payload); s[2] = min(s[2], len(payload)); s[3] = max(s[3], len(payload))
        for k, (_p, raw, dec) in enumerate(gzip_blobs(payload)):
            save(os.path.join(self.dir, "blobs", f"{self.n:05d}_{typ}_{k}.gz"), raw)
            save(os.path.join(self.dir, "blobs", f"{self.n:05d}_{typ}_{k}.raw"), dec)
        self.n += 1

    def close(self):
        self.idx.close()
        lines = [f"{'hướng':5} {'type':>6} {'số gói':>7} {'tổng byte':>10} {'nhỏ nhất':>9} {'lớn nhất':>9}"]
        for (d, typ), (c, tot, mn, mx) in sorted(self.stats.items()):
            lines.append(f"{d:5} {typ:>6} {c:>7} {tot:>10} {mn:>9} {mx:>9}")
        save(os.path.join(self.dir, "summary.txt"), "\n".join(lines).encode("utf-8"))
        print("\n".join(lines))
        print(f"\n{self.n} gói -> {self.dir}  (packets/, index.jsonl, blobs/, summary.txt và các thư mục dữ liệu map/ npc/ ... cùng nơi)")


# ====================================================================== nguồn gói + chạy
def handlers_from_source(path):
    """Các type mà server local đã có handler riêng, đọc từ mã nguồn server_server.py (khi không chạy server cùng tiến trình)."""
    if not path or not os.path.isfile(path): return set()
    src = open(path, encoding="utf-8").read()
    m = re.search(r"HANDLERS\s*=\s*\{(.*?)\n\}\s*\n", src, re.S) or re.search(r"HANDLERS\s*=\s*\{(.*?)\}\s*\n", src, re.S)
    return {int(x) for x in re.findall(r"\b(\d{1,5})\s*:", m.group(1))} | {10504, 16001, 12501} if m else set()


def iter_file(path):
    with open(path, "rb") as f:
        yield from pcap_packets(PacketStream(f))


def iter_follow(path, stop):
    with open(path, "rb") as f:
        yield from pcap_packets(PacketStream(f, follow=True, stop=stop.is_set))


def iter_stdin():
    yield from pcap_packets(PacketStream(sys.stdin.buffer))


def open_iface(iface, ips, tshark, pcapng_pipe=False):
    """Chạy tshark và trả (bộ sinh gói, tiến trình). Mặc định đọc dạng văn bản (-T fields -l) để không bị trễ do bộ đệm."""
    if ips: flt = "tcp and (" + " or ".join(f"host {i}" for i in sorted(ips)) + ")"
    else: flt = "tcp and not port 443 and not port 80 and not port 53"      # tự nhận server: bắt rộng, bỏ web/DNS
    if pcapng_pipe:
        cmd = [tshark, "-i", iface, "-f", flt, "-n", "-l", "-q", "-F", "pcapng", "-w", "-"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        packets = pcap_packets(PacketStream(proc.stdout))
    else:
        cmd = [tshark, "-i", iface, "-f", flt, "-n", "-l", "-T", "fields", "-E", "separator=|",
               "-e", "ip.src", "-e", "ip.dst", "-e", "tcp.srcport", "-e", "tcp.dstport",
               "-e", "tcp.seq_raw", "-e", "tcp.seq", "-e", "tcp.flags", "-e", "tcp.payload"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="ascii",
                                errors="ignore", bufsize=1)
        packets = tshark_text_packets(proc)
    print("chạy:", " ".join(shlex.quote(c) for c in cmd))
    threading.Thread(target=lambda: [sys.stderr.write("[tshark] " + (l if isinstance(l, str) else l.decode("utf-8", "replace")))
                                     for l in iter(proc.stderr.readline, b"" if pcapng_pipe else "")], daemon=True).start()
    return packets, proc


def run(packets, router):
    """Đọc từng gói cho tới khi hết nguồn (hoặc Ctrl+C ở nơi gọi)."""
    for p in packets:
        router.packet(*p)
    router.finish()


def dump_file(path, out_dir, ips=(), ports=(), assume_aligned=True):
    """Dump toàn bộ gói của 1 file pcap/pcapng vào out_dir (kèm dữ liệu tách sẵn: map/ npc/ mapimg/ sprite/ mission/ ...)."""
    applier = Applier(out_dir, set())
    router = Router(applier, ips, ports, extra=[RawDumper(out_dir)], assume_aligned=assume_aligned)
    run(iter_file(path), router)
    return applier


if __name__ == "__main__":
    raise SystemExit("File này là module con, không chạy riêng. Chạy: python server_live.py live | dump   (xem README.md)")
