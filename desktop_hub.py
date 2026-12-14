import sys, json, os, re, datetime, threading, subprocess, tempfile, urllib.request, webbrowser
from pathlib import Path

DATA = Path(os.environ.get("APPDATA", Path.home())) / "DesktopHub.json"
THEMES = {
    "ダーク": ("#16181d", "#e8eaed", "#4f8cff"),
    "ミッドナイト": ("#0b1020", "#dfe7ff", "#7c5cff"),
    "フォレスト": ("#14201a", "#e3f1e7", "#3ecf8e"),
    "ライト": ("#f4f5f7", "#22252b", "#2f6fed"),
}
DEFAULT = {"opacity": 92, "bg": "#16181d", "fg": "#e8eaed", "accent": "#4f8cff", "todos": [],
           "reminders": [], "on_top": True, "frameless": True, "work": 25, "brk": 5, "pos": None,
           "autostart": False, "bgimg": "", "dim": 55, "goal_name": "", "goal_date": "",
           "ics_url": "", "links": [], "memo": "", "log": {}, "icon_snap": True,
           "mini": False, "edge_hide": False, "hotkey": "Ctrl+Alt+H", "tags": ["勉強", "仕事", "その他"],
           "log2": {}, "days": [], "pending_notes": None, "dock": "", "sysmon": True}
WD = "月火水木金土日"

VERSION = "v0"
REPO = "ritoguri/DesktopHub"


def vkey(v):
    try: return tuple(int(x) for x in v.lstrip("v").split("."))
    except Exception: return (0,)


def load():
    try: return {**DEFAULT, **json.loads(DATA.read_text(encoding="utf-8"))}
    except Exception: return dict(DEFAULT)


def save(d):
    try: DATA.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception: pass


def set_autostart(on):
    if sys.platform != "win32": return
    import winreg
    k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    if on:
        if getattr(sys, "frozen", False):
            cmd = f'"{sys.executable}"'
        else:
            cmd = f'"{sys.executable.replace("python.exe", "pythonw.exe")}" "{os.path.abspath(__file__)}"'
        winreg.SetValueEx(k, "DesktopHub", 0, winreg.REG_SZ, cmd)
    else:
        try: winreg.DeleteValue(k, "DesktopHub")
        except FileNotFoundError: pass


def open_link(p):
    if p.lower().startswith(("http://", "https://")): webbrowser.open(p)
    elif hasattr(os, "startfile"): os.startfile(p)
    else: subprocess.Popen(["xdg-open", p])


