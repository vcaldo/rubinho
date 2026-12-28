"""Workflow pages for Rubinho Installer."""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QBoxLayout, QComboBox, QFileDialog, QLineEdit, QSizePolicy, QWidget

from manager import checks, library, recorder_update
from manager.widgets import (MINT, Circuit, Option, Progress, StatusLine, button, card, label, line,
                             break_long_words, mark, row, stack)
from recorder import inbox
from tracks import registry


def section(title, text=""):
    panel = card()
    panel.layout().addWidget(label(title, "section"))
    if text:
        panel.layout().addWidget(label(text))
    return panel


def field(name):
    control = QLineEdit()
    control.setReadOnly(True)
    control.setAccessibleName(name)
    return control


def set_path(control, value):
    if control.text() != str(value):
        control.setText(str(value))
        control.setCursorPosition(0)
        control.setToolTip(str(value))


def report(item, message):
    tone, text = message or ("info", "")
    item.show_text(text, tone)


def waiting(result):
    if not result.folder:
        return "Choose the BeamNG user folder in Settings first."
    if result.game.state != "closed":
        return result.game.detail
    return ""


def launch_action(control, app, course):
    status = app.installation
    control.setVisible(course is app.profile and status.tracks[course].state == "verified")
    control.setEnabled(bool(app.can_launch()))
    control.setText("Opening…" if "launch" in app.jobs else
                    "Switch track…" if status.game.state == "open" else "Open BeamNG…")
    control.setAccessibleName(f"{control.text()} · {registry.title(course)}")


