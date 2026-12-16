// Lưu ý: nội dung chỉ chạy local không public ra web.
import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";

const fmt = (n) => Number(n).toLocaleString("vi-VN");
const has = (v) => v !== undefined && v !== null && v !== "";
const LINKS = [["/#ov","Tổng quan"],["/#events","Sự kiện"],["/#rank","Xếp hạng"],["/#news","Tin tức"],["/#wiki","Tra cứu"],["/#tools","Công cụ"],["/#checkin","Điểm danh"],["/#support","Hỗ trợ"],["/#dl","Tải game"],["/player/","Nhân vật"]];

/* Định tuyến theo đường dẫn: "/" dash, "/player/" nhân vật, "/giftcode/" giftcode; địa chỉ khác là 404 */
const readLoc = () => ({ path: location.pathname.replace(/\/+$/, "") || "/", hash: location.hash.slice(1) });
const EVENTS = ["popstate", "hashchange", "navigate"];
function useLoc() {
  const [l, setL] = useState(() => ({ ...readLoc(), n: 0 }));
  useEffect(() => {
    const f = () => setL((o) => ({ ...readLoc(), n: o.n + 1 }));
    EVENTS.forEach((e) => addEventListener(e, f));
    return () => EVENTS.forEach((e) => removeEventListener(e, f));
  }, []);
  return l;
}
const go = (href) => { history.pushState(null, "", href); dispatchEvent(new Event("navigate")); };
function Link({ href, children, ...r }) {
  const click = (e) => { if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); go(href); };
  return <a href={href} onClick={click} {...r}>{children}</a>;
}

/* Tải dữ liệu từ server: load | err | ok */
function useApi(path) {
  const [s, setS] = useState({ st: "load" });
  useEffect(() => {
    let live = true; setS({ st: "load" });
    api.get(path).then((d) => live && setS({ st: "ok", d })).catch(() => live && setS({ st: "err" }));
    return () => { live = false; };
  }, [path]);
  return s;
}
const Pending = ({ text = "Chờ cập nhật: dữ liệu này chưa có từ máy chủ." }) => <p className="pend">{text}</p>;
const isEmpty = (d) => d == null || (Array.isArray(d) ? !d.length : typeof d === "object" && !Object.keys(d).length);
/* Hiện "đang tải" / "chờ cập nhật" khi chưa có dữ liệu, ngược lại gọi render(d) */
function Async({ s, render }) {
  if (s.st === "load") return <p className="pend">Đang tải…</p>;
  if (s.st === "err" || isEmpty(s.d)) return <Pending />;
  return render(s.d);
}
const Sec = ({ id, title, children }) => <section className="sec" id={id}><h2>{title}</h2>{children}</section>;
const Msg = ({ children }) => <p className="sm" role="status" style={{ minHeight: 22 }}>{children}</p>;
const Rows = ({ items }) => items.map((t, i) => <div className="row" key={i}><span>{t}</span></div>);
const Block = ({ title, items, empty }) => <><h3 style={{ marginTop: 16 }}>{title}</h3>{!Array.isArray(items) ? <Pending /> : items.length ? <Rows items={items} /> : <p className="mute sm">{empty}</p>}</>;
const Stat = ({ l, v, m }) => <div className="stat"><div><span>{l}</span><b>{fmt(v)}</b></div>{m > 0 && <div className="bar"><i style={{ width: Math.min(100, (v / m) * 100) + "%" }} /></div>}</div>;

