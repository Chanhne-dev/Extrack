// Lưu ý: nội dung chỉ chạy local không public ra web.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { createApi } from "./api/handler.js";

// server.db nằm ở ..\server\server.db (đổi bằng biến môi trường SERVER_DB)
const dbPath = process.env.SERVER_DB || fileURLToPath(new URL("../server/server.db", import.meta.url));
// API chạy ngay trong server của Vite (dev và preview) nên chỉ cần một lệnh
const serverApi = () => ({
  name: "server-api",
  configureServer: (s) => { s.middlewares.use(createApi(dbPath)); },
  configurePreviewServer: (s) => { s.middlewares.use(createApi(dbPath)); },
});
export default defineConfig({ plugins: [react(), serverApi()], server: { host: "127.0.0.1" }, preview: { host: "127.0.0.1" } });