class Page(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win, self.app = window, window.model
        self.setObjectName("page")
        self.body = stack(self, gap=15)
        self.body.setContentsMargins(0, 0, 10, 12)

    def add(self, widget):
        self.body.addWidget(widget)
        return widget.layout()

    def open_mods(self):
        if self.app.user:
            folder = self.app.user / "mods"
            self.win.open(folder if folder.is_dir() else self.app.user)


class Overview(Page):
    def __init__(self, window):
        super().__init__(window)
        panel = card("hero", padding=24)
        layout = self.add(panel)
        content = stack(horizontal=True, gap=14)
        layout.addLayout(content)
        intro = stack(gap=8)
        intro.addWidget(label("NEXT STEP", "eyebrow"))
        self.title = label(role="title")
        self.detail = label()
        self.go = button("", self.action, role="primary")
        intro.addWidget(self.title)
        intro.addWidget(self.detail)
        intro.addSpacing(5)
        self.launch = button("Open BeamNG…", window.open_track)
        intro.addLayout(row(self.go, self.launch, None))
        content.addLayout(intro, 3)
        art = stack(gap=4)
        self.circuit = Circuit()
        self.course = label(role="overline")
        self.course.setAlignment(Qt.AlignCenter)
        art.addWidget(self.circuit, 1)
        art.addWidget(self.course)
        content.addLayout(art, 2)
        stats = stack(horizontal=True, gap=12)
        self.body.addLayout(stats)
        self.states = []
        for title in ("BeamNG.drive", "Recorder mod", "Selected track"):
            tile = card(padding=16, gap=7)
            tile.layout().addWidget(label(title, "muted"))
            item = StatusLine()
            tile.layout().addWidget(item)
            stats.addWidget(tile, 1)
            self.states.append(item)
        self.activity = StatusLine()
        self.body.addWidget(self.activity)
        flow = self.add(card(gap=15))
        self.local = button("Recordings", lambda: window.navigate("recordings"), role="subtle")
        self.shared = button("Uploads", lambda: window.navigate("uploads"), role="subtle")
        self.drive_title = label(role="strong")
        self.drive_hint = label(role="muted")
        for glyph, title, detail, action in (
                ("flag", self.drive_title, self.drive_hint, self.local),
                ("uploads", label("Come back to import and upload", "strong"),
                 label("Keep Rubinho open to import saved laps and send the ones you choose to share.", "muted"),
                 self.shared)):
            if glyph == "uploads":
                flow.addWidget(line())
            info = stack(gap=3)
            info.addWidget(title)
            info.addWidget(detail)
            strip = stack(horizontal=True, gap=14)
            strip.addWidget(mark(glyph, MINT, 22), 0, Qt.AlignTop)
            strip.addLayout(info, 1)
            strip.addWidget(action)
            flow.addLayout(strip)

    def action(self):
        if self.target == "install":
            self.win.install_mod()
        elif self.target == "choose":
            self.win.choose()
        elif self.target == "refresh":
            self.app.recheck()
        else:
            self.win.navigate(self.target)

    def render(self, result, active):
        app = self.app
        title, detail, action, self.target = checks.next_step(result, app.profile, active)
        if app.attempt:
            title, detail = "Desktop recording", app.desktop_message
            action, self.target = "View controls", "guide"
        elif app.connection and app.connection.get("native"):
            title = "Recorder active in BeamNG"
            detail = "Follow the in-game HUD. You can close this app and return to import your finished laps."
            action, self.target = "View recordings", "recordings"
        elif result.mod.state == "current" and result.tracks[app.profile].state == "verified":
            if app.library.inbox_error or app.import_status and app.import_status[0] == "error":
                title = "Check your import"
                detail = "A recording needs attention. Originals stay in the BeamNG folder."
                action, self.target = "Review recordings", "recordings"
            elif app.upload_status and app.upload_status[0] in ("warn", "error"):
                title = "Finish your upload"
                detail = "Your local files are safe. Check the last upload and try again."
                action, self.target = "Review uploads", "uploads"
        self.title.setText(title)
        self.detail.setText(detail)
        self.go.setText(action)
        self.go.setEnabled("install" not in app.jobs)
        launch_action(self.launch, app, app.profile)
        self.course.setText(f"{app.profile.NAME.upper()}  /  {registry.layout_name(app.profile)}")
        self.circuit.select(app.profile)
        game = result.game
        if app.connection and game.state == "open":
            game = checks.Status("open", "BeamNG open", game.detail)
        for item, status in zip(self.states, (game, result.mod, result.tracks[app.profile])):
            item.show_text(status.title, status.tone)
            item.setToolTip(status.detail)
        if app.attempt or (app.connection and not app.connection.get("native")):
            self.drive_title.setText("Desktop controls")
            self.drive_hint.setText("Keep Rubinho open for a desktop lap. Disconnect in Driving guide "
                                    "before using the mod on its own.")
        else:
            self.drive_title.setText("Drive with BeamNG alone")
            self.drive_hint.setText("The mod records your laps, car setup and finish photo. "
                                    "You can close this app while driving.")
        self.local.setText(f"Recordings ({len(app.library.files)})")
        self.shared.setText(f"Uploads ({len(app.library.queue) + len(app.library.unrecognized)})")
        if app.privacy_unwritten or (app.user and app.pref.upload != app.capture):
            self.activity.show_text("Privacy needs attention. Open Uploads to apply your choice.", "warn")
        elif app.library.error or app.library.inbox_error:
            self.activity.show_text(app.library.error or app.library.inbox_error, "error")
        elif app.import_status and app.import_status[0] == "error" and self.target != "recordings":
            self.activity.show_text("Import needs attention. Open Recordings to retry.", "warn")
        elif "import" in app.jobs or app.library.inbox:
            self.activity.show_text(f"{len(app.library.inbox)} waiting to import. See Recordings.")
        elif "transfer" in app.jobs:
            self.activity.show_text("Uploading to rubinho.dibre.fun… See Uploads for progress.")
        elif app.upload_status and app.upload_status[0] in ("warn", "error") and self.target != "uploads":
            self.activity.show_text("Upload interrupted. Open Uploads to review and retry.", "warn")
        elif app.library.unrecognized:
            self.activity.show_text("Some saved uploads could not be verified. Review them in Uploads.", "warn")
        elif app.library.queue:
            self.activity.show_text(f"{len(app.library.queue)} waiting to upload. "
                                    + ("Uploads paused." if not app.pref.upload else "Keep Rubinho open."))
        else:
            self.activity.show_text("")


class TrackPanel(QWidget):
    def __init__(self, page, course):
        super().__init__()
        self.page, self.course = page, course
        layout = stack(self)
        panel = card()
        layout.addWidget(panel)
        content = stack(horizontal=True, gap=20)
        panel.layout().addLayout(content)
        self.circuit = Circuit()
        self.circuit.select(course)
        content.addWidget(self.circuit, 1)
        details = stack(gap=6)
        content.addLayout(details, 3)
        details.addWidget(label(registry.title(course), "section"))
        self.status = StatusLine()
        self.detail = label(role="muted")
        details.addWidget(self.status)
        details.addWidget(self.detail)
        details.addSpacing(4)
        self.select = button("Select", lambda: page.app.select_course(course))
        self.launch = button("Open BeamNG…", page.win.open_track, role="primary")
        get = button("Get map", lambda: page.win.web(course.DISTRIBUTION), "external", "subtle")
        self.install = button("Install ZIP…", self.add_zip, "download")
        self.open = button("Open mods", page.open_mods, "folder")
        for item in (self.select, get, self.install, self.open):
            item.setAccessibleName(f"{item.text()} · {registry.title(course)}")
        details.addWidget(self.launch, 0, Qt.AlignLeft)
        details.addLayout(row(self.select, self.install, self.open, get, None, gap=7))

    def add_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, f"Original {registry.title(self.course)} map", "", "Map ZIP (*.zip *.ZIP)")
        if path:
            self.page.app.install(self.course, Path(path))

    def render(self, result):
        app = self.page.app
        status = result.tracks[self.course]
        picked = app.profile is self.course
        self.status.show_text(status.title + ("  ·  Selected" if picked else ""), status.tone)
        self.detail.setText(break_long_words(status.detail))
        self.select.setVisible(not picked)
        self.select.setEnabled(not app.attempt and "launch" not in app.jobs)
        launch_action(self.launch, app, self.course)
        self.install.setVisible(status.state == "missing")
        self.install.setEnabled(not waiting(result) and app.jobs.isdisjoint({"install", "launch"}))
        self.open.setVisible(status.state != "missing" and bool(result.folder))


