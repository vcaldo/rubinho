"""Qt application shell. Headless checks and the game never import Qt."""
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QLockFile, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QMainWindow,
                               QMessageBox, QScrollArea, QStackedWidget, QWidget)

from manager import checks, pages
from manager.app import UI_POLL, RecorderWindow
from manager.widgets import (MINT, TEXT, Progress, StatusLine, button, card, label, line,
                             mark, row, stack, symbol)
from shared import storage
from shared.release import VERSION

PAGES = {
    "overview": ("Overview", pages.Overview),
    "tracks": ("Tracks", pages.Tracks),
    "recordings": ("Recordings", pages.Recordings),
    "uploads": ("Uploads", pages.Uploads),
    "guide": ("Driving guide", pages.Guide),
    "settings": ("Settings", pages.Settings),
    "diagnostics": ("Diagnostics", pages.Diagnostics),
}
PADDING = 26  # logical pixels for the normal content area
COMPACT = 970  # logical pixels below which padding and navigation shrink


def configure(application):
    application.setApplicationName("Rubinho Installer")
    application.setApplicationVersion(VERSION)
    application.setStyle("Fusion")
    application.setFont(QFont("Segoe UI" if os.name == "nt" else "Noto Sans"))
    colors = QPalette()
    for role, value in ((QPalette.Window, "#0b0f15"), (QPalette.WindowText, TEXT),
                        (QPalette.Base, "#101620"), (QPalette.Text, "#f5f8fc"),
                        (QPalette.Button, "#233344"), (QPalette.ButtonText, "#f4f7fb"),
                        (QPalette.Highlight, "#286753"), (QPalette.HighlightedText, "#ffffff")):
        colors.setColor(role, QColor(value))
    application.setPalette(colors)
    application.setStyleSheet(Path(__file__).with_name("theme.qss").read_text(encoding="utf-8"))
    application.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / "installer/rubinho.ico")))


