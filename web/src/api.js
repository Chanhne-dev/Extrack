// Lưu ý: nội dung chỉ chạy local không public ra web.
// Mọi dữ liệu đều lấy từ server qua /api. Không có dữ liệu mẫu trong mã nguồn.
const BASE = import.meta.env.VITE_API_URL || "";

async function http(path, opts = {}) {
  const r = await fetch(BASE + path, { credentials: "include", headers: { "Content-Type": "application/json" }, ...opts, body: opts.body && JSON.stringify(opts.body) });
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new Error((d && d.message) || "Có lỗi xảy ra, vui lòng thử lại.");
  return d;
}
const post = (p, body) => http(p, { method: "POST", body });

export const api = {
  get: (path) => http(path),
  session: () => http("/api/me").catch(() => null),
  register: (b) => post("/api/register", b),
  login: (b) => post("/api/login", b),
  logout: () => post("/api/logout"),
  checkin: () => post("/api/checkin"),
  redeem: (code) => post("/api/redeem", { code }),
  ticket: (kind, text) => post("/api/tickets", { kind, text }),
  password: (password) => post("/api/password", { password }),
};