function Auth({ mode, setMode, onDone }) {
  const ref = useRef(), timer = useRef(), empty = { u: "", e: "", p: "", p2: "" };
  const [f, setF] = useState(empty), [err, setErr] = useState(""), [shake, setShake] = useState(false), [busy, setBusy] = useState(false), [ok, setOk] = useState("");
  const reg = mode === "reg", set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  /* Mở: hiệu ứng pop. Đóng: thêm lớp "out" rồi mới close() để kịp chạy hiệu ứng thoát */
  useEffect(() => {
    const d = ref.current; clearTimeout(timer.current);
    if (mode) { d.classList.remove("out"); if (!d.open) d.showModal(); }
    else if (d.open) { d.classList.add("out"); timer.current = setTimeout(() => { d.close(); d.classList.remove("out"); setOk(""); }, 200); }
    return () => clearTimeout(timer.current);
  }, [mode]);
  const fail = (m) => { setErr(m); setShake(true); setTimeout(() => setShake(false), 450); };
  async function submit(e) {
    e.preventDefault(); if (busy) return;
    if (reg) {
      if (!/^[a-zA-Z0-9_]{4,16}$/.test(f.u.trim())) return fail("Tên tài khoản gồm 4–16 ký tự: chữ không dấu, số hoặc dấu gạch dưới.");
      if (!/^\S+@\S+\.\S+$/.test(f.e.trim())) return fail("Email chưa đúng định dạng.");
      if (f.p.length < 6) return fail("Mật khẩu cần ít nhất 6 ký tự.");
      if (f.p !== f.p2) return fail("Hai mật khẩu chưa khớp.");
    }
    setBusy(true);
    try {
      const u = await (reg ? api.register(f) : api.login(f));
      setErr(""); setOk(reg ? "Tạo tài khoản thành công" : "Đăng nhập thành công");
      setTimeout(() => { setF(empty); setBusy(false); onDone(u, reg ? "reg" : "login"); }, 900);
    } catch (x) { setBusy(false); fail(x.message); }
  }
  return (
    <dialog ref={ref} onCancel={(e) => { e.preventDefault(); setMode(null); }} onClose={() => setMode(null)}>
      {ok ? (
        <div className="done" role="status">
          <svg viewBox="0 0 52 52" width="64" height="64" aria-hidden="true"><circle className="ring" cx="26" cy="26" r="23" /><path className="tick" d="M15 27l8 8 14-16" /></svg>
          <p>{ok}</p>
        </div>
      ) : (
        <form className={shake ? "shake" : ""} onSubmit={submit} style={{ margin: 0 }}>
          <div key={mode} className="swap">
            <h3>{reg ? "Tạo tài khoản" : "Đăng nhập"}</h3>
            <label htmlFor="au">Tên tài khoản</label><input id="au" value={f.u} onChange={set("u")} autoComplete="username" />
            {reg && <><label htmlFor="ae">Email</label><input id="ae" type="email" value={f.e} onChange={set("e")} autoComplete="email" /></>}
            <label htmlFor="ap">Mật khẩu</label><input id="ap" type="password" value={f.p} onChange={set("p")} autoComplete={reg ? "new-password" : "current-password"} />
            {reg && <><label htmlFor="ap2">Nhập lại mật khẩu</label><input id="ap2" type="password" value={f.p2} onChange={set("p2")} autoComplete="new-password" /></>}
          </div>
          <p className="err" role="alert">{err}</p>
          <div className="acts">
            <button className="go" type="submit" disabled={busy}>{busy && <i className="spin" />}{reg ? "Đăng ký" : "Đăng nhập"}</button>
            <button className="tbtn" type="button" onClick={() => { setErr(""); setMode(reg ? "login" : "reg"); }}>{reg ? "Đã có tài khoản" : "Tạo tài khoản mới"}</button>
            <button className="tbtn" type="button" onClick={() => setMode(null)}>Đóng</button>
          </div>
        </form>
      )}
    </dialog>
  );
}

function Overview() {
  const s = useApi("/api/status"), d = s.st === "ok" && s.d ? s.d : {};
  const wait = s.st === "load" ? "Đang tải…" : "Chờ cập nhật";
  const Cell = ({ t, v, sub, lamp, txt }) => <div className="cell"><div className="lab">{lamp && <i className={"lamp " + lamp} />}{t}</div>{has(v) ? <div className={"fig" + (txt ? " txt" : "")}>{v}</div> : <p className="pend">{wait}</p>}{has(v) && sub && <div className="sub">{sub}</div>}</div>;
  return (
    <Sec id="ov" title="Tổng quan"><div className="strip">
      <Cell t="Máy chủ" txt lamp={d.open === true ? "on" : d.open === false ? "off" : ""} v={d.open === true ? "Đang mở" : d.open === false ? "Bảo trì" : null} sub={d.nextMaintenance ? "Bảo trì kế tiếp: " + d.nextMaintenance : ""} />
      <Cell t="Đang trực tuyến" v={has(d.online) ? fmt(d.online) : null} sub="người chơi" />
      <Cell t="Tài khoản" v={has(d.totalAccounts) ? fmt(d.totalAccounts) : null} />
      <Cell t="Nhân vật" v={has(d.totalCharacters) ? fmt(d.totalCharacters) : null} sub={has(d.avgLevel) ? "cấp trung bình " + d.avgLevel : ""} />
    </div></Sec>
  );
}

