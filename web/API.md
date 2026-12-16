> Lưu ý: nội dung chỉ chạy local không public ra web.

# API dashboard (api/handler.js)

Cần `server.db` phiên bản 7 (chạy server game bản mới một lần để nâng cấp). API chỉ đọc/ghi dòng dữ liệu, không sửa cấu trúc bảng.

Phiên đăng nhập dùng cookie HttpOnly. Lỗi trả về `{"message": "..."}`. Dữ liệu chưa có thì endpoint trả rỗng và giao diện hiện "Chờ cập nhật".

**Giới hạn request lỗi** (theo địa chỉ máy gọi): tối đa 3 lỗi/phút, 20 lỗi/giờ, 50 lỗi/ngày. Vượt mức thì mọi thao tác POST (trừ đăng xuất) bị chặn với mã 429 kèm thời gian chờ. Không tính: 429, 501 (tính năng chưa có) và 401 của `/api/me` khi chưa đăng nhập. Bộ đếm nằm trong bộ nhớ, khởi động lại thì xóa.

| Endpoint | Bảng / cột trong server.db |
|---|---|
| `POST /api/register` `{u,e,p,p2}` | ghi `accounts`: username, pw_salt, pw_hash, pw_iter, ukey, email, created_at |
| `POST /api/login` `{u,p}` | đọc `accounts`, cập nhật last_login |
| `GET /api/me` | `accounts`: username, email, created_at, last_login |
| `POST /api/password` `{password}` | cập nhật pw_salt, pw_hash, pw_iter |
| `POST /api/logout` | xóa phiên |
| `GET /api/status` | đếm `accounts`, `actors`, cấp trung bình |
| `GET /api/rank` | `actors`: top cấp độ |
| `GET /api/characters` | `actors` + `actor_stats` (kinh nghiệm, HP, MP, bạc, lá, KNB) + `actors.bag` (đồ mặc, hành trang) + `missions` + `actor_pets` của tài khoản đang đăng nhập |

Trả rỗng (chờ cập nhật): `/api/events`, `/api/news`, `/api/items`, `/api/calc`, `/api/checkin/rewards`, `/api/faq`, `/api/downloads`. Trả 501: `POST /api/checkin`, `/api/redeem`, `/api/tickets`.
