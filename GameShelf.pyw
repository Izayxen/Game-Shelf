"""Game Shelf: your Windows games and apps in one window. Needs Python 3.9+ and PySide6."""
import csv, glob, hashlib, json, shutil, os, random, re, subprocess, sys, time, urllib.request, winreg
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QKeySequence, QShortcut, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QFrame, QFileDialog, QApplication, QButtonGroup, QCheckBox, QComboBox, QInputDialog, QMessageBox, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMenu, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

DATA = os.path.join(os.environ["APPDATA"], "GameShelf")
os.makedirs(DATA, exist_ok=True)
SETTINGS = os.path.join(DATA, "settings.json")
HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
GPU = r"Software\Microsoft\DirectX\UserGpuPreferences"
UNINSTALL = r"Microsoft\Windows\CurrentVersion\Uninstall"
ITEMS = {}

def reg(root, path, name):
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None

def subkeys(root, path):
    try:
        with winreg.OpenKey(root, path) as k:
            return [path + "\\" + winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return []

def reg_write(path, name, value):
    with winreg.CreateKey(HKCU, path) as k:
        if value is None:
            try: winreg.DeleteValue(k, name)
            except FileNotFoundError: pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)

def read(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()

def load():
    try: return json.loads(read(SETTINGS))
    except (OSError, ValueError): return {}

def save(s):
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(s, f)

def add(name, service, kind="game", folder="", launch="", exe="", art=""):
    key = re.sub(r"\W", "", name.lower())
    if not key or any(i["key"] == key and i["kind"] == kind for i in ITEMS.values()):
        return
    i = str(len(ITEMS))
    ITEMS[i] = dict(id=i, key=key, name=name, service=service, kind=kind,
                    folder=folder, launch=launch, exe=exe, art=art)

def steam():
    root = reg(HKCU, r"Software\Valve\Steam", "SteamPath")
    if not root: return
    libs = {os.path.normpath(root)}
    try:
        for p in re.findall(r'"path"\s+"([^"]+)"', read(os.path.join(root, "steamapps", "libraryfolders.vdf"))):
            libs.add(os.path.normpath(p.replace("\\\\", "\\")))
    except OSError: pass
    for lib in libs:
        for m in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            d = dict(re.findall(r'"(appid|name|installdir)"\s+"([^"]*)"', read(m)))
            if len(d) < 3 or d["appid"] == "228980" or re.match(r"(Proton|Steam Linux)", d["name"]):
                continue
            add(d["name"], "Steam", folder=os.path.join(lib, "steamapps", "common", d["installdir"]),
                launch="steam://rungameid/" + d["appid"],
                art=next(iter(glob.glob(os.path.join(root, "appcache", "librarycache", d["appid"] + "_library_600x900.jpg"))
                          + glob.glob(os.path.join(root, "appcache", "librarycache", d["appid"], "**", "library_600x900.jpg"), recursive=True)), ""))

def epic():
    base = os.path.join(os.environ.get("PROGRAMDATA", ""), r"Epic\EpicGamesLauncher\Data\Manifests")
    for m in glob.glob(os.path.join(base, "*.item")):
        try:
            d = json.loads(read(m))
            if "games" not in d.get("AppCategories", []): continue
            add(d["DisplayName"], "Epic Games", folder=d["InstallLocation"],
                launch=f"com.epicgames.launcher://apps/{d['AppName']}?action=launch&silent=true")
        except (OSError, ValueError, KeyError): pass

def others():
    for hive in ("SOFTWARE\\WOW6432Node\\", "SOFTWARE\\"):
        for k in subkeys(HKLM, hive + r"GOG.com\Games"):
            name, exe = reg(HKLM, k, "gameName"), reg(HKLM, k, "exe")
            if name: add(name, "GOG", folder=reg(HKLM, k, "path") or "", launch=exe or "", exe=exe or "")
        for root in (HKLM, HKCU):
            for k in subkeys(root, hive + UNINSTALL):
                name, folder = reg(root, k, "DisplayName"), reg(root, k, "InstallLocation")
                if not name or not folder: continue
                pub = str(reg(root, k, "Publisher") or "")
                un = str(reg(root, k, "UninstallString") or "")
                if "Uplay Install" in k: service = "Ubisoft Connect"
                elif "Electronic Arts" in pub and name not in ("EA app", "Origin"): service = "EA"
                elif "Battle.net" in un and name != "Battle.net": service = "Battle.net"
                elif "Riot Games" in pub and name != "Riot Client": service = "Riot"
                else: continue
                add(name, service, folder=folder.strip('"'))
    for drive in "CDEFGH":
        for p in glob.glob(drive + r":\XboxGames\*"):
            if os.path.isdir(os.path.join(p, "Content")) and os.path.basename(p) != "GameSave":
                add(os.path.basename(p), "Xbox", folder=os.path.join(p, "Content"))

def apps():
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json @(Get-StartApps)"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True,
                             encoding="utf-8", timeout=60, creationflags=0x08000000, stdin=subprocess.DEVNULL).stdout
        found = json.loads(out)
    except Exception: return
    games = {i["key"]: i for i in ITEMS.values()}
    for a in sorted(found, key=lambda a: a["Name"].lower()):
        name, aid = a["Name"], a["AppID"]
        game = games.get(re.sub(r"\W", "", name.lower()))
        if game:
            if not game["launch"]: game["launch"] = "shell:AppsFolder\\" + aid
        elif not re.search(r"uninstall|readme|help|website|documentation", name, re.I) and not re.match(r"(https?|steam):", aid):
            add(name, "Microsoft Store" if "!" in aid else "Desktop", "app", launch="shell:AppsFolder\\" + aid)

