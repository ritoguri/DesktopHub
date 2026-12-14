
import sys, json, os, datetime, threading, subprocess, tempfile, urllib.request
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QTime, QObject, Signal
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QLineEdit, QSpinBox, QMessageBox, QTimeEdit, QColorDialog,
    QSlider, QDialog, QFormLayout, QCheckBox, QSystemTrayIcon, QStyle, QMenu)

DATA = Path(os.environ.get("APPDATA", Path.home())) / "DesktopHub.json"
DEFAULT = {"opacity": 92, "bg": "#16181d", "fg": "#e8eaed", "accent": "#4f8cff", "todos": [],
           "reminders": [], "on_top": True, "frameless": True, "work": 25, "brk": 5, "pos": None}
WD = "月火水木金土日"

VERSION = "v0"
REPO = "ritoguri/DesktopHub"

def vkey(v):
    try: return tuple(int(x) for x in v.lstrip("v").split("."))
    except Exception: return (0,)

class Updater(QObject):
    ready = Signal(str, str)
    def check(self):
        if not getattr(sys, "frozen", False): return
        threading.Thread(target=self._run, daemon=True).start()
    def _run(self):
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers={"User-Agent": "DesktopHub"})
            rel = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
            tag = rel["tag_name"]
            if vkey(tag) <= vkey(VERSION): return
            url = next(a["browser_download_url"] for a in rel["assets"] if a["name"].lower().endswith(".exe"))
            dst = os.path.join(tempfile.gettempdir(), "DesktopHub_new.exe")
            urllib.request.urlretrieve(url, dst)
            self.ready.emit(tag, dst)
        except Exception:
            pass

