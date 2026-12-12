# Server local Phong Vân Truyền Kỳ (PVTK)

Bộ công cụ: giải nén / sửa IP / build / ký APK, bắt dữ liệu từ server chính (Wireshark) và chạy server local để test.

> **Chỉ có MỘT file được chạy: `server\server_live.py`.** Các file `.py` khác trong `server\` là module con, không chạy riêng
> (chạy riêng sẽ báo lỗi). Không cần chạy `run.bat` nữa.

## 1. Cấu trúc thư mục

```
(gốc dự án)
├─ README.md
├─ .gitignore
├─ logs\                     log mỗi lần chạy (laster_local.log, laster_server.log và các bản .gz)
├─ server\                   mã nguồn + cơ sở dữ liệu người chơi
│   ├─ server_live.py        FILE DUY NHẤT ĐƯỢC CHẠY
│   ├─ server.db             cơ sở dữ liệu người chơi (SQLite)
│   └─ (các file module con, không chạy riêng)
├─ data\
│   ├─ apktool_3.0.3.jar        apktool                      (bạn chép vào)
│   ├─ server\                  dữ liệu server bắt từ server chính (map, npc, ảnh, sprite, nhiệm vụ, ...)
│   └─ decoded\                 APK đã giải nén bằng apktool
├─ apk\
│   ├─ server_1_Android_v37.apk   APK gốc                      (bạn chép vào)
│   ├─ server_local.apk         APK sau khi build + ký       (sinh ra)
│   └─ server.keystore          keystore
└─ bin\
    ├─ 36.1.0\               công cụ Android build-tools (apksigner.bat, zipalign) - giữ nguyên
    └─ ApkToolGui\           ApkToolGui.java (giao diện) + file .class sau khi biên dịch