SYSTEM_IDS = re.compile(r"^(\{1AC14E77|\{D65231B0|\{F38BF404|Microsoft\.Windows\.(?!Photos)|MicrosoftWindows\.|"
    r"windows\.|Microsoft\.(AAD|SecHealthUI|DesktopAppInstaller|AutoGenerated|XboxGameOverlay|StorePurchaseApp))", re.I)
SYSTEM_NAMES = re.compile(r"redistributable|runtime|\bsdk\b|driver|updat(e|er)\b|manual|\bdocs\b|command prompt|powershell|"
    r"control panel|task manager|registry|services|event viewer|odbc|iscsi|component|device manager|disk cleanup|"
    r"defragment|memory diagnostic|recovery|system (configuration|information)|administrative|^run$|module", re.I)

def scan():
    ITEMS.clear()
    for path in load().get("manual", []):
        if os.path.exists(path):
            add(os.path.splitext(os.path.basename(path))[0], "Added by you", folder=os.path.dirname(path), launch=path, exe=path)
    steam(); epic(); others(); apps()
    for i in ITEMS.values():
        i["system"] = i["kind"] == "app" and bool(SYSTEM_IDS.search(i["launch"].split("\\")[-1] if i["launch"].count("\\") == 1
                      else i["launch"].replace("shell:AppsFolder\\", "")) or SYSTEM_NAMES.search(i["name"]))

def exes(item):
    if item["exe"]: return [item["exe"]]
    junk = re.compile(r"unins|setup|redist|crash|report|easyanticheat|battleye|prereq|dotnet|helper", re.I)
    found = []
    for base, _, files in os.walk(item["folder"] or "?"):
        found += [os.path.join(base, f) for f in files if f.lower().endswith(".exe") and not junk.search(f)]
    return sorted(found, key=os.path.getsize, reverse=True)[:6]

def optimise(item, undo):
    s = load(); done = s.setdefault("optimised", {})
    if undo:
        for path, old in done.pop(item["key"], {}).items():
            reg_write(GPU, path, old)
        save(s)
        return "Restored your previous graphics setting."
    targets = exes(item)
    if not targets: return "Couldn't find this game's program file, so nothing changed."
    before = done.get(item["key"], {})
    done[item["key"]] = {p: before.get(p, reg(HKCU, GPU, p)) for p in targets}
    save(s)
    for p in targets: reg_write(GPU, p, "GpuPreference=2;")
    return "Set to use the high-performance GPU. Restart the game to apply."

def startup(on=None):
    if on is not None:
        py = sys.executable.replace("python.exe", "pythonw.exe")
        cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{py}" "{os.path.abspath(__file__)}"'
        reg_write(RUN, "GameShelf", cmd if on else None)
    return bool(reg(HKCU, RUN, "GameShelf"))

def uid(item):
    return item["kind"] + ":" + item["key"]