function Events() {
  const s = useApi("/api/events");
  return <Sec id="events" title="Sự kiện hôm nay"><div className="panel"><Async s={s} render={(l) => l.map((e, i) => <div className="row" key={i}><div><b>{e.name}</b>{e.desc && <div className="mute sm">{e.desc}</div>}</div>{e.time && <span className="tag" style={{ alignSelf: "start" }}>{e.time}</span>}</div>)} /></div></Sec>;
}

function News() {
  const s = useApi("/api/news");
  return <Sec id="news" title="Tin tức"><div className="panel"><Async s={s} render={(l) => l.map((n, i) => <div className="row" key={i}><div><b>{n.title}</b>{n.body && <div className="mute sm">{n.body}</div>}</div><span className="mute sm">{n.date}</span></div>)} /></div></Sec>;
}

function RankView({ boards }) {
  const ids = Object.keys(boards), [k, setK] = useState(ids[0]), b = boards[k] || boards[ids[0]];
  return <>
    <div className="pick">{ids.map((id) => <button key={id} type="button" aria-pressed={id === k} onClick={() => setK(id)}>{boards[id].label}</button>)}</div>
    <div className="panel wrap"><table>
      <thead><tr><th>Hạng</th><th>Nhân vật</th><th>Môn phái</th><th className="n">{b.label}</th></tr></thead>
      <tbody>{(b.rows || []).map((r, i) => <tr key={i}><td>{i + 1}</td><td><b>{r.name}</b></td><td>{has(r.sect) ? r.sect : "—"}</td><td className="n">{fmt(r.value)}</td></tr>)}</tbody>
    </table></div></>;
}
const Rank = () => <Sec id="rank" title="Bảng xếp hạng"><Async s={useApi("/api/rank")} render={(b) => <RankView boards={b} />} /></Sec>;

function WikiView({ list }) {
  const [q, setQ] = useState(""), [t, setT] = useState("");
  const types = [...new Set(list.map((i) => i.type).filter(Boolean))];
  const l = list.filter((i) => (!t || i.type === t) && (!q.trim() || ((i.name || "") + (i.desc || "")).toLowerCase().includes(q.trim().toLowerCase())));
  return <>
    <div className="pick">
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm vật phẩm theo tên hoặc mô tả" aria-label="Tìm vật phẩm" style={{ flex: 2, minWidth: 180 }} />
      <select value={t} onChange={(e) => setT(e.target.value)} aria-label="Loại vật phẩm" style={{ flex: 1, minWidth: 130 }}><option value="">Mọi loại</option>{types.map((x) => <option key={x}>{x}</option>)}</select>
    </div>
    <div className="panel flush">{l.length ? l.map((i, k) => <div className="item" key={k}><div className="nm"><b>{i.name}</b>{i.type && <span className="tag">{i.type}</span>}</div><div className="lv">{has(i.level) ? "cấp " + i.level : ""}</div><div className="mute sm">{i.desc || "Chờ cập nhật"}</div></div>) : <p className="pend pad">Không tìm thấy vật phẩm. Thử từ khóa ngắn hơn hoặc chọn “Mọi loại”.</p>}</div></>;
}
const Wiki = () => <Sec id="wiki" title="Tra cứu vật phẩm"><Async s={useApi("/api/items")} render={(l) => <WikiView list={l} />} /></Sec>;

/* Công thức lấy từ server: { pointsPerLevel, basePoints, maxLevel, stats:[{key,label}], derived:[{label,base,per:{key:hệ số}}] } */
function CalcView({ f }) {
  const [lv, setLv] = useState(1), [v, setV] = useState({});
  const n = (x) => Math.max(0, +x || 0), L = Math.min(f.maxLevel || 999, Math.max(1, n(lv) || 1));
  const total = (L - 1) * f.pointsPerLevel + (f.basePoints || 0), used = f.stats.reduce((a, s) => a + n(v[s.key]), 0), left = total - used;
  return <div className="split">
    <div className="panel"><label htmlFor="clv">Cấp độ</label><input id="clv" type="number" min="1" value={lv} onChange={(e) => setLv(e.target.value)} />
      {f.stats.map((s) => <div key={s.key}><label htmlFor={"c" + s.key}>{s.label}</label><input id={"c" + s.key} type="number" min="0" value={v[s.key] ?? ""} onChange={(e) => setV({ ...v, [s.key]: e.target.value })} /></div>)}</div>
    <div className="panel"><h3>Kết quả</h3>
      <div className="row"><span>Tổng điểm có được</span><b>{fmt(total)}</b></div><div className="row"><span>Đã dùng</span><b>{fmt(used)}</b></div>
      <div className="row"><span>Còn lại</span><b style={left < 0 ? { color: "var(--bad)" } : null}>{fmt(left)}</b></div>
      {left < 0 && <p className="sm" style={{ color: "var(--bad)" }}>Bạn đang dùng vượt {fmt(-left)} điểm. Giảm bớt ở một chỉ số.</p>}
      {(f.derived || []).map((d) => <div className="row" key={d.label}><span>{d.label}</span><b>{fmt((d.base || 0) + Object.entries(d.per || {}).reduce((a, [k, c]) => a + c * n(v[k]), 0))}</b></div>)}</div></div>;
}
const Calc = () => <Sec id="tools" title="Tính điểm tiềm năng"><Async s={useApi("/api/calc")} render={(f) => f.stats && f.pointsPerLevel ? <CalcView f={f} /> : <Pending />} /></Sec>;

