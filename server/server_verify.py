"""
server_verify.py - MODULE CON (không chạy riêng; chạy qua: python server_live.py verify | compare | play).
Quét và kiểm chứng từng file dữ liệu trong data/server, nhóm các file có nội dung trùng nhau (SHA-256), so sánh từng byte,
chọn file cho server local phát thử, và kiểm chứng server local gửi ĐÚNG từng byte của file.
"""
if __name__ == "__main__":
    raise SystemExit("File này là module con, không chạy riêng. Chạy: python server_live.py verify   (xem README.md)")

import gzip
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

from server_proto import decode_npcs, npc_blob, Msg, read_msg
from server_game import parse_groups, parse_battle_reward, parse_skill_block, split_world_blocks

CATEGORIES = ("map", "map-json", "npc", "world", "battle", "mapimg", "sprite", "mission", "replay", "anires", "player", "khác")
GROUPED = {"map", "map-json", "npc", "world", "battle", "mapimg", "sprite"}      # chỉ các loại này mới nhóm file trùng nội dung
OVERRIDE_NAME = ".override.json"
KNOWN_NPC_TYPES = {0, 1, 2, 3, 5, 7, 8, 9}
VARIES_JSON = ("mapId", "gx", "gy", "tip")          # trường JSON map đổi theo phiên / theo nhân vật (id bản sao, ô vào, lời nhắc ngẫu nhiên)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def gunzip(b):
    try:
        return gzip.decompress(b)
    except Exception:
        return None


def read(path):
    with open(path, "rb") as f:
        return f.read()


def split_variant(rel):
    """'npc/31184.bin.new' -> ('npc/31184.bin', '.new')"""
    for suf in (".new", ".old"):
        if rel.endswith(suf): return rel[:-len(suf)], suf
    return rel, ""


def category_of(base):
    p = base.replace("\\", "/")
    top = p.split("/")[0]
    if top == "map": return "map" if p.endswith(".m") else ("map-json" if p.endswith(".json") else "khác")
    if top in ("npc", "world", "battle", "mapimg", "sprite", "mission", "replay", "anires", "player"): return top
    return "khác"


def stem_id(base):
    m = re.search(r"/(\d+)\.[a-z]+$", base.replace("\\", "/"))
    return int(m.group(1)) if m else None


# ====================================================================== kiểm tra từng loại file
def map_dims(asset_dir, mid):
    p = os.path.join(asset_dir, "map", f"{mid}.m")
    if not os.path.isfile(p): return None
    dec = gunzip(read(p))
    if not dec or len(dec) < 6: return None
    n = struct.unpack(">H", dec[:2])[0]
    return dec[2 + n], dec[3 + n]


