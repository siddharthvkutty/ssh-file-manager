#!/usr/bin/env python3
"""Regenerate the README screenshots from the real UI, using made-up hosts and files.

    QT_SCALE_FACTOR=2 QT_QPA_PLATFORM=offscreen .venv/bin/python docs/screenshots.py
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sshfm  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

DEMO_CONFIG = """\
Host prod-web
    HostName 203.0.113.10
    User deploy
Host staging
    HostName 203.0.113.24
    User deploy
Host db-primary
    HostName 198.51.100.7
    Port 2222
    User admin
Host build-runner
    HostName 198.51.100.42
    User ci
Host backup-nas
    HostName 192.0.2.80
    Port 2200
    User backup
Host edge-london
    HostName 192.0.2.121
    User ops
"""

NOW = time.mktime((2026, 12, 7, 18, 30, 0, 0, 0, -1))


def entry(name, size=0, days=0.0, dir=False):
    return dict(name=name, dir=dir, link=False, size=size, mtime=NOW - days * 86400,
                mode=(0o40755 if dir else 0o100644))


FILES = [
    entry("assets", dir=True, days=3), entry("config", dir=True, days=12),
    entry("migrations", dir=True, days=1), entry("node_modules", dir=True, days=20),
    entry("releases", dir=True, days=0.2),
    entry(".env", 412, 30), entry("README.md", 3_870, 9), entry("docker-compose.yml", 1_940, 6),
    entry("package.json", 2_310, 2), entry("release-2.4.1.tar.gz", 48_230_144, 0.2),
    entry("schema.sql", 182_400, 1), entry("server.log", 7_340_032, 0.02), entry("yarn.lock", 412_900, 2),
]


def frame(widget, out, pad=96, bar=40, extra=None):
    """Wrap a widget grab in a gradient background with a macOS-style window frame."""
    shot = widget.grab()
    dpr = shot.devicePixelRatio()
    w, h = shot.width() / dpr, shot.height() / dpr
    W, H = w + 2 * pad, h + bar + 2 * pad
    canvas = QPixmap(int(W * dpr), int(H * dpr))
    canvas.setDevicePixelRatio(dpr)
    p = QPainter(canvas)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)

    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0, QColor("#3d3060"))
    g.setColorAt(0.55, QColor("#1f2848"))
    g.setColorAt(1, QColor("#10213a"))
    p.fillRect(QRectF(0, 0, W, H), g)

    win = QRectF(pad, pad, w, h + bar)
    for i in range(28):  # soft shadow
        grow = i * 1.6
        c = QColor(0, 0, 0, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(win.adjusted(-grow, -grow + 18, grow, grow + 18), 12 + grow, 12 + grow)

    clip = QPainterPath()
    clip.addRoundedRect(win, 12, 12)
    p.save()
    p.setClipPath(clip)
    p.fillRect(QRectF(win.x(), win.y(), w, bar), QColor("#2a2b32"))
    p.drawPixmap(QPointF(win.x(), win.y() + bar), shot)
    if extra:
        extra(p, QPointF(win.x(), win.y() + bar))
    p.restore()

    for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(col))
        p.drawEllipse(QPointF(win.x() + 26 + i * 22, win.y() + bar / 2), 6.5, 6.5)
    f = QFont(widget.font())
    f.setPointSizeF(10.5)
    p.setFont(f)
    p.setPen(QColor("#9b9ca6"))
    p.drawText(QRectF(win.x(), win.y(), w, bar), Qt.AlignCenter, widget.windowTitle())
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 28), 1))
    p.drawRoundedRect(win.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
    p.end()
    canvas.save(str(out), "PNG")
    print("wrote", out)


def browse(w, host, path, entries):
    w.host = host
    w.conns[host] = (None, None, "/home/deploy")
    for a in w.remote_actions:
        a.setEnabled(True)
    w.places.setCurrentRow(1 + list(w.hosts).index(host))
    w.stack.setCurrentWidget(w.view)
    w.gen += 1
    w.listed(w.gen, path, True, entries, None)
    w.back = ["/home/deploy"]  # so Back looks enabled
    w.a_back.setEnabled(True)


def select(w, *names):
    sm = w.view.selectionModel()
    sm.clearSelection()
    for i in range(w.proxy.rowCount()):
        if w.proxy.index(i, 0).data() in names:
            sm.select(w.proxy.index(i, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
            sm.setCurrentIndex(w.proxy.index(i, 0), QItemSelectionModel.NoUpdate)


def main():
    app = QApplication(sys.argv)
    cfg = Path(tempfile.mkdtemp()) / "config"
    cfg.write_text(DEMO_CONFIG)
    sshfm.SSH_CONFIG = cfg
    out = ROOT / "docs"

    w = sshfm.Window()
    w.resize(1100, 470)
    w.show()
    w.hostview.setCurrentRow(0)
    app.processEvents()
    frame(w, out / "hosts.png")

    w.resize(1100, 560)
    browse(w, "prod-web", "/home/deploy/shop", FILES)
    w.view.setCurrentIndex(w.proxy.index(0, 0))
    select(w, "release-2.4.1.tar.gz", "schema.sql")
    w.status("Uploading release-2.4.1.tar.gz — 64%")
    app.processEvents()
    frame(w, out / "browser.png")

    # context menu, drawn next to the selection
    select(w, "schema.sql")
    m = QMenu(w)
    for a in (w.a_down, w.a_rename, w.a_delete):
        m.addAction(a)
    m.addSeparator()
    for a in (w.a_up_files, w.a_mkdir, w.a_hidden, w.a_reload):
        m.addAction(a)
    m.ensurePolished()
    m.adjustSize()
    app.processEvents()
    mp = m.grab()
    row = w.view.visualRect(w.proxy.index(w.proxy.rowCount() // 2 + 2, 0))
    pos = QPointF(row.x() + 260, row.y() + w.view.mapTo(w, QPoint(0, 0)).y() + w.view.header().height())
    w.status("")
    app.processEvents()

    def draw_menu(p, origin):
        at = QPointF(origin.x() + pos.x(), origin.y() + pos.y() + 30)
        r = QRectF(at, mp.size() / mp.devicePixelRatio()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#232629"))  # the grab is translucent; give it a solid backing
        p.drawRoundedRect(r, 6, 6)
        p.drawPixmap(at, mp)
    frame(w, out / "menu.png", extra=draw_menu)


if __name__ == "__main__":
    main()