function useAction(user, ask) {
  const [m, setM] = useState("");
  return [m, async (fn, ok) => {
    if (!user) { setM("Bạn cần đăng nhập trước."); return ask("login"); }
    try { await fn(); setM(ok); } catch (e) { setM(e.message); }
  }];
}

function Checkin({ user, setUser, ask }) {
  const [m, run] = useAction(user, ask), s = useApi("/api/checkin/rewards");
  const n = user && user.checkin ? user.checkin.length : 0, k = n === 0 ? 0 : ((n - 1) % 7) + 1;
  return (
    <Sec id="checkin" title="Điểm danh hằng ngày"><div className="panel">
      <Async s={s} render={(rw) => <>
        <p className="mute sm" style={{ margin: 0 }}>Điểm danh liên tiếp để nhận thưởng theo từng ngày.</p>
        <div className="ci">{rw.map((r, i) => <div key={i} className={i < k ? "d" : ""}><b>Ngày {i + 1}</b><br />{r}</div>)}</div>
        <button className="go" type="button" onClick={() => run(async () => setUser(await api.checkin()), "Điểm danh thành công.")}>Điểm danh hôm nay</button><Msg>{m}</Msg></>} />
    </div></Sec>
  );
}

function Gift({ user, setUser, ask }) {
  const [code, setCode] = useState(""), [m, run] = useAction(user, ask);
  return (
    <Sec id="gift" title="Giftcode"><div className="grid">
      <div className="panel"><h3>Nhập mã quà tặng</h3>
        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="Nhập mã" aria-label="Mã quà tặng" autoComplete="off" /><Msg>{m}</Msg>
        <button className="go" type="button" onClick={() => run(async () => { if (!code.trim()) throw new Error("Hãy nhập mã quà tặng."); setUser(await api.redeem(code.trim())); setCode(""); }, "Nhận quà thành công.")}>Nhận quà</button></div>
      <div className="panel"><h3>Lịch sử nhận</h3>
        {!user ? <p className="mute sm">Đăng nhập để xem lịch sử.</p> : !Array.isArray(user.gifts) ? <Pending /> : user.gifts.length ? user.gifts.map((g, i) => <div className="row" key={i}><b>{g.code}</b><span className="mute sm">{g.reward}</span></div>) : <p className="mute sm">Chưa có mã nào được nhận.</p>}</div>
    </div></Sec>
  );
}

function Support({ user, setUser, ask }) {
  const [kind, setKind] = useState("Tài khoản"), [text, setText] = useState(""), [m, run] = useAction(user, ask), s = useApi("/api/faq");
  return (
    <Sec id="support" title="Hỗ trợ"><div className="grid">
      <div className="panel"><h3>Câu hỏi thường gặp</h3><Async s={s} render={(l) => l.map((x, i) => <details key={i}><summary>{x.q}</summary><p className="mute sm">{x.a}</p></details>)} /></div>
      <div className="panel"><h3>Gửi yêu cầu hỗ trợ</h3>
        <label htmlFor="tk">Loại</label><select id="tk" value={kind} onChange={(e) => setKind(e.target.value)}>{["Tài khoản", "Mất vật phẩm", "Lỗi game", "Khác"].map((x) => <option key={x}>{x}</option>)}</select>
        <label htmlFor="tt">Nội dung</label><textarea id="tt" rows="3" value={text} onChange={(e) => setText(e.target.value)} /><Msg>{m}</Msg>
        <button className="go" type="button" onClick={() => run(async () => { if (text.trim().length < 10) throw new Error("Hãy mô tả vấn đề ít nhất 10 ký tự."); setUser(await api.ticket(kind, text.trim())); setText(""); }, "Đã gửi. Bạn có thể xem lại trong mục Nhân vật.")}>Gửi yêu cầu</button></div>
    </div></Sec>
  );
}