def check_file(asset_dir, base, data):
    """-> (status, info, csha). status: OK | CẢNH BÁO | LỖI. csha = hash nội dung 'thật' (đã giải nén / bỏ phần thay đổi theo phiên)."""
    cat = category_of(base)
    mid = stem_id(base)
    try:
        if cat == "map":
            dec = gunzip(data)
            if dec is None: return "LỖI", "không giải nén được GZIP", None
            if len(dec) < 6: return "LỖI", f"bản đồ quá ngắn ({len(dec)}B)", sha(dec)
            n = struct.unpack(">H", dec[:2])[0]
            cols, rows = dec[2 + n], dec[3 + n]
            info = f"{cols}x{rows} ô, giải nén {len(dec)}B"
            jp = os.path.join(asset_dir, "map", f"{mid}.json")
            if os.path.isfile(jp):
                try:
                    j = json.loads(read(jp).decode("utf-8"))
                    info += f", org={j.get('orgMapID', '-')}, tên '{j.get('name', '')}'"
                except Exception:
                    pass
                st = "OK"
            else:
                st, info = "CẢNH BÁO", info + " | thiếu map/%s.json" % mid
            if not (cols and rows): st = "LỖI"
            return st, info, sha(dec)
        if cat == "map-json":
            j = json.loads(data.decode("utf-8"))
            canon = {k: v for k, v in j.items() if k not in VARIES_JSON}
            csha = sha(json.dumps(canon, sort_keys=True, ensure_ascii=False).encode("utf-8"))
            st, notes = "OK", []
            if j.get("mapId") != mid: st = "LỖI"; notes.append(f"mapId trong file = {j.get('mapId')} khác tên file")
            if mid is not None and 30000 <= mid <= 31999 and "orgMapID" not in j: st = "CẢNH BÁO"; notes.append("map sao chép nhưng thiếu orgMapID")
            for k in ("gx", "gy", "name"):
                if k not in j: st = st if st != "OK" else "CẢNH BÁO"; notes.append(f"thiếu '{k}'")
            info = f"org={j.get('orgMapID', '-')} vào=({j.get('gx')},{j.get('gy')}) '{j.get('name', '')}' thời tiết={j.get('weather', '-')}"
            return st, info + (" | " + "; ".join(notes) if notes else ""), csha
        if cat == "npc":
            dec = gunzip(data)
            if dec is None: return "LỖI", "không giải nén được GZIP", None
            npcs = decode_npcs(dec)
            dims = map_dims(asset_dir, mid) if mid is not None else None
            bad = [n["id"] for n in npcs if dims and (n["gx"] >= dims[0] or n["gy"] >= dims[1])]
            unk = [n["id"] for n in npcs if n["npcType"] not in KNOWN_NPC_TYPES]
            st = "OK"; notes = []
            if bad: st = "CẢNH BÁO"; notes.append(f"NPC {bad} nằm ngoài bản đồ {dims[0]}x{dims[1]}")
            if unk: st = "CẢNH BÁO"; notes.append(f"NPC {unk} loại lạ")
            if dims is None and mid is not None: notes.append("chưa có map cùng id để đối chiếu vị trí")
            info = f"{len(npcs)} NPC: " + ", ".join(f"{n['id']}={n['name']}" for n in npcs[:6]) + ("..." if len(npcs) > 6 else "")
            signs = {n["id"]: n["sign"] for n in npcs if n["sign"]}
            if signs: info += f" | dấu hiệu nhiệm vụ (sign) khác 0: {signs}"
            fixed = sha(npc_blob([dict(n, sign=0) for n in npcs]))      # nội dung cố định: bỏ dấu hiệu nhiệm vụ (đổi theo tiến độ nhân vật)
            return st, info + (" | " + "; ".join(notes) if notes else ""), fixed
        if cat == "world":
            groups, pos = parse_groups(data)
            if pos >= len(data): return "LỖI", "khối nhóm quái hết file, thiếu khối quái", sha(data)
            miss = [g for g in groups if not os.path.isfile(os.path.join(asset_dir, "battle", f"{g}.bin"))]
            info = "nhóm quái " + ", ".join(f"{g}:{v}" for g, v in groups.items()) + f" | khối quái {len(data) - pos}B"
            return ("CẢNH BÁO" if miss else "OK"), info + (f" | thiếu battle/{miss}.bin" if miss else ""), sha(data)
        if cat == "battle":
            rw = parse_battle_reward(data)
            if rw is None: return "CẢNH BÁO", f"{len(data)}B, không phải kết quả thắng có thưởng (byte đầu {data[:1].hex()})", sha(data)
            return "OK", f"thưởng {rw['exp']} kinh nghiệm, tiền {rw['money3']}, giết {rw['kills']}", sha(data)
        if cat == "mapimg":
            kind = "PNG" if data[:4] == b"\x89PNG" else "dữ liệu thô"
            return "OK", f"{len(data)}B ({kind})", sha(data)
        if cat == "sprite":
            dec = gunzip(data[4:4 + int.from_bytes(data[1:4], "big")])
            if dec is None: return "LỖI", "không giải nén được khối GZIP", None
            n, pos, ids = dec[0], 1, []
            for _ in range(n):
                i, ln = struct.unpack(">HH", dec[pos:pos + 4]); ids.append(i); pos += 4 + ln
            return "OK", f"{n} sprite: {ids}, giải nén {len(dec)}B", sha(dec)
        if cat == "mission":
            m = re.match(r"(\d+)_(-?\d+)_(-?\d+)__", os.path.basename(base))
            if m and m.group(1) == "14501":
                n, pos, ids = data[0], 1, []
                for _ in range(n):
                    ln = int.from_bytes(data[pos:pos + 3], "big"); ids.append(struct.unpack(">h", data[pos + 3:pos + 5])[0]); pos += 3 + ln
                if pos > len(data): return "LỖI", "khối nhiệm vụ vượt quá file", sha(data)
                return "OK", f"14501 npc {m.group(2)}: nhiệm vụ {ids}", sha(data)
            return "OK", (f"loại {m.group(1)} npc {m.group(2)} nhiệm vụ {m.group(3)}, byte đầu {data[:1].hex()}" if m else f"{len(data)}B"), sha(data)
        if cat == "player":
            name = os.path.basename(base)
            if name.startswith("skills"):
                ok = parse_skill_block(data, 0, len(data)) is not None
                return ("OK" if ok else "LỖI"), f"kỹ năng: {struct.unpack('>h', data[:2])[0]}" if ok else "không đọc được khối kỹ năng", sha(data)
            return "OK", f"túi đồ: {struct.unpack('>h', data[:2])[0]} vật phẩm ({len(data)}B)", sha(data)
    except Exception as e:
        return "LỖI", f"lỗi đọc: {type(e).__name__}: {e}", None
    return "OK", f"{len(data)}B", sha(data)