class Tracks(Page):
    def __init__(self, window):
        super().__init__(window)
        self.body.addWidget(label("Select a layout for setup and desktop controls. "
                                  "For Nürburgring, select the same layout in the HUD. All supported laps import automatically."))
        self.condition = StatusLine()
        self.body.addWidget(self.condition)
        self.panels = [TrackPanel(self, c) for c in registry.COURSES]
        for panel in self.panels:
            self.body.addWidget(panel)
        self.active = StatusLine()
        self.body.addWidget(self.active)
        self.body.addWidget(label("Get map opens GheoLei’s page. Rubinho checks your original ZIP before "
                                  "installing it and never replaces an existing map.", "muted"))

    def render(self, result, active):
        hint = waiting(result) if any(s.state == "missing" for s in result.tracks.values()) or not result.folder else ""
        if self.app.attempt:
            hint = "Finish your desktop lap before changing tracks."
        self.condition.show_text(hint, "warn" if hint else "info")
        for panel in self.panels:
            panel.render(result)
        self.active.show_text(f"{active.title}. {active.detail}" if result.game.state != "closed" else "", active.tone)


class Recordings(Page):
    def __init__(self, window):
        super().__init__(window)
        self.files = self.dates = ()
        self.revision = 0
        self.selected = self.details = None
        self.problem = ""
        top = self.add(card())
        self.count = label(role="section")
        self.scan = button("Import now", self.app.refresh, "retry")
        top.addLayout(row(self.count, self.scan, button("Open folder", lambda: window.open(self.app.folder), "folder")))
        self.hint = label()
        top.addWidget(self.hint)
        self.progress = Progress("Import progress")
        top.addWidget(self.progress)
        self.status = StatusLine()
        top.addWidget(self.status)
        self.open_inbox = button("Open inbox", self.inbox, "folder", "subtle")
        top.addLayout(row(self.open_inbox, None))
        self.panel = card(gap=14)
        body = self.add(self.panel)
        self.selector = QComboBox()
        self.selector.setAccessibleName("Choose a recording")
        self.selector.setMinimumWidth(0)
        self.selector.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.selector.currentIndexChanged.connect(self.choose_lap)
        body.addWidget(self.selector)
        content = stack(horizontal=True, gap=20)
        body.addLayout(content)
        self.photo = label("No finish photo", "preview")
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setMinimumHeight(155)
        content.addWidget(self.photo, 4)
        info = stack(gap=6)
        content.addLayout(info, 5)
        self.track = label(role="strong")
        self.time = label(role="counter")
        self.car = label()
        self.setup = label(role="muted")
        self.sharing = StatusLine()
        for item in (self.track, self.time, self.car, self.setup, self.sharing):
            info.addWidget(item)
        self.published = button("View on site", self.open_public, "external", "subtle")
        info.addLayout(row(self.published, None))
        self.view_photo = button("View photo", self.open_photo, "picture")
        self.save = button("Export lap…", self.export, "download")
        self.send = button("Upload lap…", lambda: self.app.send((self.selected,), manual=True), "uploads")
        body.addLayout(row(self.save, self.view_photo, self.send, None))
        self.empty = card(padding=25)
        hint = self.add(self.empty)
        hint.addWidget(mark("flag", MINT, 28))
        hint.addWidget(label("Your first lap starts in BeamNG", "section"))
        hint.addWidget(label("Press Record in the Rubinho HUD and finish a valid lap. "
                             "Return here to see your recording, setup and finish photo."))
        hint.addLayout(row(button("How to record", lambda: window.navigate("guide"), "guide"), None))

    def inbox(self):
        folder = self.app.user / inbox.ROOT / "laps"
        self.win.open(folder if folder.is_dir() else self.app.user)

    def choose_lap(self, index):
        if index < 0:
            return
        self.selected = self.files[index]
        self.details = None
        self.problem = ""
        self.app.dirty = True

    def load(self):
        file = self.selected

        def loaded(details):
            if self.selected == file:
                self.details = details

        def failed(error):
            if self.selected == file:
                self.problem = (f"{error}. Check the layout and release in Tracks."
                                if isinstance(error, registry.UnsupportedCourse) else
                                "Cannot read this lap. Check the original file in the recordings folder.")

        self.app.task("details", lambda: library.describe(file, self.app.server), loaded, failed)

    def open_public(self):
        if self.public_id:
            self.win.web(f"{self.app.server}/laps/{self.public_id}")

    def open_photo(self):
        if self.details and self.details.image:
            self.win.picture(self.details)

    def export(self):
        file = self.selected
        path, _ = QFileDialog.getSaveFileName(self, "Export lap and attachments",
                                               str(Path.home() / (file.stem + "_export.zip")), "ZIP (*.zip)",
                                               options=QFileDialog.DontConfirmOverwrite)
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".zip":
            target = target.with_name(target.name + ".zip")
        if target.exists():
            self.app.show("A file already has that name. Choose a new name to keep both copies.", "warn")
            return
        self.app.show("Exporting the lap and attachments…")
        self.app.task("export", lambda: library.export(file, target),
                      lambda _: self.app.show(f"Exported {target.name} with its available attachments.", "good"),
                      durable=True)

    def render(self, result, active):
        app, data = self.app, self.app.library
        self.count.setText(f"{len(data.files)} recording" + ("" if len(data.files) == 1 else "s"))
        self.scan.setEnabled(bool(app.user) and "import" not in app.jobs and not app.attempt)
        self.open_inbox.setVisible(bool(app.user and (data.inbox_error or data.inbox)))
        self.hint.setText("Choose the BeamNG user folder in Settings to import new laps." if not app.user else
                          "Import resumes after the desktop lap." if app.attempt else
                          f"{len(data.inbox)} waiting in BeamNG." if data.inbox else
                          "This app checks the BeamNG inbox every five seconds. Originals stay in the game folder.")
        self.progress.display(app.progress.get("import"))
        problem = data.error or data.inbox_error
        report(self.status, ("error", problem) if problem else app.import_status)
        self.panel.setVisible(bool(data.files))
        self.empty.setVisible(not data.files and not problem and not data.inbox)
        if (data.files, data.dates) != (self.files, self.dates):
            self.files, self.dates = data.files, data.dates
            self.selector.blockSignals(True)
            self.selector.clear()
            for file, modified in zip(self.files, self.dates):
                try:
                    date = datetime.fromtimestamp(modified / 1e9).strftime("%d %b %Y  ·  %H:%M")
                except (OSError, OverflowError, ValueError):
                    date = "Unknown date"
                self.selector.addItem(f"{date}    /    {file.name}")
            index = self.files.index(self.selected) if self.selected in self.files else 0
            self.selector.setCurrentIndex(index)
            self.selector.blockSignals(False)
            if self.files:
                self.choose_lap(index)
        if not self.files:
            return
        if self.revision != app.revision:
            self.revision = app.revision
            self.choose_lap(self.selector.currentIndex())
        if not self.details and not self.problem and "details" not in app.jobs:
            self.load()
        d = self.details
        self.time.setText(d.time if d else "")
        self.track.setText(d.track if d else self.problem or "Reading the recording…")
        self.car.setText(break_long_words(f"{d.driver}  ·  {d.vehicle}") if d else "")
        self.setup.setText(break_long_words(f"{d.setup}  ·  {d.photo}") if d else "")
        if d and d.image:
            image = QPixmap()
            if image.loadFromData(d.image, "PNG"):
                self.photo.setPixmap(image.scaled(max(160, self.photo.width()), 190, Qt.KeepAspectRatio,
                                                  Qt.SmoothTransformation))
        else:
            self.photo.setText("No finish photo" if d else "—")
        self.view_photo.setVisible(bool(d and d.image))
        self.save.setEnabled("export" not in app.jobs)
        self.send.setEnabled(bool(d) and "transfer" not in app.jobs)
        self.public_id = app.online.get(self.selected) or (d.published if d else None)
        self.published.setVisible(bool(self.public_id))
        retry = app.manual_result and app.manual_result[0] == self.selected and app.manual_result[1][0] != "good"
        self.send.setText("Retry upload…" if retry else "Upload lap…")
        if "transfer" in app.jobs:
            self.sharing.show_text("An upload is in progress.")
        elif retry:
            report(self.sharing, app.manual_result[1])
        elif any(item.name == self.selected.name for item, _ in data.queue):
            self.sharing.show_text("Waiting to upload", "warn")
        elif self.public_id:
            self.sharing.show_text(f"Published · Lap #{self.public_id}", "good")
        else:
            self.sharing.show_text("Saved locally")