def apply_update(new_exe):
    cur = sys.executable
    bat = os.path.join(tempfile.gettempdir(), "desktophub_update.bat")
    with open(bat, "w", encoding="cp932") as f:
        f.write(f'@echo off\r\ntimeout /t 2 /nobreak >nul\r\nmove /y "{new_exe}" "{cur}"\r\nstart "" "{cur}"\r\ndel "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000)


# ---------- ICS (Googleカレンダーの秘密のURL) ----------
def _unfold(text):
    out = []
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if ln[:1] in (" ", "\t") and out: out[-1] += ln[1:]
        else: out.append(ln)
    return out


def _parse_dt(params, val):
    val = val.strip()
    if "VALUE=DATE" in params.upper() and "T" not in val or len(val) == 8:
        return datetime.datetime.strptime(val[:8], "%Y%m%d"), True
    if val.endswith("Z"):
        dt = datetime.datetime.strptime(val[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone().replace(tzinfo=None), False
    return datetime.datetime.strptime(val[:15], "%Y%m%dT%H%M%S"), False


def _occurs(ev, day):
    if ev.get("cancel") or "start" not in ev: return None
    s = ev["start"]; allday = ev.get("allday", False); sd = s.date()
    end = ev.get("end") or (s + datetime.timedelta(days=1 if allday else 0))
    r = ev.get("rrule")
    label_time = "" if allday else s.strftime("%H:%M")
    if not r:
        last = (end - datetime.timedelta(seconds=1)).date() if end > s else sd
        if not (sd <= day <= max(last, sd)): return None
        if sd < day and not allday: label_time = ""
    else:
        if day < sd: return None
        until = r.get("UNTIL")
        if until and day > datetime.datetime.strptime(until[:8], "%Y%m%d").date(): return None
        iv = int(r.get("INTERVAL", "1") or 1); f = r.get("FREQ", ""); delta = (day - sd).days
        days = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
        if f == "DAILY": hit = delta % iv == 0
        elif f == "WEEKLY":
            byday = [x[-2:] for x in r.get("BYDAY", "").split(",") if x] or [days[sd.weekday()]]
            hit = days[day.weekday()] in byday and ((delta + sd.weekday()) // 7) % iv == 0
        elif f == "MONTHLY": hit = day.day == sd.day and ((day.year - sd.year) * 12 + day.month - sd.month) % iv == 0
        elif f == "YEARLY": hit = (day.month, day.day) == (sd.month, sd.day) and (day.year - sd.year) % iv == 0
        else: hit = False
        if not hit: return None
    if day.strftime("%Y%m%d") in ev.get("ex", set()): return None
    return {"allday": allday or not label_time, "time": label_time,
            "label": label_time or "終日", "title": ev.get("title", "(無題)")}


def ics_events(text, day):
    evs, cur = [], None
    for ln in _unfold(text):
        if ln == "BEGIN:VEVENT": cur = {"ex": set()}; continue
        if ln == "END:VEVENT":
            if cur:
                e = _occurs(cur, day)
                if e: evs.append(e)
            cur = None; continue
        if cur is None or ":" not in ln: continue
        key, val = ln.split(":", 1); name, _, params = key.partition(";"); name = name.upper()
        try:
            if name == "DTSTART": cur["start"], cur["allday"] = _parse_dt(params, val)
            elif name == "DTEND": cur["end"], _ = _parse_dt(params, val)
            elif name == "SUMMARY": cur["title"] = val.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ")
            elif name == "RRULE": cur["rrule"] = dict(p.split("=", 1) for p in val.split(";") if "=" in p)
            elif name == "EXDATE":
                for v in val.split(","): cur["ex"].add(v.strip()[:8])
            elif name == "STATUS" and val.strip().upper() == "CANCELLED": cur["cancel"] = True
        except Exception:
            pass
    evs.sort(key=lambda e: (not e["allday"], e["time"]))
    return evs


# ---------- タスク・記録 ----------
def roll_tasks(todos, today):
    ts = today.isoformat(); changed = False
    for t in todos:
        rep, last = t.get("rep", ""), t.get("last", "")
        if not (t.get("done") and rep and last and last < ts): continue
        if rep == "daily": reset = True
        else:
            ld = datetime.date.fromisoformat(last)
            reset = today.weekday() == t.get("wd", 0) or (today - ld).days >= 7
        if not reset: continue
        t["done"] = False; changed = True
        if t.get("due"):
            d = datetime.date.fromisoformat(t["due"]); step = datetime.timedelta(days=1 if rep == "daily" else 7)
            while d < today: d += step
            t["due"] = d.isoformat()
    return changed


def days_left(s, today):
    try: return (datetime.date.fromisoformat(s) - today).days
    except Exception: return None


def week_minutes(log, today):
    return sum(log.get((today - datetime.timedelta(days=i)).isoformat(), 0) for i in range(today.weekday() + 1))


# ---------- アイコン配置 ----------
def snap_pos(x, y, w, h, cw, ch, others, snap=True, thr=12, grid=8, gap=4):
    if snap:
        xs = [0, cw - w]; ys = [0, ch - h]
        for ol, ot, ow, oh in others:
            xs += [ol + ow + gap, ol - w - gap, ol, ol + ow - w]
            ys += [ot + oh + gap, ot - h - gap, ot, ot + oh - h]
        bx = min(xs, key=lambda v: abs(v - x)); by = min(ys, key=lambda v: abs(v - y))
        x = bx if abs(bx - x) <= thr else round(x / grid) * grid
        y = by if abs(by - y) <= thr else round(y / grid) * grid
    return max(0, min(x, max(cw - w, 0))), max(0, min(y, max(ch - h, 0)))


def overlaps(a, b):
    al, at, aw, ah = a; bl, bt, bw, bh = b
    return al < bl + bw and bl < al + aw and at < bt + bh and bt < at + ah


def free_slot(w, h, placed, cols=4, rows=30):
    for r in range(rows):
        for c in range(cols):
            rect = (8 + c * 92, 8 + r * 104, w, h)
            if not any(overlaps(rect, o) for o in placed): return rect[0], rect[1]
    return 8, 8


# ---------- v1.1 ロジック ----------
def leaf_links(links):
    for l in links:
        if l.get("g"):
            for c in l.get("items", []): yield c
        else: yield l


def set_focus(todos, idx, today, limit=3):
    ts = today.isoformat(); t = todos[idx]
    if t.get("focus") == ts: t["focus"] = ""; return True
    if sum(1 for x in todos if x.get("focus") == ts) >= limit: return False
    t["focus"] = ts; return True


def week_tag_minutes(log2, today):
    out = {}
    for i in range(today.weekday() + 1):
        for tag, m in log2.get((today - datetime.timedelta(days=i)).isoformat(), {}).items(): out[tag] = out.get(tag, 0) + m
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def calc_streak(days, today):
    st = set(days); d = today if today.isoformat() in st else today - datetime.timedelta(days=1); n = 0
    while d.isoformat() in st: n += 1; d -= datetime.timedelta(days=1)
    return n


def next_item(reminders, events, hm):
    c = [(r["t"], r["m"]) for r in reminders if r["t"] > hm]
    c += [(e["time"], e["title"]) for e in events if e.get("time") and e["time"] > hm]
    return min(c) if c else None


# ---------- システム使用率 ----------
def cpu_times():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        i, k, u = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
        f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime
        return f(i), f(k) + f(u)
    with open("/proc/stat") as fh:
        p = [int(x) for x in fh.readline().split()[1:]]
    return p[3] + (p[4] if len(p) > 4 else 0), sum(p[:8])


def cpu_percent(prev, cur):
    di, dt = cur[0] - prev[0], cur[1] - prev[1]
    return 0 if dt <= 0 else max(0, min(100, round(100 * (dt - di) / dt)))


def mem_info():
    if sys.platform == "win32":
        import ctypes
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS(); m.dwLength = ctypes.sizeof(m); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        total = m.ullTotalPhys; used = total - m.ullAvailPhys
    else:
        info = {}
        with open("/proc/meminfo") as fh:
            for ln in fh:
                k, v = ln.split(":", 1); info[k] = int(v.split()[0]) * 1024
        total = info["MemTotal"]; used = total - info["MemAvailable"]
    return round(100 * used / total) if total else 0, used / 2**30, total / 2**30


# ---------- GUI ----------
from PySide6.QtCore import Qt, QTimer, QTime, QDate, QObject, Signal, QRect, QPoint, QSize, QFileInfo, QPropertyAnimation, QAbstractAnimation
from PySide6.QtGui import QFont, QColor, QPainter, QPixmap, QPen, QKeySequence, QCursor
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QLineEdit, QSpinBox, QMessageBox, QTimeEdit, QColorDialog, QSlider, QDialog,
    QFormLayout, QCheckBox, QSystemTrayIcon, QStyle, QMenu, QTabWidget, QComboBox, QDateEdit, QTextEdit, QFileDialog,
    QToolButton, QKeySequenceEdit, QFileIconProvider, QInputDialog, QTableWidget, QTableWidgetItem, QAbstractItemView)


def qss(d, solid=False):
    bg = QColor(d["bg"]); dark = bg.lightness() < 128
    pc = bg.lighter(140) if dark else bg.darker(106)
    panel = f"rgba({pc.red()},{pc.green()},{pc.blue()},{235 if solid else 200})"
    base = d["bg"] if solid else "transparent"
    return f"""QWidget{{background:{base};color:{d['fg']};font-family:'Meiryo UI';font-size:13px;}}
    QLabel#cap{{color:{d['accent']};font-size:11px;font-weight:bold;letter-spacing:2px;margin-top:6px;}}
    QLabel#sub{{color:#8a8f98;}}
    QPushButton{{background:{panel};border:none;border-radius:6px;padding:6px 8px;}}
    QPushButton:hover{{background:{d['accent']};color:#fff;}}
    QToolButton{{background:{panel};border:none;border-radius:8px;padding:4px;}}
    QToolButton:hover{{background:{d['accent']};color:#fff;}}
    QListWidget,QLineEdit,QTextEdit,QSpinBox,QTimeEdit,QDateEdit,QComboBox{{background:{panel};border:none;border-radius:6px;padding:4px;}}
    QComboBox QAbstractItemView{{background:{d['bg']};}}
    QTabWidget::pane{{border:none;}}
    QTabBar::tab{{background:transparent;color:#8a8f98;padding:6px 12px;}}
    QTabBar::tab:selected{{color:{d['fg']};border-bottom:2px solid {d['accent']};}}"""


class Updater(QObject):
    found = Signal(str, str, str); ready = Signal(str, str); failed = Signal(str); uptodate = Signal()

    def check(self, manual=False):
        if not getattr(sys, "frozen", False):
            if manual: self.failed.emit("更新はexe版でのみ動作します")
            return
        threading.Thread(target=self._check, args=(manual,), daemon=True).start()

    def _check(self, manual):
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers={"User-Agent": "DesktopHub"})
            rel = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
            tag = rel["tag_name"]
            if vkey(tag) <= vkey(VERSION):
                if manual: self.uptodate.emit()
                return
            url = next(a["browser_download_url"] for a in rel["assets"] if a["name"].lower().endswith(".exe"))
            self.found.emit(tag, url, rel.get("body") or "")
        except Exception as e:
            if manual: self.failed.emit(f"更新の確認に失敗: {e}")

    def download(self, tag, url):
        def run():
            try:
                dst = os.path.join(tempfile.gettempdir(), "DesktopHub_new.exe")
                urllib.request.urlretrieve(url, dst)
                self.ready.emit(tag, dst)
            except Exception as e:
                self.failed.emit(f"ダウンロードに失敗: {e}")
        threading.Thread(target=run, daemon=True).start()


class Toast(QWidget):
    def __init__(self, hub, title, msg, snooze=None, snooze_text="あと5分"):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.hub = hub; d = hub.d; self.setObjectName("toast")
        self.setAttribute(Qt.WA_ShowWithoutActivating); self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet(qss(d, True) + f"QWidget#toast{{border:1px solid {d['accent']};}}")
        v = QVBoxLayout(self); v.setContentsMargins(14, 12, 14, 12)
        t = QLabel(title); t.setObjectName("cap"); v.addWidget(t)
        m = QLabel(msg); m.setWordWrap(True); m.setFont(QFont("Meiryo UI", 12)); v.addWidget(m)
        r = QHBoxLayout()
        if snooze:
            sb = QPushButton(snooze_text); sb.clicked.connect(lambda: (self.close(), snooze())); r.addWidget(sb)
        ok = QPushButton("OK"); ok.clicked.connect(self.close); r.addWidget(ok); v.addLayout(r)
        self.setFixedWidth(280); self.adjustSize()
        hub.toasts.append(self); Toast.layout_all(hub); self.show()
        QTimer.singleShot(60000, self.close)

    @staticmethod
    def layout_all(hub):
        ag = QApplication.primaryScreen().availableGeometry(); y = ag.bottom() - 16
        for t in hub.toasts:
            y -= t.height(); t.move(ag.right() - 16 - t.width(), y); y -= 8

    def closeEvent(self, e):
        if self in self.hub.toasts: self.hub.toasts.remove(self)
        Toast.layout_all(self.hub); super().closeEvent(e)


def to_hotkey(seq):
    if seq.isEmpty(): return None
    kc = seq[0]
    try:
        mods = kc.keyboardModifiers(); key = kc.key()
        m = (1 if mods & Qt.AltModifier else 0) | (2 if mods & Qt.ControlModifier else 0) | \
            (4 if mods & Qt.ShiftModifier else 0) | (8 if mods & Qt.MetaModifier else 0)
        k = key.value if hasattr(key, "value") else int(key)
    except AttributeError:
        v = int(kc)
        m = (1 if v & 0x08000000 else 0) | (2 if v & 0x04000000 else 0) | (4 if v & 0x02000000 else 0) | (8 if v & 0x10000000 else 0)
        k = v & 0x01FFFFFF
    if not m: return None
    if 0x30 <= k <= 0x39 or 0x41 <= k <= 0x5A: return (m, k)
    if 0x01000030 <= k <= 0x0100003B: return (m, 0x70 + k - 0x01000030)
    return None


class Hotkeys(QObject):
    fired = Signal(int)

    def __init__(self):
        super().__init__(); self.tid = None; self.th = None; self.failed = []

    def set(self, mapping):
        self.stop()
        if sys.platform != "win32": return
        ready = threading.Event()
        self.th = threading.Thread(target=self._loop, args=(dict(mapping), ready), daemon=True)
        self.th.start(); ready.wait(2)

    def stop(self):
        if self.tid and sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)
            if self.th: self.th.join(1)
        self.tid = None

    def _loop(self, mapping, ready):
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32; msg = wintypes.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ok = [i for i, (m, v) in mapping.items() if u.RegisterHotKey(None, i, m | 0x4000, v)]
        self.failed = [i for i in mapping if i not in ok]; ready.set()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312: self.fired.emit(int(msg.wParam))
        for i in ok: u.UnregisterHotKey(None, i)


class KeyDialog(QDialog):
    def __init__(self, d, link):
        super().__init__(None); self.setWindowTitle(f"ショートカットキー: {link['n']}"); self.setStyleSheet(qss(d, True))
        v = QVBoxLayout(self)
        v.addWidget(QLabel("キーの組み合わせを押してください\n(Ctrl / Alt / Shift / Win のどれか + 英数字 または F1〜F12)"))
        self.ed = QKeySequenceEdit(QKeySequence(link.get("k", "")))
        try: self.ed.setMaximumSequenceLength(1)
        except Exception: pass
        v.addWidget(self.ed)
        r = QHBoxLayout(); cl = QPushButton("クリア"); cl.clicked.connect(self.ed.clear)
        ok = QPushButton("OK"); ok.clicked.connect(self.accept); r.addWidget(cl); r.addWidget(ok); v.addLayout(r)


class IconBtn(QToolButton):
    def __init__(self, L, link):
        super().__init__(L.canvas); self.L = L; self.link = link; self.dragging = False
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.clicked.connect(self.on_click)
        self.update_look()

    def on_click(self):
        if self.link.get("g"): self.L.open_group(self)
        else: self.L.hub.try_open(self.link["p"], self.link)

    def update_look(self):
        s = self.link.get("s", 48); self.setIconSize(QSize(s, s)); self.setFixedSize(s + 24, s + 34)
        if self.link.get("g"): self.setIcon(self.L.hub.style().standardIcon(QStyle.SP_DirIcon))
        else: self.setIcon(self.L.icon_for(self.link["p"]))
        self.setText(self.fontMetrics().elidedText(self.link["n"], Qt.ElideRight, s + 16))
        if self.link.get("g"): tip = f"{self.link['n']}\n{len(self.link.get('items', []))}個"
        else:
            tip = f"{self.link['n']}\n{self.link['p']}"
            if self.link.get("k"): tip += f"\n[{self.link['k']}]"
        self.setToolTip(tip)
        self.setCursor(Qt.SizeAllCursor if self.L.edit else Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if self.L.edit and e.button() == Qt.LeftButton:
            self.off = e.position().toPoint(); self.start = self.pos(); self.dragging = True; self.raise_(); return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.dragging:
            p = self.mapToParent(e.position().toPoint()) - self.off
            self.move(p); self.L.show_ghost(self, p.x(), p.y()); return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.dragging: self.dragging = False; self.L.drop(self); return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e): self.L.menu(self, e.globalPos())


class Canvas(QWidget):
    def __init__(self, L):
        super().__init__(); self.L = L; self.setMinimumHeight(240); self.setAcceptDrops(True)

    def _ok(self, e):
        md = e.mimeData()
        if md.hasUrls() or (md.hasText() and md.text().strip().lower().startswith("http")): e.acceptProposedAction()

    def dragEnterEvent(self, e): self._ok(e)
    def dragMoveEvent(self, e): self._ok(e)
    def dropEvent(self, e): self.L.on_drop(e)

    def paintEvent(self, e):
        L = self.L; p = QPainter(self); d = L.hub.d
        fg = QColor(d["fg"]); fg.setAlpha(28 if not L.edit else 70)
        p.setPen(QPen(fg, 1, Qt.DashLine if L.edit else Qt.SolidLine)); p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)
        if L.edit:
            dot = QColor(d["fg"]); dot.setAlpha(60); p.setPen(dot)
            for gx in range(8, self.width(), 16):
                for gy in range(8, self.height(), 16): p.drawPoint(gx, gy)
        if L.ghost is not None:
            c = QColor(d["accent"] if L.ghost_ok else "#ff6b6b")
            p.setPen(QPen(c, 2, Qt.DashLine)); fill = QColor(c); fill.setAlpha(50); p.setBrush(fill)
            p.drawRoundedRect(QRect(*L.ghost), 8, 8)