def scan(asset_dir, only=None):
    """Quét toàn bộ asset_dir. Trả list dict: cat, rel, size, sha, csha, group, status, info."""
    rows = []
    for root, _, files in os.walk(asset_dir):
        for f in sorted(files):
            if f in (".reload", OVERRIDE_NAME): continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, asset_dir).replace("\\", "/")
            base, variant = split_variant(rel)
            cat = category_of(base)
            if only and cat not in only: continue
            try:
                data = read(full)
            except OSError as e:
                rows.append(dict(cat=cat, rel=rel, size=0, sha="", csha=None, group="", status="LỖI", info=f"không đọc được: {e}")); continue
            st, info, csha = check_file(asset_dir, base, data)
            if variant:
                bp = os.path.join(asset_dir, base)
                if os.path.isfile(bp):
                    same = (csha is not None and csha == check_file(asset_dir, base, read(bp))[2]) or read(bp) == data
                    info = f"bản {variant} của {base}: " + ("GIỐNG bản chính" if same else "KHÁC bản chính") + " | " + info
                else:
                    info = f"bản {variant}, không có bản chính | " + info
                if st == "OK": st = "CẢNH BÁO"
            rows.append(dict(cat=cat, rel=rel, size=len(data), sha=sha(data), csha=csha, group="", status=st, info=info))
    # nhóm file có cùng nội dung (cùng loại)
    buckets = {}
    for r in rows:
        if r["cat"] in GROUPED and r["csha"] and not r["rel"].endswith((".new", ".old")):
            buckets.setdefault((r["cat"], r["csha"]), []).append(r)
    k = 0
    for (_cat, _h), members in sorted(buckets.items(), key=lambda kv: kv[1][0]["rel"]):
        if len(members) > 1:
            k += 1
            for r in members: r["group"] = f"G{k} (x{len(members)})"
    rows.sort(key=lambda r: (CATEGORIES.index(r["cat"]), r["rel"]))
    return rows


def format_tsv(rows):
    out = []
    for r in rows:
        clean = lambda s: str(s).replace("\t", " ").replace("\n", " ")
        out.append("\t".join(["R", r["cat"], clean(r["rel"]), str(r["size"]), r["sha"], r["csha"] or "", r["group"], r["status"], clean(r["info"])]))
    return out


def summary(rows):
    cnt = {}
    for r in rows: cnt.setdefault(r["cat"], [0, 0, 0])[0] += 1
    for r in rows:
        if r["status"] == "CẢNH BÁO": cnt[r["cat"]][1] += 1
        elif r["status"] == "LỖI": cnt[r["cat"]][2] += 1
    lines = [f"{'loại':10} {'số file':>8} {'cảnh báo':>9} {'lỗi':>5}"]
    for c in CATEGORIES:
        if c in cnt: lines.append(f"{c:10} {cnt[c][0]:>8} {cnt[c][1]:>9} {cnt[c][2]:>5}")
    groups = {r["group"] for r in rows if r["group"]}
    lines.append(f"tổng {len(rows)} file | {len(groups)} nhóm file trùng nội dung | "
                 f"{sum(1 for r in rows if r['status'] == 'LỖI')} lỗi, {sum(1 for r in rows if r['status'] == 'CẢNH BÁO')} cảnh báo")
    return lines


