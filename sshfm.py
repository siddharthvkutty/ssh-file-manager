#!/usr/bin/env python3
"""SSH file manager in the style of Dolphin. Hosts come from ~/.ssh/config."""
import os
import posixpath
import stat
import sys
import time
from functools import lru_cache
from pathlib import Path

import paramiko
from PySide6.QtCore import (QMimeDatabase, QObject, QRunnable, QSize, QSortFilterProxyModel, Qt,
                            QThreadPool, Signal)
from PySide6.QtGui import QAction, QIcon, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QInputDialog, QLabel,
                               QLineEdit, QListView, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QSizePolicy, QStackedWidget, QToolBar,
                               QTreeView, QAbstractItemView, QHeaderView)

SSH_CONFIG = Path.home() / ".ssh" / "config"
ENTRY, SORT = Qt.UserRole + 1, Qt.UserRole + 2
MIME = QMimeDatabase()


# ---------- ssh / sftp (blocking; always called from a worker thread) ----------

def load_hosts():
    if not SSH_CONFIG.exists():
        return {}
    cfg = paramiko.SSHConfig.from_path(str(SSH_CONFIG))  # ponytail: no `Include` support
    return {h: cfg.lookup(h) for h in sorted(cfg.get_hostnames()) if not set(h) & set("*?!")}


def connect(info):
    c = paramiko.SSHClient()
    c.load_system_host_keys()
    c.set_missing_host_key_policy(paramiko.RejectPolicy())  # unknown host: `ssh <host>` once to trust
    # ponytail: no passphrase prompt; passphrase-protected keys must be in ssh-agent
    c.connect(info["hostname"], port=int(info.get("port", 22)), username=info.get("user"),
              key_filename=info.get("identityfile"), timeout=15,
              sock=paramiko.ProxyCommand(info["proxycommand"]) if "proxycommand" in info else None)
    sftp = c.open_sftp()
    return c, sftp, sftp.normalize(".")


def listdir(sftp, path):
    out = []
    for a in sftp.listdir_attr(path):
        mode = a.st_mode or 0
        isdir, link = stat.S_ISDIR(mode), stat.S_ISLNK(mode)
        if link:
            try:
                isdir = stat.S_ISDIR(sftp.stat(posixpath.join(path, a.filename)).st_mode)
            except OSError:
                pass  # broken link
        out.append(dict(name=a.filename, dir=isdir, link=link, size=a.st_size or 0,
                        mtime=a.st_mtime or 0, mode=mode))
    return out


def get_tree(sftp, remote, local, isdir, cb):
    if isdir:
        os.makedirs(local, exist_ok=True)
        for a in sftp.listdir_attr(remote):
            get_tree(sftp, posixpath.join(remote, a.filename), os.path.join(local, a.filename),
                     stat.S_ISDIR(a.st_mode), cb)
    else:
        sftp.get(remote, local, callback=cb)


def put_tree(sftp, local, remote, cb):
    if os.path.isdir(local):
        try:
            sftp.mkdir(remote)
        except IOError:
            pass  # already exists (a real failure surfaces on the first put)
        for n in os.listdir(local):
            put_tree(sftp, os.path.join(local, n), posixpath.join(remote, n), cb)
    else:
        sftp.put(local, remote, callback=cb)


def rm_tree(sftp, path):
    for a in sftp.listdir_attr(path):
        p = posixpath.join(path, a.filename)
        rm_tree(sftp, p) if stat.S_ISDIR(a.st_mode) else sftp.remove(p)  # lstat mode: links are unlinked
    sftp.rmdir(path)


# ---------- run blocking work off the UI thread ----------

class _Sig(QObject):
    done = Signal(object, object)


class _Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.sig = fn, _Sig()

    def run(self):
        try:
            r, e = self.fn(), None
        except Exception as ex:  # surfaced to the user by the callback
            r, e = None, ex
        self.sig.done.emit(r, e)