class Window(QMainWindow):
    linux = sys.platform == "linux"

    def __init__(self, locations=storage.USER, **options):
        super().__init__()
        self.setWindowTitle(f"Rubinho Installer {VERSION}")
        self.model = RecorderWindow(self, locations, **options)
        self.current = "overview"
        self.links, self.pages = {}, {}
        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        outer = stack(shell, gap=0, horizontal=True)
        self.rail = card("rail", gap=5, padding=14)
        outer.addWidget(self.rail)
        nav = self.rail.layout()
        nav.addSpacing(9)
        brand = row(mark("brand", size=20), label("Rubinho", "brand", wrap=False), None, gap=8)
        brand.setContentsMargins(10, 0, 0, 0)
        nav.addLayout(brand)
        version = label(f"INSTALLER   {VERSION}", "version", wrap=False)
        version.setContentsMargins(11, 0, 0, 0)
        nav.addWidget(version)
        nav.addSpacing(22)
        for key, (title, _) in PAGES.items():
            if key == "guide":
                nav.addSpacing(12)
                nav.addWidget(line())
                nav.addSpacing(12)
            link = button("  " + title, lambda name=key: self.navigate(name), key, "nav")
            link.setAccessibleName(title)
            link.setCheckable(True)
            nav.addWidget(link)
            self.links[key] = link
        nav.addStretch()
        self.privacy = button("", lambda: self.navigate("uploads"), "lock", "subtle")
        nav.addWidget(self.privacy)
        self.main = stack(gap=16)
        outer.addLayout(self.main, 1)
        self.heading = label("Overview", "heading")
        self.check = button("Check again", self.model.recheck, "retry")
        self.main.addLayout(row(self.heading, self.check))
        self.note = card("note", padding=10)
        self.notification = StatusLine()
        dismiss = button("", lambda: self.model.show(""), "close", "compact")
        dismiss.setAccessibleName("Dismiss message")
        self.note.layout().addLayout(row(self.notification, dismiss))
        self.note.hide()
        self.main.addWidget(self.note)
        self.area = QStackedWidget()
        self.main.addWidget(self.area, 1)
        self.startup()
        for key, (_, cls) in PAGES.items():
            page = cls(self)
            page.body.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setAccessibleName(PAGES[key][0])
            self.area.addWidget(scroll)
            self.pages[key] = page
        self.setMinimumSize(780, 545)
        available = self.screen().availableGeometry()
        self.resize(min(1110, available.width() - 48), min(720, available.height() - 60))
        self.fit()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.model.update)
        self.timer.setInterval(UI_POLL)
        self.render()

    def begin(self):
        self.model.begin()
        self.timer.start()

    def startup(self):
        content = QWidget()
        box = stack(content)
        intro = card(padding=26)
        box.addWidget(intro)
        panel = intro.layout()
        self.loading = label(role="section")
        self.work = StatusLine()
        self.progress = Progress("Checking older files")
        self.location = pages.field("File needing attention")
        self.origin = button("Open location", self.problem_folder, "folder")
        self.other = button("Open other copy", lambda: self.problem_folder(other=True), "folder")
        self.again = button("Retry", self.model.migrate, "retry", "primary")
        for item in (self.loading, self.work, self.progress, self.location):
            panel.addWidget(item)
        panel.addLayout(row(self.again, self.origin, self.other, None))
        box.addStretch()
        self.area.addWidget(content)

    def problem_folder(self, other=False):
        error = self.model.migration_error
        path = error.other if other else error.path
        while not path.is_dir() and path.parent != path:
            path = path.parent
        self.open(path)

    def navigate(self, key):
        self.current = key
        self.render()

    def render(self):
        app = self.model
        ready = bool(app.ready and app.installation and not app.closing)
        self.privacy.setVisible(ready)
        self.check.setVisible(ready)
        self.note.setVisible(bool(app.notice) and ready)
        for key, link in self.links.items():
            active = key == self.current
            link.setEnabled(ready)
            link.setChecked(active)
            link.setIcon(QIcon(symbol(key, MINT if active else TEXT)))
        if not ready:
            self.heading.setText("Getting started")
            self.area.setCurrentIndex(0)
            if app.closing:
                self.heading.setText("Closing Rubinho")
                self.loading.setText("Finishing your current task")
                self.work.show_text("Waiting for your files to be saved. This window will close automatically.")
                self.progress.display((0, 0, ""))
                for item in (self.again, self.origin, self.other, self.location):
                    item.hide()
                return
            error = app.migration_error
            self.loading.setText("Migration needs attention" if error else "Preparing your library")
            self.work.show_text(str(error) + " Import and upload will wait." if error else
                                "Checking your settings, previous recordings and BeamNG installation…",
                                "warn" if error else "info")
            self.progress.display(app.progress.get("migration") if error else
                                  app.progress.get("migration", (0, 0, "")))
            for item in (self.again, self.origin, self.location):
                item.setVisible(bool(error))
            self.other.setVisible(bool(error and error.other))
            self.other.setToolTip(str(error.other) if error and error.other else "")
            if error:
                pages.set_path(self.location, error.path)
            return
        self.heading.setText(PAGES[self.current][0])
        self.privacy.setText(" Auto upload on" if app.pref.upload else " Private mode")
        self.privacy.setIcon(QIcon(symbol("uploads" if app.pref.upload else "lock", MINT)))
        checking = app.checking or app.full_scan
        self.check.setText("Checking…" if checking else "Check again")
        self.check.setEnabled(not checking and "install" not in app.jobs)
        pages.report(self.notification, app.notice)
        self.area.setCurrentIndex(list(PAGES).index(self.current) + 1)
        active = checks.active_map(app.connection, app.profile)
        self.pages[self.current].render(app.installation, active)

    def fit(self):
        compact = self.width() < COMPACT or self.height() < 630
        self.compact = compact
        margin = 14 if compact else PADDING
        self.rail.setFixedWidth(183 if compact else 207)
        self.rail.layout().setContentsMargins(8 if compact else 14, margin // 2, 8 if compact else 14, 10)
        self.main.setContentsMargins(margin, margin, margin - 8, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()
        self.model.dirty = True

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, "model"):
            self.model.next_library = self.model.next_scan = 0

    def closeEvent(self, event):
        if self.model.close():
            self.timer.stop()
            event.accept()
        else:
            event.ignore()

    def ask(self, title, text):
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def warn(self, text):
        QMessageBox.warning(self, "Rubinho Installer", text)

    def prompt(self, name):
        value, ok = QInputDialog.getText(self, "Record lap", name)
        return value if ok else None

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "BeamNG user folder (above mods)",
                                                  str(self.model.user or self.model.paths.home))
        if folder:
            self.model.change_folder(folder)

    def install_mod(self):
        unknown = self.model.installation.mod.state == "unknown"
        if unknown and not self.ask("Reinstall mod?",
                f"Replace the unverified RubinhoRecorder.zip with version {VERSION}? "
                "Back up any changes to the mod first. Laps and maps stay in place."):
            return
        self.model.install(replace_unknown=unknown)

    def open(self, path, create=False):
        try:
            if create:
                path.mkdir(parents=True, exist_ok=True)
            if path.exists() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                return
        except OSError:
            pass
        self.model.show(f"Could not open {path}. Check access and try again.", "warn")

    def web(self, url):
        if not QDesktopServices.openUrl(QUrl(url)):
            self.model.show(f"Open this address in your browser — {url}", "warn")

    def picture(self, details):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{details.track} · {details.photo}")
        image = QPixmap()
        image.loadFromData(details.image, "PNG")
        bounds = self.screen().availableGeometry()
        preview = label(wrap=False)
        preview.setPixmap(image.scaled(min(image.width(), bounds.width()-90), min(image.height(), bounds.height()-140),
                                       Qt.KeepAspectRatio, Qt.SmoothTransformation))
        preview.setAccessibleName("Finish photo")
        panel = stack(dialog, padding=12)
        panel.addWidget(preview)
        panel.addLayout(row(label(details.photo), button("Close", dialog.accept)))
        dialog.exec()


def run():
    application = QApplication(sys.argv)
    configure(application)
    lock = QLockFile(str(storage.USER.data / "installer.lock"))
    lock.setStaleLockTime(0)
    while True:
        try:
            storage.USER.data.mkdir(parents=True, exist_ok=True)
            if lock.tryLock(0):
                break
            if lock.error() == QLockFile.LockFailedError:
                QMessageBox.information(None, "Rubinho Installer", "Rubinho is already open. Use the existing window.")
                return 1
        except OSError:
            pass
        if QMessageBox.warning(None, "Cannot open the library",
                f"Check access and free space in {storage.USER.data}. Original files are safe.",
                QMessageBox.Retry | QMessageBox.Close, QMessageBox.Retry) == QMessageBox.Close:
            return 1
    window = Window()
    window.show()
    window.begin()
    return application.exec()
