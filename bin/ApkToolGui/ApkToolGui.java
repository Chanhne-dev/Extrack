import javax.swing.*;
import java.awt.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.List;
import java.util.stream.Stream;
import java.util.prefs.Preferences;
import javax.swing.text.*;
import javax.swing.table.DefaultTableCellRenderer;
import javax.swing.table.DefaultTableModel;
import javax.swing.table.TableRowSorter;
import javax.swing.event.ListSelectionEvent;
import javax.swing.plaf.FontUIResource;

/**
 * ApkToolGui - Giải nén / đổi IP / đổi package / build / ký APK bằng apktool_3.0.3.jar
 * Tab "Server live": 2 "terminal" độc lập, mỗi bên có nút Chạy / Dừng / Khởi động lại và ô log riêng:
 *     [Server local]  python server\\server_live.py serve --ip IP --port PORT
 *     [Server chính]  python server\\server_live.py live --iface N --no-serve   (bắt gói Wireshark/tshark, áp dụng dữ liệu vào data\\server)
 *   Hai bên chạy thành 2 tiến trình riêng; server local tự nạp nóng dữ liệu mới do server chính bắt được. Mỗi bên ghi log vào
 *   logs\\laster_local.log / logs\\laster_server.log (lần chạy mới nén log cũ thành .gz).
 * Tab "Kiểm tra dữ liệu": quét toàn bộ data\\server (map, npc, world, battle, sprite, ...), kiểm tra từng file, tính SHA-256, nhóm các file
 *   có CÙNG nội dung (vd các bản sao của 1 map), so sánh 2 file từng byte, chọn file để server local PHÁT THỬ ở lần vào game tiếp theo,
 *   và kiểm chứng server local gửi đúng từng byte của file (server_live.py verify / compare / play).
 * Cỡ chữ (góc phải thanh menu) áp dụng cho toàn bộ ứng dụng.
 * Cách mở: python server\\server_live.py gui   (tự biên dịch file này vào bin\\ApkToolGui rồi mở)
 *
 * Bố cục thư mục (gốc dự án = -Dserver.root, mặc định thư mục hiện tại):
 *   apk\\server_1_Android_v37.apk    APK gốc          apk\\server_local.apk      APK đã build + ký
 *   apk\\server.keystore          keystore         data\\apktool_3.0.3.jar     apktool
 *   data\\decoded\\               APK đã giải nén   data\\server\\            dữ liệu server (không bị xóa khi giải nén lại)
 *   bin\\36.1.0\\apksigner.bat    công cụ ký       bin\\ApkToolGui\\          file này + .class
 */
public class ApkToolGui extends JFrame {

    /** Thư mục gốc dự án: server_live.py truyền vào bằng -Dserver.root; không có thì dùng thư mục hiện tại. */
    private static final Path ROOT = Paths.get(System.getProperty("server.root", "")).toAbsolutePath().normalize();

    private final JTextField tfWork = new JTextField(ROOT.toString());
    private final JTextField tfApktool = new JTextField("data\\apktool_3.0.3.jar");
    private final JTextField tfApk = new JTextField("apk\\server_1_Android_v37.apk");
    private final JTextField tfSmali = new JTextField("smali\\com\\hz\\main\\MsgHandler.smali");
    private final JTextField tfOldIp = new JTextField("123.30.142.219");
    private final JTextField tfNewIp = new JTextField("192.168.1.77");
    private final JCheckBox cbSkipWait = new JCheckBox("Hộp thoại \"Hãy đợi...\" (STR_PLEASE_WIAT): báo lỗi rồi quay về giao diện trước", PREFS.getBoolean("skipWait", true));
    private final JTextField tfWaitSec = new JTextField("5");
    private final JTextField tfWaitMsg = new JTextField("Tính năng chưa khả dụng");
    private final JCheckBox cbRunErr = new JCheckBox("Lỗi \"Vận hành lỗi\" (STR_RUN_ERROR): báo thông báo rồi quay về màn hình trước", PREFS.getBoolean("runErr", true));
    private final JTextField tfRunErrMsg = new JTextField("Tính năng chưa khả dụng");
    private final JTextField tfOldPkg = new JTextField("cmn.phongvan.truyenky");
    private final JTextField tfNewPkg = new JTextField("cmn.phongvan.truyenky1");
    private final JTextField tfAppName = new JTextField();
    private final JTextField tfOut = new JTextField("apk\\server_local.apk");
    private final JTextField tfSigner = new JTextField(defaultApksigner());
    private final JTextField tfKs = new JTextField("apk\\server.keystore");
    private final JTextField tfAlias = new JTextField("pvtk");
    private final JPasswordField pfPass = new JPasswordField();
    // ---- Tab Server ----
    private final JTextField tfPython = new JTextField("python");
    private final JTextField tfSrvScript = new JTextField("server\\server_live.py");
    private final JTextField tfSrvIp = new JTextField("192.168.1.77");
    private final JTextField tfSrvPort = new JTextField("30000");
    private final JTextField tfIface = new JTextField("5");
    private final JTextField tfMainIp = new JTextField();
    private final JTextField tfTshark = new JTextField();
    private final JCheckBox cbOverwrite = new JCheckBox("Dữ liệu mới khác dữ liệu cũ thì ghi đè (--overwrite; mặc định ghi cạnh .new)", PREFS.getBoolean("srvOverwrite", false));
    private final JCheckBox cbDry = new JCheckBox("Chỉ báo cáo, không ghi file (--dry)", PREFS.getBoolean("srvDry", false));
    private final JCheckBox cbConsole = new JCheckBox("Mở mỗi bên trong cửa sổ console riêng của Windows (không dừng được từ đây)", PREFS.getBoolean("srvConsole", false));

    // ---- Log: JTextPane để tô màu, có wrap text. Cỡ chữ dùng chung với cả app ----
    private static final Preferences PREFS = Preferences.userRoot().node("server_apktoolgui");   // node mới: không đọc lại đường dẫn cũ của bố cục App\\
    private static final int BASE_UI_SIZE = 12;          // cỡ chữ mặc định của giao diện (=100%)
    private static final Map<Object, Font> BASE_FONTS = new HashMap<>();
    private boolean wrapText = PREFS.getBoolean("wrap", false);
    private int uiFontSize = PREFS.getInt("uiFont", BASE_UI_SIZE);
    private final JTextPane log = newLogPane();
    /** 2 terminal độc lập của tab "Server live". */
    private final Term termLocal = new Term("Server local", () -> "socket://" + tfSrvIp.getText().trim() + ":" + tfSrvPort.getText().trim());
    private final Term termMain = new Term("Server chính (bắt gói Wireshark)", () -> "card mạng " + tfIface.getText().trim());
    private final JCheckBox cbRemember = new JCheckBox("Nhớ mật khẩu", PREFS.getBoolean("rememberPass", false));
    private final JSpinner spFont = new JSpinner(new SpinnerNumberModel(uiFontSize, 8, 40, 1));
    private final List<JCheckBox> wrapBoxes = new ArrayList<>();
    private final JCheckBoxMenuItem miWrap = new JCheckBoxMenuItem("Wrap text", wrapText);
    private final List<JButton> buttons = new ArrayList<>();

    private JTextPane newLogPane() {
        return new JTextPane() {
            @Override public boolean getScrollableTracksViewportWidth() {
                if (wrapText) return true;
                Container p = getParent();   // không wrap: cho phép cuộn ngang khi dòng dài
                return p == null || getUI().getPreferredSize(this).width <= p.getWidth();
            }
        };
    }