class Uploads(Page):
    def __init__(self, window):
        super().__init__(window)
        privacy = self.add(section("Privacy"))
        self.auto = Option("Automatically publish new laps")
        self.auto.clicked.connect(self.change)
        privacy.addWidget(self.auto)
        self.policy = label()
        privacy.addWidget(self.policy)
        privacy.addWidget(label("Public uploads include the driver name, telemetry, available setup, parts, "
                                "mod list and finish photo. A driver-view photo can include the HUD.", "muted"))
        self.sync = StatusLine()
        self.apply = button("Apply to BeamNG", self.app.sync_privacy)
        privacy.addLayout(row(self.sync, self.apply))
        transfer = self.add(card())
        self.queue = label(role="section")
        self.retry = button("Retry now", lambda: self.app.send(manual=True), "retry")
        transfer.addLayout(row(self.queue, self.retry))
        self.state = label()
        self.progress = Progress("Upload progress")
        self.status = StatusLine()
        self.pending = QComboBox()
        self.pending.setAccessibleName("Pending recordings and drivers")
        self.pending.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for widget in (self.state, self.progress, self.status, self.pending):
            transfer.addWidget(widget)
        self.unknown = StatusLine()
        self.inspect = button("Open queue", lambda: window.open(self.app.folder / ".rubinho-pending"), "folder")
        transfer.addLayout(row(self.unknown, self.inspect))
        self.online = button("View latest lap", self.latest, "external", "subtle")
        transfer.addLayout(row(self.online, None))
        manual = self.add(section("Publish saved laps",
                          "Check all local recordings, including private ones. Only missing laps and "
                          "attachments are sent. You’ll be asked to confirm."))
        self.batch = button("Upload all laps…", lambda: self.app.send(self.app.library.files, manual=True), "uploads")
        self.reason = label(role="muted")
        manual.addLayout(row(self.batch, self.reason))
        self.previous = ()

    def change(self, value):
        if value and not self.win.ask("Turn on automatic publishing?",
                "Publish new laps and resume all pending uploads to rubinho.dibre.fun? "
                "Driver names, telemetry, setups, mod lists and photos will be public. "
                "Previously private laps stay local."):
            self.auto.setChecked(False)
            return
        self.app.change_sharing(value)

    def latest(self):
        key = next(reversed(self.app.online.values()))
        self.win.web(f"{self.app.server}/laps/{key}")

    def render(self, result, active):
        app, data = self.app, self.app.library
        on = app.pref.upload
        self.auto.setChecked(on)
        self.auto.setEnabled("install" not in app.jobs and not app.privacy_unwritten)
        self.policy.setText("Keep this app open to upload. Leave sharing on when you record and when you import."
                            if on else "New laps stay private. Turning this on also resumes queued uploads.")
        mismatch = bool(app.user and app.capture != on)
        self.sync.show_text("Wait for installation to finish before changing privacy." if "install" in app.jobs else
                            "Uploads are paused for now. Save your choice before closing." if app.privacy_unwritten else
                            "BeamNG’s preference differs or could not be read. Apply your choice again." if mismatch
                            else "Choose the BeamNG folder to apply this to the game." if not app.user else "",
                            "warn")
        self.apply.setText("Retry saving" if app.privacy_unwritten else "Apply to BeamNG")
        self.apply.setVisible((app.privacy_unwritten or mismatch) and "install" not in app.jobs)
        busy = "transfer" in app.jobs
        self.queue.setText(f"{len(data.queue)} pending" if data.queue else "Upload queue")
        self.retry.setVisible(bool(data.queue) and not busy)
        self.retry.setText("Retry now" if on else "Send queued…")
        self.online.setVisible(bool(app.online))
        progress = app.progress.get("transfer")
        self.progress.display(progress)
        self.state.setText(f"Uploading {progress[0]} of {progress[1]}  ·  {progress[2]}" if progress else
                           "Checking recordings…" if busy else "No uploads ready to send." if not data.queue else
                           "Automatic uploads paused. You can send the queue once or enable sharing." if not on else
                           "Retrying in about a minute. Keep Rubinho open." if app.upload_status
                           and app.upload_status[0] == "warn" else
                           "Check the failed items and retry." if app.blocked else
                           "Keep this app open. BeamNG can stay closed.")
        report(self.status, ("error", data.error) if data.error else app.upload_status)
        self.pending.setVisible(bool(data.queue))
        self.unknown.show_text(f"{len(data.unrecognized)} held for review. Cannot confirm the driver or site for "
                               f"{data.unrecognized[0].name}. Check the saved queue and original recording."
                               if data.unrecognized else "", "warn")
        self.inspect.setVisible(bool(data.unrecognized))
        if self.previous != data.queue:
            self.previous = data.queue
            self.pending.clear()
            for marker, author in data.queue:
                self.pending.addItem(f"{author}   /   {marker.name}")
        self.batch.setEnabled(bool(data.files) and not busy and not data.error)
        self.reason.setText("Finish the current upload first." if busy else
                            "Check access to the library first." if data.error else
                            "Import a lap first." if not data.files else "")