```

## 2. Mô tả file

| File | Chức năng |
|---|---|
| `server\server_live.py` | File chạy duy nhất. Gồm các lệnh: chạy server local, bắt gói trực tiếp từ Wireshark và áp dụng dữ liệu vào `data\server`, dump file pcapng, quản trị cơ sở dữ liệu, giải mã NPC, mở giao diện APK, chuyển dữ liệu từ thư mục cũ, in đường dẫn. |
| `server\server.db` | Cơ sở dữ liệu người chơi: tài khoản, nhân vật, vị trí, chỉ số (kể cả điểm thuộc tính đã cộng), túi đồ, kỹ năng, tiến độ nhiệm vụ. Tự nâng cấp từ bản cũ khi chạy server (giữ nguyên dữ liệu). |
| `bin\ApkToolGui\ApkToolGui.java` | Giao diện: giải nén APK, đổi IP server, đổi package, đổi tên ứng dụng, build, căn chỉnh, ký APK; tab "Server live" có 2 terminal độc lập (server local, server chính) với nút chạy / dừng / khởi động lại riêng; tab "Kiểm tra dữ liệu" quét, kiểm chứng, so sánh và phát thử từng file dữ liệu. |
| `logs\laster_local.log`, `logs\laster_server.log` | Log lần chạy mới nhất của server local và của server chính (bắt gói). Mỗi lần chạy mới, log cũ được nén thành `logs\local_<ngày>-<số>.log.gz` / `logs\server_<ngày>-<số>.log.gz` (giống server Minecraft). |
| `apk\...` | Chứa APK gốc `server_1_Android_v37.apk`, APK build ra `server_local.apk` và khóa ký `server.keystore`. |
| `apk\server.keystore` | Khóa ký APK. Bản cập nhật APK phải ký cùng khóa nên đừng làm mất. Alias bên trong vẫn là `pvtk` (alias nằm trong keystore, không đổi được bằng cách đổi tên file). |
| `data\...` | Dữ liệu đầu vào và dữ liệu sinh ra (xem mục 5). |

Các file còn lại trong `server\` là module con, không mô tả và không chạy riêng.

## 3. Chuẩn bị

1. Python 3.10 trở lên.
2. JDK (có `javac`) để biên dịch giao diện APK; Java trong PATH.
3. Wireshark có tick **TShark** (và Npcap) nếu muốn bắt gói trực tiếp. Bắt gói thường cần chạy terminal bằng quyền Administrator.
4. Chép APK gốc `server_1_Android_v37.apk` vào `apk\` và `apktool_3.0.3.jar` vào `data\`. Giữ nguyên `bin\36.1.0\`.

Kiểm tra mọi đường dẫn:

```
python server\server_live.py paths
```

## 4. Cách chạy

Chạy tất cả lệnh từ thư mục gốc dự án. Xem trợ giúp từng lệnh: `python server\server_live.py <lệnh> --help`.

### 4.1. Giao diện APK (giải nén, đổi IP, build, ký)

```
python server\server_live.py gui
```

Tự biên dịch `bin\ApkToolGui\ApkToolGui.java` (lần đầu hoặc khi file đổi) rồi mở giao diện. Tab **Server live** có 2 terminal chạy độc lập,
mỗi bên một ô log và nút Chạy / Dừng / Khởi động lại riêng: **Server local** (`serve`) và **Server chính** (`live --iface N --no-serve`, bắt gói Wireshark).
Nút "Liệt kê card mạng" cho biết số card để điền; "Chạy cả hai" bật lần lượt cả hai. Thứ tự dùng:
giải nén `apk\server_1_Android_v37.apk` vào `data\decoded` → đổi IP / package / tên ứng dụng → build và ký ra `apk\server_local.apk`.
Giải nén lại chỉ xóa `data\decoded`, **không** động tới `data\server`. Biên dịch lại bắt buộc: thêm `--rebuild`.

### 4.2. Chạy server local

```
python server\server_live.py serve
python server\server_live.py serve --ip 192.168.1.77 --port 30000
```

Mặc định tự nhận IP LAN của máy và cổng 30000. IP này là địa chỉ client được báo để nối lại sau bước đăng nhập; nếu sai client báo mất kết nối. Máy có nhiều card mạng (VPN, hotspot) thì chỉ rõ bằng `--ip`.

### 4.3. Bắt dữ liệu từ server chính và áp dụng vào server local NGAY

```
python server\server_live.py live --list                 # xem số card mạng
python server\server_live.py live --iface 5              # bắt trực tiếp + chạy server local; trên Windows tự TÁCH 2 cửa sổ console độc lập
python server\server_live.py live --iface 5 --single     # chạy chung 1 cửa sổ
python server\server_live.py live --iface 5 --no-serve   # chỉ bắt, không chạy server (đúng phần "server chính")
python server\server_live.py live --follow capture.pcapng   # đọc file Wireshark đang ghi dở
python server\server_live.py live --file capture.pcapng     # đọc 1 file có sẵn (đọc hết rồi dừng)
python server\server_live.py live --file capture.pcapng --serve   # đọc xong chạy luôn server
```

- Mở game và **đăng nhập mới sau khi bắt đã chạy** (cần thấy gói đầu kết nối). Server game được tự nhận từ gói đầu tiên; file pcapng bắt giữa chừng vẫn đọc được.
- Dữ liệu mới được ghi vào `data\server` rồi server local tự nạp lại trong khoảng 1 giây (dòng `[nạp nóng]`), không cần khởi động lại. Map hoặc NPC mới thì client vào lại map đó mới thấy.
- Tùy chọn hay dùng: `--overwrite` (dữ liệu mới khác dữ liệu cũ cùng tên thì ghi đè, giữ bản cũ thành `.old`; mặc định ghi cạnh thành `.new`), `--dry` (chỉ báo cáo, không ghi), `--done 1111,1112` (tiến độ nhiệm vụ lúc bắt đầu, mặc định tự nhận), `--main-ip IP` (chỉ bắt 1 địa chỉ server chính), `--tshark ĐƯỜNG_DẪN`.
- Kết thúc (Ctrl+C hoặc hết file) in báo cáo: diễn biến tiến độ nhiệm vụ, loại gói, danh sách file mới và file khác nội dung.
- PowerShell làm hỏng dữ liệu nhị phân khi dùng ống `|`; dùng `--iface` hoặc `--follow`. Với `cmd.exe` có thể dùng `dumpcap ... -w - | python server\server_live.py live --stdin`.

Hai cửa sổ chạy độc lập: cửa sổ **server local** (log `logs\laster_local.log`) và cửa sổ **server chính** (log `logs\laster_server.log`). Đóng cửa sổ nào thì dừng phần đó; server local vẫn tự nạp dữ liệu mới do server chính ghi vào `data\server`. Thêm `--no-log` nếu không muốn ghi log.

### 4.4. Export dữ liệu từ file pcapng

```
python server\server_live.py live --file capture.pcapng --no-serve --data-dir C:\ra\thu_muc   # chỉ lấy dữ liệu có cấu trúc
python server\server_live.py dump capture.pcapng C:\ra\dump                                 # dump TOÀN BỘ gói
python server\server_live.py npc data\server\npc\31184.bin > npc.json                       # xem / sửa NPC dạng JSON
```

`dump` ghi: `packets\` (mỗi gói một file), `index.jsonl`, `blobs\` (khối GZIP đã giải nén), `summary.txt`, kèm các thư mục dữ liệu ở mục 5.

### 4.5. Kiểm tra, so sánh và phát thử dữ liệu

Mỗi lần vào một map, server chính gửi file với id bản sao khác nhau (30950, 30951, ...). Công cụ này cho biết file nào thật sự khác nhau.

```
python server\server_live.py verify                       # quét toàn bộ data\server, kiểm tra từng file, SHA-256, nhóm file trùng nội dung
python server\server_live.py verify --category npc        # chỉ 1 loại (map, map-json, npc, world, battle, mapimg, sprite, mission, ...)
python server\server_live.py verify --net                 # kiểm chứng qua server local: gửi thật rồi so SHA-256 với file trên đĩa
python server\server_live.py compare npc\30950.bin npc\30952.bin     # so sánh 2 file từng byte
python server\server_live.py play --map 30950             # server local phát thử map 30950 (kèm npc, world cùng id)
python server\server_live.py play --map 30950 --npc 30952 --world 30951   # ghép các file khác nhau để thử
python server\server_live.py play --clear                 # gỡ phát thử
```

- **Nhóm trùng nội dung:** các file cùng loại có nội dung thật giống nhau được xếp chung một nhóm (G1, G2...). SHA-256 nội dung tính sau khi giải nén GZIP, và bỏ các phần đổi theo phiên: id bản sao, ô vào, lời nhắc ngẫu nhiên (`tip`) của file `.json`, dấu hiệu nhiệm vụ (`sign`) của NPC (đổi theo tiến độ nhân vật).
- **Kiểm tra từng file:** giải nén được GZIP, định dạng đọc được, NPC nằm trong bản đồ, nhóm quái có file trận đánh tương ứng, `mapId` trong `.json` khớp tên file, ...
- **Phát thử:** ghi `data\server\.override.json`. Ở lần vào game tiếp theo server local luôn vào map đó và gửi file NPC / nhóm quái đã chọn, kể cả khi nhân vật đang đứng ở map khác. Server in `[phát thử] ...` và `[gửi] map/...  sha256=...` cho từng khối dữ liệu đã gửi, để đối chiếu với SHA-256 trong công cụ.
- **`--net`:** chạy một server tạm (cơ sở dữ liệu tạm, cổng ngẫu nhiên, không đụng `server.db` và không ghi đè file phát thử của bạn), vào từng map rồi so SHA-256.
- Trong giao diện: tab **Kiểm tra dữ liệu** có bảng, bộ lọc loại / từ khóa / chỉ nhóm trùng / chỉ cảnh báo, nút So sánh 2 file đã chọn, Phát thử, Gỡ phát thử và Kiểm chứng qua server local.

### 4.6. Cơ sở dữ liệu người chơi

```
python server\server_live.py db accounts
python server\server_live.py db actors
python server\server_live.py db passwd <tài khoản> <mật khẩu mới>
python server\server_live.py db backup D:\sao_luu.db
```

Xem đủ lệnh: `python server\server_live.py db --help`.

### 4.7. Chuyển file từ bố cục cũ

APK build + ký luôn được ghi vào `apk\` (tên mặc định `apk\server_local.apk`; nếu ô "APK đã ký" chỉ có tên file thì cũng vào `apk\`). File build ở chỗ cũ như `data\PVTK_local.apk` được `migrate` chuyển sang `apk\server_local.apk`.

```
python server\server_live.py migrate --dry          # xem trước
python server\server_live.py migrate                # chuyển data\PVTK_local.apk, keystore, APK gốc cũ vào apk\; chép App\decoded\unknown -> data\server (không ghi đè file đã có)
python server\server_live.py migrate --move         # dữ liệu server: chuyển thay vì chép
```

## 5. Dữ liệu trong `data\server` (file được export)

| Thư mục | Nội dung |
|---|---|
| `map\<id>.m`, `map\<id>.json` | Bản đồ (GZIP) và thông tin: orgMapID, vị trí vào, tên, lời nhắc, thời tiết |
| `npc\<id>.bin` | Danh sách NPC của map (GZIP) |
| `world\<id>.bin` | Nhóm quái và quái của map (cần để đánh quái) |
| `battle\<nhóm>.bin` | Kết quả trận đánh theo nhóm quái (thưởng, quái đã giết) |
| `mapimg\<id>.bin` | Ảnh map / bảng màu |
| `player\bag.bin`, `player\skills.bin` | Túi đồ và kỹ năng ban đầu của nhân vật mới (bắt từ gói vào game của nhân vật chưa làm nhiệm vụ nào); server gán cho mọi nhân vật tạo mới |
| `sprite\...` | Dữ liệu sprite NPC (skin) |
| `anires\...` | Tài nguyên ani (skin) |
| `mission\...` | Trả lời nhiệm vụ theo tiến độ (`<loại>_<npc>_<nhiệm vụ>__d<xong>.a<đang làm>.bin`) |
| `replay\<loại>\...` | Trả lời phát lại cho các gói chưa có xử lý riêng |
| `.reload` | File báo cho server nạp lại dữ liệu (tự sinh) |
| `.override.json` | File phát thử: map / npc / world mà server local sẽ gửi (do `play` hoặc tab Kiểm tra dữ liệu tạo, `play --clear` để gỡ) |

## 6. Chuyển từ cấu trúc cũ sang cấu trúc này

1. Giải nén bản mới vào thư mục dự án, giữ nguyên `bin\36.1.0\`.
2. Xóa các file cũ: `run.bat`, `ApkToolGui.java` (ở gốc), `server\pvtk_*.py`, `server\pvtk.db*`, `apk\pvtk.keystore`, `apk\PVTK_local.apk.idsig`.
3. Chuyển dữ liệu: `python server\server_live.py migrate`.
4. Giải nén lại APK bằng giao diện (kết quả vào `data\decoded`). Nếu bạn đã có thư mục `data\decode` từ bản trước thì đổi tên thành `data\decoded` hoặc xóa đi giải nén lại. Cơ sở dữ liệu và keystore đã được đổi tên sẵn (`server\server.db`, `apk\server.keystore`).
5. Biến môi trường đã đổi tên: `PVTK_IP`, `PVTK_PORT`, `PVTK_BOSS_HIEN`, `PVTK_LECH_DUONG` thành `SERVER_IP`, `SERVER_PORT`, `SERVER_BOSS_HIEN`, `SERVER_LECH_DUONG`.
6. Giao diện lưu cấu hình ở nơi mới nên lần đầu cần nhập lại mật khẩu keystore (alias giữ nguyên là `pvtk`).
