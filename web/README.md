> Lưu ý: nội dung chỉ chạy local không public ra web.

# Dashboard (React + API Node, một dự án)

Cấu trúc: `Extrack\server\` (code game + server.db), `Extrack\web\` (giao diện React, API trong `api\handler.js`).

1. **Sao lưu** `server\server.db`, dừng server game, dùng `server_db.py` mới nhất của bạn (DB phiên bản 7); gói này không kèm file đó. Xóa `web\api\server_api.py` và `web\api\requirements.txt` của bản Python cũ.
2. `cd web`, `npm install` (cần Node.js LTS; gói `better-sqlite3` tải sẵn bản dựng cho Windows).
3. `npm run dev` để chạy, hoặc `npm run build` rồi `npm start`. API chạy chung một tiến trình, chỉ nghe trên máy này.

Địa chỉ: `/` (dash), `/player/` (nhân vật, cần đăng nhập), `/giftcode/`. Địa chỉ khác hiện trang 404.
Đổi đường dẫn DB: đặt biến môi trường `SERVER_DB`.