const Download = () => <Sec id="dl" title="Tải game"><Async s={useApi("/api/downloads")} render={(l) => <div className="grid">{l.map((d, i) => <div className="panel" key={i}><h3>{d.label}</h3>{d.desc && <p className="mute sm">{d.desc}</p>}{d.url ? <a className="go" href={d.url} rel="noopener">Tải về</a> : <Pending text="Liên kết tải: chờ cập nhật" />}</div>)}</div>} /></Sec>;

function Chars({ user }) {
  const s = useApi("/api/characters"), [i, setI] = useState(0);
  if (s.st === "ok" && Array.isArray(s.d) && !s.d.length) return <div className="panel"><p className="mute sm">Tài khoản chưa có nhân vật. Hãy tạo nhân vật trong game.</p></div>;
  return <Async s={s} render={(list) => { const c = list[Math.min(i, list.length - 1)]; return (
    <div className="split">
      <div className="panel"><h3>Danh sách</h3>{list.map((x, k) => <button className="charitem" type="button" key={k} aria-current={k === i} onClick={() => setI(k)}><b>{x.name}</b><div className="mute sm">{[x.sect, has(x.level) && "cấp " + x.level].filter(Boolean).join(" · ")}</div></button>)}</div>
      <div className="panel"><h3>{c.name} {c.sect && <span className="tag">{c.sect}</span>}</h3>
        <p className="mute sm">{[has(c.id) && "ID " + c.id, has(c.level) && "Cấp " + c.level, has(c.power) && "Lực chiến " + fmt(c.power), c.map && "Đang ở " + c.map].filter(Boolean).join(" · ")}</p>
        {Array.isArray(c.stats) && c.stats.length ? c.stats.map((t) => <Stat key={t.label} l={t.label} v={t.value} m={t.max} />) : <Pending text="Chỉ số: chờ cập nhật" />}
        {Array.isArray(c.wallet) && <><h3 style={{ marginTop: 16 }}>Tài sản</h3>{c.wallet.map((w) => <Stat key={w.label} l={w.label} v={w.value} />)}</>}
        <Block title="Trang bị" items={c.gear} empty="Chưa mặc trang bị." />
        <Block title="Túi đồ" items={c.bag} empty="Túi đồ trống." />
        <Block title="Nhiệm vụ" items={c.quests} empty="Không có nhiệm vụ đang làm." />
        <h3 style={{ marginTop: 16 }}>Thú cưng</h3>{c.pet === undefined ? <Pending /> : c.pet ? <div className="row"><span>{c.pet.name}{has(c.pet.level) && " · cấp " + c.pet.level}</span>{c.pet.skill && <span className="tag">{c.pet.skill}</span>}</div> : <p className="mute sm">Chưa có thú cưng.</p>}</div>
    </div>); }} />;
}

function CharPage({ user, setUser, ask }) {
  const [pw, setPw] = useState(""), [m, setM] = useState("");
  if (!user) return <div className="panel"><h3>Cần đăng nhập</h3><p className="mute sm">Đăng nhập để xem nhân vật, túi đồ và nhiệm vụ của bạn.</p><button className="go" type="button" onClick={() => ask("login")}>Đăng nhập</button> <button className="tbtn" type="button" onClick={() => ask("reg")}>Tạo tài khoản</button></div>;
  async function changePw() { try { if (pw.length < 6) throw new Error("Mật khẩu mới cần ít nhất 6 ký tự."); setUser(await api.password(pw)); setPw(""); setM("Đã đổi mật khẩu."); } catch (e) { setM(e.message); } }
  const W = ({ k, v }) => <div className="row"><span>{k}</span>{has(v) ? <b>{v}</b> : <span className="mute sm">Chờ cập nhật</span>}</div>;
  return <>
    <Chars user={user} />
    <div className="grid" style={{ marginTop: 16 }}>
      <div className="panel"><h3>Tài khoản</h3><W k="Tên" v={user.name} /><W k="Email" v={user.email} /><W k="Ngày tạo" v={user.created} />
        <label htmlFor="pw1">Mật khẩu mới</label><input id="pw1" type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" /><Msg>{m}</Msg><button className="go" type="button" onClick={changePw}>Đổi mật khẩu</button></div>
      <div className="panel"><h3>Đăng nhập gần đây</h3>{Array.isArray(user.logins) ? user.logins.length ? <Rows items={user.logins} /> : <p className="mute sm">Chưa có dữ liệu.</p> : <Pending />}</div>
      <div className="panel"><h3>Yêu cầu hỗ trợ đã gửi</h3>{!Array.isArray(user.tickets) ? <Pending /> : user.tickets.length ? user.tickets.map((t, k) => <div className="row" key={k}><div><b>{t.kind}</b><div className="mute sm">{t.text}</div></div><span className="mute sm">{t.date}</span></div>) : <p className="mute sm">Bạn chưa gửi yêu cầu nào.</p>}</div>
    </div></>;
}