_live = set()


def bg(fn, cb):
    t = _Task(fn)
    _live.add(t)

    def fin(r, e):
        _live.discard(t)
        cb(r, e)
    t.sig.done.connect(fin)
    QThreadPool.globalInstance().start(t)


# ---------- ui ----------

def human(n):
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or u == "TiB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


@lru_cache(maxsize=4096)
def file_icon(name):
    m = MIME.mimeTypeForFile(name, QMimeDatabase.MatchExtension)
    return QIcon.fromTheme(m.iconName(), QIcon.fromTheme(m.genericIconName(), QIcon.fromTheme("text-x-generic")))


class Proxy(QSortFilterProxyModel):
    show_hidden = False

    def filterAcceptsRow(self, row, parent):
        return self.show_hidden or not self.sourceModel().item(row).data(ENTRY)["name"].startswith(".")

    def lessThan(self, a, b):  # folders always first, like Dolphin
        da, db = a.siblingAtColumn(0).data(ENTRY)["dir"], b.siblingAtColumn(0).data(ENTRY)["dir"]
        if da != db:
            return da == (self.sortOrder() == Qt.AscendingOrder)
        return a.data(SORT) < b.data(SORT)


class FileView(QTreeView):
    dropped = Signal(list)

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasUrls() else e.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()