class Settings(Page):
    def __init__(self, window):
        super().__init__(window)
        user = self.add(section("BeamNG user folder",
                        "Use Manage User Folder in the launcher. Choose the folder above mods."))
        self.folder = field("BeamNG user folder")
        user.addWidget(self.folder)
        self.choose = button("Choose folder…", window.choose, "folder")
        self.detect = button("Use automatic detection", self.app.change_folder)
        self.reason = label(role="muted")
        user.addLayout(row(self.choose, self.detect, self.reason))
        driver = self.add(section("Fallback driver",
                          "Used only when the game or recording has no name. Change your in-game name in the HUD."))
        self.author = QComboBox()
        self.author.setAccessibleName("Fallback driver")
        self.author.setEditable(True)
        self.author.setInsertPolicy(QComboBox.NoInsert)
        self.author.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.author.lineEdit().setPlaceholderText("Optional name")
        save = button("Save name", self.save)
        self.author.lineEdit().returnPressed.connect(self.save)
        driver.addLayout(row(self.author, save))
        self.previous = None
        updates = self.add(section("Application updates"))
        self.auto = Option("Update the app on exit")
        self.auto.clicked.connect(self.app.toggle_updates)
        self.check = button("Check for updates", lambda: self.app.check_updates(True), "retry")
        self.current = label(role="muted")
        updates.addLayout(row(self.auto, self.check, None))
        updates.addWidget(self.current)
        tools = self.add(section("Saved car setups",
                         "Remove verified Rubinho saves and backups from BeamNG. "
                         "You can restore a setup from a recording’s share ZIP."))
        self.clean = button("Review cleanup…", self.app.cleanup)
        self.clean_hint = label(role="muted")
        tools.addLayout(row(self.clean, self.clean_hint))

    def save(self):
        if self.app.save_driver(self.author.currentText()):
            self.previous = None

    def render(self, result, active):
        app = self.app
        set_path(self.folder, app.user or app.pref.manual or "No folder detected")
        busy = bool(app.attempt or not app.jobs.isdisjoint({"install", "import"}))
        self.choose.setEnabled(not busy)
        self.detect.setVisible(bool(app.pref.manual))
        self.detect.setEnabled(not busy)
        self.reason.setText("Wait for the current task to finish." if busy else
                            "Check this path." if not app.user else "")
        if self.previous != (app.pref.author, app.pref.authors):
            self.author.clear()
            self.author.addItems(app.pref.authors)
            self.author.setEditText(app.pref.author)
            self.previous = (app.pref.author, app.pref.authors)
        self.auto.setVisible(app.installed)
        self.auto.setChecked(app.automatic)
        self.check.setVisible(app.installed)
        self.check.setEnabled("update" not in app.jobs and not app.pending_update)
        text = "Install a new SteamOS package to update this app." if self.win.linux else (
            "Signed updates are available in the packaged Windows app.")
        self.current.setText((app.update_status or f"Version {recorder_update.VERSION}. Only signed app updates "
                              "install on exit. Check the mod separately.") if app.installed else text)
        self.clean.setEnabled(bool(app.user) and not busy)
        self.clean_hint.setText("Wait for the current task to finish." if busy else
                                "Choose a BeamNG folder first." if not app.user else "")