class Launcher(QWidget):
    def __init__(self, hub):
        super().__init__(); self.hub = hub; self.edit = False; self.ghost = None; self.ghost_ok = True; self.btns = []
        self.provider = QFileIconProvider()
        v = QVBoxLayout(self); v.setContentsMargins(0, 4, 0, 0)
        r1 = QHBoxLayout()
        for text, fn in (("＋ファイル", self.add_file), ("＋URL", self.add_url), ("＋グループ", self.new_group)):
            b = QPushButton(text); b.clicked.connect(fn); r1.addWidget(b)
        v.addLayout(r1)
        r2 = QHBoxLayout()
        self.be = QPushButton("配置を変える"); self.be.setCheckable(True); self.be.toggled.connect(self.set_edit); r2.addWidget(self.be)
        self.bs = QPushButton("吸着"); self.bs.setCheckable(True); self.bs.setChecked(hub.d["icon_snap"]); self.bs.toggled.connect(self.set_snap); r2.addWidget(self.bs)
        v.addLayout(r2)
        r3 = QHBoxLayout(); r3.addWidget(QLabel("全体の大きさ"))
        self.sl = QSlider(Qt.Horizontal); self.sl.setRange(32, 96); self.sl.setSingleStep(8); self.sl.setValue(48)
        self.sl.sliderReleased.connect(lambda: self.set_all_size(self.sl.value())); r3.addWidget(self.sl); v.addLayout(r3)
        self.fcap = QLabel("FREQUENT"); self.fcap.setObjectName("cap"); v.addWidget(self.fcap)
        self.fbox = QWidget(); self.fl = QHBoxLayout(self.fbox); self.fl.setContentsMargins(0, 0, 0, 0); v.addWidget(self.fbox)
        self.canvas = Canvas(self); v.addWidget(self.canvas, 1)
        self.hint = QLabel("右クリック: 大きさ / キー / グループ / 名前 / 削除。ファイルはここにドロップで追加"); self.hint.setObjectName("sub"); self.hint.setWordWrap(True); v.addWidget(self.hint)

    def icon_for(self, path):
        st = self.hub.style()
        if path.lower().startswith(("http://", "https://")): return st.standardIcon(QStyle.SP_DriveNetIcon)
        if os.path.exists(path): return self.provider.icon(QFileInfo(path))
        return st.standardIcon(QStyle.SP_FileIcon)

    def refresh(self):
        for b in self.btns: b.deleteLater()
        self.btns = []; placed = []
        for link in self.hub.d["links"]:
            link.setdefault("s", 48)
            if link.get("g"): link.setdefault("items", [])
            b = IconBtn(self, link); w, h = b.width(), b.height()
            if "x" not in link or "y" not in link: link["x"], link["y"] = free_slot(w, h, placed)
            b.move(link["x"], link["y"]); b.show(); placed.append((link["x"], link["y"], w, h)); self.btns.append(b)
        save(self.hub.d); self.hub.register_hotkeys(); self.refresh_freq()

    def refresh_freq(self):
        while self.fl.count():
            w = self.fl.takeAt(0).widget()
            if w: w.deleteLater()
        top = sorted([l for l in leaf_links(self.hub.d["links"]) if l.get("c", 0) > 0], key=lambda l: -l["c"])[:4]
        self.fcap.setVisible(bool(top)); self.fbox.setVisible(bool(top))
        for l in top:
            b = QPushButton(self.fontMetrics().elidedText(l["n"], Qt.ElideRight, 70)); b.setToolTip(f"{l['n']}  ({l['c']}回)")
            b.clicked.connect(lambda _, l=l: self.hub.try_open(l["p"], l)); self.fl.addWidget(b)
        self.fl.addStretch()

    def others(self, btn):
        return [(o.x(), o.y(), o.width(), o.height()) for o in self.btns if o is not btn]

    def show_ghost(self, btn, x, y):
        w, h = btn.width(), btn.height(); oth = self.others(btn)
        gx, gy = snap_pos(x, y, w, h, self.canvas.width(), self.canvas.height(), oth, self.hub.d["icon_snap"])
        self.ghost = (gx, gy, w, h); self.ghost_ok = not any(overlaps(self.ghost, o) for o in oth); self.canvas.update()

    def drop(self, btn):
        if self.ghost and self.ghost_ok:
            btn.move(self.ghost[0], self.ghost[1]); btn.link["x"], btn.link["y"] = self.ghost[0], self.ghost[1]
        else: btn.move(btn.start)
        self.ghost = None; self.canvas.update(); save(self.hub.d)

    def set_edit(self, on):
        self.edit = on; self.be.setText("配置を確定" if on else "配置を変える"); self.ghost = None
        for b in self.btns: b.update_look()
        self.canvas.update()

    def set_snap(self, on): self.hub.d["icon_snap"] = on; save(self.hub.d)

    def add_link(self, name, path, pos=None, refresh=True):
        link = {"n": name, "p": path, "s": 48}
        if pos is not None:
            w, h = 72, 82
            oth = [(l["x"], l["y"], l.get("s", 48) + 24, l.get("s", 48) + 34) for l in self.hub.d["links"] if "x" in l]
            x, y = snap_pos(pos.x() - w // 2, pos.y() - h // 2, w, h, self.canvas.width(), self.canvas.height(), oth, self.hub.d["icon_snap"])
            if not any(overlaps((x, y, w, h), o) for o in oth): link["x"], link["y"] = x, y
        self.hub.d["links"].append(link)
        if refresh: self.refresh()

    def add_file(self):
        p, _ = QFileDialog.getOpenFileName(None, "ファイルを選択")
        if p: self.add_link(Path(p).stem, p)

    def add_url(self):
        u, ok = QInputDialog.getText(None, "URLを追加", "URL:")
        if ok and u.strip():
            u = u.strip(); host = re.sub(r"^https?://(www\.)?", "", u).split("/")[0] or u
            self.add_link(host, u if u.lower().startswith("http") else "https://" + u)

    def on_drop(self, e):
        pos = e.position().toPoint(); md = e.mimeData(); items = []
        for u in md.urls():
            if u.isLocalFile(): p = u.toLocalFile(); items.append((Path(p).stem or Path(p).name, p))
            else:
                s = u.toString(); items.append((re.sub(r"^https?://(www\.)?", "", s).split("/")[0] or s, s))
        if not items and md.hasText() and md.text().strip().lower().startswith("http"):
            s = md.text().strip(); items.append((re.sub(r"^https?://(www\.)?", "", s).split("/")[0] or s, s))
        for i, (n, p) in enumerate(items): self.add_link(n, p, pos + QPoint(i * 12, i * 12), refresh=False)
        if items: e.acceptProposedAction(); self.refresh()

    def set_all_size(self, s):
        for l in self.hub.d["links"]: l["s"] = s
        self.refresh()

    def new_group(self):
        t, ok = QInputDialog.getText(None, "グループを追加", "グループ名:")
        if ok and t.strip(): self.hub.d["links"].append({"n": t.strip(), "p": "", "g": True, "items": [], "s": 48}); self.refresh()

    def open_group(self, btn):
        g = btn.link; m = QMenu()
        for it in g.get("items", []): m.addAction(it["n"], lambda it=it: self.hub.try_open(it["p"], it))
        if not g.get("items"): m.addAction("(空のグループ)").setEnabled(False)
        else:
            m.addSeparator(); sm = m.addMenu("外に出す")
            for it in g["items"]: sm.addAction(it["n"], lambda it=it: self.eject(g, it))
        m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def eject(self, g, it):
        g["items"].remove(it); it.pop("x", None); it.pop("y", None); self.hub.d["links"].append(it); self.refresh()

    def move_to_group(self, link, g):
        self.hub.d["links"].remove(link); link.pop("x", None); link.pop("y", None); g["items"].append(link); self.refresh()

    def ungroup(self, g):
        for it in g.get("items", []): it.pop("x", None); it.pop("y", None); self.hub.d["links"].append(it)
        self.hub.d["links"].remove(g); self.refresh()

    def menu(self, btn, pos):
        link = btn.link; m = QMenu(); sm = m.addMenu("大きさ")
        for name, s in (("小 32", 32), ("中 48", 48), ("大 64", 64), ("特大 96", 96)):
            sm.addAction(name, lambda ss=s: self.set_size(link, ss))
        if link.get("g"):
            m.addAction("グループを解除(中身を外へ)", lambda: self.ungroup(link))
        else:
            m.addAction(f"ショートカットキー設定…  [{link.get('k') or 'なし'}]", lambda: self.set_key(link))
            groups = [g for g in self.hub.d["links"] if g.get("g")]
            if groups:
                gm = m.addMenu("グループへ移動")
                for g in groups: gm.addAction(g["n"], lambda g=g: self.move_to_group(link, g))
        m.addAction("名前を変更…", lambda: self.rename(link)); m.addAction("削除", lambda: self.remove(link)); m.exec(pos)

    def set_size(self, link, s): link["s"] = s; self.refresh()

    def rename(self, link):
        t, ok = QInputDialog.getText(None, "名前を変更", "名前:", text=link["n"])
        if ok and t.strip(): link["n"] = t.strip(); self.refresh()

    def remove(self, link):
        extra = "(中身も削除されます)" if link.get("g") and link.get("items") else ""
        if QMessageBox.question(None, "削除", f"「{link['n']}」を削除しますか？{extra}") == QMessageBox.Yes:
            self.hub.d["links"].remove(link); self.refresh()

    def set_key(self, link):
        dlg = KeyDialog(self.hub.d, link)
        if not dlg.exec(): return
        seq = dlg.ed.keySequence()
        if seq.isEmpty(): link["k"] = ""
        else:
            hk = to_hotkey(seq)
            if not hk: QMessageBox.warning(None, "ショートカットキー", "Ctrl / Alt / Shift / Win のどれかと、英数字またはF1〜F12の組み合わせにしてください"); return
            if hk == self.hub.main_hk(): QMessageBox.warning(None, "ショートカットキー", "表示/非表示のホットキーと重複しています"); return
            for o in leaf_links(self.hub.d["links"]):
                if o is not link and o.get("k") and to_hotkey(QKeySequence(o["k"])) == hk:
                    QMessageBox.warning(None, "ショートカットキー", f"「{o['n']}」と重複しています"); return
            link["k"] = seq.toString()
        self.refresh()


def make_date_edit(fmt):
    w = QDateEdit(); w.setCalendarPopup(True); w.setDisplayFormat(fmt)
    w.setMinimumDate(QDate.currentDate().addDays(-1)); w.setSpecialValueText("なし"); w.setDate(w.minimumDate())
    return w


def date_value(w):
    return "" if w.date() == w.minimumDate() else w.date().toString("yyyy-MM-dd")


class Settings(QDialog):
    def __init__(self, d, hub):
        super().__init__(None); self.d = d; self.hub = hub; self.imported = False
        self.setWindowTitle("設定"); self.setStyleSheet(qss(d, True)); self.resize(400, 540)
        root = QVBoxLayout(self); tabs = QTabWidget(); root.addWidget(tabs)

        p1 = QWidget(); f = QFormLayout(p1)
        self.theme = QComboBox(); self.theme.addItems(list(THEMES) + ["カスタム"])
        cur = next((k for k, v in THEMES.items() if v == (d["bg"], d["fg"], d["accent"])), "カスタム")
        self.theme.setCurrentText(cur); self.theme.currentTextChanged.connect(self.set_theme)
        f.addRow("テーマ", self.theme)
        for lab, k in (("背景色", "bg"), ("文字色", "fg"), ("アクセント色", "accent")):
            b = QPushButton("選ぶ"); b.clicked.connect(lambda _, kk=k: self.pick(kk)); f.addRow(lab, b)
        self.op = QSlider(Qt.Horizontal); self.op.setRange(30, 100); self.op.setValue(d["opacity"]); f.addRow("透明度", self.op)
        self.dim = QSlider(Qt.Horizontal); self.dim.setRange(0, 90); self.dim.setValue(d["dim"]); f.addRow("背景画像の暗さ", self.dim)
        ib = QHBoxLayout(); b1 = QPushButton("画像を選ぶ"); b2 = QPushButton("解除")
        b1.clicked.connect(self.pick_img); b2.clicked.connect(lambda: d.update(bgimg="")); ib.addWidget(b1); ib.addWidget(b2); f.addRow("背景画像", ib)
        self.top = QCheckBox("常に最前面"); self.top.setChecked(d["on_top"]); f.addRow(self.top)
        self.fl = QCheckBox("枠なし(ドラッグで移動)"); self.fl.setChecked(d["frameless"]); f.addRow(self.fl)
        self.auto = QCheckBox("PC起動時に自動起動"); self.auto.setChecked(d["autostart"]); f.addRow(self.auto)
        self.eh = QCheckBox("画面の端に寄せると自動で隠す"); self.eh.setChecked(d["edge_hide"]); f.addRow(self.eh)
        self.sm = QCheckBox("CPU・メモリ使用率を表示"); self.sm.setChecked(d["sysmon"]); f.addRow(self.sm)
        tabs.addTab(p1, "表示")

        p2 = QWidget(); f2 = QFormLayout(p2)
        self.w = QSpinBox(); self.w.setRange(1, 180); self.w.setValue(d["work"]); self.w.setSuffix(" 分"); f2.addRow("作業", self.w)
        self.b = QSpinBox(); self.b.setRange(1, 60); self.b.setValue(d["brk"]); self.b.setSuffix(" 分"); f2.addRow("休憩", self.b)
        self.gn = QLineEdit(d["goal_name"]); self.gn.setPlaceholderText("例: 共通テスト"); f2.addRow("目標の名前", self.gn)
        self.gd = make_date_edit("yyyy/MM/dd"); self.gd.setMinimumDate(QDate(2000, 1, 1)); self.gd.setSpecialValueText("なし")
        if d["goal_date"]: self.gd.setDate(QDate.fromString(d["goal_date"], "yyyy-MM-dd"))
        else: self.gd.setDate(self.gd.minimumDate())
        f2.addRow("目標の日付", self.gd)
        tabs.addTab(p2, "タイマー・目標")

        p3 = QWidget(); v3 = QVBoxLayout(p3)
        rt = QHBoxLayout(); self.rt = QTimeEdit(QTime(20, 0)); self.rm = QLineEdit(); self.rm.setPlaceholderText("内容")
        ad = QPushButton("追加"); ad.clicked.connect(self.add_rem); rt.addWidget(self.rt); rt.addWidget(self.rm); rt.addWidget(ad)
        self.rl = QListWidget(); dl = QPushButton("選択を削除"); dl.clicked.connect(self.del_rem)
        v3.addLayout(rt); v3.addWidget(self.rl); v3.addWidget(dl); self.refresh_rem()
        tabs.addTab(p3, "リマインダー")

        p5 = QWidget(); v5 = QVBoxLayout(p5)
        v5.addWidget(QLabel("Googleカレンダーの「非公開URL(iCal形式)」を貼り付け\n(カレンダー設定 → カレンダーの統合 → iCal形式の非公開URL)"))
        self.ics = QLineEdit(d["ics_url"]); self.ics.setPlaceholderText("https://calendar.google.com/calendar/ical/.../basic.ics"); v5.addWidget(self.ics)
        v5.addWidget(QLabel("ホットキーは「ショートカット」タブで設定します"))
        chk = QPushButton("今すぐ更新を確認"); chk.clicked.connect(lambda: hub.up.check(True)); v5.addWidget(chk)
        ex = QPushButton("設定とデータを書き出し(バックアップ)"); ex.clicked.connect(self.export); v5.addWidget(ex)
        im = QPushButton("バックアップから読み込み"); im.clicked.connect(self.import_); v5.addWidget(im)
        q = QPushButton("アプリを終了"); q.clicked.connect(self.quit_app); v5.addWidget(q)
        v5.addStretch(); tabs.addTab(p5, "連携・データ")

        p6 = QWidget(); v6 = QVBoxLayout(p6)
        v6.addWidget(QLabel("キー欄をクリックして、押したい組み合わせを入力。Backspaceで解除"))
        self.kt = QTableWidget(0, 3); self.kt.setHorizontalHeaderLabels(["対象", "キー", "状態"])
        self.kt.horizontalHeader().setStretchLastSection(True); self.kt.setColumnWidth(0, 130); self.kt.setColumnWidth(1, 130)
        self.kt.verticalHeader().setVisible(False); self.kt.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v6.addWidget(self.kt); self.build_keys(); tabs.addTab(p6, "ショートカット")

        ok = QPushButton("保存"); ok.clicked.connect(self.accept); root.addWidget(ok)

    def build_keys(self):
        d = self.d; failed = set(getattr(self.hub.hk, "failed", []))
        idmap = {id(v): k for k, v in self.hub.hk_map.items()}
        rows = [("表示/非表示", d["hotkey"], None)]
        for l in d["links"]:
            if l.get("g"):
                for c in l.get("items", []): rows.append((f"{l['n']} / {c['n']}", c.get("k", ""), c))
            else: rows.append((l["n"], l.get("k", ""), l))
        self.kt.setRowCount(len(rows)); self.keds = []; self.klinks = []; self.korig = []; self.kfail = []
        for r, (name, key, link) in enumerate(rows):
            self.kt.setItem(r, 0, QTableWidgetItem(name)); self.kt.setItem(r, 2, QTableWidgetItem(""))
            ed = QKeySequenceEdit(QKeySequence(key))
            try: ed.setMaximumSequenceLength(1)
            except Exception: pass
            self.kt.setCellWidget(r, 1, ed); self.keds.append(ed); self.klinks.append(link); self.korig.append(key)
            hid = 1 if link is None else idmap.get(id(link))
            self.kfail.append(hid in failed if hid is not None else False)
        for ed in self.keds: ed.keySequenceChanged.connect(self.check_keys)
        self.check_keys()

    def check_keys(self, *_):
        hks = []
        for ed in self.keds:
            sq = ed.keySequence(); hks.append(None if sq.isEmpty() else (to_hotkey(sq) or "bad"))
        cnt = {}
        for h in hks:
            if h not in (None, "bad"): cnt[h] = cnt.get(h, 0) + 1
        bad = ""
        for i, (ed, h) in enumerate(zip(self.keds, hks)):
            if h is None: st = "必須" if i == 0 else ""
            elif h == "bad": st = "使えない組み合わせ"
            elif cnt[h] > 1: st = "重複"
            elif ed.keySequence().toString() == self.korig[i] and self.kfail[i]: st = "他のアプリが使用中"
            else: st = "OK"
            if st in ("必須", "使えない組み合わせ", "重複") and not bad:
                bad = f"「{self.kt.item(i, 0).text()}」: " + ("空にできません" if st == "必須" else st)
            self.kt.item(i, 2).setText(st)
        return bad

    def set_theme(self, name):
        if name in THEMES: self.d["bg"], self.d["fg"], self.d["accent"] = THEMES[name]

    def pick(self, k):
        c = QColorDialog.getColor(QColor(self.d[k]), self)
        if c.isValid(): self.d[k] = c.name(); self.theme.setCurrentText("カスタム")

    def pick_img(self):
        p, _ = QFileDialog.getOpenFileName(self, "背景画像", "", "画像 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if p: self.d["bgimg"] = p

    def add_rem(self):
        if self.rm.text().strip():
            self.d["reminders"].append({"t": self.rt.time().toString("HH:mm"), "m": self.rm.text().strip()})
            self.d["reminders"].sort(key=lambda r: r["t"]); self.rm.clear(); self.refresh_rem()

    def del_rem(self):
        i = self.rl.currentRow()
        if i >= 0: self.d["reminders"].pop(i); self.refresh_rem()

    def refresh_rem(self):
        self.rl.clear()
        for r in self.d["reminders"]: self.rl.addItem(f'{r["t"]}  {r["m"]}')

    def export(self):
        p, _ = QFileDialog.getSaveFileName(self, "書き出し", "DesktopHub_backup.json", "JSON (*.json)")
        if p: Path(p).write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")

    def import_(self):
        p, _ = QFileDialog.getOpenFileName(self, "読み込み", "", "JSON (*.json)")
        if not p: return
        try: data = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception as e:
            QMessageBox.warning(self, "エラー", f"読み込めません: {e}"); return
        self.d.clear(); self.d.update({**DEFAULT, **data}); save(self.d); self.imported = True
        QMessageBox.information(self, "完了", "読み込みました"); self.accept()

    def quit_app(self):
        if QMessageBox.question(self, "終了", "Desktop Hubを終了しますか？") == QMessageBox.Yes:
            save(self.d); self.hub.tray.hide(); QApplication.quit()

    def accept(self):
        if not self.imported:
            d = self.d; msg = self.check_keys()
            if msg: QMessageBox.warning(self, "ショートカット", msg); return
            for ed, link in zip(self.keds[1:], self.klinks[1:]):
                link["k"] = "" if ed.keySequence().isEmpty() else ed.keySequence().toString()
            d.update(opacity=self.op.value(), dim=self.dim.value(), on_top=self.top.isChecked(), frameless=self.fl.isChecked(),
                     autostart=self.auto.isChecked(), work=self.w.value(), brk=self.b.value(), edge_hide=self.eh.isChecked(), sysmon=self.sm.isChecked(),
                     goal_name=self.gn.text().strip(), goal_date=date_value(self.gd), ics_url=self.ics.text().strip(),
                     hotkey=self.keds[0].keySequence().toString())
            if not d["edge_hide"]: d["dock"] = ""
            try: set_autostart(d["autostart"])
            except Exception: pass
        super().accept()


class Hub(QWidget):
    cal_ready = Signal(str)

    def __init__(self):
        super().__init__(); self.d = load(); self.left = 0; self.mode = None; self.cur_min = 0; self.cur_tag = "未分類"
        self.fired = set(); self.drag = None; self.today = datetime.date.today(); self.pix = None
        self.cal_text = ""; self.events = []; self.toasts = []; self.dock_hidden = False; self.anim = None
        self.notes = None; self.hk_map = {}; self.warned = set(); self.sysprev = None; self.sys_text = ""; self.sys_short = ""
        if self.d["mini"]: self.resize(260, 132)
        else: self.resize(340, 600)
        if self.d["pos"]: self.move(*self.d["pos"])
        L = QVBoxLayout(self); L.setContentsMargins(14, 10, 14, 12)

        hd = QHBoxLayout()
        self.clock = QLabel(); self.clock.setFont(QFont("Segoe UI", 38, QFont.Light)); hd.addWidget(self.clock, 1)
        mb = QPushButton("▁"); mb.setFixedWidth(34); mb.setToolTip("ミニモード"); mb.clicked.connect(self.toggle_mini); hd.addWidget(mb)
        gb = QPushButton("⚙"); gb.setFixedWidth(34); gb.clicked.connect(self.open_settings); hd.addWidget(gb)
        xb = QPushButton("×"); xb.setFixedWidth(34); xb.clicked.connect(self.hide); hd.addWidget(xb)
        L.addLayout(hd)
        self.minil = QLabel(); self.minil.setObjectName("sub"); L.addWidget(self.minil)
        self.tabs = QTabWidget(); L.addWidget(self.tabs)

        home = QWidget(); H = QVBoxLayout(home); H.setContentsMargins(0, 4, 0, 0)
        self.date = QLabel(); self.date.setFont(QFont("Meiryo UI", 11))
        self.goal = QLabel(); self.goal.setObjectName("sub")
        self.streak = QLabel(); self.streak.setObjectName("sub")
        self.next = QLabel(); self.next.setObjectName("sub")
        self.sysl = QLabel(); self.sysl.setObjectName("sub")
        H.addWidget(self.date); H.addWidget(self.goal); H.addWidget(self.streak); H.addWidget(self.next); H.addWidget(self.sysl)
        c = QLabel("TODAY"); c.setObjectName("cap"); H.addWidget(c)
        self.ev = QLabel(); self.ev.setWordWrap(True); H.addWidget(self.ev)
        cf = QLabel("FOCUS  今日の3つ"); cf.setObjectName("cap"); H.addWidget(cf)
        self.focus = QListWidget(); self.focus.setFixedHeight(84); self.focus.itemChanged.connect(self.on_check)
        self.focus.setContextMenuPolicy(Qt.CustomContextMenu)
        self.focus.customContextMenuRequested.connect(lambda p: self.task_menu(self.focus, p)); H.addWidget(self.focus)
        self.cap = QLabel("TASKS"); self.cap.setObjectName("cap"); H.addWidget(self.cap)
        self.lst = QListWidget(); self.lst.itemChanged.connect(self.on_check); self.lst.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lst.customContextMenuRequested.connect(lambda p: self.task_menu(self.lst, p)); H.addWidget(self.lst)
        r1 = QHBoxLayout(); self.inp = QLineEdit(); self.inp.setPlaceholderText("タスクを追加してEnter (右クリックでフォーカス)")
        self.inp.returnPressed.connect(self.add_todo); r1.addWidget(self.inp)
        ab = QPushButton("追加"); ab.clicked.connect(self.add_todo); r1.addWidget(ab); H.addLayout(r1)
        r2 = QHBoxLayout(); self.due = make_date_edit("〆MM/dd"); self.rep = QComboBox(); self.rep.addItems(["繰り返しなし", "毎日", "毎週"])
        cb = QPushButton("完了を削除"); cb.clicked.connect(self.clear_done)
        r2.addWidget(self.due); r2.addWidget(self.rep); r2.addWidget(cb); H.addLayout(r2)
        self.tabs.addTab(home, "ホーム")

        foc = QWidget(); F = QVBoxLayout(foc)
        c2 = QLabel("TIMER"); c2.setObjectName("cap"); F.addWidget(c2)
        self.tl = QLabel("--:--"); self.tl.setFont(QFont("Segoe UI", 40, QFont.Light)); F.addWidget(self.tl)
        self.ts = QLabel(""); self.ts.setObjectName("sub"); F.addWidget(self.ts)
        tg = QHBoxLayout(); tg.addWidget(QLabel("科目")); self.tag = QComboBox(); self.tag.setEditable(True)
        self.tag.addItems(self.d["tags"]); tg.addWidget(self.tag, 1); F.addLayout(tg)
        th = QHBoxLayout()
        pb = QPushButton("ポモドーロ"); pb.clicked.connect(self.start_pomo); th.addWidget(pb)
        for m in (15, 30, 60):
            b = QPushButton(f"{m}m"); b.clicked.connect(lambda _, x=m: self.start("タイマー", x)); th.addWidget(b)
        sp = QPushButton("■"); sp.clicked.connect(self.stop); th.addWidget(sp); F.addLayout(th)
        c3 = QLabel("FOCUS LOG"); c3.setObjectName("cap"); F.addWidget(c3)
        self.logl = QLabel(); F.addWidget(self.logl); F.addStretch()
        self.tabs.addTab(foc, "集中")

        self.launcher = Launcher(self); self.tabs.addTab(self.launcher, "ランチャー")
        ml = QWidget(); M = QVBoxLayout(ml); c5 = QLabel("MEMO"); c5.setObjectName("cap"); M.addWidget(c5)
        self.memo = QTextEdit(); self.memo.setPlainText(self.d["memo"]); M.addWidget(self.memo, 1)
        self.memo_t = QTimer(self); self.memo_t.setSingleShot(True); self.memo_t.timeout.connect(self.save_memo)
        self.memo.textChanged.connect(lambda: self.memo_t.start(800))
        self.tabs.addTab(ml, "メモ")

        self.tray = QSystemTrayIcon(self.style().standardIcon(QStyle.SP_ComputerIcon), self)
        menu = QMenu(); menu.addAction("表示/非表示", self.toggle); menu.addAction("ミニモード切替", self.toggle_mini)
        menu.addAction("設定", self.open_settings); menu.addAction("終了", self.quit_app); self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.toggle() if r == QSystemTrayIcon.Trigger else None); self.tray.show()

        self.up = Updater(); self.up.found.connect(self.on_found); self.up.ready.connect(self.on_ready)
        self.up.failed.connect(lambda m: self.notify("アップデート", m)); self.up.uptodate.connect(lambda: self.notify("アップデート", "最新版です"))
        self.hk = Hotkeys(); self.hk.fired.connect(self.on_hotkey)
        self.cal_ready.connect(self.on_cal)

        self.apply_style(); self.reload_all(); self.apply_mini()
        self.tm = QTimer(self); self.tm.timeout.connect(self.tick); self.tm.start(1000); self.tick()
        self.cal_t = QTimer(self); self.cal_t.timeout.connect(self.refresh_cal); self.cal_t.start(15 * 60 * 1000)
        self.edge_t = QTimer(self); self.edge_t.timeout.connect(self.edge_check); self.edge_t.start(150)
        QTimer.singleShot(2000, self.refresh_cal); QTimer.singleShot(1500, self.show_notes); self.up.check()

    # --- ホットキー ---
    def main_hk(self):
        return to_hotkey(QKeySequence(self.d["hotkey"])) or (3, 0x48)

    def register_hotkeys(self):
        main = self.main_hk(); mapping = {1: main}; used = {main}; self.hk_map = {}
        for i, l in enumerate(leaf_links(self.d["links"])):
            if l.get("k"):
                hk = to_hotkey(QKeySequence(l["k"]))
                if hk and hk not in used: used.add(hk); mapping[100 + i] = hk; self.hk_map[100 + i] = l
        self.hk.set(mapping)
        bad = [("表示/非表示" if i == 1 else self.hk_map[i]["n"]) for i in self.hk.failed if i == 1 or i in self.hk_map]
        new = [b for b in bad if b not in self.warned]
        if new: self.warned.update(new); self.notify("ショートカット", "他のアプリが使用中で登録できません: " + "、".join(new))

    def on_hotkey(self, i):
        if i == 1: self.toggle()
        elif i in self.hk_map: self.try_open(self.hk_map[i]["p"], self.hk_map[i])

    # --- 基本 ---
    def notify(self, title, msg):
        QApplication.beep(); self.tray.showMessage(title, msg, QSystemTrayIcon.Information, 8000)

    def alert(self, title, msg, snooze=None, snooze_text="あと5分"):
        QApplication.beep(); Toast(self, title, msg, snooze, snooze_text)

    def toggle(self):
        if self.isVisible():
            if self.dock_hidden: self.slide(False)
            else: self.hide()
        else: self.show(); self.raise_(); self.activateWindow()

    def quit_app(self):
        save(self.d); self.hk.stop(); self.tray.hide(); QApplication.quit()

    def closeEvent(self, e): e.ignore(); self.hide()

    def apply_style(self):
        d = self.d; self.setWindowOpacity(d["opacity"] / 100)
        fl = Qt.Window
        if d["on_top"]: fl |= Qt.WindowStaysOnTopHint
        if d["frameless"]: fl |= Qt.FramelessWindowHint
        self.setWindowFlags(fl); self.setStyleSheet(qss(d)); self.dock_hidden = False
        self.pix = QPixmap(d["bgimg"]) if d["bgimg"] and os.path.exists(d["bgimg"]) else None
        self.show()

    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(self.rect(), QColor(self.d["bg"]))
        if self.pix and not self.pix.isNull():
            s = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - s.width()) // 2, (self.height() - s.height()) // 2, s)
            p.fillRect(self.rect(), QColor(0, 0, 0, int(self.d["dim"] * 2.55)))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self.drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
    def mouseMoveEvent(self, e):
        if self.drag is not None and e.buttons() & Qt.LeftButton: self.move(e.globalPosition().toPoint() - self.drag)
    def mouseReleaseEvent(self, e):
        self.drag = None; dock = ""
        if self.d["edge_hide"]:
            ag = self.screen().availableGeometry(); r = self.frameGeometry()
            if abs(r.left() - ag.left()) <= 10: dock = "left"; self.move(ag.left(), r.top())
            elif abs(ag.right() - r.right()) <= 10: dock = "right"; self.move(ag.right() - self.width() + 1, r.top())
            elif abs(r.top() - ag.top()) <= 10: dock = "top"; self.move(r.left(), ag.top())
        self.d["dock"] = dock; self.d["pos"] = [self.x(), self.y()]; save(self.d)

    # --- 画面端への自動格納 ---
    def slide(self, hide):
        ag = self.screen().availableGeometry(); x, y = self.x(), self.y(); dock = self.d["dock"]
        if dock == "left": x = ag.left() - self.width() + 4 if hide else ag.left()
        elif dock == "right": x = ag.right() - 3 if hide else ag.right() - self.width() + 1
        elif dock == "top": y = ag.top() - self.height() + 4 if hide else ag.top()
        else: return
        self.dock_hidden = hide
        self.anim = QPropertyAnimation(self, b"pos"); self.anim.setDuration(140)
        self.anim.setStartValue(self.pos()); self.anim.setEndValue(QPoint(x, y)); self.anim.start()
        if not hide: self.raise_()

    def edge_check(self):
        if not self.d["edge_hide"] or not self.d["dock"] or self.drag is not None or not self.isVisible(): return
        if self.anim is not None and self.anim.state() == QAbstractAnimation.Running: return
        if QApplication.activeModalWidget() or QApplication.activePopupWidget(): return
        inside = self.frameGeometry().adjusted(-3, -3, 3, 3).contains(QCursor.pos())
        if inside and self.dock_hidden: self.slide(False)
        elif not inside and not self.dock_hidden and not self.launcher.edit: self.slide(True)

    # --- ミニモード ---
    def toggle_mini(self):
        self.d["mini"] = not self.d["mini"]; save(self.d); self.apply_mini()

    def apply_mini(self):
        m = self.d["mini"]; self.tabs.setVisible(not m); self.minil.setVisible(m)
        self.clock.setFont(QFont("Segoe UI", 28 if m else 38, QFont.Light))
        self.setMinimumSize(0, 0)
        if m: self.resize(260, 132)
        else: self.resize(340, 600)

    def reload_all(self):
        self.load_todos(); self.launcher.refresh(); self.refresh_goal(); self.refresh_log(); self.refresh_streak()
        self.memo.blockSignals(True); self.memo.setPlainText(self.d["memo"]); self.memo.blockSignals(False)
        self.refresh_cal()

    def open_settings(self):
        if Settings(self.d, self).exec():
            save(self.d); self.apply_style(); self.reload_all()

    def save_memo(self): self.d["memo"] = self.memo.toPlainText(); save(self.d)

    # --- タスク ---
    def load_todos(self):
        if roll_tasks(self.d["todos"], self.today): save(self.d)
        self.d["todos"].sort(key=lambda t: (t["done"], t.get("due") or "9999-99-99"))
        ts = self.today.isoformat()
        for lw in (self.lst, self.focus): lw.blockSignals(True); lw.clear()
        def mk(i, t, txt, isf):
            it = QListWidgetItem(txt); it.setData(Qt.UserRole, i); it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if t["done"] else Qt.Unchecked)
            due = t.get("due", "")
            if due and not t["done"]:
                left = days_left(due, self.today)
                if left is not None and left < 0: it.setForeground(QColor("#ff6b6b"))
                elif left is not None and left <= 2: it.setForeground(QColor("#ffb454"))
            return it
        for i, t in enumerate(self.d["todos"]):
            txt = t["t"]; due = t.get("due", ""); isf = t.get("focus") == ts
            if due: txt += f"  〆{due[5:7]}/{due[8:]}"
            if t.get("rep"): txt += "  ↻" + ("毎日" if t["rep"] == "daily" else "毎週")
            self.lst.addItem(mk(i, t, ("★ " if isf else "") + txt, isf))
            if isf: self.focus.addItem(mk(i, t, txt, isf))
        for lw in (self.lst, self.focus): lw.blockSignals(False)
        self.count()

    def count(self):
        n = sum(t["done"] for t in self.d["todos"]); self.cap.setText(f"TASKS  {n}/{len(self.d['todos'])}")

    def on_check(self, item):
        i = item.data(Qt.UserRole); t = self.d["todos"][i]; done = item.checkState() == Qt.Checked
        if done and not t["done"]: t["last"] = self.today.isoformat(); self.mark_day()
        t["done"] = done; save(self.d); self.count(); QTimer.singleShot(0, self.load_todos)

    def task_menu(self, lw, pos):
        item = lw.itemAt(pos)
        if not item: return
        i = item.data(Qt.UserRole); t = self.d["todos"][i]; isf = t.get("focus") == self.today.isoformat(); m = QMenu()
        m.addAction("フォーカスを外す" if isf else "今日のフォーカスにする", lambda: self.toggle_focus(i))
        m.addAction("削除", lambda: self.del_task(i)); m.exec(lw.mapToGlobal(pos))

    def toggle_focus(self, i):
        if not set_focus(self.d["todos"], i, self.today): QMessageBox.information(None, "フォーカス", "フォーカスは3つまでです"); return
        save(self.d); self.load_todos()

    def del_task(self, i):
        self.d["todos"].pop(i); save(self.d); self.load_todos()

    def add_todo(self):
        txt = self.inp.text().strip()
        if not txt: return
        due = date_value(self.due); rep = ["", "daily", "weekly"][self.rep.currentIndex()]
        wd = datetime.date.fromisoformat(due).weekday() if due else self.today.weekday()
        self.d["todos"].append({"t": txt, "done": False, "due": due, "rep": rep, "wd": wd, "last": ""})
        self.inp.clear(); self.due.setDate(self.due.minimumDate()); self.rep.setCurrentIndex(0); save(self.d); self.load_todos()

    def clear_done(self):
        self.d["todos"] = [t for t in self.d["todos"] if not (t["done"] and not t.get("rep"))]; save(self.d); self.load_todos()

    # --- 連続日数 ---
    def mark_day(self):
        ts = self.today.isoformat()
        if ts not in self.d["days"]: self.d["days"].append(ts); self.d["days"] = self.d["days"][-400:]; save(self.d)
        self.refresh_streak()

    def refresh_streak(self):
        n = calc_streak(self.d["days"], self.today)
        if n > 0: self.streak.setText(f"連続 {n}日"); self.streak.show()
        else: self.streak.hide()

    # --- タイマー・記録 ---
    def start(self, mode, m): self.mode = mode; self.left = m * 60; self.cur_min = m; self.ts.setText(mode)
    def start_pomo(self):
        self.cur_tag = self.tag.currentText().strip() or "未分類"; self.start("作業", self.d["work"])
    def stop(self): self.left = 0; self.mode = None; self.ts.setText(""); self.tl.setText("--:--")

    def refresh_log(self):
        lg = self.d["log"]; wt = week_tag_minutes(self.d["log2"], self.today); top = max(wt.values()) if wt else 0
        lines = [f"今日  {lg.get(self.today.isoformat(), 0)}分", f"今週  {week_minutes(lg, self.today)}分"]
        for tag, m in wt.items(): lines.append(f"{tag}  {m}分  " + "█" * max(1, round(m / top * 10)))
        self.logl.setText("\n".join(lines))

    def add_log(self, minutes):
        k = self.today.isoformat(); lg = self.d["log"]; lg[k] = lg.get(k, 0) + minutes
        l2 = self.d["log2"].setdefault(k, {}); l2[self.cur_tag] = l2.get(self.cur_tag, 0) + minutes
        for old in sorted(lg)[:-60]: lg.pop(old, None)
        for old in sorted(self.d["log2"])[:-60]: self.d["log2"].pop(old, None)
        if self.cur_tag != "未分類" and self.cur_tag not in self.d["tags"]:
            self.d["tags"].append(self.cur_tag); self.d["tags"] = self.d["tags"][-20:]
            if self.tag.findText(self.cur_tag) < 0: self.tag.addItem(self.cur_tag)
        save(self.d); self.refresh_log()

    # --- 目標・リンク・予定 ---
    def refresh_goal(self):
        n = days_left(self.d["goal_date"], self.today)
        if self.d["goal_name"] and n is not None and n >= 0: self.goal.setText(f"{self.d['goal_name']}まで あと {n}日"); self.goal.show()
        else: self.goal.hide()

    def try_open(self, p, link=None):
        try: open_link(p)
        except Exception as e: self.notify("リンク", f"開けません: {e}"); return
        if link is not None:
            link["c"] = link.get("c", 0) + 1; save(self.d); self.launcher.refresh_freq()

    def refresh_cal(self):
        url = self.d["ics_url"].replace("webcal://", "https://")
        if not url: self.ev.setText("設定 → 連携で Googleカレンダー(iCal URL)を登録"); return
        def run():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "DesktopHub"})
                self.cal_ready.emit(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace"))
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def on_cal(self, text):
        self.cal_text = text; self.show_events()

    def show_events(self):
        if not self.cal_text: return
        self.events = ics_events(self.cal_text, self.today)
        self.ev.setText("\n".join(f"{e['label']}  {e['title']}" for e in self.events[:7]) or "予定なし")

    # --- 更新 ---
    def on_found(self, tag, url, body):
        if QMessageBox.question(None, "アップデート", f"{tag} があります。更新しますか？") == QMessageBox.Yes:
            self.notes = {"tag": tag, "body": body[:1500]}; self.notify("アップデート", "ダウンロード中..."); self.up.download(tag, url)

    def on_ready(self, tag, path):
        if self.notes: self.d["pending_notes"] = self.notes; save(self.d)
        self.notify("アップデート", f"{tag} に更新して再起動します")
        QTimer.singleShot(2500, lambda: (apply_update(path), self.quit_app()))

    def show_notes(self):
        pn = self.d.get("pending_notes")
        if pn and VERSION != "v0" and vkey(VERSION) >= vkey(pn["tag"]):
            self.d["pending_notes"] = None; save(self.d)
            QMessageBox.information(None, f"{pn['tag']} の更新内容", pn["body"] or "更新が完了しました")

    # --- リマインダー/スヌーズ ---
    def snooze_reminder(self, msg):
        QTimer.singleShot(300000, lambda: self.alert("リマインダー", msg, lambda: self.snooze_reminder(msg)))

    # --- システム使用率 ---
    def update_sys(self):
        try:
            cur = cpu_times(); cpu = cpu_percent(self.sysprev, cur) if self.sysprev else 0; self.sysprev = cur
            mp, used, total = mem_info()
            self.sys_text = f"CPU {cpu}%   メモリ {mp}% ({used:.1f}/{total:.0f}GB)"; self.sys_short = f"CPU {cpu}%   MEM {mp}%"
        except Exception:
            self.sys_text = ""; self.sys_short = ""

    # --- 毎秒 ---
    def tick(self):
        now = datetime.datetime.now()
        if now.date() != self.today:
            self.today = now.date(); self.load_todos(); self.refresh_goal(); self.refresh_log(); self.refresh_streak(); self.show_events()
        self.clock.setText(now.strftime("%H:%M")); self.date.setText(now.strftime(f"%Y/%m/%d ({WD[now.weekday()]})"))
        hm = now.strftime("%H:%M")
        for r in self.d["reminders"]:
            k = (now.date(), r["t"])
            if r["t"] == hm and k not in self.fired:
                self.fired.add(k); self.alert("リマインダー", r["m"], lambda m=r["m"]: self.snooze_reminder(m))
        nx = next_item(self.d["reminders"], self.events, hm); txt = f"次: {nx[0]}  {nx[1]}" if nx else ""
        if self.d["sysmon"] and now.second % 2 == 0: self.update_sys()
        self.next.setText(txt); self.sysl.setVisible(self.d["sysmon"]); self.sysl.setText(self.sys_text)
        self.minil.setText((txt or "予定なし") + (("\n" + self.sys_short) if self.d["sysmon"] and self.sys_short else ""))
        if self.mode:
            self.left -= 1; self.tl.setText(f"{max(self.left, 0) // 60:02d}:{max(self.left, 0) % 60:02d}")
            if self.left <= 0:
                if self.mode in ("作業", "延長"):
                    self.add_log(self.cur_min); self.mark_day()
                    self.alert("ポモドーロ", "作業終了。休憩しよう", lambda: self.start("延長", 5), "あと5分作業"); self.start("休憩", self.d["brk"])
                elif self.mode == "休憩":
                    self.alert("ポモドーロ", "休憩終了", lambda: self.start("休憩", 5), "あと5分休む"); self.stop()
                else:
                    self.alert("タイマー", "時間です", lambda: self.start("タイマー", 5)); self.stop()


if __name__ == "__main__":
    app = QApplication(sys.argv); app.setQuitOnLastWindowClosed(False)
    w = Hub(); sys.exit(app.exec())