VERSION = "2.0"
DEFAULT_REPO = ""  # filled in by the GitHub build
OLLAMA = "http://127.0.0.1:11434/api/"

def fetch(url, body=None, timeout=300):
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(url, data, {"User-Agent": "GameShelf", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()

def curate(category, pool=None, task=None):
    """Ask a free model running on this PC (Ollama) which entries fit."""
    try:
        models = [m["name"] for m in json.loads(fetch(OLLAMA + "tags", timeout=5))["models"]]
    except OSError:
        raise RuntimeError("The local AI isn't running. Run DO_ALL.bat to install it, or open Ollama.")
    if not models: raise RuntimeError("No AI model found. In Command Prompt run: ollama pull llama3.2")
    model = next((m for m in models if m.startswith("llama3.2")), models[0])
    pool = pool or [i for i in ITEMS.values() if not i["system"]]
    task = task or f"Pick the entries that clearly fit the library category {json.dumps(category)}."
    picks = []
    for start in range(0, len(pool), 50):
        part = pool[start:start + 50]
        listing = "\n".join(f"{n}. {i['name']} ({i['kind']})" for n, i in enumerate(part))
        reply = json.loads(fetch(OLLAMA + "generate", {"model": model, "stream": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": 8192},
            "prompt": f'{task}\nAnswer as JSON: {{"picks": [numbers]}}\n\n{listing}'}))
        numbers = json.loads(reply["response"]).get("picks", [])
        picks += [uid(part[n]) for n in numbers if isinstance(n, int) and 0 <= n < len(part)]
    return picks

def newer_release(repo):
    release = json.loads(fetch(f"https://api.github.com/repos/{repo}/releases/latest", timeout=15))
    number = lambda v: tuple(int(x) for x in re.findall(r"\d+", v))
    if number(release["tag_name"]) <= number(VERSION): return None
    asset = next((a for a in release["assets"] if a["name"] == "GameShelf.exe"), None)
    return (release["tag_name"], asset) if asset else None

def install_update(asset):
    exe = sys.executable
    data = fetch(asset["browser_download_url"])
    digest = asset.get("digest") or ""
    if len(data) != asset["size"] or (digest.startswith("sha256:") and hashlib.sha256(data).hexdigest() != digest[7:]):
        raise RuntimeError("The download was damaged, so nothing changed.")
    with open(exe + ".new", "wb") as f: f.write(data)
    os.replace(exe, exe + ".old")  # Windows lets a running program be renamed
    os.replace(exe + ".new", exe)
    subprocess.Popen([exe], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))

def cleanup():
    """Remove what earlier versions left behind."""
    shutil.rmtree(os.path.join(DATA, "window"), ignore_errors=True)
    settings = load()
    if settings.pop("api_key", None): save(settings)
    if getattr(sys, "frozen", False):
        try: os.remove(sys.executable + ".old")
        except OSError: pass  # still closing; removed on the next start

def perform(action, item):
    if action in ("optimise", "undo"):
        return optimise(item, action == "undo")
    target = item["folder"] if action == "folder" else item["launch"] or next(iter(exes(item)), "")
    if not target: return "Nothing to open for this one."
    if target.startswith("shell:"): subprocess.Popen(["explorer", target])
    elif "://" in target: os.startfile(target)
    else: os.startfile(target, cwd=os.path.dirname(target) if target.lower().endswith(".exe") else None)
    return "Opening " + item["name"]

COLORS = {"Steam": "#2f8fd8", "Epic Games": "#8a8f98", "GOG": "#a455d6", "Ubisoft Connect": "#3d6bff",
          "EA": "#ff5a4f", "Battle.net": "#18b5e8", "Riot": "#e0405a", "Xbox": "#2fa84f",
          "Microsoft Store": "#e8912d", "Desktop": "#6f62b5", "Added by you": "#d6a21e"}

# background, panel, hover, text, accent, text on accent
THEMES = {"Midnight": ("#17132b", "#2a2347", "#3a3163", "#f3efff", "#b9a4ff", "#17132b"),
          "Light": ("#f4f5fa", "#e3e5f0", "#d3d6e8", "#1c1d29", "#4b55c4", "#ffffff"),
          "Black": ("#000000", "#17171a", "#2a2a30", "#f2f2f2", "#ffffff", "#000000"),
          "Forest": ("#0f1f1a", "#1c342b", "#294a3d", "#ecf7f0", "#7fe0a7", "#0f1f1a"),
          "Sunset": ("#2a1420", "#472136", "#63304b", "#fff0ea", "#ffad76", "#2a1420")}
SIZES = {"Small": 140, "Medium": 180, "Large": 230}

def style(name):
    bg, panel, hover, text, accent, on = THEMES.get(name, THEMES["Midnight"])
    return f"""
QWidget {{ background: {bg}; color: {text}; font: 14px "Segoe UI Variable Text", "Segoe UI"; }}
QLabel#logo {{ font: bold 28px "Bahnschrift"; color: {accent}; }}
QLabel#heading {{ font: bold 36px "Bahnschrift"; }}
QFrame#hero {{ border-radius: 18px; background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {hover}, stop:1 {panel}); }}
QFrame#hero QLabel {{ background: transparent; }}
QLabel#heroName {{ font: bold 30px "Bahnschrift"; }}
QPushButton#play {{ background: {accent}; color: {on}; font: bold 18px "Bahnschrift"; padding: 12px 40px; border-radius: 22px; }}
QFrame#side, QFrame#side QLabel {{ background: {panel}; }}
QPushButton, QLineEdit, QComboBox {{ background: {panel}; border: 0; border-radius: 8px; padding: 9px 14px; }}
QFrame#side QPushButton, QFrame#side QComboBox {{ background: {bg}; text-align: left; }}
QPushButton:hover, QToolButton:hover, QFrame#side QPushButton:hover {{ background: {hover}; }}
QPushButton:checked, QFrame#side QPushButton:checked {{ background: {accent}; color: {on}; }}
QToolButton {{ border: 0; border-radius: 6px; padding: 4px 10px; font-size: 18px; }}
QToolButton::menu-indicator {{ image: none; }}
QMenu {{ background: {panel}; padding: 6px; }}
QMenu::item {{ padding: 7px 22px; }}
QMenu::item:selected {{ background: {hover}; }}
QScrollArea {{ border: 0; }}
"""

def cover(item, w, h):
    pic = QPixmap(item["art"]) if item["art"] else QPixmap()
    out = QPixmap(w, h); out.fill(Qt.transparent)
    p = QPainter(out); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath(); clip.addRoundedRect(0, 0, w, h, 12, 12); p.setClipPath(clip)
    color = QColor(COLORS[item["service"]])
    if pic.isNull():
        shade = QLinearGradient(0, 0, w, h); shade.setColorAt(0, color); shade.setColorAt(1, QColor("#221c3d"))
        p.fillRect(out.rect(), shade)
        p.setPen(QColor("#f3efff")); p.setFont(QFont("Segoe UI", 44, QFont.Bold))
        p.drawText(out.rect(), Qt.AlignCenter, item["name"][0])
    else:
        p.drawPixmap(0, 0, pic.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
    p.fillRect(0, h - 6, w, 6, color); p.end()
    return out

class Shelf(QMainWindow):
    def __init__(self):
        super().__init__()
        self.kind, self.cards, self.declined = "game", [], False
        prefs = load()
        self.setWindowTitle("Game Shelf"); self.resize(1280, 820)
        root = QWidget(); page = QHBoxLayout(root); page.setContentsMargins(0, 0, 0, 0); page.setSpacing(0)
        side = QFrame(); side.setObjectName("side"); side.setFixedWidth(220)
        nav = QVBoxLayout(side); nav.setContentsMargins(16, 22, 16, 16); nav.setSpacing(8)
        title = QLabel("Game Shelf"); title.setObjectName("logo")
        nav.addWidget(title); nav.addSpacing(14)

        def button(text, slot, layout=nav):
            b = QPushButton(text); b.clicked.connect(lambda _: slot()); layout.addWidget(b); return b

        group = QButtonGroup(self)
        for text, kind in (("Games", "game"), ("Apps", "app")):
            b = button(text, lambda k=kind: self.switch(k)); b.setCheckable(True)
            b.setChecked(kind == "game"); group.addButton(b)
        nav.addSpacing(18)
        self.category = QComboBox(); self.category.addItems(["No category"] + sorted(prefs.get("categories", {})))
        self.category.currentTextChanged.connect(self.draw); nav.addWidget(self.category)
        button("New AI category", self.new_category); button("Delete category", self.delete_category)
        nav.addSpacing(18)
        self.tools = [button("Surprise me", self.surprise), button("Optimise all", self.optimise_all),
                      button("Add a game", self.add_game)]
        self.again = button("Rescan", self.rescan)
        nav.addStretch()
        button("Guide", self.guide); self.boot = button("Settings", self.open_settings)

        main = QVBoxLayout(); main.setContentsMargins(24, 18, 16, 8); main.setSpacing(16)
        bar = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Search your library"); self.search.textChanged.connect(self.draw)
        self.service = QComboBox(); self.service.currentTextChanged.connect(self.draw)
        self.sort = QComboBox(); self.sort.addItems(["Name", "Favourites first", "Recently opened", "Most opened"])
        self.sort.setCurrentText(prefs.get("sort", "Name")); self.sort.currentTextChanged.connect(self.draw)
        self.only = QCheckBox("Favourites only"); self.only.toggled.connect(self.draw)
        bar.addWidget(self.search, 1)
        for w in (self.service, self.sort, self.only): bar.addWidget(w)
        main.addLayout(bar)
        self.heading = QLabel(); self.heading.setObjectName("heading"); main.addWidget(self.heading)
        self.hero = QFrame(); self.hero.setObjectName("hero"); row = QHBoxLayout(self.hero)
        row.setContentsMargins(18, 18, 24, 18); row.setSpacing(22)
        self.hero_art, self.hero_name, self.hero_note = QLabel(), QLabel(), QLabel()
        self.hero_name.setObjectName("heroName"); self.hero_name.setTextFormat(Qt.PlainText)
        words = QVBoxLayout(); words.addStretch(); words.addWidget(self.hero_name); words.addWidget(self.hero_note)
        words.addStretch(); row.addWidget(self.hero_art); row.addLayout(words, 1)
        play = QPushButton("Open"); play.setObjectName("play")
        play.clicked.connect(lambda _: self.run("play", self.hero_item)); row.addWidget(play, 0, Qt.AlignBottom)
        main.addWidget(self.hero)
        self.system, self.hidden = QCheckBox(), QCheckBox()  # changed from Settings
        self.area = QScrollArea(widgetResizable=True); main.addWidget(self.area)
        page.addWidget(side); page.addLayout(main, 1); self.setCentralWidget(root)
        QShortcut(QKeySequence("Ctrl+F"), self, self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, self.rescan)
        self.services()

    def open_settings(self):
        prefs = load()
        box = QDialog(self); box.setWindowTitle("Settings"); box.setMinimumWidth(420)
        form = QFormLayout(box); form.setSpacing(12)
        theme = QComboBox(); theme.addItems(list(THEMES)); theme.setCurrentText(prefs.get("theme", "Midnight"))
        size = QComboBox(); size.addItems(list(SIZES)); size.setCurrentText(prefs.get("size", "Medium"))
        form.addRow("Theme", theme); form.addRow("Cover size", size)

        def check(text, on):
            c = QCheckBox(text); c.setChecked(on); form.addRow(c); return c

        boot = check("Open on startup", startup())
        small = check("Minimise after opening something", prefs.get("minimise", False))
        full = check("Start maximised", prefs.get("maximised", False))
        every = check("Show all apps", self.system.isChecked())
        hidden = check("Show hidden items", self.hidden.isChecked())

        def action(text, slot):
            b = QPushButton(text); b.clicked.connect(lambda _: slot()); form.addRow(b)

        def forget(name, done):
            settings = load(); settings.pop(name, None); save(settings)
            QMessageBox.information(box, "Settings", done)

        action("Export library to a spreadsheet", self.export)
        action("Undo all optimisations", self.undo_all)
        repo = QLineEdit(prefs.get("repo") or DEFAULT_REPO, placeholderText="yourname/gameshelf")
        form.addRow("Update from GitHub", repo)
        action("Check for updates", lambda: (self.set_repo(repo.text()), self.check_updates()))
        action("Reset AI app filter", lambda: forget("ai_apps", "The filter will run again next time you open Apps."))
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(box.accept); buttons.rejected.connect(box.reject); form.addRow(buttons)
        if box.exec() != QDialog.Accepted: return
        settings = load()
        settings.update(repo=repo.text().strip(), theme=theme.currentText(), size=size.currentText(),
                        minimise=small.isChecked(), maximised=full.isChecked())
        save(settings); startup(boot.isChecked())
        self.system.setChecked(every.isChecked()); self.hidden.setChecked(hidden.isChecked())
        QApplication.instance().setStyleSheet(style(settings["theme"])); self.draw()

    def set_repo(self, text):
        settings = load(); settings["repo"] = text.strip(); save(settings)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export library", "library.csv", "CSV (*.csv)")
        if not path: return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f); writer.writerow(["Name", "Type", "Service", "Folder"])
                writer.writerows([i["name"], i["kind"], i["service"], i["folder"]] for i in ITEMS.values())
        except OSError as e:
            QMessageBox.warning(self, "Export failed", str(e))

    def undo_all(self):
        settings = load()
        for paths in settings.pop("optimised", {}).values():
            for path, old in paths.items(): reg_write(GPU, path, old)
        save(settings); self.draw()
        QMessageBox.information(self, "Settings", "Previous graphics settings restored.")

    def switch(self, kind):
        self.kind = kind; self.category.setCurrentIndex(0); self.services()
        if kind == "app": self.sort_apps()

    def sort_apps(self):
        seen = set(load().get("ai_apps", {}).get("seen", []))
        new = [i for i in ITEMS.values() if i["kind"] == "app" and not i["system"] and uid(i) not in seen]
        if not new or self.declined: return
        keep = self.ask_ai("", new, "Pick only the Windows programs a typical person would deliberately open, such as "
            "browsers, chat, media, creative and office apps. Leave out helpers, uninstallers and system utilities.")
        if keep is None:
            self.declined = True; return
        settings = load(); result = settings.setdefault("ai_apps", {"keep": [], "seen": []})
        result["keep"] += keep; result["seen"] += [uid(i) for i in new]; save(settings); self.draw()

    def ask_ai(self, category, pool=None, task=None):
        self.statusBar().showMessage("The AI on your PC is thinking. This can take a minute.")
        QApplication.setOverrideCursor(Qt.WaitCursor); QApplication.processEvents()
        try:
            picks, error = curate(category, pool, task), None
        except Exception as e:
            picks, error = None, e
        QApplication.restoreOverrideCursor(); self.statusBar().clearMessage()
        if error: QMessageBox.warning(self, "AI didn't run", str(error))
        return picks

    def new_category(self):
        name, ok = QInputDialog.getText(self, "New AI category", "Category name (for example, Co-op night):")
        name = name.strip()
        if not ok or not name or name == "No category": return
        picks = self.ask_ai(name)
        if picks is None: return
        settings = load(); settings.setdefault("categories", {})[name] = picks; save(settings)
        if self.category.findText(name) < 0: self.category.addItem(name)
        self.category.setCurrentText(name); self.draw()

    def check_updates(self, quiet=False):
        repo = load().get("repo") or DEFAULT_REPO
        if not repo:
            if not quiet: QMessageBox.information(self, "Updates", "Add your GitHub repository in Settings first.")
            return
        try:
            found = newer_release(repo)
            if not found:
                if not quiet: QMessageBox.information(self, "Updates", "You're up to date.")
                return
            if not getattr(sys, "frozen", False):
                raise RuntimeError("Updates work in the built GameShelf.exe.")
            if QMessageBox.question(self, "Update", f"Install version {found[0]} and restart?") != QMessageBox.Yes: return
            install_update(found[1]); QApplication.quit()
        except Exception as e:
            if not quiet: QMessageBox.warning(self, "Update failed", str(e))

    def update_hero(self, shown):
        plays = load().get("plays", {})
        self.hero_item = max(shown, key=lambda i: plays.get(uid(i), [0, 0])[1], default=None)
        self.hero.setVisible(bool(self.hero_item) and not self.search.text())
        self.heading.setText(f"{self.category.currentText() if self.category.currentIndex() else self.kind.title() + 's'}  {len(shown)}")
        if not self.hero_item: return
        item = self.hero_item
        self.hero_art.setPixmap(cover(item, 100, 150))
        self.hero_name.setText(item["name"])
        self.hero_note.setText(("Jump back in on " if uid(item) in plays else "Ready to open from ") + item["service"])

    def delete_category(self):
        if self.category.currentIndex() == 0: return
        settings = load(); settings.get("categories", {}).pop(self.category.currentText(), None); save(settings)
        self.category.removeItem(self.category.currentIndex())

    def services(self, *_):
        self.service.blockSignals(True); self.service.clear()
        self.service.addItems(["All services"] + sorted({i["service"] for i in ITEMS.values() if i["kind"] == self.kind}))
        self.service.blockSignals(False); self.draw()

    def rescan(self):
        QApplication.setOverrideCursor(Qt.WaitCursor); scan(); self.services()
        QApplication.restoreOverrideCursor(); self.statusBar().showMessage("Library updated", 4000)

    def toggle(self, name, item):
        settings = load(); values = set(settings.get(name, []))
        values ^= {uid(item)}; settings[name] = sorted(values); save(settings); self.draw()

    def surprise(self):
        games = [i for i in ITEMS.values() if i["kind"] == "game" and uid(i) not in load().get("hidden", [])]
        if not games: return
        pick = random.choice(games)
        if QMessageBox.question(self, "Surprise me", f"How about {pick['name']}? Open it now?") == QMessageBox.Yes:
            self.run("play", pick)

    def optimise_all(self):
        games = [i for i in ITEMS.values() if i["kind"] == "game"]
        ask = f"Set all {len(games)} games to use the high-performance GPU? You can undo each one from its three-dot menu."
        if QMessageBox.question(self, "Optimise all", ask) != QMessageBox.Yes: return
        QApplication.setOverrideCursor(Qt.WaitCursor); failed = 0
        for item in games:
            try: optimise(item, False)
            except Exception: failed += 1
        QApplication.restoreOverrideCursor(); self.draw()
        self.statusBar().showMessage(f"Finished {len(games)} games, {failed} failed", 6000)

    def add_game(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the game's program", "", "Programs (*.exe)")
        if not path: return
        settings = load()
        settings["manual"] = sorted(set(settings.get("manual", [])) | {os.path.normpath(path)}); save(settings)
        self.rescan()

    def guide(self):
        steps = [(None, "Welcome", "This is your library. Click a cover to open it. The three dots have Optimise, favourites and hiding."),
            (self.search, "Search", "Type to filter by name. Ctrl+F jumps here."),
            (self.service, "Services", "Show only Steam, Epic Games and so on."),
            (self.category, "AI categories", "Press New AI category, name it, and a free AI on your PC picks what fits."),
            (self.sort, "Sorting", "Order by name, favourites, or what you open from this app."),
            (self.tools[0], "Surprise me", "Picks a random game when you can't decide."),
            (self.tools[1], "Optimise all", "Sets every game to the high-performance GPU."),
            (self.tools[2], "Add a game", "Add anything the scan missed by choosing its .exe."),
            (self.again, "Rescan", "Press this or F5 after installing something."),
            (self.boot, "Settings", "Change theme, cover size, startup, export your library and more.")]
        for n, (widget, title, text) in enumerate(steps, 1):
            old = widget.styleSheet() if widget else ""
            if widget: widget.setStyleSheet("border: 2px solid #ffd166;")
            box = QMessageBox(self); box.setWindowTitle(f"{title} ({n} of {len(steps)})"); box.setText(text)
            forward = box.addButton("Finish" if n == len(steps) else "Next", QMessageBox.AcceptRole)
            box.addButton("Skip guide", QMessageBox.RejectRole); box.exec()
            if widget: widget.setStyleSheet(old)
            if box.clickedButton() != forward: break

    def run(self, action, item):
        if action in ("favourites", "hidden"):
            return self.toggle(action, item)
        if action == "play":
            settings = load(); plays = settings.setdefault("plays", {})
            plays[uid(item)] = [plays.get(uid(item), [0, 0])[0] + 1, time.time()]; save(settings)
        try: message = perform(action, item)
        except Exception as e: message = f"That didn't work: {e}"
        self.statusBar().showMessage(message, 5000)
        if action in ("optimise", "undo"): self.draw()
        if action == "play" and load().get("minimise"): self.showMinimized()

    def card(self, item, done):
        size = SIZES.get(load().get("size"), 180)
        box = QWidget(); box.setFixedWidth(size); col = QVBoxLayout(box); col.setContentsMargins(0, 0, 0, 0)
        w, h = size, size * 3 // 2 if item["kind"] == "game" else size * 3 // 4
        art = QPushButton(); art.setIcon(QIcon(cover(item, w, h))); art.setIconSize(QSize(w, h))
        art.setFixedSize(w, h); art.setStyleSheet("padding: 0; background: transparent;")
        art.setCursor(Qt.PointingHandCursor); art.clicked.connect(lambda: self.run("play", item))
        col.addWidget(art)
        row = QHBoxLayout(); text = QLabel(); text.setTextFormat(Qt.PlainText); text.setWordWrap(True)
        text.setText(f"{item['name']}\n{item['service']}" + (", optimised" if item["key"] in done else ""))
        dots = QToolButton(text="⋮"); dots.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(dots)
        options = [("play", "Open")]
        if item["kind"] == "game": options += [("optimise", "Optimise"), ("undo", "Undo optimisation")]
        if item["folder"]: options.append(("folder", "Show files"))
        prefs = load()
        options.append(("favourites", "Remove favourite" if uid(item) in prefs.get("favourites", []) else "Add to favourites"))
        options.append(("hidden", "Unhide" if uid(item) in prefs.get("hidden", []) else "Hide"))
        if uid(item) in prefs.get("favourites", []): text.setText("★ " + text.text())
        for action, label in options:
            menu.addAction(label).triggered.connect(lambda _, a=action: self.run(a, item))
        dots.setMenu(menu)
        row.addWidget(text, 1); row.addWidget(dots, 0, Qt.AlignTop); col.addLayout(row)
        return box

    def draw(self):
        q, s, done = self.search.text().lower(), self.service.currentText(), load().get("optimised", {})
        picks = load().get("categories", {}).get(self.category.currentText())
        shown = sorted((i for i in ITEMS.values() if q in i["name"].lower()
                        and (self.system.isChecked() or not i["system"])
                        and (uid(i) in picks if picks is not None
                             else i["kind"] == self.kind and s in ("All services", i["service"]))),
                       key=lambda i: i["name"].lower())
        settings = load(); settings["sort"] = self.sort.currentText(); save(settings)
        prefs = load(); stars = set(prefs.get("favourites", [])); gone = set(prefs.get("hidden", []))
        plays = prefs.get("plays", {}); order = self.sort.currentText()
        shown = [i for i in shown if (self.hidden.isChecked() or uid(i) not in gone)
                 and (not self.only.isChecked() or uid(i) in stars)]
        ai = prefs.get("ai_apps", {}); skip = set(ai.get("seen", [])) - set(ai.get("keep", []))
        if not self.system.isChecked() and picks is None:
            shown = [i for i in shown if uid(i) not in skip or uid(i) in stars]
        if order == "Favourites first": shown.sort(key=lambda i: uid(i) not in stars)
        if order in ("Recently opened", "Most opened"):
            n = 1 if order == "Recently opened" else 0
            shown.sort(key=lambda i: -plays.get(uid(i), [0, 0])[n])
        self.cards = [self.card(i, done) for i in shown] or [QLabel("Nothing found. Try Rescan.")]
        self.update_hero(shown); self.layout_cards()

    def column_count(self):
        return max(1, (self.width() - 300) // (SIZES.get(load().get("size"), 180) + 22))

    def layout_cards(self):
        inner = self.area.takeWidget()
        host = QWidget(); grid = QGridLayout(host); grid.setSpacing(22)
        grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.columns = self.column_count()
        for n, card in enumerate(self.cards):
            grid.addWidget(card, n // self.columns, n % self.columns)
        self.area.setWidget(host)
        if inner: inner.deleteLater()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.cards and self.column_count() != self.columns:
            self.draw()

def main():
    cleanup()
    s = load()
    if not s.get("started"):
        startup(True); s["started"] = True; save(s)
    elif startup():
        startup(True)  # point startup at whichever copy was opened last
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(style(load().get("theme")))
    scan()
    window = Shelf()
    window.showMaximized() if load().get("maximised") else window.show()
    if not load().get("toured"):
        window.guide(); settings = load(); settings["toured"] = True; save(settings)
    window.check_updates(quiet=True)
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