    public ApkToolGui() {
        super("APK Tool GUI - apktool 3.0.3");
        setDefaultCloseOperation(EXIT_ON_CLOSE);
        setLayout(new BorderLayout(8, 8));
        ((JComponent) getContentPane()).setBorder(BorderFactory.createEmptyBorder(8, 8, 8, 8));

        // ---------- Menu ----------
        JMenuBar mb = new JMenuBar();
        JMenu mFile = new JMenu("File");
        mFile.add(item("Chọn APK & giải nén...", e -> chooseAndDecode()));
        mFile.add(item("Build + Ký + Xác minh", e -> buildAndSign()));
        mFile.addSeparator();
        mFile.add(item("Thoát", e -> System.exit(0)));
        JMenu mLog = new JMenu("Log");
        mLog.add(miWrap);
        mLog.addSeparator();
        mLog.add(item("Xóa log", e -> clearLog()));
        JMenu mView = new JMenu("Giao diện");
        mView.add(item("Tăng cỡ chữ", e -> spFont.setValue(Math.min(40, uiFontSize + 1))));
        mView.add(item("Giảm cỡ chữ", e -> spFont.setValue(Math.max(8, uiFontSize - 1))));
        mView.add(item("Cỡ chữ mặc định (" + BASE_UI_SIZE + ")", e -> spFont.setValue(BASE_UI_SIZE)));
        mb.add(mFile);
        mb.add(mLog);
        mb.add(mView);
        mb.add(Box.createHorizontalGlue());
        mb.add(new JLabel("Cỡ chữ: "));
        mb.add(spFont);
        mb.add(Box.createHorizontalStrut(6));
        setJMenuBar(mb);

        // ---------- Form ----------
        JPanel form = new JPanel(new GridBagLayout());
        int r = 0;
        r = row(form, r, "Thư mục làm việc", tfWork, browse(tfWork, true));
        r = row(form, r, "File apktool.jar", tfApktool, browse(tfApktool, false));
        r = row(form, r, "APK gốc", tfApk, browse(tfApk, false));
        r = sep(form, r, "Đổi IP server");
        r = row(form, r, "File smali chứa IP", tfSmali, null);
        r = row(form, r, "IP cũ", tfOldIp, null);
        r = row(form, r, "IP mới", tfNewIp, null);
        r = sep(form, r, "Hộp thoại chờ \"Hãy đợi...\" (MsgHandler.waitForRequest)");
        r = row(form, r, "Tùy chọn", cbSkipWait, null);
        r = row(form, r, "Chờ tối đa (giây, 1-32)", tfWaitSec, null);
        r = row(form, r, "Nội dung thông báo", tfWaitMsg, null);
        r = sep(form, r, "Lỗi \"Vận hành lỗi\" (GameCanvas.run)");
        r = row(form, r, "Tùy chọn", cbRunErr, null);
        r = row(form, r, "Nội dung thông báo", tfRunErrMsg, null);
        r = sep(form, r, "Đổi package name (AndroidManifest.xml)");
        r = row(form, r, "Package cũ", tfOldPkg, null);
        r = row(form, r, "Package mới", tfNewPkg, null);
        r = sep(form, r, "Tên ứng dụng (hiển thị trên launcher)");
        r = row(form, r, "Tên mới (trống = giữ nguyên)", tfAppName, null);
        r = sep(form, r, "Build & ký");
        r = row(form, r, "APK đã ký", tfOut, null);
        r = row(form, r, "apksigner.bat", tfSigner, browse(tfSigner, false));
        r = row(form, r, "Keystore", tfKs, browse(tfKs, false));
        r = row(form, r, "Key alias", tfAlias, null);
        r = row(form, r, "Mật khẩu keystore", pfPass, cbRemember);

        JPanel btns = new JPanel(new FlowLayout(FlowLayout.LEFT, 6, 4));
        btns.add(button("Giải nén APK", e -> chooseAndDecode()));
        btns.add(button("Build + Ký + Xác minh (xuất APK cài được)", e -> buildAndSign()));

        JPanel top = new JPanel(new BorderLayout());
        top.add(form, BorderLayout.CENTER);
        top.add(btns, BorderLayout.SOUTH);

        log.setEditable(false);
        applyLogFont();

        spFont.addChangeListener(e -> {
            uiFontSize = (Integer) spFont.getValue();
            PREFS.putInt("uiFont", uiFontSize);
            applyUiFont();
        });
        miWrap.addActionListener(e -> setWrap(miWrap.isSelected()));

        // ---------- Tab APK: form cuộn được (cỡ chữ lớn vẫn dùng được), log bên dưới ----------
        JScrollPane topScroll = new JScrollPane(top);
        topScroll.setBorder(null);
        topScroll.getVerticalScrollBar().setUnitIncrement(16);
        JSplitPane apkTab = new JSplitPane(JSplitPane.VERTICAL_SPLIT, topScroll,
                logPanel(log, () -> clearLog()));
        apkTab.setResizeWeight(0);
        apkTab.setBorder(null);

        // ---------- Tab Server ----------
        JTabbedPane tabs = new JTabbedPane();
        tabs.addTab("APK", apkTab);
        tabs.addTab("Server live", buildServerTab());
        tabs.addTab("Kiểm tra dữ liệu", new VerifyPanel(ROOT, this::baseLaunch));
        add(tabs, BorderLayout.CENTER);

        loadAndAutoSaveSettings();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {   // đóng app thì tắt luôn cả 2 tiến trình
            termLocal.kill();
            termMain.kill();
        }));

        setSize(1100, 820);
        setLocationRelativeTo(null);
    }

    /** Khung log: thanh công cụ (Wrap, Xóa log) + vùng log cuộn được. */
    private JPanel logPanel(JTextPane pane, Runnable onClear) {
        JPanel bar = new JPanel(new FlowLayout(FlowLayout.LEFT, 8, 2));
        bar.add(new JLabel("Log"));
        JCheckBox wrap = new JCheckBox("Wrap text", wrapText);
        wrap.addActionListener(e -> setWrap(wrap.isSelected()));
        wrapBoxes.add(wrap);
        bar.add(wrap);
        JButton clear = new JButton("Xóa log");
        clear.addActionListener(e -> onClear.run());
        bar.add(clear);
        JPanel p = new JPanel(new BorderLayout());
        p.add(bar, BorderLayout.NORTH);
        p.add(new JScrollPane(pane), BorderLayout.CENTER);
        return p;
    }


    // ================= Tab "Kiểm tra dữ liệu" =================

    /** Quét / kiểm chứng / so sánh / phát thử các file trong data\server bằng server_live.py (verify, compare, play). */
    private static final class VerifyPanel extends JPanel {
        static final String[] CATS = {"Tất cả", "map", "map-json", "npc", "world", "battle", "mapimg", "sprite", "mission", "replay", "anires", "player", "khác"};
        static final String[] COLS = {"Loại", "File", "Kích thước", "SHA-256 file", "SHA-256 nội dung", "Nhóm trùng", "Trạng thái", "Thông tin"};

        private final Path root;
        private final java.util.function.Function<String[], Launch> launcher;
        private final JTextField tfDir = new JTextField();
        private final JComboBox<String> cbCat = new JComboBox<>(CATS);
        private final JTextField tfFilter = new JTextField(14);
        private final JCheckBox cbDup = new JCheckBox("Chỉ file thuộc nhóm trùng nội dung");
        private final JCheckBox cbBad = new JCheckBox("Chỉ cảnh báo / lỗi");
        private final DefaultTableModel model = new DefaultTableModel(COLS, 0) {
            @Override public boolean isCellEditable(int r, int c) { return false; }
        };
        private final JTable table = new JTable(model);
        private final TableRowSorter<DefaultTableModel> sorter = new TableRowSorter<>(model);
        private final JTextArea out = new JTextArea();
        private final JLabel lbCount = new JLabel(" ");
        private final JLabel lbPlay = new JLabel("Phát thử: (chưa kiểm tra)");
        private final List<JButton> btns = new ArrayList<>();
        private final List<String[]> rows = new ArrayList<>();      // dữ liệu đầy đủ (SHA-256 đủ 64 ký tự) cùng thứ tự với model gốc

        VerifyPanel(Path root, java.util.function.Function<String[], Launch> launcher) {
            super(new BorderLayout(6, 6));
            this.root = root;
            this.launcher = launcher;
            tfDir.setText(root.resolve("data").resolve("server").toString());
            setBorder(BorderFactory.createEmptyBorder(6, 0, 0, 0));

            // --- thanh trên: thư mục + lọc
            JPanel top = new JPanel(new GridBagLayout());
            GridBagConstraints g = new GridBagConstraints();
            g.insets = new Insets(2, 4, 2, 4); g.anchor = GridBagConstraints.WEST;
            g.gridy = 0; g.gridx = 0; top.add(new JLabel("Thư mục dữ liệu"), g);
            g.gridx = 1; g.weightx = 1; g.fill = GridBagConstraints.HORIZONTAL; top.add(tfDir, g);
            g.gridx = 2; g.weightx = 0; g.fill = GridBagConstraints.NONE;
            JButton bBrowse = add(new JButton("Chọn..."));
            bBrowse.addActionListener(e -> {
                JFileChooser fc = new JFileChooser(tfDir.getText());
                fc.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
                if (fc.showOpenDialog(this) == JFileChooser.APPROVE_OPTION) tfDir.setText(fc.getSelectedFile().getAbsolutePath());
            });
            top.add(bBrowse, g);
            g.gridx = 3; JButton bOpen = add(new JButton("Mở thư mục")); bOpen.addActionListener(e -> openDir()); top.add(bOpen, g);

            JPanel filt = new JPanel(new FlowLayout(FlowLayout.LEFT, 6, 2));
            JButton bScan = add(new JButton("Quét và kiểm tra"));
            bScan.addActionListener(e -> scan());
            JButton bNet = add(new JButton("Kiểm chứng qua server local (SHA-256)"));
            bNet.addActionListener(e -> netCheck());
            filt.add(bScan); filt.add(bNet);
            filt.add(new JLabel("   Loại:")); filt.add(cbCat);
            filt.add(new JLabel("Tìm:")); filt.add(tfFilter);
            filt.add(cbDup); filt.add(cbBad);
            g.gridy = 1; g.gridx = 0; g.gridwidth = 4; g.fill = GridBagConstraints.HORIZONTAL; top.add(filt, g);
            add(top, BorderLayout.NORTH);

            // --- bảng + ô kết quả
            table.setRowSorter(sorter);
            table.setSelectionMode(ListSelectionModel.MULTIPLE_INTERVAL_SELECTION);
            table.setAutoResizeMode(JTable.AUTO_RESIZE_OFF);
            int[] widths = {70, 210, 80, 130, 130, 90, 80, 560};
            for (int i = 0; i < widths.length; i++) table.getColumnModel().getColumn(i).setPreferredWidth(widths[i]);
            table.setDefaultRenderer(Object.class, new DefaultTableCellRenderer() {
                @Override public Component getTableCellRendererComponent(JTable t, Object v, boolean sel, boolean foc, int r, int c) {
                    Component comp = super.getTableCellRendererComponent(t, v, sel, foc, r, c);
                    if (!sel) {
                        String st = String.valueOf(t.getValueAt(r, 6));
                        comp.setForeground(st.equals("LỖI") ? new Color(0xC62828) : st.equals("CẢNH BÁO") ? new Color(0xB26A00) : t.getForeground());
                    }
                    return comp;
                }
            });
            table.getSelectionModel().addListSelectionListener((ListSelectionEvent e) -> { if (!e.getValueIsAdjusting()) showDetails(); });
            out.setEditable(false);
            out.setFont(new Font(Font.MONOSPACED, Font.PLAIN, 12));
            out.setLineWrap(true); out.setWrapStyleWord(true);
            JSplitPane split = new JSplitPane(JSplitPane.VERTICAL_SPLIT, new JScrollPane(table), new JScrollPane(out));
            split.setResizeWeight(0.62);
            add(split, BorderLayout.CENTER);

            // --- thanh dưới: hành động
            JPanel bottom = new JPanel(new FlowLayout(FlowLayout.LEFT, 6, 4));
            JButton bCmp = add(new JButton("So sánh 2 file đã chọn")); bCmp.addActionListener(e -> compare());
            JButton bPlay = add(new JButton("Phát thử trên server local")); bPlay.addActionListener(e -> play());
            JButton bClear = add(new JButton("Gỡ phát thử")); bClear.addActionListener(e -> run("Gỡ phát thử", new String[]{"play", "--clear", "--dir", dir()}, lines -> { appendAll(lines); refreshPlay(); }));
            JButton bClr = add(new JButton("Xóa ô kết quả")); bClr.addActionListener(e -> out.setText(""));
            bottom.add(bCmp); bottom.add(bPlay); bottom.add(bClear); bottom.add(bClr); bottom.add(lbCount); bottom.add(lbPlay);
            add(bottom, BorderLayout.SOUTH);

            javax.swing.event.DocumentListener dl = new javax.swing.event.DocumentListener() {
                public void insertUpdate(javax.swing.event.DocumentEvent e) { applyFilter(); }
                public void removeUpdate(javax.swing.event.DocumentEvent e) { applyFilter(); }
                public void changedUpdate(javax.swing.event.DocumentEvent e) { applyFilter(); }
            };
            tfFilter.getDocument().addDocumentListener(dl);
            cbCat.addActionListener(e -> applyFilter());
            cbDup.addActionListener(e -> applyFilter());
            cbBad.addActionListener(e -> applyFilter());
            out.setText("Bấm \"Quét và kiểm tra\" để quét toàn bộ file dữ liệu.\n"
                    + "- Nhóm trùng nội dung: các file cùng loại có nội dung giống nhau (SHA-256 sau khi giải nén, bỏ phần đổi theo phiên như id bản sao, ô vào, lời nhắc, dấu hiệu nhiệm vụ).\n"
                    + "- Chọn 2 dòng rồi \"So sánh\" để xem khác từng byte. Chọn 1 dòng map / npc / world rồi \"Phát thử\": server local sẽ gửi đúng file đó ở lần vào game tiếp theo.\n"
                    + "- \"Kiểm chứng qua server local\": chạy server tạm, vào từng map và so SHA-256 dữ liệu server gửi với file trên đĩa.\n");
        }

        private JButton add(JButton b) { btns.add(b); return b; }
        private String dir() { return tfDir.getText().trim(); }

        // ---------- chạy lệnh server_live.py và nhận kết quả
        private void run(String title, String[] args, java.util.function.Consumer<List<String>> done) {
            Launch l = launcher.apply(args);
            if (l.error != null) { append("[LỖI] " + l.error); return; }
            append("> " + title + "   (" + String.join(" ", l.cmd) + ")");
            for (JButton b : btns) b.setEnabled(false);
            Thread t = new Thread(() -> {
                List<String> lines = new ArrayList<>();
                try {
                    ProcessBuilder pb = new ProcessBuilder(l.cmd).directory(l.dir.toFile()).redirectErrorStream(true);
                    pb.environment().putAll(l.env);
                    Process p = pb.start();
                    try (BufferedReader br = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
                        String line;
                        while ((line = br.readLine()) != null) lines.add(line);
                    }
                    p.waitFor();
                } catch (Exception ex) {
                    lines.add("[LỖI] " + ex.getMessage());
                }
                SwingUtilities.invokeLater(() -> {
                    for (JButton b : btns) b.setEnabled(true);
                    done.accept(lines);
                });
            }, "verify-" + title);
            t.setDaemon(true);
            t.start();
        }

        private void append(String s) { out.append(s + "\n"); out.setCaretPosition(out.getDocument().getLength()); }
        private void appendAll(List<String> lines) { for (String l : lines) append(l); }

        // ---------- quét
        /** Dòng bảng "R\tloại\tfile\tkích thước\tsha\tcsha\tnhóm\ttrạng thái\tthông tin" -> 8 trường, hoặc null nếu không phải dòng bảng. */
        static String[] parseRow(String line) {
            if (!line.startsWith("R\t")) return null;
            String[] f = line.split("\t", -1);
            return f.length >= 9 ? Arrays.copyOfRange(f, 1, 9) : null;
        }

        static String shortHash(String h) { return h.length() > 16 ? h.substring(0, 16) : h; }

        void scan() {
            run("Quét và kiểm tra", new String[]{"verify", "--tsv", "--dir", dir()}, lines -> {
                model.setRowCount(0); rows.clear();
                List<String> others = new ArrayList<>();
                for (String l : lines) {
                    String[] r = parseRow(l);
                    if (r == null) { others.add(l.startsWith("S\t") ? l.substring(2) : l); continue; }
                    rows.add(r);
                    long size = 0;
                    try { size = Long.parseLong(r[2]); } catch (NumberFormatException ignored) {}
                    model.addRow(new Object[]{r[0], r[1], size, shortHash(r[3]), shortHash(r[4]), r[5], r[6], r[7]});
                }
                appendAll(others);
                applyFilter();
                refreshPlay();
            });
        }

        void applyFilter() {
            final String cat = cbCat.getSelectedIndex() <= 0 ? null : String.valueOf(cbCat.getSelectedItem());
            final String q = tfFilter.getText().trim().toLowerCase();
            final boolean dup = cbDup.isSelected(), bad = cbBad.isSelected();
            sorter.setRowFilter(new RowFilter<DefaultTableModel, Integer>() {
                @Override public boolean include(Entry<? extends DefaultTableModel, ? extends Integer> e) {
                    if (cat != null && !cat.equals(String.valueOf(e.getValue(0)))) return false;
                    if (dup && String.valueOf(e.getValue(5)).isEmpty()) return false;
                    if (bad && String.valueOf(e.getValue(6)).equals("OK")) return false;
                    if (!q.isEmpty()) {
                        StringBuilder sb = new StringBuilder();
                        for (int i : new int[]{0, 1, 5, 6, 7}) sb.append(e.getValue(i)).append(' ');
                        if (!sb.toString().toLowerCase().contains(q)) return false;
                    }
                    return true;
                }
            });
            lbCount.setText("   Hiển thị " + table.getRowCount() + " / " + model.getRowCount() + " file");
        }

        /** Chỉ số dòng trong danh sách đầy đủ của các dòng đang chọn (đã đổi từ chỉ số hiển thị sang chỉ số model). */
        private List<String[]> selected() {
            List<String[]> sel = new ArrayList<>();
            for (int vr : table.getSelectedRows()) sel.add(rows.get(table.convertRowIndexToModel(vr)));
            return sel;
        }

        private void showDetails() {
            List<String[]> sel = selected();
            if (sel.size() != 1) return;
            String[] r = sel.get(0);
            out.setText("File: " + r[1] + "   (loại " + r[0] + ")\nKích thước: " + r[2] + " byte\nSHA-256 file     : " + r[3]
                    + "\nSHA-256 nội dung : " + (r[4].isEmpty() ? "-" : r[4]) + "\nNhóm trùng       : " + (r[5].isEmpty() ? "-" : r[5])
                    + "\nTrạng thái       : " + r[6] + "\nThông tin        : " + r[7] + "\n");
            if (!r[5].isEmpty()) {
                StringBuilder same = new StringBuilder("Các file cùng nhóm " + r[5] + " (cùng nội dung):\n");
                for (String[] o : rows) if (o[5].equals(r[5])) same.append("  ").append(o[1]).append('\n');
                out.append("\n" + same);
            }
        }

        // ---------- so sánh
        void compare() {
            List<String[]> sel = selected();
            if (sel.size() != 2) { append("[!] Hãy chọn đúng 2 dòng để so sánh (giữ Ctrl khi bấm)."); return; }
            run("So sánh", new String[]{"compare", sel.get(0)[1], sel.get(1)[1], "--dir", dir()}, lines -> { out.setText(""); appendAll(lines); });
        }

        // ---------- kiểm chứng qua server local
        void netCheck() {
            List<String[]> sel = selected();
            List<String> args = new ArrayList<>(Arrays.asList("verify", "--net", "--tsv", "--dir", dir()));
            for (String[] r : sel) if (r[0].equals("map")) { String id = baseName(r[1]); if (!id.isEmpty()) { args.add("--map"); args.add(id); } }
            run("Kiểm chứng qua server local", args.toArray(new String[0]), lines -> {
                out.setText("Kết quả kiểm chứng (server tạm gửi thật, so SHA-256 với file trên đĩa):\n");
                out.append(String.format("%8s %8s %8s %8s  %s%n", "map", "map.m", "npc", "world", "chi tiết"));
                for (String l : lines) {
                    if (l.startsWith("N\t")) {
                        String[] f = l.split("\t", -1);
                        if (f.length >= 6) out.append(String.format("%8s %8s %8s %8s  %s%n", f[1], mark(f[2]), mark(f[3]), mark(f[4]), f[5]));
                    } else if (l.startsWith("S\t")) out.append("\n" + l.substring(2) + "\n");
                    else out.append(l + "\n");
                }
            });
        }

        static String mark(String v) { return v.equals("1") ? "ĐÚNG" : v.equals("0") ? "SAI" : "-"; }

        /** "map/30950.m" -> "30950"; không có số thì chuỗi rỗng. */
        static String baseName(String rel) {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile("/(\\d+)\\.[a-z]+$").matcher(rel.replace('\\', '/'));
            return m.find() ? m.group(1) : "";
        }

        // ---------- phát thử
        /** Từ các dòng đã chọn: map/<id> -> map; npc/<id> -> npc; world/<id> -> world. Chỉ chọn map thì npc và world lấy cùng id nếu file tồn tại. */
        static String[] playArgs(List<String[]> sel, String dir) {
            String map = null, npc = null, world = null;
            for (String[] r : sel) {
                String id = baseName(r[1]);
                if (id.isEmpty()) continue;
                if (r[0].equals("map") || r[0].equals("map-json")) map = id;
                else if (r[0].equals("npc")) npc = id;
                else if (r[0].equals("world")) world = id;
            }
            if (map != null) {
                final String m = map;
                boolean hasNpc = false, hasWorld = false;
                for (String[] r : sel) { hasNpc |= r[0].equals("npc"); hasWorld |= r[0].equals("world"); }
                if (!hasNpc) npc = m;      // server bỏ qua nếu thiếu file; xem log server
                if (!hasWorld) world = m;
            }
            List<String> a = new ArrayList<>(Arrays.asList("play", "--dir", dir));
            if (map != null) { a.add("--map"); a.add(map); }
            if (npc != null) { a.add("--npc"); a.add(npc); }
            if (world != null) { a.add("--world"); a.add(world); }
            return (map == null && npc == null && world == null) ? null : a.toArray(new String[0]);
        }

        void play() {
            String[] a = playArgs(selected(), dir());
            if (a == null) { append("[!] Hãy chọn dòng map / npc / world để phát thử."); return; }
            run("Phát thử", a, lines -> { appendAll(lines); refreshPlay(); });
        }

        void refreshPlay() {
            run("Đọc phát thử hiện tại", new String[]{"play", "--dir", dir()}, lines -> {
                String t = lines.isEmpty() ? "" : lines.get(lines.size() - 1);
                lbPlay.setText("   " + (t.startsWith("phát thử hiện tại") ? "ĐANG PHÁT THỬ " + t.substring(t.indexOf('{')) : "Không phát thử"));
            });
        }

        private void openDir() {
            try { Desktop.getDesktop().open(new File(dir())); } catch (Exception ex) { append("[LỖI] không mở được thư mục: " + ex.getMessage()); }
        }
    }

    // ================= Tab Server live: 2 terminal độc lập =================

    /** Lệnh chạy 1 tiến trình: dòng lệnh, thư mục, biến môi trường; error != null nghĩa là chưa đủ thông tin. */
    private static final class Launch {
        final List<String> cmd = new ArrayList<>();
        final Map<String, String> env = new LinkedHashMap<>();
        Path dir = ROOT;
        String error, info;
    }

    /** Một "terminal": ô log + nút Chạy / Dừng / Khởi động lại cho 1 tiến trình (server local hoặc server chính). */
    private final class Term {
        final String name;
        final java.util.function.Supplier<String> runningInfo;
        final JTextPane pane = newLogPane();
        final JLabel status = new JLabel();
        final JButton bStart = new JButton("Chạy"), bStop = new JButton("Dừng"), bRestart = new JButton("Khởi động lại");
        final Set<Process> stopped = java.util.concurrent.ConcurrentHashMap.newKeySet();
        volatile Process proc;
        java.util.function.Supplier<Launch> launcher;

        Term(String name, java.util.function.Supplier<String> runningInfo) {
            this.name = name;
            this.runningInfo = runningInfo;
            pane.setEditable(false);
            bStart.addActionListener(e -> start());
            bStop.addActionListener(e -> stop());
            bRestart.addActionListener(e -> restart());
            setUi(false);
        }

        JComponent panel() {
            JPanel head = new JPanel(new FlowLayout(FlowLayout.LEFT, 6, 3));
            JLabel title = new JLabel(name);
            title.setFont(title.getFont().deriveFont(Font.BOLD));
            head.add(title); head.add(bStart); head.add(bStop); head.add(bRestart); head.add(status);
            JPanel p = new JPanel(new BorderLayout());
            p.setBorder(BorderFactory.createTitledBorder(name));
            p.add(head, BorderLayout.NORTH);
            p.add(logPanel(pane, () -> pane.setText("")), BorderLayout.CENTER);
            return p;
        }

        boolean running() { Process p = proc; return p != null && p.isAlive(); }

        void start() { start(launcher.get()); }

        void start(Launch l) {
            if (running()) { say(pane, "[!] Đang chạy rồi."); return; }
            if (l.error != null) { say(pane, "[LỖI] " + l.error); return; }
            say(pane, "========== " + name.toUpperCase() + " ==========");
            say(pane, "> " + String.join(" ", l.cmd));
            if (l.info != null) say(pane, l.info);
            if (cbConsole.isSelected() && isWindows()) { openConsole(l); return; }
            ProcessBuilder pb = new ProcessBuilder(l.cmd).directory(l.dir.toFile()).redirectErrorStream(true);
            pb.environment().putAll(l.env);
            final Process p;
            try {
                p = pb.start();
            } catch (IOException ex) {
                say(pane, "[LỖI] Không chạy được Python: " + ex.getMessage() + " (kiểm tra ô Python, ví dụ: python hoặc py)");
                return;
            }
            proc = p;
            setUi(true);
            Thread reader = new Thread(() -> {
                try (BufferedReader br = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = br.readLine()) != null) say(pane, line);
                } catch (IOException ignored) {}
                int code = -1;
                try { code = p.waitFor(); } catch (InterruptedException ignored) {}
                if (stopped.remove(p)) say(pane, "Đã dừng (exit code " + code + ").\n");
                else say(pane, (code == 0 ? "Đã kết thúc" : "[LỖI] Thoát ngoài ý muốn") + ", exit code " + code + "\n");
                if (proc == p) proc = null;
                setUi(running());
            }, "term-" + name);
            reader.setDaemon(true);
            reader.start();
        }

        /** Windows: mở cửa sổ console riêng qua file .bat tạm (tiến trình độc lập với giao diện). */
        void openConsole(Launch l) {
            try {
                Path bat = Files.createTempFile("server_console_", ".bat");
                StringBuilder sb = new StringBuilder("@echo off\r\nchcp 65001 >nul\r\ntitle ").append(name).append("\r\n");
                sb.append("cd /d \"").append(l.dir).append("\"\r\n");
                for (Map.Entry<String, String> en : l.env.entrySet()) sb.append("set ").append(en.getKey()).append('=').append(en.getValue()).append("\r\n");
                for (String c : l.cmd) sb.append(c.contains(" ") ? "\"" + c + "\"" : c).append(' ');
                sb.append("\r\necho.\r\necho === Da dung. Dong cua so nay hoac bam phim bat ky ===\r\npause >nul\r\ndel \"%~f0\"\r\n");
                Files.write(bat, sb.toString().getBytes(StandardCharsets.UTF_8));
                new ProcessBuilder("cmd", "/c", "start", name, bat.toString()).directory(l.dir.toFile()).start();
                say(pane, "Đã mở cửa sổ console riêng \"" + name + "\" (đóng cửa sổ đó để dừng).");
            } catch (IOException ex) {
                say(pane, "[LỖI] Không mở được cửa sổ console: " + ex.getMessage());
            }
        }

        /** Dừng tiến trình và gọi done (trên luồng giao diện) khi đã thoát. */
        void stopThen(Runnable done) {
            Process p = proc;
            if (p == null || !p.isAlive()) { if (done != null) done.run(); else say(pane, "[!] Chưa chạy."); return; }
            stopped.add(p);
            p.destroy();
            new Thread(() -> {
                try {
                    if (!p.waitFor(2, java.util.concurrent.TimeUnit.SECONDS)) { p.destroyForcibly(); p.waitFor(); }
                } catch (InterruptedException ignored) {}
                if (done != null) SwingUtilities.invokeLater(done);
            }, "term-stop-" + name).start();
        }

        void stop() { stopThen(null); }

        void restart() { stopThen(this::start); }

        void kill() { Process p = proc; if (p != null) p.destroyForcibly(); }

        void setUi(boolean running) {
            SwingUtilities.invokeLater(() -> {
                bStart.setEnabled(!running);
                bStop.setEnabled(running);
                bRestart.setEnabled(running);
                Process p = proc;
                if (running) {
                    status.setForeground(GREEN);
                    status.setText("● Đang chạy  " + runningInfo.get() + (p != null ? "  (PID " + p.pid() + ")" : ""));
                } else {
                    status.setForeground(Color.GRAY);
                    status.setText("● Đã dừng");
                }
            });
        }
    }

    private static boolean isWindows() { return System.getProperty("os.name", "").toLowerCase().contains("win"); }

    private JComponent buildServerTab() {
        termLocal.launcher = this::localLaunch;
        termMain.launcher = this::mainLaunch;

        JPanel form = new JPanel(new GridBagLayout());
        int r = 0;
        r = sep(form, r, "Chung");
        r = row(form, r, "Python (python / py / đường dẫn)", tfPython, browse(tfPython, false));
        r = row(form, r, "File chạy (server_live.py)", tfSrvScript, browse(tfSrvScript, false));
        r = sep(form, r, "Terminal 1 - Server local  (server_live.py serve)");
        JButton bSync = new JButton("Lấy IP mới của tab APK");
        bSync.addActionListener(e -> tfSrvIp.setText(tfNewIp.getText().trim()));
        r = row(form, r, "IP server local (--ip)", tfSrvIp, bSync);
        r = row(form, r, "Cổng (--port)", tfSrvPort, null);
        r = sep(form, r, "Terminal 2 - Server chính / bắt gói  (server_live.py live --iface N --no-serve)");
        JButton bList = new JButton("Liệt kê card mạng");
        bList.addActionListener(e -> termMain.start(listLaunch()));
        r = row(form, r, "Card mạng (--iface)", tfIface, bList);
        r = row(form, r, "IP server chính (--main-ip, trống = tự nhận)", tfMainIp, null);
        r = row(form, r, "tshark (trống = tự tìm)", tfTshark, browse(tfTshark, false));
        r = row(form, r, "Tùy chọn", cbOverwrite, null);
        r = row(form, r, "", cbDry, null);
        r = row(form, r, "", cbConsole, null);

        JPanel btns = new JPanel(new FlowLayout(FlowLayout.LEFT, 6, 4));
        btns.add(button("Chạy cả hai (server local + server chính)", e -> { termLocal.start(); termMain.start(); }));
        btns.add(button("Dừng cả hai", e -> { termLocal.stop(); termMain.stop(); }));
        btns.add(button("Khởi động lại cả hai", e -> { termLocal.restart(); termMain.restart(); }));
        btns.add(new JLabel("   Log: logs\\laster_local.log, logs\\laster_server.log (lần chạy mới nén log cũ thành .gz)"));

        JPanel top = new JPanel(new BorderLayout());
        top.add(form, BorderLayout.CENTER);
        top.add(btns, BorderLayout.SOUTH);

        JSplitPane split = new JSplitPane(JSplitPane.HORIZONTAL_SPLIT, termLocal.panel(), termMain.panel());
        split.setResizeWeight(0.5);
        split.setBorder(null);

        JPanel tab = new JPanel(new BorderLayout(8, 8));
        tab.setBorder(BorderFactory.createEmptyBorder(8, 0, 0, 0));
        tab.add(top, BorderLayout.NORTH);
        tab.add(split, BorderLayout.CENTER);
        return tab;
    }

    /** File chạy: đường dẫn tuyệt đối, hoặc tính từ gốc dự án, rồi tới thư mục làm việc. */
    private Path serverScript() {
        Path p = Paths.get(tfSrvScript.getText().trim());
        if (p.isAbsolute()) return p;
        Path inRoot = ROOT.resolve(p);
        return Files.exists(inRoot) ? inRoot : workDir().resolve(p);
    }

    /** python -u server_live.py <args...> */
    private Launch baseLaunch(String... args) {
        Launch l = new Launch();
        String py = tfPython.getText().trim();
        Path script = serverScript();
        if (py.isEmpty()) { l.error = "Chưa nhập lệnh Python."; return l; }
        if (!Files.isRegularFile(script)) { l.error = "Không thấy file chạy: " + script; return l; }
        l.cmd.add(py); l.cmd.add("-u"); l.cmd.add(script.toString());
        l.cmd.addAll(Arrays.asList(args));
        l.dir = ROOT;
        l.env.put("PYTHONIOENCODING", "utf-8");
        l.env.put("PYTHONUTF8", "1");
        return l;
    }

    /** Terminal 1: server local. */
    private Launch localLaunch() {
        String ip = tfSrvIp.getText().trim(), portStr = tfSrvPort.getText().trim();
        if (ip.isEmpty()) { Launch l = new Launch(); l.error = "Chưa nhập IP server local."; return l; }
        int port;
        try {
            port = Integer.parseInt(portStr);
            if (port < 1 || port > 65535) throw new NumberFormatException();
        } catch (NumberFormatException ex) { Launch l = new Launch(); l.error = "Cổng không hợp lệ: " + portStr; return l; }
        Launch l = baseLaunch("serve", "--ip", ip, "--port", String.valueOf(port));
        if (l.error == null) {
            l.env.put("SERVER_IP", ip);
            l.env.put("SERVER_PORT", String.valueOf(port));
            l.info = "IP " + ip + " | cổng " + port + " | log logs\\laster_local.log";
        }
        return l;
    }

    /** Terminal 2: server chính (bắt gói, không chạy server local - server local đã chạy ở terminal 1). */
    private Launch mainLaunch() {
        String iface = tfIface.getText().trim();
        if (iface.isEmpty()) { Launch l = new Launch(); l.error = "Chưa nhập card mạng (bấm \"Liệt kê card mạng\" để xem số)."; return l; }
        List<String> a = new ArrayList<>(Arrays.asList("live", "--iface", iface, "--no-serve"));
        for (String ip : tfMainIp.getText().trim().split("[,;\\s]+")) if (!ip.isEmpty()) { a.add("--main-ip"); a.add(ip); }
        if (!tfTshark.getText().trim().isEmpty()) { a.add("--tshark"); a.add(tfTshark.getText().trim()); }
        if (cbOverwrite.isSelected()) a.add("--overwrite");
        if (cbDry.isSelected()) a.add("--dry");
        Launch l = baseLaunch(a.toArray(new String[0]));
        if (l.error == null) l.info = "Card mạng " + iface + (tfMainIp.getText().trim().isEmpty() ? " | server chính: tự nhận" : " | server chính: " + tfMainIp.getText().trim())
                + " | log logs\\laster_server.log | hãy ĐĂNG NHẬP MỚI trong game";
        return l;
    }

    /** Liệt kê card mạng: live --list (chạy 1 lần trong terminal server chính). */
    private Launch listLaunch() {
        List<String> a = new ArrayList<>(Arrays.asList("live", "--list"));
        if (!tfTshark.getText().trim().isEmpty()) { a.add("--tshark"); a.add(tfTshark.getText().trim()); }
        return baseLaunch(a.toArray(new String[0]));
    }

    // ================= Lưu / nạp dữ liệu đã nhập =================

    /** Nạp giá trị đã lưu ở lần chạy trước, rồi tự lưu mỗi khi người dùng sửa ô nhập. */
    private void loadAndAutoSaveSettings() {
        Map<String, JTextField> fields = new LinkedHashMap<>();
        fields.put("work", tfWork);       fields.put("apktool", tfApktool);
        fields.put("apk", tfApk);         fields.put("smali", tfSmali);
        fields.put("oldIp", tfOldIp);     fields.put("newIp", tfNewIp);
        fields.put("oldPkg", tfOldPkg);   fields.put("newPkg", tfNewPkg);
        fields.put("appName", tfAppName); fields.put("out", tfOut);
        fields.put("signer", tfSigner);   fields.put("ks", tfKs);
        fields.put("alias", tfAlias);
        fields.put("runErrMsg", tfRunErrMsg);
        fields.put("waitSec", tfWaitSec);  fields.put("waitMsg", tfWaitMsg);
        fields.put("py", tfPython);       fields.put("srvScript", tfSrvScript);
        fields.put("srvIp", tfSrvIp);     fields.put("srvPort", tfSrvPort);
        fields.put("iface", tfIface);     fields.put("mainIp", tfMainIp);
        fields.put("tshark", tfTshark);

        for (Map.Entry<String, JTextField> en : fields.entrySet()) {
            String saved = PREFS.get("f_" + en.getKey(), null);
            if (saved != null && !(en.getKey().equals("signer") && saved.isEmpty()))
                en.getValue().setText(saved);
        }
        if (cbRemember.isSelected()) pfPass.setText(PREFS.get("f_pass", ""));

        javax.swing.event.DocumentListener save = new javax.swing.event.DocumentListener() {
            void go() { saveSettings(fields); }
            public void insertUpdate(javax.swing.event.DocumentEvent e) { go(); }
            public void removeUpdate(javax.swing.event.DocumentEvent e) { go(); }
            public void changedUpdate(javax.swing.event.DocumentEvent e) { go(); }
        };
        fields.values().forEach(f -> f.getDocument().addDocumentListener(save));
        pfPass.getDocument().addDocumentListener(save);
        cbRemember.addActionListener(e -> saveSettings(fields));
        cbSkipWait.addActionListener(e -> PREFS.putBoolean("skipWait", cbSkipWait.isSelected()));
        cbRunErr.addActionListener(e -> PREFS.putBoolean("runErr", cbRunErr.isSelected()));
        cbOverwrite.addActionListener(e -> PREFS.putBoolean("srvOverwrite", cbOverwrite.isSelected()));
        cbDry.addActionListener(e -> PREFS.putBoolean("srvDry", cbDry.isSelected()));
        cbConsole.addActionListener(e -> PREFS.putBoolean("srvConsole", cbConsole.isSelected()));
        Runtime.getRuntime().addShutdownHook(new Thread(() -> saveSettings(fields)));
    }

    private void saveSettings(Map<String, JTextField> fields) {
        fields.forEach((k, f) -> PREFS.put("f_" + k, f.getText()));
        PREFS.putBoolean("rememberPass", cbRemember.isSelected());
        if (cbRemember.isSelected()) PREFS.put("f_pass", new String(pfPass.getPassword()));
        else PREFS.remove("f_pass");
    }

    // ================= Chức năng chính =================

    private void chooseAndDecode() {
        // Đã có đường dẫn APK hợp lệ thì dùng luôn, không mở hộp chọn file
        String cur = tfApk.getText().trim();
        Path curPath = cur.isEmpty() ? null : resolveIn(cur, "apk");
        boolean ok = curPath != null && Files.isRegularFile(curPath) && cur.toLowerCase().endsWith(".apk");
        if (ok) {
            tfApk.setText(curPath.toAbsolutePath().toString());
        } else {
            JFileChooser fc = new JFileChooser(tfWork.getText());
            fc.setDialogTitle("Chọn file APK cần giải nén");
            fc.setFileFilter(new javax.swing.filechooser.FileNameExtensionFilter("APK (*.apk)", "apk"));
            if (fc.showOpenDialog(this) != JFileChooser.APPROVE_OPTION) return;
            tfApk.setText(fc.getSelectedFile().getAbsolutePath());
        }

        runTask("GIẢI NÉN", () -> {
            Path decoded = decodedDir();
            say("Xóa thư mục cũ: " + decoded);
            deleteRecursive(decoded);
            int code = exec(javaCmd("d", tfApk.getText().trim(), "-f", "-o", decoded.toString()));
            if (code != 0) throw new IOException("apktool d lỗi, exit code " + code);
            say("Giải nén xong -> " + decoded);
            String curName = readAppName(decoded);
            if (curName != null) {
                say("Tên ứng dụng hiện tại: " + curName);
                SwingUtilities.invokeLater(() -> tfAppName.setText(curName));
            }
        });
    }

    private void buildAndSign() {
        runTask("BUILD + KÝ + XÁC MINH", () -> {
            Path decoded = decodedDir();
            if (!Files.isDirectory(decoded)) throw new IOException("Chưa giải nén APK (không thấy thư mục decoded).");

            // --- Đổi IP ---
            Path smali = decoded.resolve(tfSmali.getText().trim());
            String oldIp = tfOldIp.getText().trim(), newIp = tfNewIp.getText().trim();
            if (!oldIp.isEmpty() && !newIp.isEmpty()) {
                int n = replaceInFile(smali, oldIp, newIp);
                say("Đổi IP: " + n + " vị trí trong " + smali.getFileName());
                String after = read(smali);
                say("  còn IP cũ: " + after.contains(oldIp) + " | có IP mới: " + after.contains(newIp));
            }

            // --- Hộp thoại "Hãy đợi...": chờ quá lâu thì báo lỗi + quay về giao diện trước (bật/tắt được, idempotent) ---
            boolean waitNotice = cbSkipWait.isSelected();
            int waitSec = 5;
            try { waitSec = Math.max(1, Math.min(32, Integer.parseInt(tfWaitSec.getText().trim()))); } catch (NumberFormatException ignore) { }
            String waitMsg = tfWaitMsg.getText().trim();
            if (waitMsg.isEmpty()) waitMsg = "Tính năng chưa khả dụng";
            patchWaitNotice(smali, waitNotice, waitSec, waitMsg);
            say(waitNotice ? "Hộp thoại \"Hãy đợi...\": sau " + waitSec + "s sẽ báo \"" + waitMsg + "\" và quay về giao diện trước"
                           : "Giữ nguyên hộp thoại \"Hãy đợi...\" (đã gỡ bản vá nếu có)");

            // --- "Vận hành lỗi": bắt Exception trong GameCanvas.run, báo + đóng màn trên cùng, game chạy tiếp ---
            boolean runErr = cbRunErr.isSelected();
            String runErrMsg = tfRunErrMsg.getText().trim();
            if (runErrMsg.isEmpty()) runErrMsg = "Tính năng chưa khả dụng";
            patchRunError(smali.resolveSibling("GameCanvas.smali"), runErr, runErrMsg);
            say(runErr ? "\"Vận hành lỗi\": sẽ báo \"" + runErrMsg + "\" và quay về màn hình trước (GameCanvas.smali)"
                       : "Giữ nguyên xử lý \"Vận hành lỗi\" (đã gỡ bản vá nếu có)");

            // --- Đổi package (idempotent: chạy lại nhiều lần không bị truyenky11) ---
            Path manifest = decoded.resolve("AndroidManifest.xml");
            String oldPkg = tfOldPkg.getText().trim(), newPkg = tfNewPkg.getText().trim();
            if (!oldPkg.isEmpty() && !newPkg.isEmpty()) {
                String c = read(manifest);
                c = c.replace(newPkg, oldPkg).replace(oldPkg, newPkg);
                write(manifest, c);
                say("Đổi package: " + oldPkg + " -> " + newPkg);
                for (String line : c.split("\\R"))
                    if (line.contains("package=") || line.contains("authorities")) say("  " + line.trim());
            }

            // --- Đổi tên ứng dụng ---
            String appName = tfAppName.getText().trim();
            if (!appName.isEmpty()) {
                changeAppName(decoded, appName);
            }

            // --- Build -> zipalign -> ký -> xác minh. File trung gian là file tạm, tự xóa ---
            Path built = Files.createTempFile("server_build_", ".apk");
            Path aligned = Files.createTempFile("server_aligned_", ".apk");
            try {
                say("[1/4] Build");
                int code = exec(javaCmd("b", decoded.toString(), "-o", built.toString()));
                if (code != 0) throw new IOException("apktool b lỗi, exit code " + code);

                say("[2/4] Zipalign");
                Path toSign = zipalign(built, aligned);

                say("[3/4] Ký APK");
                Path out = signApk(toSign);

                say("[4/4] Xác minh chữ ký");
                code = exec(signerCmd("verify", "--verbose", out.toString()));
                if (code != 0) throw new IOException("Xác minh chữ ký thất bại, exit code " + code);

                say("==> APK cài được: " + out);
                say("    Package : " + tfNewPkg.getText().trim());
                if (!appName.isEmpty()) say("    Tên app : " + appName);
            } finally {
                Files.deleteIfExists(built);
                Files.deleteIfExists(aligned);
            }
        });
    }

    private static final String MOD_BEGIN = "# [MOD_WAIT_NOTICE_BEGIN]";
    private static final String MOD_END = "# [MOD_WAIT_NOTICE_END]";
    private static final String OLD_BEGIN = "# [MOD_SKIP_WAIT_BEGIN]";   // bản vá cũ (ẩn hộp thoại) - luôn được gỡ
    private static final String OLD_END = "# [MOD_SKIP_WAIT_END]";
    private static final String WAIT_METHOD = ".method public static waitForRequest(Lcom/hz/net/Message;II)Z";

    private static String stripBlock(String c, String begin, String end) {
        return c.replaceAll("(?s)[ \\t]*" + java.util.regex.Pattern.quote(begin) + ".*?"
                + java.util.regex.Pattern.quote(end) + "\\R", "");
    }

    /** Chuỗi Java -> literal smali: ký tự ngoài ASCII đổi thành \\uXXXX. */
    private static String smaliString(String s) {
        StringBuilder sb = new StringBuilder("\"");
        for (char ch : s.toCharArray()) {
            if (ch == '"') sb.append("\\\"");
            else if (ch == '\\') sb.append("\\\\");
            else if (ch < 0x20 || ch > 0x7e) sb.append(String.format("\\u%04x", (int) ch));
            else sb.append(ch);
        }
        return sb.append('"').toString();
    }

    /**
     * Chèn (enable=true) hoặc gỡ (enable=false) bản vá ở đầu mỗi vòng chờ của MsgHandler.waitForRequest:
     * nếu hộp thoại vẫn là "Hãy đợi..." (STR_PLEASE_WIAT) quá {@code seconds} giây thì
     * hiện thông báo {@code message} (WorldMessage.addPromptMsg), tắt cờ chờ và return false,
     * tức là thoát vòng chờ y như khi hết thời gian chờ -> game trở về giao diện trước đó.
     * Khi server vẫn trả dữ liệu ("Nhận dữ liệu") thì mốc thời gian được game đặt lại nên không bị cắt.
     */
    private static void patchWaitNotice(Path smali, boolean enable, int seconds, String message) throws IOException {
        if (!Files.exists(smali)) throw new FileNotFoundException("Không thấy file: " + smali);
        String c = read(smali);
        String nl = c.contains("\r\n") ? "\r\n" : "\n";
        c = stripBlock(stripBlock(c, MOD_BEGIN, MOD_END), OLD_BEGIN, OLD_END);   // luôn về trạng thái sạch
        if (enable) {
            int m = c.indexOf(WAIT_METHOD);
            if (m < 0) throw new IOException("Không thấy method waitForRequest(Message, int, int) trong " + smali.getFileName());
            int end = c.indexOf(".end method", m);
            int lbl = c.indexOf("    :goto_1", m);
            if (lbl < 0 || lbl > end) throw new IOException("waitForRequest không có nhãn :goto_1, không chèn được.");
            int at = c.indexOf('\n', lbl) + 1;
            String[] lines = {
                "    " + MOD_BEGIN,
                "    sget-object v9, Lcom/hz/main/MsgHandler;->loadingText:Ljava/lang/String;",
                "",
                "    const-string v10, \"H\\u00e3y \\u0111\\u1ee3i...\"",
                "",
                "    invoke-virtual {v10, v9}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z",
                "",
                "    move-result v9",
                "",
                "    if-eqz v9, :mod_wait_cont",
                "",
                "    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J",
                "",
                "    move-result-wide v9",
                "",
                "    sget-wide v11, Lcom/hz/main/MsgHandler;->waitingStartTime:J",
                "",
                "    sub-long/2addr v9, v11",
                "",
                "    const-wide/16 v11, 0x" + Integer.toHexString(seconds * 1000),
                "",
                "    cmp-long v9, v9, v11",
                "",
                "    if-ltz v9, :mod_wait_cont",
                "",
                "    const-string v9, " + smaliString(message),
                "",
                "    invoke-static {v9}, Lcom/hz/main/WorldMessage;->addPromptMsg(Ljava/lang/String;)V",
                "",
                "    const/4 v9, 0x0",
                "",
                "    sput-boolean v9, Lcom/hz/main/MsgHandler;->isRequestWaiting:Z",
                "",
                "    sput-object v3, Lcom/hz/main/MsgHandler;->loadingText:Ljava/lang/String;",
                "",
                "    return v9",
                "",
                "    :mod_wait_cont",
                "    " + MOD_END,
                ""
            };
            c = c.substring(0, at) + String.join(nl, lines) + c.substring(at);
        }
        write(smali, c);
    }

    private static final String RUN_BEGIN = "# [MOD_RUN_ERROR_BEGIN]";
    private static final String RUN_END = "# [MOD_RUN_ERROR_END]";

    /**
     * GameCanvas.run(): catch Exception vốn hiện Form "Vận hành lỗi" rồi THOÁT vòng lặp (game đứng).
     * Bản vá: bắt lỗi -> UIHandler.closeTopUI() (về màn hình trước) -> UIHandler.alertMessage(message)
     * -> quay lại đầu vòng lặp. Nếu lỗi lặp liên tiếp > 3 vòng thì giữ hành vi cũ (tránh lặp vô hạn).
     */
    private static void patchRunError(Path smali, boolean enable, String message) throws IOException {
        if (!Files.exists(smali)) throw new FileNotFoundException("Không thấy file: " + smali);
        String c = read(smali);
        String nl = c.contains("\r\n") ? "\r\n" : "\n";
        c = stripBlock(c, RUN_BEGIN, RUN_END);                       // luôn về trạng thái sạch
        if (enable) {
            // 1) field đếm lỗi liên tiếp
            int dm = c.indexOf("# direct methods");
            if (dm < 0) dm = c.indexOf(".method ");
            if (dm < 0) throw new IOException("GameCanvas.smali không có method nào.");
            String fld = RUN_BEGIN + nl + ".field public static modErrCount:I" + nl + RUN_END + nl + nl;
            c = c.substring(0, dm) + fld + c.substring(dm);

            // 2) trong run(): reset bộ đếm sau khi logic()+doRepaint() chạy ổn
            int m = c.indexOf(".method public run()V");
            if (m < 0) throw new IOException("Không thấy method run() trong GameCanvas.smali");
            int end = c.indexOf(".end method", m);
            int lg = c.indexOf("->logic()V", m);
            int rp = lg < 0 ? -1 : c.indexOf("->doRepaint()V", lg);
            if (lg < 0 || rp < 0 || rp > end) throw new IOException("run() không có logic()/doRepaint() như dự kiến.");
            int at = c.indexOf('\n', rp) + 1;
            String reset = String.join(nl,
                "    " + RUN_BEGIN,
                "    const/4 v7, 0x0",
                "",
                "    sput v7, Lcom/hz/main/GameCanvas;->modErrCount:I",
                "    " + RUN_END,
                "");
            c = c.substring(0, at) + reset + c.substring(at);

            // 3) trong catch_0: báo + về màn trước + chạy tiếp
            end = c.indexOf(".end method", m);
            int cj = c.indexOf(":catch_0", m);
            int me = cj < 0 ? -1 : c.indexOf("move-exception v0", cj);
            if (cj < 0 || me < 0 || me > end) throw new IOException("run() không có :catch_0 như dự kiến.");
            at = c.indexOf('\n', me) + 1;
            String[] lines = {
                "    " + RUN_BEGIN,
                "    sget v7, Lcom/hz/main/GameCanvas;->modErrCount:I",
                "",
                "    add-int/lit8 v7, v7, 0x1",
                "",
                "    sput v7, Lcom/hz/main/GameCanvas;->modErrCount:I",
                "",
                "    const/4 v8, 0x3",
                "",
                "    if-gt v7, v8, :mod_run_error_fatal",
                "",
                "    :mod_try_start",
                "    invoke-static {}, Lcom/hz/ui/UIHandler;->closeTopUI()V",
                "",
                "    const-string v7, " + smaliString(message),
                "",
                "    invoke-static {v7}, Lcom/hz/ui/UIHandler;->alertMessage(Ljava/lang/String;)Lcom/hz/ui/UIHandler;",
                "    :mod_try_end",
                "    .catch Ljava/lang/Exception; {:mod_try_start .. :mod_try_end} :mod_swallow",
                "",
                "    goto :goto_0",
                "",
                "    :mod_swallow",
                "    move-exception v7",
                "",
                "    goto :goto_0",
                "",
                "    :mod_run_error_fatal",
                "    " + RUN_END,
                ""
            };
            c = c.substring(0, at) + String.join(nl, lines) + c.substring(at);
        }
        write(smali, c);
    }

    /** Căn chỉnh APK (bắt buộc để cài được trên Android 11+). Không có zipalign thì bỏ qua. */
    private Path zipalign(Path in, Path out) throws Exception {
        File signer = new File(tfSigner.getText().trim());
        File dir = signer.getParentFile();
        File za = dir == null ? null : new File(dir, "zipalign.exe");
        if (za == null || !za.exists()) za = dir == null ? null : new File(dir, "zipalign");
        if (za == null || !za.exists()) {
            say("  (không tìm thấy zipalign cạnh apksigner, bỏ qua bước này)");
            return in;
        }
        Files.deleteIfExists(out);
        int code = exec(Arrays.asList(za.getAbsolutePath(), "-f", "-p", "4", in.toString(), out.toString()));
        if (code != 0) throw new IOException("zipalign lỗi, exit code " + code);
        return out;
    }

    private Path signApk(Path unsigned) throws Exception {
        Path ks = resolveIn(tfKs.getText(), "apk");
        String pass = new String(pfPass.getPassword());
        if (pass.isEmpty()) throw new IOException("Hãy nhập mật khẩu keystore.");
        if (!Files.exists(ks)) createKeystore(ks, pass);

        Path out = resolveIn(tfOut.getText(), "apk");       // APK đã build + ký luôn nằm trong apk\\
        Files.createDirectories(out.getParent());
        Files.deleteIfExists(out);
        int code = exec(signerCmd("sign", "--ks", ks.toString(), "--ks-key-alias", tfAlias.getText().trim(),
                "--ks-pass", "pass:" + pass, "--out", out.toString(), unsigned.toString()));
        if (code != 0) throw new IOException("apksigner sign lỗi, exit code " + code);
        return out;
    }

    /** Chỉ tạo khi chưa có keystore. Keystore đã có thì luôn dùng lại (bản cập nhật cần cùng khóa ký). */
    private void createKeystore(Path ks, String pass) throws Exception {
        if (pass.length() < 6) throw new IOException("Chưa có keystore, cần mật khẩu >= 6 ký tự để tạo mới.");
        say("  Chưa có keystore, tạo mới: " + ks);
        String keytool = Paths.get(System.getProperty("java.home"), "bin", "keytool").toString();
        int code = exec(Arrays.asList(keytool, "-genkeypair", "-keystore", ks.toString(),
                "-alias", tfAlias.getText().trim(), "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
                "-storepass", pass, "-keypass", pass, "-dname", "CN=server, O=local, C=VN"));
        if (code != 0) throw new IOException("keytool lỗi, exit code " + code);
    }

    // ================= Tên ứng dụng =================

    private static final java.util.regex.Pattern APP_LABEL = java.util.regex.Pattern.compile(
            "<application\\b[^>]*?android:label=\"([^\"]*)\"", java.util.regex.Pattern.DOTALL);

    private static java.util.regex.Pattern stringPattern(String key) {
        return java.util.regex.Pattern.compile(
                "(<string\\s+name=\"" + java.util.regex.Pattern.quote(key) + "\"[^>]*>)(.*?)(</string>)",
                java.util.regex.Pattern.DOTALL);
    }

    /** Danh sách res/values*\/strings.xml. */
    private static List<Path> stringFiles(Path decoded) throws IOException {
        List<Path> list = new ArrayList<>();
        Path res = decoded.resolve("res");
        if (!Files.isDirectory(res)) return list;
        try (Stream<Path> s = Files.list(res)) {
            s.filter(d -> d.getFileName().toString().startsWith("values"))
             .map(d -> d.resolve("strings.xml")).filter(Files::exists).forEach(list::add);
        }
        Collections.sort(list);
        return list;
    }

    /** Đọc tên ứng dụng hiện tại (null nếu không tìm thấy). */
    private String readAppName(Path decoded) {
        try {
            java.util.regex.Matcher m = APP_LABEL.matcher(read(decoded.resolve("AndroidManifest.xml")));
            if (!m.find()) return null;
            String label = m.group(1);
            if (!label.startsWith("@string/")) return label;
            java.util.regex.Pattern p = stringPattern(label.substring(8));
            Path def = decoded.resolve("res/values/strings.xml");
            List<Path> files = new ArrayList<>(stringFiles(decoded));
            if (Files.exists(def)) { files.remove(def); files.add(0, def); }
            for (Path f : files) {
                java.util.regex.Matcher sm = p.matcher(read(f));
                if (sm.find()) return sm.group(2).replace("\\'", "'").replace("&amp;", "&");
            }
        } catch (IOException ignored) {}
        return null;
    }

    private void changeAppName(Path decoded, String name) throws IOException {
        Path manifest = decoded.resolve("AndroidManifest.xml");
        String m = read(manifest);
        java.util.regex.Matcher lm = APP_LABEL.matcher(m);
        if (!lm.find()) throw new IOException("Không tìm thấy android:label trong thẻ <application>.");
        String label = lm.group(1);

        if (label.startsWith("@string/")) {
            String key = label.substring(8);
            String val = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                             .replace("'", "\\'").replace("\"", "\\\"");
            int files = 0;
            for (Path f : stringFiles(decoded)) {
                String c = read(f);
                java.util.regex.Matcher sm = stringPattern(key).matcher(c);
                if (sm.find()) {
                    write(f, sm.replaceAll(java.util.regex.Matcher.quoteReplacement("") + "$1"
                            + java.util.regex.Matcher.quoteReplacement(val) + "$3"));
                    files++;
                }
            }
            if (files == 0) throw new IOException("Không thấy string '" + key + "' trong res/values*/strings.xml");
            say("Đổi tên ứng dụng -> \"" + name + "\" (string '" + key + "', " + files + " file strings.xml)");
        } else {
            String val = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;");
            write(manifest, m.substring(0, lm.start(1)) + val + m.substring(lm.end(1)));
            say("Đổi tên ứng dụng -> \"" + name + "\" (android:label trong manifest)");
        }
    }

    // ================= Tiện ích chạy lệnh =================

    private List<String> javaCmd(String... args) {
        List<String> cmd = new ArrayList<>();
        cmd.add(Paths.get(System.getProperty("java.home"), "bin", "java").toString());
        cmd.add("-jar");
        cmd.add(apktoolPath().toString());
        cmd.addAll(Arrays.asList(args));
        return cmd;
    }

    private List<String> signerCmd(String... args) {
        List<String> cmd = new ArrayList<>();
        String signer = tfSigner.getText().trim();
        if (signer.isEmpty()) throw new IllegalStateException("Chưa chọn apksigner.bat");
        if (signer.toLowerCase().endsWith(".bat")) {
            cmd.add("cmd");
            cmd.add("/c");
        }
        cmd.add(signer);
        cmd.addAll(Arrays.asList(args));
        return cmd;
    }

    private int exec(List<String> cmd) throws IOException, InterruptedException {
        List<String> shown = new ArrayList<>(cmd);
        for (int i = 0; i < shown.size(); i++) if (shown.get(i).startsWith("pass:")) shown.set(i, "pass:****");
        say("> " + String.join(" ", shown));
        ProcessBuilder pb = new ProcessBuilder(cmd).directory(workDir().toFile()).redirectErrorStream(true);
        // apksigner.bat đọc JAVA_HOME của hệ thống; nếu biến này trỏ sai thì lỗi -> ép dùng đúng JDK đang chạy tool
        pb.environment().put("JAVA_HOME", System.getProperty("java.home"));
        Process p = pb.start();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = br.readLine()) != null) say(line);
        }
        return p.waitFor();
    }

    private interface Job { void run() throws Exception; }

    private void runTask(String name, Job job) {
        setButtons(false);
        new Thread(() -> {
            say("========== " + name + " ==========");
            try {
                job.run();
                say("[OK] " + name + " hoàn tất.\n");
            } catch (Exception ex) {
                say("[LỖI] " + ex.getMessage() + "\n");
            } finally {
                SwingUtilities.invokeLater(() -> setButtons(true));
            }
        }).start();
    }

    private void setButtons(boolean on) { buttons.forEach(b -> b.setEnabled(on)); }

    private void say(String s) { say(log, s); }

    private void say(JTextPane pane, String s) {
        SwingUtilities.invokeLater(() -> {
            StyledDocument doc = pane.getStyledDocument();
            SimpleAttributeSet a = new SimpleAttributeSet();
            Color c = colorOf(s);
            if (c != null) StyleConstants.setForeground(a, c);
            if (isHeader(s)) StyleConstants.setBold(a, true);
            try {
                doc.insertString(doc.getLength(), s + "\n", a);
                if (doc.getLength() > 600_000) doc.remove(0, 150_000);   // log server chạy lâu: cắt bớt phần đầu
            } catch (BadLocationException ignored) {}
            pane.setCaretPosition(doc.getLength());
        });
    }

    // ---- Tô màu log ----
    private static final Color RED = new Color(200, 30, 30), ORANGE = new Color(200, 115, 0),
            GREEN = new Color(20, 140, 55), BLUE = new Color(50, 100, 190), HEAD = new Color(110, 60, 170);

    private static boolean isHeader(String s) {
        return s.startsWith("==========") || s.matches("^\\[\\d/\\d\\].*");
    }

    private static Color colorOf(String s) {
        String l = s.toLowerCase();
        if (s.startsWith("> ")) return BLUE;                       // dòng lệnh
        if (isHeader(s)) return HEAD;                              // tiêu đề / các bước
        if (s.startsWith("[LỖI]") || l.startsWith("e: ") || l.contains("error") || l.contains("exception")
                || l.contains("lỗi") || l.contains("failed") || l.contains("thất bại")) return RED;
        if (l.startsWith("verified using")) return l.endsWith("true") ? GREEN : ORANGE;
        if (l.startsWith("traceback") || l.startsWith("[-]")) return RED;            // log server
        if (l.contains("[!]")) return ORANGE;
        if (l.startsWith("server on") || l.startsWith("server chạy") || l.startsWith("[+]") || l.contains("[tự nhận]")
                || l.contains("[mới]") || l.contains("[nạp nóng]") || l.contains("[trận đánh]") || l.contains("[tiến độ]")) return GREEN;
        if (l.contains("[khác]") || l.contains("[thay]") || l.contains("[chờ]")) return ORANGE;
        if (l.startsWith("warning") || l.startsWith("w: ") || l.contains("cảnh báo")
                || l.contains("bỏ qua") || l.contains("không tìm thấy") || l.contains("chưa có keystore")) return ORANGE;
        if (s.startsWith("[OK]") || s.startsWith("==>") || l.startsWith("verifies") || l.contains("giải nén xong")
                || l.startsWith("đã ký") || l.startsWith("i: built apk")) return GREEN;
        return null;
    }

    /** Ô log dùng font monospace, cỡ bằng cỡ chữ chung của app. */
    private void applyLogFont() {
        for (JTextPane pane : Arrays.asList(log, termLocal.pane, termMain.pane)) {
            Style def = pane.getStyledDocument().getStyle(StyleContext.DEFAULT_STYLE);
            StyleConstants.setFontFamily(def, Font.MONOSPACED);
            StyleConstants.setFontSize(def, uiFontSize);
            pane.setFont(new Font(Font.MONOSPACED, Font.PLAIN, uiFontSize));
            pane.revalidate();
            pane.repaint();
        }
    }

    /** Nhân tất cả font mặc định của Swing theo tỉ lệ size/12 (giữ font gốc để không bị nhân dồn). */
    private static void applyUiFontSize(int size) {
        if (BASE_FONTS.isEmpty()) {
            for (Object k : Collections.list(UIManager.getDefaults().keys())) {
                Object v = UIManager.get(k);
                if (v instanceof Font) BASE_FONTS.put(k, (Font) v);
            }
        }
        float scale = size / (float) BASE_UI_SIZE;
        for (Map.Entry<Object, Font> e : BASE_FONTS.entrySet()) {
            Font f = e.getValue();
            UIManager.put(e.getKey(), new FontUIResource(f.deriveFont(Math.max(6f, f.getSize2D() * scale))));
        }
    }

    private void applyUiFont() {
        applyUiFontSize(uiFontSize);
        SwingUtilities.updateComponentTreeUI(this);
        applyLogFont();
        termLocal.setUi(termLocal.running());
        termMain.setUi(termMain.running());
        revalidate();
        repaint();
    }

    private void setWrap(boolean on) {
        wrapText = on;
        wrapBoxes.forEach(b -> b.setSelected(on));
        miWrap.setSelected(on);
        PREFS.putBoolean("wrap", on);
        for (JTextPane pane : Arrays.asList(log, termLocal.pane, termMain.pane)) { pane.revalidate(); pane.repaint(); }
    }

    private void clearLog() {
        log.setText("");
    }

    // ================= File helpers =================

    /** Thư mục làm việc = gốc dự án, tự tạo nếu chưa có. */
    private Path workDir() {
        Path p = Paths.get(tfWork.getText().trim());
        try { Files.createDirectories(p); } catch (IOException ignored) {}
        return p;
    }

    /** apktool.jar: tìm cạnh tool trước, rồi tới thư mục data. */
    private Path apktoolPath() {
        Path p = Paths.get(tfApktool.getText().trim());
        if (p.isAbsolute()) return p;
        Path inApp = Paths.get("").toAbsolutePath().resolve(p);
        return Files.exists(inApp) ? inApp : workDir().resolve(p);
    }

    /** APK giải nén nằm trong data\\decoded (tách khỏi data\\server nên giải nén lại không xóa dữ liệu server). */
    private Path decodedDir() { return workDir().resolve("data").resolve("decoded"); }

    /** Đường dẫn tuyệt đối giữ nguyên; chỉ có TÊN FILE thì nằm trong thư mục mặc định (apk\\); còn lại tính từ gốc dự án. */
    private static Path resolveIn(String text, String defaultDir) {
        Path p = Paths.get(text.trim());
        if (p.isAbsolute()) return p;
        if (p.getNameCount() == 1) return ROOT.resolve(defaultDir).resolve(p);
        return ROOT.resolve(p);
    }

    private Path resolve(String p) {
        Path path = Paths.get(p.trim());
        return path.isAbsolute() ? path : workDir().resolve(path);
    }

    private static String read(Path p) throws IOException {
        return new String(Files.readAllBytes(p), StandardCharsets.UTF_8);
    }

    private static void write(Path p, String s) throws IOException {
        Files.write(p, s.getBytes(StandardCharsets.UTF_8)); // UTF-8 không BOM
    }

    private static int replaceInFile(Path p, String from, String to) throws IOException {
        if (!Files.exists(p)) throw new FileNotFoundException("Không thấy file: " + p);
        String c = read(p);
        int count = 0, idx = 0;
        while ((idx = c.indexOf(from, idx)) >= 0) { count++; idx += from.length(); }
        write(p, c.replace(from, to));
        return count;
    }

    private static void deleteRecursive(Path dir) throws IOException {
        if (!Files.exists(dir)) return;
        try (Stream<Path> s = Files.walk(dir)) {
            s.sorted(Comparator.reverseOrder()).forEach(p -> p.toFile().delete());
        }
    }

    /** Ưu tiên apksigner nằm trong dự án: bin\\36.1.0\\apksigner.bat; không có thì dò Android SDK. */
    private static String defaultApksigner() {
        Path local = ROOT.resolve("bin").resolve("36.1.0").resolve("apksigner.bat");
        return Files.isRegularFile(local) ? local.toString() : detectApksigner();
    }

    private static String detectApksigner() {
        String local = System.getenv("LOCALAPPDATA");
        if (local == null) return "";
        File bt = new File(local, "Android\\Sdk\\build-tools");
        File[] vers = bt.listFiles(File::isDirectory);
        if (vers == null || vers.length == 0) return "";
        Arrays.sort(vers, Comparator.comparing(File::getName).reversed());
        for (File v : vers) {
            File f = new File(v, "apksigner.bat");
            if (f.exists()) return f.getAbsolutePath();
        }
        return "";
    }

    // ================= UI helpers =================

    private JMenuItem item(String t, java.awt.event.ActionListener a) {
        JMenuItem m = new JMenuItem(t);
        m.addActionListener(a);
        return m;
    }

    private JButton button(String t, java.awt.event.ActionListener a) {
        JButton b = new JButton(t);
        b.addActionListener(a);
        buttons.add(b);
        return b;
    }

    private JButton browse(JTextField tf, boolean dirOnly) {
        JButton b = new JButton("...");
        b.addActionListener(e -> {
            JFileChooser fc = new JFileChooser(tfWork.getText());
            if (dirOnly) fc.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
            if (fc.showOpenDialog(this) == JFileChooser.APPROVE_OPTION) tf.setText(fc.getSelectedFile().getAbsolutePath());
        });
        return b;
    }

    private int row(JPanel p, int r, String label, JComponent field, JComponent extra) {
        GridBagConstraints g = new GridBagConstraints();
        g.insets = new Insets(2, 4, 2, 4);
        g.gridy = r;
        g.gridx = 0; g.anchor = GridBagConstraints.WEST;
        p.add(new JLabel(label), g);
        g.gridx = 1; g.weightx = 1; g.fill = GridBagConstraints.HORIZONTAL;
        p.add(field, g);
        g.gridx = 2; g.weightx = 0; g.fill = GridBagConstraints.NONE;
        if (extra != null) p.add(extra, g);
        return r + 1;
    }

    private int sep(JPanel p, int r, String title) {
        GridBagConstraints g = new GridBagConstraints();
        g.gridy = r; g.gridx = 0; g.gridwidth = 3;
        g.fill = GridBagConstraints.HORIZONTAL;
        g.insets = new Insets(8, 4, 2, 4);
        JLabel l = new JLabel(title) {
            @Override public void updateUI() {        // đổi cỡ chữ toàn app: tính lại font đậm theo font mới
                setFont(null);
                super.updateUI();
                setFont(getFont().deriveFont(Font.BOLD));
            }
        };
        l.setBorder(BorderFactory.createMatteBorder(0, 0, 1, 0, Color.GRAY));
        p.add(l, g);
        return r + 1;
    }

    public static void main(String[] args) {
        SwingUtilities.invokeLater(() -> {
            try { UIManager.setLookAndFeel(UIManager.getSystemLookAndFeelClassName()); } catch (Exception ignored) {}
            applyUiFontSize(PREFS.getInt("uiFont", BASE_UI_SIZE));
            new ApkToolGui().setVisible(true);
        });
    }
}