class Diagnostics(Page):
    def __init__(self, window):
        super().__init__(window)
        info = self.add(section("Installation checks"))
        self.rows = []
        for name in ("BeamNG.drive", "Recorder mod", *(registry.title(c) for c in registry.COURSES), "Active map"):
            if self.rows:
                info.addWidget(line())
            title, value, detail = label(name, "strong"), StatusLine(), label(role="muted")
            strip = stack(horizontal=True, gap=14)
            title.setMinimumWidth(148)
            strip.addWidget(title, 2)
            status = stack(horizontal=True, gap=10)
            strip.addLayout(status, 7)
            status.addWidget(value, 3)
            status.addWidget(detail, 4)
            self.rows.append((status, value, detail))
            info.addLayout(strip)
        self.install = button("Install Mod", window.install_mod, "download")
        self.mods = button("Open mods", self.open_mods, "folder")
        self.fix = button("Choose folder…", window.choose, "folder")
        info.addLayout(row(self.install, self.mods, self.fix, None))
        logs = self.add(section("Local files"))
        self.location = field("Recordings folder")
        self.logs = field("Logs folder")
        self.log_state = StatusLine()
        logs.addWidget(self.log_state)
        logs.addLayout(row(self.location, button("Recordings", lambda: window.open(self.app.folder), "folder")))
        logs.addLayout(row(self.logs, button("Open logs", lambda: window.open(self.app.paths.log.parent), "folder")))
        self.history = label(role="muted")
        logs.addWidget(self.history)
        self.originals = button("Old recordings", self.legacy, "folder", "subtle")
        logs.addLayout(row(button("Open settings", lambda: window.open(self.app.paths.config, create=True),
                                  "folder", "subtle"), self.originals, None))

    def legacy(self):
        sources = self.app.migrated.sources
        if sources:
            self.win.open(sources[0])

    def render(self, result, active):
        app = self.app
        if result.game.state == "closed":
            active = checks.Status("closed", "Game closed", "Choose a track after starting BeamNG.")
        for (layout, value, detail), status in zip(self.rows, (result.game, result.mod, *result.tracks.values(), active)):
            layout.setDirection(QBoxLayout.TopToBottom if self.win.compact else QBoxLayout.LeftToRight)
            layout.setSpacing(4 if self.win.compact else 10)
            value.show_text(status.title, status.tone)
            detail.setText(break_long_words(status.detail))
        self.install.setVisible(result.mod.state in ("missing", "unknown", "outdated"))
        self.install.setEnabled(not waiting(result) and "install" not in app.jobs)
        self.install.setText("Update mod" if result.mod.state == "outdated" else
                             "Reinstall mod" if result.mod.state == "unknown" else "Install Mod")
        self.mods.setVisible(bool(app.user))
        self.fix.setVisible(not app.user)
        set_path(self.location, app.folder)
        set_path(self.logs, app.paths.log.parent)
        ok = app.log_handler and not app.log_handler.failed
        self.log_state.show_text("Logs rotate at 2 MiB. Up to three previous files are kept." if ok else
                                 "Logs unavailable. Check access and disk space. Recording still works.",
                                 "info" if ok else "warn")
        self.originals.setVisible(bool(app.migrated.sources))
        self.history.setText("Old recordings copied and checked. Originals kept." if app.migrated.sources else "")