class Window(QMainWindow):
    progress = Signal(str)

    def __init__(self):
        super().__init__()
        self.resize(1050, 650)
        self.hosts, self.conns = load_hosts(), {}  # conns: alias -> (client, sftp, home)
        self.host = self.sftp = self.cwd = None
        self.back, self.fwd, self.names, self.gen = [], [], set(), 0

        # Places panel
        self.places = QListWidget()
        self.places.setIconSize(QSize(22, 22))
        self.places.itemClicked.connect(lambda i: self.open_host(i.data(Qt.UserRole)))
        dock = QDockWidget("Places")
        dock.setWidget(self.places)
        dock.setFeatures(QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)

        # host list page
        self.hostview = QListWidget()
        self.hostview.setViewMode(QListView.IconMode)
        self.hostview.setIconSize(QSize(64, 64))
        self.hostview.setGridSize(QSize(200, 110))
        self.hostview.setResizeMode(QListView.Adjust)
        self.hostview.setMovement(QListView.Static)
        self.hostview.setWordWrap(True)
        self.hostview.itemActivated.connect(lambda i: self.open_host(i.data(Qt.UserRole)))

        # file list page
        self.model = QStandardItemModel(0, 4)
        self.model.setHorizontalHeaderLabels(["Name", "Size", "Modified", "Permissions"])
        self.proxy = Proxy()
        self.proxy.setSourceModel(self.model)
        self.view = FileView()
        self.view.setModel(self.proxy)
        self.view.setRootIsDecorated(False)
        self.view.setUniformRowHeights(True)
        self.view.setAllColumnsShowFocus(True)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.AscendingOrder)
        self.view.setIconSize(QSize(22, 22))
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setAcceptDrops(True)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            self.view.header().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.menu)
        self.view.activated.connect(self.activate)
        self.view.dropped.connect(self.upload)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.hostview)
        self.stack.addWidget(self.view)
        self.setCentralWidget(self.stack)

        # actions + toolbar
        def act(text, icon, slot, key=None):
            a = QAction(QIcon.fromTheme(icon), text, self)
            a.triggered.connect(slot)
            if key:
                a.setShortcut(QKeySequence(key))
            self.addAction(a)
            return a
        self.a_back = act("Back", "go-previous", self.go_back, "Alt+Left")
        self.a_fwd = act("Forward", "go-next", self.go_fwd, "Alt+Right")
        self.a_up = act("Up", "go-up", lambda: self.go(".."), "Alt+Up")
        self.a_reload = act("Reload", "view-refresh", self.reload, "F5")
        self.a_up_files = act("Upload…", "document-import", self.pick_upload, "Ctrl+U")
        self.a_down = act("Download…", "document-export", self.download, "Ctrl+D")
        self.a_mkdir = act("New Folder…", "folder-new", self.mkdir, "F10")
        self.a_rename = act("Rename…", "edit-rename", self.rename, "F2")
        self.a_delete = act("Delete", "edit-delete", self.delete, "Del")
        self.a_hidden = act("Show Hidden Files", "view-visible", self.toggle_hidden, "Alt+.")
        self.a_hidden.setCheckable(True)
        self.a_loc = act("Location", "document-open", lambda: (self.loc.setFocus(), self.loc.selectAll()), "Ctrl+L")
        dock.toggleViewAction().setShortcut(QKeySequence("F9"))
        self.addAction(dock.toggleViewAction())

        self.loc = QLineEdit()
        self.loc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.loc.returnPressed.connect(lambda: self.go(self.loc.text().replace("~", self.conns[self.host][2], 1)))
        tb = QToolBar()
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        for a in (self.a_back, self.a_fwd, self.a_up):
            tb.addAction(a)
        tb.addWidget(self.loc)
        for a in (self.a_reload, self.a_up_files, self.a_down, self.a_mkdir):
            tb.addAction(a)
        self.addToolBar(tb)
        self.remote_actions = [self.a_back, self.a_fwd, self.a_up, self.a_up_files, self.a_down,
                               self.a_mkdir, self.a_rename, self.a_delete, self.loc]

        self.count = QLabel()
        self.statusBar().addPermanentWidget(self.count)
        self.progress.connect(self.status)
        self.fill_hosts()
        self.show_hosts()

    # --- host list ---
    def fill_hosts(self):
        icon = QIcon.fromTheme("network-server", QIcon.fromTheme("computer"))
        self.places.clear()
        self.hostview.clear()
        for text, ic, key in [("All Hosts", QIcon.fromTheme("network-workgroup", icon), None)] + [
                (h, icon, h) for h in self.hosts]:
            it = QListWidgetItem(ic, text)
            it.setData(Qt.UserRole, key)
            self.places.addItem(it)
        for h, i in self.hosts.items():
            port = f":{i['port']}" if i.get("port", "22") != "22" else ""
            it = QListWidgetItem(icon, f"{h}\n{i.get('user', '')}@{i['hostname']}{port}".replace("\n@", "\n"))
            it.setData(Qt.UserRole, h)
            self.hostview.addItem(it)
        if not self.hosts:
            self.hostview.addItem(QListWidgetItem(f"No hosts found in {SSH_CONFIG}"))
            self.hostview.item(0).setFlags(Qt.NoItemFlags)

    def show_hosts(self):
        self.host = self.sftp = self.cwd = None
        self.gen += 1
        self.stack.setCurrentWidget(self.hostview)
        self.places.setCurrentRow(0)
        self.loc.clear()
        self.count.clear()
        self.setWindowTitle("Hosts — SSH Files")
        for a in self.remote_actions:
            a.setEnabled(False)

    def open_host(self, alias):
        if alias is None:
            return self.show_hosts()
        if alias in self.conns:
            return self.enter(alias)
        self.status(f"Connecting to {alias}…")
        bg(lambda: connect(self.hosts[alias]), lambda r, e: self.connected(alias, r, e))

    def connected(self, alias, r, e):
        if e:
            hint = f"\n\nUnknown host key? Run `ssh {alias}` once in a terminal to trust it." \
                if "known hosts" in str(e) else ""
            self.status("")
            return QMessageBox.critical(self, f"Can't connect to {alias}", f"{e}{hint}")
        self.conns[alias] = r
        self.enter(alias)

    def enter(self, alias):
        self.host, (_, self.sftp, home) = alias, self.conns[alias]
        self.cwd, self.back, self.fwd = None, [], []
        for a in self.remote_actions:
            a.setEnabled(True)
        self.places.setCurrentRow(1 + list(self.hosts).index(alias))
        self.stack.setCurrentWidget(self.view)
        self.go(home)

    # --- navigation ---
    def status(self, msg):
        self.statusBar().showMessage(msg)

    def go(self, path, push=True):
        if not self.host:
            return
        path = posixpath.normpath(posixpath.join(self.cwd or "/", path))
        sftp, self.gen = self.sftp, self.gen + 1
        gen = self.gen
        self.status(f"Loading {path}…")
        bg(lambda: listdir(sftp, path), lambda r, e: self.listed(gen, path, push, r, e))

    def listed(self, gen, path, push, r, e):
        if gen != self.gen:
            return  # superseded by a newer navigation
        if e:
            t = self.conns[self.host][0].get_transport()
            if not (t and t.is_active()):  # connection died
                del self.conns[self.host]
                self.show_hosts()
            self.loc.setText(self.cwd or "")
            return self.status(f"{path}: {e}")
        if push and self.cwd and self.cwd != path:
            self.back.append(self.cwd)
            self.fwd.clear()
        self.cwd = path
        self.a_back.setEnabled(bool(self.back))
        self.a_fwd.setEnabled(bool(self.fwd))
        self.a_up.setEnabled(path != "/")
        self.loc.setText(path)
        self.setWindowTitle(f"{posixpath.basename(path) or '/'} — {self.host}")
        self.names = {x["name"] for x in r}
        self.model.removeRows(0, self.model.rowCount())
        icon_dir = QIcon.fromTheme("folder")
        for x in r:
            name = QStandardItem(icon_dir if x["dir"] else file_icon(x["name"]), x["name"])
            name.setData(x, ENTRY)
            name.setData(x["name"].lower(), SORT)
            cells = [name]
            for text, key in (("" if x["dir"] else human(x["size"]), x["size"]),
                              (time.strftime("%Y-%m-%d %H:%M", time.localtime(x["mtime"])), x["mtime"]),
                              (stat.filemode(x["mode"]), stat.filemode(x["mode"]))):
                c = QStandardItem(text)
                c.setData(key, SORT)
                cells.append(c)
            self.model.appendRow(cells)
        self.proxy.invalidateFilter()
        shown = [x for x in r if self.a_hidden.isChecked() or not x["name"].startswith(".")]
        nd = sum(x["dir"] for x in shown)
        self.count.setText(f"{nd} Folders, {len(shown) - nd} Files "
                           f"({human(sum(x['size'] for x in shown if not x['dir']))})")
        self.status("")

    def go_back(self):
        if self.back:
            self.fwd.append(self.cwd)
            self.go(self.back.pop(), push=False)

    def go_fwd(self):
        if self.fwd:
            self.back.append(self.cwd)
            self.go(self.fwd.pop(), push=False)

    def reload(self):
        if self.host:
            self.go(self.cwd, push=False)
        else:
            self.hosts = load_hosts()
            self.fill_hosts()
            self.places.setCurrentRow(0)

    def toggle_hidden(self):
        self.proxy.show_hidden = self.a_hidden.isChecked()
        self.proxy.invalidateFilter()
        if self.host:
            self.reload()  # refreshes the count in the status bar

    def activate(self, idx):
        e = idx.data(ENTRY) or idx.siblingAtColumn(0).data(ENTRY)
        self.go(posixpath.join(self.cwd, e["name"])) if e["dir"] else self.download()

    # --- file operations ---
    def selected(self):
        return [i.data(ENTRY) for i in self.view.selectionModel().selectedRows(0)]

    def run(self, fn):
        """Run fn off-thread, report errors, then refresh the listing."""
        gen_host = self.host

        def done(_, e):
            self.status("")
            if e:
                QMessageBox.warning(self, "Error", str(e))
            if self.host == gen_host:
                self.reload()
        bg(fn, done)

    def prog(self, label):
        last = [-1]

        def cb(done, total):
            pct = done * 100 // max(total, 1)
            if pct != last[0]:
                last[0] = pct
                self.progress.emit(f"{label} — {pct}%")
        return cb

    def ask(self, title, label, text=""):
        name, ok = QInputDialog.getText(self, title, label, text=text)
        name = name.strip()
        if not ok or not name:
            return None
        if "/" in name:
            QMessageBox.warning(self, title, "Names can't contain '/'.")
            return None
        return name

    def mkdir(self):
        if name := self.ask("New Folder", "Name:"):
            sftp, p = self.sftp, posixpath.join(self.cwd, name)
            self.run(lambda: sftp.mkdir(p))

    def rename(self):
        sel = self.selected()
        if len(sel) == 1 and (name := self.ask("Rename", "New name:", sel[0]["name"])):
            sftp, a, b = self.sftp, posixpath.join(self.cwd, sel[0]["name"]), posixpath.join(self.cwd, name)
            self.run(lambda: sftp.rename(a, b))

    def delete(self):
        sel = self.selected()
        if not sel or QMessageBox.question(
                self, "Delete", f"Permanently delete {len(sel)} item(s) from {self.host}?\n"
                + "\n".join(x["name"] for x in sel[:8])) != QMessageBox.Yes:
            return
        sftp, cwd = self.sftp, self.cwd

        def work():
            for x in sel:
                p = posixpath.join(cwd, x["name"])
                rm_tree(sftp, p) if x["dir"] and not x["link"] else sftp.remove(p)
        self.run(work)

    def download(self):
        sel = self.selected()
        dest = sel and QFileDialog.getExistingDirectory(self, "Download to", str(Path.home() / "Downloads"))
        if not dest:
            return
        clash = [x["name"] for x in sel if os.path.exists(os.path.join(dest, x["name"]))]
        if clash and QMessageBox.question(self, "Overwrite?", "Already exist locally:\n" + "\n".join(clash[:8])) != QMessageBox.Yes:
            return
        sftp, cwd = self.sftp, self.cwd

        def work():
            for x in sel:
                get_tree(sftp, posixpath.join(cwd, x["name"]), os.path.join(dest, x["name"]),
                         x["dir"], self.prog(f"Downloading {x['name']}"))
        self.run(work)

    def pick_upload(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Upload files")
        self.upload(files)

    def upload(self, paths):
        if not paths or not self.host:
            return
        clash = [os.path.basename(p) for p in paths if os.path.basename(p) in self.names]
        if clash and QMessageBox.question(self, "Overwrite?", f"Already exist on {self.host}:\n" + "\n".join(clash[:8])) != QMessageBox.Yes:
            return
        sftp, cwd = self.sftp, self.cwd

        def work():
            for p in paths:
                n = os.path.basename(p.rstrip("/"))
                put_tree(sftp, p, posixpath.join(cwd, n), self.prog(f"Uploading {n}"))
        self.run(work)

    def menu(self, pos):
        if not self.host:
            return
        m, sel = QMenu(self), self.selected()
        if sel:
            m.addAction(self.a_down)
            if len(sel) == 1:
                m.addAction(self.a_rename)
            m.addAction(self.a_delete)
            m.addSeparator()
        for a in (self.a_up_files, self.a_mkdir, self.a_hidden, self.a_reload):
            m.addAction(a)
        m.exec(self.view.viewport().mapToGlobal(pos))

    def closeEvent(self, e):
        for c, _, _ in self.conns.values():
            c.close()
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SSH Files")
    app.setDesktopFileName("sshfm")  # matches sshfm.desktop so the shell shows the right icon
    if QIcon.fromTheme("folder").isNull():
        QIcon.setThemeName("breeze")
    app.setWindowIcon(QIcon.fromTheme("sshfm"))
    w = Window()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