# ====================================================================== so sánh 2 file
def _hex_ctx(b, i, w=16):
    lo = max(0, i - w // 2)
    return f"{lo:#08x}: " + b[lo:lo + w].hex(" ")


def compare_files(asset_dir, a_rel, b_rel):
    pa, pb = (p if os.path.isabs(p) else os.path.join(asset_dir, p) for p in (a_rel, b_rel))
    for p in (pa, pb):
        if not os.path.isfile(p): return f"không thấy file: {p}"
    da, db = read(pa), read(pb)
    ba, bb = split_variant(a_rel.replace("\\", "/"))[0], split_variant(b_rel.replace("\\", "/"))[0]
    L = [f"A: {a_rel}   {len(da)}B   sha256 {sha(da)}", f"B: {b_rel}   {len(db)}B   sha256 {sha(db)}", ""]
    L.append("Từng byte (SHA-256 file): " + ("GIỐNG HỆT" if da == db else "KHÁC"))
    ca, cb = check_file(asset_dir, ba, da), check_file(asset_dir, bb, db)
    if ca[2] and cb[2]:
        what = {"map-json": "bỏ mapId, gx, gy, tip", "npc": "bỏ dấu hiệu nhiệm vụ sign"}.get(category_of(ba), "đã giải nén")
        L.append(f"Nội dung cố định ({what}): " + ("GIỐNG" if ca[2] == cb[2] else "KHÁC"))
    L.append(f"A: [{ca[0]}] {ca[1]}"); L.append(f"B: [{cb[0]}] {cb[1]}")
    # so sánh ở mức dữ liệu đã giải nén nếu là GZIP
    xa, xb = (gunzip(da) or da), (gunzip(db) or db)
    if xa != da or xb != db: L.append(f"Sau giải nén: A {len(xa)}B, B {len(xb)}B")
    if xa == xb:
        L.append("=> Hai file có CÙNG nội dung" + ("" if da == db else " (chỉ khác cách nén / đóng gói)"))
    else:
        diffs = [i for i in range(min(len(xa), len(xb))) if xa[i] != xb[i]]
        first = diffs[0] if diffs else min(len(xa), len(xb))
        L.append(f"Số byte khác: {len(diffs)} trên {min(len(xa), len(xb))} byte chung" + (f"; độ dài khác nhau ({len(xa)} / {len(xb)})" if len(xa) != len(xb) else ""))
        L.append(f"Khác đầu tiên tại byte {first}:"); L.append("  A " + _hex_ctx(xa, first)); L.append("  B " + _hex_ctx(xb, first))
    cat = category_of(ba)
    try:
        if cat == "map-json":
            ja, jb = json.loads(da.decode("utf-8")), json.loads(db.decode("utf-8"))
            L.append(""); L.append("So sánh trường JSON:")
            for k in sorted(set(ja) | set(jb)):
                va, vb = ja.get(k, "<thiếu>"), jb.get(k, "<thiếu>")
                L.append(f"  {k:10} {'=' if va == vb else '≠'}  A={va!r}  B={vb!r}")
        elif cat == "npc" and xa != xb:
            na, nb = {n["id"]: n for n in decode_npcs(xa)}, {n["id"]: n for n in decode_npcs(xb)}
            L.append(""); L.append("So sánh NPC:")
            for i in sorted(set(na) | set(nb)):
                if i not in na or i not in nb: L.append(f"  NPC {i}: chỉ có ở {'B' if i not in na else 'A'}")
                else:
                    d = [k for k in na[i] if na[i][k] != nb[i].get(k)]
                    if d: L.append(f"  NPC {i} ({na[i]['name']}): khác ở {d}")
        elif cat == "world" and da != db:
            ga, gb = parse_groups(da)[0], parse_groups(db)[0]
            L.append(""); L.append(f"Nhóm quái: A={ga}  B={gb}")
    except Exception as e:
        L.append(f"(không so sánh sâu được: {e})")
    return "\n".join(L)


# ====================================================================== phát thử: chọn file cho server local
def override_path(asset_dir):
    return os.environ.get("SERVER_OVERRIDE") or os.path.join(asset_dir, OVERRIDE_NAME)


def write_override(asset_dir, map_id=None, npc=None, world=None, path=None):
    """Server local đọc file này mỗi lần vào game: map = bản đồ vào, npc / world = id file NPC / nhóm quái dùng thay cho mặc định."""
    ov = {k: v for k, v in (("map", map_id), ("npc", npc), ("world", world)) if v is not None}
    path = path or override_path(asset_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ov, f)
    return ov


def clear_override(asset_dir):
    path = override_path(asset_dir)
    if os.path.isfile(path): os.remove(path); return True
    return False


def read_override(asset_dir):
    try:
        with open(override_path(asset_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


# ====================================================================== kiểm chứng qua server local
def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def net_check(asset_dir, script, python=None, only_maps=None, log=print):
    """Chạy server local TẠM (cơ sở dữ liệu tạm, cổng ngẫu nhiên, không đụng server.db) rồi với từng map: chọn map đó, đăng nhập,
    vào game, xin dữ liệu thế giới và SO SÁNH SHA-256 của dữ liệu server thật sự gửi với file trên đĩa.
    Trả list dict: map, map_ok, npc_ok, world_ok, detail."""
    from server_capture import gzip_blobs
    maps = sorted(int(m.group(1)) for f in os.listdir(os.path.join(asset_dir, "map")) if (m := re.fullmatch(r"(\d+)\.m", f))) \
        if os.path.isdir(os.path.join(asset_dir, "map")) else []
    if only_maps: maps = [m for m in maps if m in only_maps]
    if not maps: return []
    tmpdir = tempfile.mkdtemp(prefix="server_verify_")
    port = _free_port()
    ov_path = os.path.join(tmpdir, "override.json")
    env = dict(os.environ, SERVER_DB=os.path.join(tmpdir, "check.db"), SERVER_OVERRIDE=ov_path, SERVER_PORT=str(port),
               SERVER_IP="127.0.0.1", SERVER_DATA=asset_dir, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    proc = subprocess.Popen([python or sys.executable, "-u", script, "serve", "--no-log"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        for _ in range(100):                                   # chờ server mở cổng
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close(); break
            except OSError:
                if proc.poll() is not None: raise RuntimeError("server tạm không chạy được")
                time.sleep(0.1)
        def conn():
            s = socket.create_connection(("127.0.0.1", port)); s.settimeout(8); return s
        def ask(s, m): s.sendall(m.pack()); return read_msg(s)
        s1 = conn(); r = ask(s1, Msg(5002).put_string("verify").put_string("verify")); ukey = int.from_bytes(r.buf[1:9], "big")
        s2 = conn(); ask(s2, Msg(1).put_long(ukey).put_int(1000))
        ask(s2, Msg(10002).put_byte(1).put_byte(0).put_byte(1).put_int(0x222108).put_int(0).put_int(0).put_string("kiemchung"))
        aid = int.from_bytes(ask(s2, Msg(10001)).buf[1:5], "big")
        for mid in maps:
            write_override(asset_dir, map_id=mid, npc=mid, world=mid, path=ov_path)      # file override CỦA server tạm, không đụng file thật
            res = dict(map=mid, map_ok=None, npc_ok=None, world_ok=None, detail=[])
            try:
                enter = bytes(ask(s2, Msg(2).put_int(aid).put_int(0x51003e)).buf)
                got_id = struct.unpack(">i", enter[32:36])[0]
                if got_id != mid: res["detail"].append(f"server vào map {got_id} thay vì {mid}")
                want = read(os.path.join(asset_dir, "map", f"{mid}.m"))
                blobs = [raw for _p, raw, _d in gzip_blobs(enter)]
                res["map_ok"] = bool(blobs) and blobs[0] == want
                if not res["map_ok"]: res["detail"].append(f"map: gửi {sha(blobs[0])[:12] if blobs else '-'} ≠ file {sha(want)[:12]}")
                world = bytes(ask(s2, Msg(10503).put_short(mid).put_bool(True).put_int(0x3c00).put_byte(0)).buf)
                npcf = os.path.join(asset_dir, "npc", f"{mid}.bin")
                if os.path.isfile(npcf):
                    wb = [raw for _p, raw, _d in gzip_blobs(world)]
                    res["npc_ok"] = bool(wb) and wb[0] == read(npcf)
                    if not res["npc_ok"]: res["detail"].append(f"npc: gửi {sha(wb[0])[:12] if wb else '-'} ≠ file {sha(read(npcf))[:12]}")
                wf = os.path.join(asset_dir, "world", f"{mid}.bin")
                if os.path.isfile(wf):
                    sp = split_world_blocks(world)
                    res["world_ok"] = bool(sp) and sp[1] == read(wf)
                    if not res["world_ok"]: res["detail"].append(f"world: gửi {sha(sp[1])[:12] if sp else '-'} ≠ file {sha(read(wf))[:12]}")
            except Exception as e:
                res["detail"].append(f"lỗi: {type(e).__name__}: {e}")
            results.append(res)
    finally:
        proc.terminate()
        try: proc.wait(5)
        except Exception: proc.kill()
    return results


def format_net(results):
    mark = lambda v: "-" if v is None else ("ĐÚNG" if v else "SAI")
    L = [f"{'map':>7} {'map.m':>6} {'npc':>6} {'world':>6}  chi tiết"]
    for r in results:
        L.append(f"{r['map']:>7} {mark(r['map_ok']):>6} {mark(r['npc_ok']):>6} {mark(r['world_ok']):>6}  " + "; ".join(r["detail"]))
    bad = sum(1 for r in results if any(v is False for v in (r["map_ok"], r["npc_ok"], r["world_ok"])) or r["detail"])
    L.append(f"=> {len(results)} map, {bad} map có sai khác giữa dữ liệu server gửi và file trên đĩa")
    return L