def apply_update(new_exe):
    cur = sys.executable
    bat = os.path.join(tempfile.gettempdir(), "desktophub_update.bat")
    with open(bat, "w", encoding="cp932") as f:
        f.write(f'@echo off\r\ntimeout /t 2 /nobreak >nul\r\nmove /y "{new_exe}" "{cur}"\r\nstart "" "{cur}"\r\ndel "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000)
    QApplication.quit()

def load():
    try: return {**DEFAULT, **json.loads(DATA.read_text(encoding="utf-8"))}
    except Exception: return dict(DEFAULT)

def save(d): DATA.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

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

class Settings(QDialog):
    def __init__(self, d, parent=None):
        super().__init__(parent); self.d = d; self.setWindowTitle("設定")
        f = QFormLayout(self)
        self.op = QSlider(Qt.Horizontal); self.op.setRange(30, 100); self.op.setValue(d["opacity"])
        self.top = QCheckBox("常に最前面"); self.top.setChecked(d["on_top"])
        self.fl = QCheckBox("枠なし(ドラッグで移動)"); self.fl.setChecked(d["frameless"])
        self.auto = QCheckBox("PC起動時に自動起動")
        self.w = QSpinBox(); self.w.setRange(1, 180); self.w.setValue(d["work"]); self.w.setSuffix(" 分")
        self.b = QSpinBox(); self.b.setRange(1, 60); self.b.setValue(d["brk"]); self.b.setSuffix(" 分")
        for lab, k in (("背景色", "bg"), ("文字色", "fg"), ("アクセント色", "accent")):
            btn = QPushButton("選ぶ"); btn.clicked.connect(lambda _, kk=k: self.pick(kk)); f.addRow(lab, btn)
        rt = QHBoxLayout(); self.rt = QTimeEdit(QTime(20, 0)); self.rm = QLineEdit(); self.rm.setPlaceholderText("内容")
        ad = QPushButton("追加"); ad.clicked.connect(self.add_rem); rt.addWidget(self.rt); rt.addWidget(self.rm); rt.addWidget(ad)
        self.rl = QListWidget(); self.refresh()
        dl = QPushButton("選択を削除"); dl.clicked.connect(self.del_rem)
        ok = QPushButton("保存"); ok.clicked.connect(self.accept)
        f.addRow("透明度", self.op); f.addRow(self.top); f.addRow(self.fl); f.addRow(self.auto)
        f.addRow("作業", self.w); f.addRow("休憩", self.b); f.addRow("リマインダー", rt); f.addRow(self.rl); f.addRow(dl); f.addRow(ok)
    def pick(self, k):
        c = QColorDialog.getColor(QColor(self.d[k]), self)
        if c.isValid(): self.d[k] = c.name()
    def add_rem(self):
        if self.rm.text().strip():
            self.d["reminders"].append({"t": self.rt.time().toString("HH:mm"), "m": self.rm.text().strip()})
            self.d["reminders"].sort(key=lambda r: r["t"]); self.rm.clear(); self.refresh()
    def del_rem(self):
        i = self.rl.currentRow()
        if i >= 0: self.d["reminders"].pop(i); self.refresh()
    def refresh(self):
        self.rl.clear()
        for r in self.d["reminders"]: self.rl.addItem(f'{r["t"]}  {r["m"]}')
    def accept(self):
        d = self.d; d.update(opacity=self.op.value(), on_top=self.top.isChecked(), frameless=self.fl.isChecked(),
                             work=self.w.value(), brk=self.b.value())
        try: set_autostart(self.auto.isChecked())
        except Exception: pass
        super().accept()

class Hub(QWidget):
    def __init__(self):
        super().__init__(); self.d = load(); self.left = 0; self.mode = None; self.fired = set(); self.drag = None
        self.resize(300, 500)
        if self.d["pos"]: self.move(*self.d["pos"])
        L = QVBoxLayout(self); L.setContentsMargins(16, 14, 16, 14)
        self.clock = QLabel(); self.clock.setFont(QFont("Segoe UI", 40, QFont.Light))
        self.date = QLabel(); self.date.setFont(QFont("Meiryo UI", 11))
        self.next = QLabel(); self.next.setObjectName("sub")
        L.addWidget(self.clock); L.addWidget(self.date); L.addWidget(self.next)
        self.cap = QLabel("TASKS"); self.cap.setObjectName("cap"); L.addWidget(self.cap)
        self.lst = QListWidget(); self.lst.itemChanged.connect(self.sync); L.addWidget(self.lst)
        h = QHBoxLayout(); self.inp = QLineEdit(); self.inp.setPlaceholderText("タスクを追加してEnter")
        self.inp.returnPressed.connect(self.add_todo); h.addWidget(self.inp)
        cb = QPushButton("完了を削除"); cb.clicked.connect(self.clear_done); h.addWidget(cb); L.addLayout(h)
        c2 = QLabel("TIMER"); c2.setObjectName("cap"); L.addWidget(c2)
        self.tl = QLabel("--:--"); self.tl.setFont(QFont("Segoe UI", 26, QFont.Light)); L.addWidget(self.tl)
        self.ts = QLabel(""); self.ts.setObjectName("sub"); L.addWidget(self.ts)
        th = QHBoxLayout()
        pb = QPushButton("ポモドーロ"); pb.clicked.connect(lambda: self.start("作業", self.d["work"]))
        th.addWidget(pb)
        for m in (15, 30, 60):
            b = QPushButton(f"{m}m"); b.clicked.connect(lambda _, x=m: self.start("タイマー", x)); th.addWidget(b)
        sp = QPushButton("■"); sp.clicked.connect(self.stop); th.addWidget(sp); L.addLayout(th)
        bt = QHBoxLayout()
        st = QPushButton("設定"); st.clicked.connect(self.open_settings); bt.addWidget(st)
        q = QPushButton("終了"); q.clicked.connect(QApplication.quit); bt.addWidget(q); L.addLayout(bt)
        self.tray = QSystemTrayIcon(self.style().standardIcon(QStyle.SP_ComputerIcon), self); self.tray.show()
        self.load_todos(); self.apply_style()
        self.tm = QTimer(self); self.tm.timeout.connect(self.tick); self.tm.start(1000); self.tick()
        self.up = Updater(); self.up.ready.connect(self.on_update); self.up.check()

    def on_update(self, tag, path):
        self.notify("アップデート", f"{tag} に更新して再起動します")
        QTimer.singleShot(3000, lambda: apply_update(path))

    def notify(self, title, msg):
        QApplication.beep(); self.tray.showMessage(title, msg, QSystemTrayIcon.Information, 8000)

    def apply_style(self):
        d = self.d; self.setWindowOpacity(d["opacity"] / 100)
        fl = Qt.Window
        if d["on_top"]: fl |= Qt.WindowStaysOnTopHint
        if d["frameless"]: fl |= Qt.FramelessWindowHint
        self.setWindowFlags(fl)
        self.setStyleSheet(f"""QWidget{{background:{d['bg']};color:{d['fg']};font-family:'Meiryo UI';font-size:13px;}}
        QLabel#cap{{color:{d['accent']};font-size:11px;font-weight:bold;letter-spacing:2px;margin-top:8px;}}
        QLabel#sub{{color:#8a8f98;}}
        QPushButton{{background:#252932;border:none;border-radius:6px;padding:6px 8px;}}
        QPushButton:hover{{background:{d['accent']};}}
        QListWidget,QLineEdit{{background:#1e2128;border:none;border-radius:6px;padding:4px;}}""")
        self.show()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self.drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
    def mouseMoveEvent(self, e):
        if self.drag is not None and e.buttons() & Qt.LeftButton: self.move(e.globalPosition().toPoint() - self.drag)
    def mouseReleaseEvent(self, e):
        self.drag = None; self.d["pos"] = [self.x(), self.y()]; save(self.d)

    def load_todos(self):
        self.lst.blockSignals(True); self.lst.clear()
        for t in self.d["todos"]:
            it = QListWidgetItem(t["t"]); it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if t["done"] else Qt.Unchecked); self.lst.addItem(it)
        self.lst.blockSignals(False); self.count()

    def count(self):
        n = sum(t["done"] for t in self.d["todos"]); self.cap.setText(f"TASKS  {n}/{len(self.d['todos'])}")

    def sync(self, *_):
        self.d["todos"] = [{"t": self.lst.item(i).text(), "done": self.lst.item(i).checkState() == Qt.Checked}
                           for i in range(self.lst.count())]
        save(self.d); self.count()

    def add_todo(self):
        if self.inp.text().strip():
            self.d["todos"].append({"t": self.inp.text().strip(), "done": False}); self.inp.clear(); save(self.d); self.load_todos()

    def clear_done(self):
        self.d["todos"] = [t for t in self.d["todos"] if not t["done"]]; save(self.d); self.load_todos()

    def start(self, mode, m): self.mode = mode; self.left = m * 60; self.ts.setText(mode)
    def stop(self): self.left = 0; self.mode = None; self.ts.setText(""); self.tl.setText("--:--")

    def tick(self):
        now = datetime.datetime.now()
        self.clock.setText(now.strftime("%H:%M")); self.date.setText(now.strftime(f"%Y/%m/%d ({WD[now.weekday()]})"))
        hm = now.strftime("%H:%M")
        for r in self.d["reminders"]:
            k = (now.date(), r["t"])
            if r["t"] == hm and k not in self.fired: self.fired.add(k); self.notify("リマインダー", r["m"])
        up = [r for r in self.d["reminders"] if r["t"] > hm]
        self.next.setText(f"次: {up[0]['t']}  {up[0]['m']}" if up else "")
        if self.mode:
            self.left -= 1; self.tl.setText(f"{max(self.left,0)//60:02d}:{max(self.left,0)%60:02d}")
            if self.left <= 0:
                if self.mode == "作業": self.notify("ポモドーロ", "作業終了。休憩しよう"); self.start("休憩", self.d["brk"])
                elif self.mode == "休憩": self.notify("ポモドーロ", "休憩終了"); self.stop()
                else: self.notify("タイマー", "時間です"); self.stop()

    def open_settings(self):
        if Settings(self.d, self).exec(): save(self.d); self.apply_style()

if __name__ == "__main__":
    app = QApplication(sys.argv); w = Hub(); sys.exit(app.exec())