const NotFound = () => <div className="panel nf"><div className="big">404</div><h3>Không tìm thấy trang</h3><p className="mute sm">Địa chỉ này không tồn tại.</p><Link href="/" className="go">Về trang chủ</Link></div>;

export default function App() {
  const l = useLoc(), { path, hash } = l;
  const [user, setUser] = useState(null), [ready, setReady] = useState(false), [mode, setMode] = useState(null);
  const [leaving, setLeaving] = useState(false), [toast, setToast] = useState(""), tt = useRef();
  const notify = (m) => { setToast(m); clearTimeout(tt.current); tt.current = setTimeout(() => setToast(""), 2600); };
  useEffect(() => { api.session().then((u) => { setUser(u); setReady(true); }); }, []);
  useEffect(() => { if (path === "/player" && ready && !user) setMode("login"); }, [path, ready, user]);
  useEffect(() => { const el = path === "/" && hash ? document.getElementById(hash) : null; if (el) el.scrollIntoView(); else scrollTo(0, 0); }, [l.n]);
  const p = { user, setUser, ask: setMode };
  const toggleTheme = () => { const r = document.documentElement, d = r.dataset.theme ? r.dataset.theme === "dark" : matchMedia("(prefers-color-scheme:dark)").matches; r.dataset.theme = d ? "light" : "dark"; };
  /* switching = true: đổi tài khoản (đăng xuất rồi mở hộp đăng nhập) */
  async function logout(switching) {
    setLeaving(true);
    await Promise.all([api.logout().catch(() => {}), new Promise((r) => setTimeout(r, 260))]);
    setUser(null); setLeaving(false);
    if (switching) { setMode("login"); notify("Chọn tài khoản khác để đăng nhập."); }
    else { if (path === "/player") go("/"); notify("Đã đăng xuất."); }
  }
  const cur = path === "/player" ? "/player/" : path === "/" ? "/#" + (hash || "ov") : "";
  const page = path === "/" ? <><Overview /><div className="duo"><Events /><Rank /></div><News /><Wiki /><Calc /><Checkin {...p} /><Support {...p} /><Download /></>
    : path === "/player" ? <><h2>Nhân vật</h2><CharPage {...p} /></>
    : path === "/giftcode" ? <Gift {...p} /> : <NotFound />;
  return <>
    <header>
      <Link href="/" className="brand"><h1>server</h1><span>Bảng điều khiển người chơi</span></Link>
      <div className="acts">
        <Link href="/giftcode/" className="tbtn gift">Giftcode</Link>
        <div className={"acts auth " + (leaving ? "out" : "in")} key={user ? "u" : "g"}>
          {user ? <><span className="who">{user.name}</span><button className="tbtn" type="button" onClick={() => logout(true)}>Đổi tài khoản</button><button className="tbtn" type="button" onClick={() => logout(false)}>Đăng xuất</button></>
            : <><button className="tbtn" type="button" onClick={() => setMode("login")}>Đăng nhập</button><button className="go" type="button" onClick={() => setMode("reg")}>Đăng ký</button></>}
        </div>
        <button className="tbtn" type="button" onClick={toggleTheme}>Giao diện</button>
      </div>
    </header>
    <nav><div className="in">{LINKS.map(([h, t]) => <Link key={h} href={h} className={cur === h ? "cur" : ""}>{t}</Link>)}</div></nav>
    <main key={path} className="page">{page}</main>
    <footer>Dữ liệu được lấy trực tiếp từ máy chủ game. Mục nào chưa có dữ liệu sẽ hiển thị “Chờ cập nhật”.</footer>
    <Auth mode={mode} setMode={setMode} onDone={(u, k) => { setUser(u); setMode(null); notify(k === "reg" ? "Chào mừng! Tài khoản đã được tạo." : "Đăng nhập thành công."); }} />
    {toast && <div className="toast" role="status" key={toast}>{toast}</div>}
  </>;
}
