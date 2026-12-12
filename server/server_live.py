# Lưu ý: nội dung chỉ chạy local không public ra web.
"""
server_live.py - FILE DUY NHẤT ĐƯỢC CHẠY của dự án. Mọi file khác trong server/ là module con, không chạy riêng.

Cách dùng (chạy từ thư mục gốc dự án hoặc từ thư mục server/):

    python server\\server_live.py <lệnh> [tùy chọn]

Lệnh:
    serve     chạy server game local
    live      bắt gói TRỰC TIẾP từ Wireshark (tshark) hoặc đọc file pcapng, áp dụng dữ liệu mới vào data\\server NGAY
              và (mặc định) chạy luôn server local, server tự nạp nóng dữ liệu mới. Trên Windows `live --iface N` tự TÁCH
              thành 2 cửa sổ console độc lập (server local + server chính); thêm --single để chạy chung 1 cửa sổ
    dump      dump toàn bộ gói của 1 file pcapng ra thư mục (kèm dữ liệu tách sẵn)
    db        quản trị cơ sở dữ liệu người chơi (server\\server.db)
    verify    quét và kiểm chứng từng file dữ liệu (SHA-256, nhóm file trùng nội dung); --net: kiểm chứng qua server local
    compare   so sánh 2 file dữ liệu từng byte
    play      chọn file (map / NPC / nhóm quái) để server local phát thử ở lần vào game tiếp theo
    npc       giải mã 1 file NPC (.bin) ra JSON để xem / sửa
    gui       biên dịch và mở giao diện ApkTool (giải nén APK, đổi IP, build, ký)
    migrate   chuyển APK build / keystore cũ vào apk\\ và chép dữ liệu server cũ (App\\decoded\\unknown) sang data\\server
    paths     in ra các đường dẫn đang dùng

Log: mỗi lần chạy ghi vào logs\\laster_local.log (server local) và logs\\laster_server.log (bắt gói từ server chính); lần chạy
mới nén log cũ thành logs\\local_<ngày>-<số>.log.gz / server_<ngày>-<số>.log.gz.

Xem chi tiết từng lệnh:  python server\\server_live.py <lệnh> --help      và README.md
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))        # server/   : mã nguồn + server.db
ROOT = os.path.dirname(HERE)                               # gốc dự án
DATA = os.path.join(ROOT, "data")                          # data/     : apktool, server/, decoded/
ASSET = os.path.join(DATA, "server")                       # data/server : dữ liệu game bắt từ server chính
DECODE = os.path.join(DATA, "decoded")                    # data/decoded : APK đã giải nén
APK_DIR = os.path.join(ROOT, "apk")                        # apk/      : APK gốc, APK đã build + ký, keystore
GUI_DIR = os.path.join(ROOT, "bin", "ApkToolGui")          # bin/ApkToolGui : ApkToolGui.java (+ .class sau khi biên dịch)
DB_FILE = os.path.join(HERE, "server.db")
LOG_DIR = os.path.join(ROOT, "logs")                       # logs/    : laster_local.log, laster_server.log + các bản .gz
LOG_NAMES = {"local": "laster_local.log", "server": "laster_server.log"}   # local = server local, server = bắt gói từ server chính
sys.path.insert(0, HERE)

try:  # log tiếng Việt có dấu không bị lỗi mã hóa khi ghi ra file hoặc terminal cũ
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# ====================================================================== log (giống server Minecraft: bản mới nhất + các bản cũ nén .gz)
def rotate_log(kind):
    """Mỗi lần chạy mới: nén log lần chạy trước (logs\\laster_<kind>.log) thành logs\\<kind>_YYYY-MM-DD-N.log.gz rồi xóa bản cũ."""
    import gzip
    latest = os.path.join(LOG_DIR, LOG_NAMES[kind])
    os.makedirs(LOG_DIR, exist_ok=True)
    if os.path.isfile(latest):
        if os.path.getsize(latest) > 0:
            day = time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(latest)))      # ngày lần chạy trước kết thúc ghi
            n = 1
            while os.path.exists(os.path.join(LOG_DIR, f"{kind}_{day}-{n}.log.gz")): n += 1
            gz = os.path.join(LOG_DIR, f"{kind}_{day}-{n}.log.gz")
            with open(latest, "rb") as src, gzip.open(gz, "wb") as dst:
                shutil.copyfileobj(src, dst)
        os.remove(latest)
    return latest


class LogStream:
    """Thay sys.stdout / sys.stderr: vẫn in ra màn hình, đồng thời ghi từng dòng (kèm giờ) vào file log.
    Chế độ chạy chung 1 tiến trình (live có server): luồng chính (bắt gói) ghi laster_server.log, luồng khác (server) ghi laster_local.log."""

    def __init__(self, console, main_file, other_file=None):
        self.console, self.main_file, self.other_file = console, main_file, other_file or main_file
        self.bufs, self.lock = {}, threading.Lock()

    def write(self, text):
        try: self.console.write(text)
        except Exception: pass
        main = threading.current_thread() is threading.main_thread()
        f = self.main_file if main else self.other_file
        with self.lock:
            buf = self.bufs.get(f, "") + text
            *lines, rest = buf.split("\n")
            self.bufs[f] = rest
            stamp = time.strftime("[%H:%M:%S] ")
            for ln in lines:
                f.write(stamp + ln.rstrip("\r") + "\n")
            if lines: f.flush()
        return len(text)

    def flush(self):
        try: self.console.flush()
        except Exception: pass

    def __getattr__(self, name):                           # encoding, isatty, ...
        return getattr(self.console, name)


def start_logging(main_kind, other_kind=None):
    """Mở log cho lần chạy này (nén log cũ trước). main_kind: log của luồng chính; other_kind: log của các luồng khác."""
    files = {}
    for kind in {k for k in (main_kind, other_kind) if k}:
        files[kind] = open(rotate_log(kind), "w", encoding="utf-8", buffering=1)
    stream = LogStream(sys.stdout, files[main_kind], files.get(other_kind))
    sys.stdout = sys.stderr = stream
    print(f"=== bắt đầu {time.strftime('%Y-%m-%d %H:%M:%S')} | log: " + ", ".join(os.path.join("logs", LOG_NAMES[k]) for k in files) + " ===")


def nums(text):
    return {int(x) for x in re.split(r"[,+ ]+", text or "") if x.strip().isdigit()}


# ====================================================================== serve
def apply_server_env(a):
    """server_server.py đọc cấu hình từ biến môi trường: phải đặt TRƯỚC khi import nó."""
    if getattr(a, "ip", None): os.environ["SERVER_IP"] = a.ip
    if getattr(a, "port", None): os.environ["SERVER_PORT"] = str(a.port)
    if getattr(a, "data_dir", None): os.environ["SERVER_DATA"] = os.path.abspath(a.data_dir)
    if getattr(a, "boss_hien", False): os.environ["SERVER_BOSS_HIEN"] = "1"
    if getattr(a, "lech_duong", None): os.environ["SERVER_LECH_DUONG"] = a.lech_duong
    os.makedirs(os.environ.get("SERVER_DATA") or ASSET, exist_ok=True)


def cmd_serve(a):
    if not a.no_log: start_logging("local")
    apply_server_env(a)
    import server_server
    try:
        server_server.serve(block=True)
    except KeyboardInterrupt:
        print("\nđã dừng server")


# ====================================================================== live
def live_commands(a):
    """Tách `live` thành 2 lệnh độc lập: (1) server local = serve; (2) server chính = live ... --no-serve."""
    py, script = sys.executable, os.path.abspath(__file__)
    local = [py, "-u", script, "serve"]
    for flag, val in (("--ip", a.ip), ("--port", a.port), ("--data-dir", a.data_dir)):
        if val: local += [flag, str(val)]
    if a.boss_hien: local.append("--boss-hien")
    if a.lech_duong: local += ["--lech-duong", a.lech_duong]
    if a.no_log: local.append("--no-log")
    main = [py, "-u", script, "live", "--no-serve"]
    for flag, val in (("--iface", a.iface), ("--file", a.file), ("--follow", a.follow), ("--tshark", a.tshark), ("--data-dir", a.data_dir),
                      ("--done", a.done), ("--active", a.active)):
        if val: main += [flag, str(val)]
    for ip in a.main_ip or []: main += ["--main-ip", ip]
    for pt in a.main_port or []: main += ["--main-port", str(pt)]
    for flag, on in (("--pcapng-pipe", a.pcapng_pipe), ("--assume-aligned", a.assume_aligned), ("--dry", a.dry), ("--overwrite", a.overwrite),
                     ("--no-report", a.no_report), ("--no-log", a.no_log)):
        if on: main.append(flag)
    return local, main


def split_live(a):
    """Mở 2 cửa sổ console riêng, chạy độc lập: server local (log laster_local.log) và server chính (log laster_server.log)."""
    local, main = live_commands(a)
    flags = subprocess.CREATE_NEW_CONSOLE
    subprocess.Popen(local, cwd=ROOT, creationflags=flags)
    time.sleep(0.5)
    subprocess.Popen(main, cwd=ROOT, creationflags=flags)
    print("đã mở 2 cửa sổ console độc lập:")
    print("  [1] server local :", " ".join(local[2:]))
    print("  [2] server chính :", " ".join(main[2:]))
    print("đóng cửa sổ nào thì dừng phần đó. Muốn chạy chung 1 cửa sổ: thêm --single")


def cmd_live(a):
    import server_capture as cap
    data_dir = os.path.abspath(a.data_dir or ASSET)
    a.data_dir = data_dir
    tshark = a.tshark or find_tshark()
    if tshark and not (os.path.isfile(tshark) or shutil.which(tshark)):
        sys.exit(f"không thấy tshark tại: {tshark}  (kiểm tra --tshark, hoặc cài Wireshark và tick 'TShark')")
    if a.list:
        if not tshark: sys.exit("không tìm thấy tshark (cài Wireshark, tick 'TShark') hoặc dùng --tshark ĐƯỜNG_DẪN")
        sys.exit(subprocess.call([tshark, "-D"]))
    sources = [bool(a.iface), bool(a.file), bool(a.follow), bool(a.stdin)]
    if sum(sources) != 1:
        sys.exit("chọn đúng 1 nguồn: --iface SỐ | --file FILE | --follow FILE | --stdin   (xem card mạng: live --list)")

    serving = a.serve or (not a.no_serve and not a.file)
    if serving and not a.single and not a.stdin and os.name == "nt":
        return split_live(a)                                 # Windows: 2 cửa sổ console độc lập (server local / server chính)
    if not a.no_log:
        start_logging("server", "local" if serving else None)   # chạy chung 1 tiến trình: luồng chính = bắt gói, luồng khác = server
    if serving:
        apply_server_env(a)
        import server_server
        handled = server_server.handled_types()
    else:
        os.makedirs(data_dir, exist_ok=True)
        handled = cap.handlers_from_source(os.path.join(HERE, "server_server.py"))

    ips = set(a.main_ip or cap.DEFAULT_SERVER_IPS)
    ports = set(a.main_port or [])
    applier = cap.Applier(data_dir, handled, a.dry, nums(a.done), nums(a.active), a.overwrite)
    router = cap.Router(applier, ips, ports, assume_aligned=bool(a.file) or a.assume_aligned)
    print(f"DỮ LIỆU = {data_dir}{'  (CHỈ BÁO CÁO, không ghi)' if a.dry else ''}")
    print("server chính: " + (", ".join(sorted(ips)) if ips else "TỰ NHẬN từ gói đầu của game") +
          (f" cổng {sorted(ports)}" if ports else "") + f" | server local có handler riêng cho {len(handled)} loại gói")

    proc, stop = None, threading.Event()
    if serving:
        server_server.serve(block=False)
    try:
        if a.file:
            cap.run(cap.iter_file(a.file), router)
        elif a.follow:
            print(f"theo dõi {a.follow} (Ctrl+C để dừng)")
            cap.run(cap.iter_follow(a.follow, stop), router)
        elif a.stdin:
            cap.run(cap.iter_stdin(), router)
        else:
            if not tshark: sys.exit("không tìm thấy tshark (cài Wireshark, tick 'TShark') hoặc dùng --tshark ĐƯỜNG_DẪN")
            packets, proc = cap.open_iface(a.iface, ips, tshark, a.pcapng_pipe)
            print("đang bắt trực tiếp... (Ctrl+C để dừng). Hãy mở game và ĐĂNG NHẬP MỚI để thấy cả gói SYN.")
            cap.run(packets, router)
        if serving:                                         # nguồn đã hết (vd --file): vẫn giữ server chạy để test
            print("đã đọc hết nguồn; server local vẫn chạy (Ctrl+C để dừng)")
            while True: time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if proc: proc.terminate()
    if not a.no_report:
        applier.report()


def find_tshark():
    for name in ("tshark", "tshark.exe"):
        p = shutil.which(name)
        if p: return p
    for p in (r"C:\Program Files\Wireshark\tshark.exe", r"C:\Program Files (x86)\Wireshark\tshark.exe",
              "/usr/bin/tshark", "/usr/local/bin/tshark"):
        if os.path.isfile(p): return p
    return None


# ====================================================================== dump
def cmd_dump(a):
    import server_capture as cap
    applier = cap.dump_file(a.file, os.path.abspath(a.out), set(a.main_ip or ()), set(a.main_port or ()))
    applier.report()


# ====================================================================== db
def cmd_db(a):
    import server_db
    args = list(a.args)
    if a.db: args += ["--db", a.db]
    server_db.cli(args, DB_FILE)


# ====================================================================== verify / compare / play (kiểm tra dữ liệu)
def cmd_verify(a):
    import server_verify as V
    d = os.path.abspath(a.dir or ASSET)
    if not os.path.isdir(d): sys.exit(f"không thấy thư mục dữ liệu: {d}")
    if a.net:
        res = V.net_check(d, os.path.abspath(__file__), sys.executable, {int(x) for x in a.map} if a.map else None)
        if a.tsv:
            for r in res:
                ok = lambda v: "-" if v is None else ("1" if v else "0")
                print("\t".join(["N", str(r["map"]), ok(r["map_ok"]), ok(r["npc_ok"]), ok(r["world_ok"]), " ; ".join(r["detail"]).replace("\t", " ")]))
            print("S\t" + V.format_net(res)[-1])
        else:
            print("\n".join(V.format_net(res)))
        return
    rows = V.scan(d, set(a.category) if a.category else None)
    if a.tsv:
        print("\n".join(V.format_tsv(rows)))
        for line in V.summary(rows): print("S\t" + line)
        return
    for r in rows:
        mark = {"OK": "  ok ", "CẢNH BÁO": "CANH?", "LỖI": " LỖI "}[r["status"]]
        print(f"[{mark}] {r['cat']:9} {r['rel']}  {r['size']}B  sha256={r['sha'][:16]}  {r['group']}  | {r['info']}")
    print()
    print("\n".join(V.summary(rows)))


def cmd_compare(a):
    import server_verify as V
    print(V.compare_files(os.path.abspath(a.dir or ASSET), a.a, a.b))


def cmd_play(a):
    import server_verify as V
    d = os.path.abspath(a.dir or ASSET)
    if a.clear:
        print("đã gỡ phát thử" if V.clear_override(d) else "không có phát thử nào đang bật"); return
    if a.map is None and a.npc is None and a.world is None:
        ov = V.read_override(d)
        print(f"phát thử hiện tại: {ov}" if ov else "không có phát thử nào đang bật"); return
    ov = V.write_override(d, a.map, a.npc, a.world)
    print(f"đã bật phát thử {ov}: server local sẽ dùng các file này ở LẦN VÀO GAME TIẾP THEO (vào lại map để thấy). Gỡ: play --clear")


# ====================================================================== npc
def cmd_npc(a):
    import gzip
    import server_proto
    raw = open(a.file, "rb").read()
    if raw[:2] == b"\x1f\x8b": raw = gzip.decompress(raw)
    npcs = server_proto.decode_npcs(raw)
    print(json.dumps(npcs, ensure_ascii=False, indent=1))


# ====================================================================== gui (ApkToolGui.java)
def cmd_gui(a):
    src = os.path.join(GUI_DIR, "ApkToolGui.java")
    if not os.path.isfile(src): sys.exit(f"không thấy {src}")
    cls = os.path.join(GUI_DIR, "ApkToolGui.class")
    if a.rebuild or not os.path.isfile(cls) or os.path.getmtime(cls) < os.path.getmtime(src):
        javac = shutil.which("javac")
        if not javac and os.environ.get("JAVA_HOME"):
            cand = os.path.join(os.environ["JAVA_HOME"], "bin", "javac.exe" if os.name == "nt" else "javac")
            javac = cand if os.path.isfile(cand) else None
        if not javac: sys.exit("không tìm thấy javac (cần cài JDK và thêm vào PATH)")
        print("biên dịch ApkToolGui.java ...")
        r = subprocess.run([javac, "-encoding", "UTF-8", "-d", GUI_DIR, src])
        if r.returncode != 0: sys.exit("biên dịch lỗi")
    for need, hint in ((os.path.join(DATA, "apktool_3.0.3.jar"), "chép apktool_3.0.3.jar vào data\\"),
                       (os.path.join(APK_DIR, "server_1_Android_v37.apk"), "chép APK gốc server_1_Android_v37.apk vào apk\\")):
        if not os.path.isfile(need): print(f"[!] thiếu {need}  ->  {hint}")
    java = shutil.which("javaw") if os.name == "nt" else None
    java = java or shutil.which("java")
    if not java: sys.exit("không tìm thấy java (cần cài JRE/JDK và thêm vào PATH)")
    subprocess.Popen([java, f"-Dserver.root={ROOT}", "-cp", GUI_DIR, "ApkToolGui"], cwd=ROOT)
    print("đã mở giao diện ApkTool")


# ====================================================================== migrate
def migrate_apk_files(dry):
    """APK build ra / keystore / APK gốc nằm ở chỗ cũ (data\\, App\\) -> chuyển vào apk\\ (không ghi đè file đã có)."""
    moves = []
    for base in (DATA, os.path.join(ROOT, "App")):
        moves += [(os.path.join(base, "server_local.apk"), os.path.join(APK_DIR, "server_local.apk")),
                  (os.path.join(base, "server_local.apk.idsig"), os.path.join(APK_DIR, "server_local.apk.idsig")),
                  (os.path.join(base, "server_local.apk"), os.path.join(APK_DIR, "server_local.apk")),
                  (os.path.join(base, "server.keystore"), os.path.join(APK_DIR, "server.keystore")),
                  (os.path.join(base, "server.keystore"), os.path.join(APK_DIR, "server.keystore")),
                  (os.path.join(base, "server_1_Android_v37.apk"), os.path.join(APK_DIR, "server_1_Android_v37.apk"))]
    n = 0
    for src, dst in moves:
        if not os.path.isfile(src): continue
        if os.path.exists(dst):
            print(f"  bỏ qua {src} (đã có {dst})"); continue
        print(f"  {'(thử) ' if dry else ''}chuyển {src} -> {dst}")
        if not dry:
            os.makedirs(APK_DIR, exist_ok=True); shutil.move(src, dst)
        n += 1
    return n


def cmd_migrate(a):
    n_apk = migrate_apk_files(a.dry)
    if n_apk: print(f"{'(thử) ' if a.dry else ''}đã chuyển {n_apk} file APK / keystore vào {APK_DIR}")
    old = os.path.abspath(a.old or os.path.join(ROOT, "App", "decoded", "unknown"))
    if not os.path.isdir(old):
        print(f"(không thấy thư mục dữ liệu cũ: {old} - bỏ qua phần dữ liệu server)"); return
    n_new = n_skip = 0
    for root, _, files in os.walk(old):
        for f in files:
            sp = os.path.join(root, f)
            dp = os.path.join(ASSET, os.path.relpath(sp, old))
            if os.path.exists(dp): n_skip += 1; continue
            if not a.dry:
                os.makedirs(os.path.dirname(dp), exist_ok=True)
                (shutil.move if a.move else shutil.copy2)(sp, dp)
            n_new += 1
    print(f"{'(thử) ' if a.dry else ''}{'đã chuyển' if a.move else 'đã chép'} {n_new} file từ {old} -> {ASSET}; bỏ qua {n_skip} file đã có")


# ====================================================================== paths
def cmd_paths(a):
    rows = (("Gốc dự án", ROOT), ("Mã nguồn + CSDL", HERE), ("CSDL người chơi", DB_FILE), ("Log (laster_local.log, laster_server.log)", LOG_DIR), ("Dữ liệu (data)", DATA),
            ("Dữ liệu server (map, npc, ...)", ASSET), ("APK giải nén", DECODE), ("APK gốc + APK build ra", APK_DIR),
            ("ApkToolGui.java", GUI_DIR), ("apksigner", os.path.join(ROOT, "bin", "36.1.0", "apksigner.bat")),
            ("APK gốc", os.path.join(APK_DIR, "server_1_Android_v37.apk")), ("apktool", os.path.join(DATA, "apktool_3.0.3.jar")))
    for name, p in rows:
        print(f"{name:34} {'[có]  ' if os.path.exists(p) else '[thiếu]'} {p}")
    print(f"{'tshark':34} {'[có]  ' if find_tshark() else '[thiếu]'} {find_tshark() or '(cài Wireshark, tick TShark)'}")


# ====================================================================== dòng lệnh
def build_parser():
    ap = argparse.ArgumentParser(prog="server_live.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", metavar="lệnh")

    def server_opts(p):
        p.add_argument("--ip", help="IP của máy này mà client kết nối tới (mặc định: tự nhận IP LAN)")
        p.add_argument("--port", type=int, help="cổng server local (mặc định 30000)")
        p.add_argument("--data-dir", help="thư mục dữ liệu game (mặc định: data\\server)")
        p.add_argument("--boss-hien", action="store_true", help="thử nghiệm: NPC đánh nhau luôn hiện")
        p.add_argument("--lech-duong", help="thử nghiệm: dịch ô đích chỉ đường, vd -1,0")

    s = sub.add_parser("serve", help="chạy server local", description="Chạy server game local.")
    server_opts(s); s.add_argument("--no-log", action="store_true", help="không ghi file log trong logs\\"); s.set_defaults(fn=cmd_serve)

    l = sub.add_parser("live", help="bắt gói trực tiếp / đọc pcapng + áp dụng + (mặc định) chạy server",
                       description="Bắt gói và áp dụng dữ liệu mới vào data\\server ngay. Nguồn: --iface | --file | --follow | --stdin.")
    server_opts(l)
    l.add_argument("--list", action="store_true", help="liệt kê card mạng (tshark -D) rồi thoát")
    l.add_argument("--iface", help="số/tên card mạng để bắt trực tiếp qua tshark (xem --list)")
    l.add_argument("--file", help="đọc 1 file pcap/pcapng (đọc hết rồi dừng; thêm --serve để chạy server sau đó)")
    l.add_argument("--follow", help="đọc file pcapng đang được Wireshark ghi (theo dõi liên tục)")
    l.add_argument("--stdin", action="store_true", help="đọc luồng pcapng từ stdin (cmd.exe: dumpcap ... -w - | python server_live.py live --stdin)")
    l.add_argument("--tshark", help="đường dẫn tshark nếu không tự tìm thấy")
    l.add_argument("--pcapng-pipe", action="store_true", help="với --iface: lấy pcapng qua ống thay vì văn bản (có thể bị trễ)")
    l.add_argument("--main-ip", action="append", help="IP server CHÍNH cần bắt (có thể lặp lại; mặc định tự nhận)")
    l.add_argument("--main-port", action="append", type=int, help="cổng server chính (tùy chọn)")
    l.add_argument("--serve", action="store_true", help="chạy server local cả khi nguồn là --file")
    l.add_argument("--no-serve", action="store_true", help="chỉ bắt, không chạy server local")
    l.add_argument("--dry", action="store_true", help="chỉ báo cáo, không ghi file")
    l.add_argument("--overwrite", action="store_true", help="dữ liệu mới khác dữ liệu cũ cùng tên thì ghi đè (giữ bản cũ .old); mặc định ghi cạnh .new")
    l.add_argument("--done", default="", help="nhiệm vụ đã xong lúc bắt đầu, vd 1111,1112 (mặc định tự nhận từ gói vào game)")
    l.add_argument("--active", default="", help="nhiệm vụ đang làm lúc bắt đầu, vd 1113")
    l.add_argument("--assume-aligned", action="store_true", help="chấp nhận luồng bắt giữa chừng (không có gói SYN); --file luôn bật sẵn")
    l.add_argument("--single", action="store_true", help="chạy server local và bắt gói chung 1 cửa sổ (mặc định trên Windows: tách 2 cửa sổ)")
    l.add_argument("--no-report", action="store_true", help="không in báo cáo cuối")
    l.add_argument("--no-log", action="store_true", help="không ghi file log trong logs\\")
    l.set_defaults(fn=cmd_live)

    d = sub.add_parser("dump", help="dump toàn bộ gói của 1 file pcapng", description="Dump mọi gói ra thư mục (packets/, index.jsonl, blobs/, summary.txt + map/ npc/ ... tách sẵn).")
    d.add_argument("file", help="file .pcap / .pcapng"); d.add_argument("out", help="thư mục xuất")
    d.add_argument("--main-ip", action="append"); d.add_argument("--main-port", action="append", type=int)
    d.set_defaults(fn=cmd_dump)

    b = sub.add_parser("db", help="quản trị cơ sở dữ liệu", description=__import__("server_db").CLI_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    b.add_argument("args", nargs=argparse.REMAINDER, help="lệnh db (accounts, actors, passwd, ban, ...)")
    b.add_argument("--db", help="đường dẫn file .db khác"); b.set_defaults(fn=cmd_db)

    n = sub.add_parser("npc", help="giải mã file NPC ra JSON"); n.add_argument("file", help="npc\\<id>.bin (hoặc blob đã giải nén)"); n.set_defaults(fn=cmd_npc)

    g = sub.add_parser("gui", help="mở giao diện ApkTool", description="Biên dịch (nếu cần) và mở bin\\ApkToolGui\\ApkToolGui.java.")
    g.add_argument("--rebuild", action="store_true", help="biên dịch lại dù đã có .class"); g.set_defaults(fn=cmd_gui)

    m = sub.add_parser("migrate", help="chuyển APK/keystore vào apk\\ và dữ liệu server từ thư mục cũ sang data\\server")
    m.add_argument("--old", help="thư mục cũ (mặc định App\\decoded\\unknown)"); m.add_argument("--move", action="store_true", help="chuyển thay vì chép")
    m.add_argument("--dry", action="store_true"); m.set_defaults(fn=cmd_migrate)

    v = sub.add_parser("verify", help="quét + kiểm chứng từng file dữ liệu (SHA-256, nhóm file trùng)",
                       description="Quét toàn bộ data\\server: kiểm tra từng file, tính SHA-256, nhóm các file có cùng nội dung. --net: chạy server tạm và so SHA-256 dữ liệu server GỬI với file trên đĩa.")
    v.add_argument("--dir", help="thư mục dữ liệu (mặc định data\\server)")
    v.add_argument("--category", action="append", help="chỉ quét loại này (map, map-json, npc, world, battle, ...); lặp lại được")
    v.add_argument("--net", action="store_true", help="kiểm chứng qua server local tạm (gửi thật rồi so SHA-256)")
    v.add_argument("--map", action="append", help="với --net: chỉ kiểm map này (lặp lại được)")
    v.add_argument("--tsv", action="store_true", help="xuất dạng bảng tab cho giao diện"); v.set_defaults(fn=cmd_verify)

    c = sub.add_parser("compare", help="so sánh 2 file dữ liệu từng byte", description="So sánh 2 file: SHA-256, nội dung giải nén, byte khác đầu tiên, khác biệt trường JSON / NPC.")
    c.add_argument("a", help="file A (đường dẫn tương đối trong data\\server hoặc tuyệt đối)"); c.add_argument("b", help="file B")
    c.add_argument("--dir", help="thư mục dữ liệu"); c.set_defaults(fn=cmd_compare)

    y = sub.add_parser("play", help="chọn file để server local phát thử", description="Ghi .override.json: server local gửi map / NPC / nhóm quái được chọn ở lần vào game tiếp theo.")
    y.add_argument("--map", type=int, help="id bản đồ cho nhân vật vào (file map\\<id>.m)")
    y.add_argument("--npc", type=int, help="id file npc\\<id>.bin dùng cho NPC")
    y.add_argument("--world", type=int, help="id file world\\<id>.bin dùng cho nhóm quái")
    y.add_argument("--clear", action="store_true", help="gỡ phát thử"); y.add_argument("--dir", help="thư mục dữ liệu"); y.set_defaults(fn=cmd_play)

    p = sub.add_parser("paths", help="in đường dẫn đang dùng"); p.set_defaults(fn=cmd_paths)
    return ap


def main():
    ap = build_parser()
    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help(); return
    a.fn(a)


if __name__ == "__main__":
    main()