class Guide(Page):
    def __init__(self, window):
        super().__init__(window)
        drive = self.add(section("Record with the game alone"))
        for n, text in enumerate((
            "Load a verified track in single-player Freeroam. Choose a car and unpause.",
            "Add Rubinho Lap Recorder in UI Apps, or search for Rubinho in Options → Controls → Gameplay.",
            "At Nürburgring, choose GP-Strecke or Nordschleife in the HUD. For desktop controls, "
            "select the same layout in Tracks.",
            "For One Lap, press Record. Cross the yellow line forward to start timing. "
            "Cancel discards the attempt. In either mode, hold the brake and press Restart for the short start.",
            "For Continuous, stop and hold the brake. Record moves you to the short start. "
            "Each valid finish starts the next lap. Stop keeps completed laps.",
            "Open Rubinho to import saved laps and photos. Review Privacy in Uploads before sharing.",
        ), 1):
            drive.addLayout(row(label(f"0{n}", "eyebrow", wrap=False), label(text), gap=14))
        tools = self.add(section("Optional desktop controls",
                         "For a One Lap short start, enable the MCP server in Options → Advanced. "
                         "Connect only in single player. Stop and hold the brake before recording."))
        self.connection = Option("Connect to BeamNG for this session")
        self.connection.clicked.connect(self.connect)
        tools.addWidget(self.connection)
        self.state = StatusLine()
        self.reason = label(role="muted")
        self.status = label()
        tools.addWidget(self.state)
        tools.addWidget(self.reason)
        self.start = button("Record lap", self.app.start, "play", "primary")
        self.stop = button("Cancel lap", self.app.cancel)
        tools.addLayout(row(self.start, self.stop, None))
        tools.addWidget(self.status)

    def connect(self, enabled):
        if enabled:
            self.app.controls.enabled.set()
        else:
            self.app.disconnect()
        self.app.dirty = True

    def render(self, result, active):
        app = self.app
        running = bool(app.attempt)
        enabled = app.controls.enabled.is_set()
        eligible = result.mod.state == "current" and result.game.state != "closed"
        self.connection.setChecked(enabled)
        self.connection.setEnabled(eligible and not running)
        self.state.show_text(active.title if enabled else "", active.tone)
        if running:
            reason = "Cancel the current lap to disconnect."
        elif result.game.state == "closed":
            reason = "Open BeamNG to connect."
        elif result.mod.state != "current":
            reason = "Verify the recorder mod in Diagnostics first."
        elif not enabled:
            reason = "Connect to use the desktop short start. Native recording needs no connection."
        elif not app.connection:
            reason = "Waiting for BeamNG. Check single player, the mod and the MCP server."
        elif app.connection.get("native"):
            reason = "Finish the in-game recording first."
        elif result.tracks[app.profile].state != "verified":
            reason = "Verify the selected layout in Tracks."
        elif active.state != "match":
            reason = active.detail
        else:
            reason = ""
        self.reason.setText(reason or f"Connected  ·  Driver — {app.game_driver or app.pref.author or 'Choose a name'}")
        self.start.setEnabled(not reason)
        self.stop.setVisible(running)
        self.status.setText(app.desktop_message)
        self.status.setVisible(bool(app.desktop_message))
