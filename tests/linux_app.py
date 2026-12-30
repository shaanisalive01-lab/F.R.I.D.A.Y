"""A small window to try Ultron's hands on. Run with the system's Python:  linux_app.py 3.0|4.0 <file to write what happened to>"""

import sys
from pathlib import Path

import gi

V = sys.argv[1]
gi.require_version("Gtk", V)
from gi.repository import Gtk  # noqa: E402

out = open(sys.argv[2], "a", buffering=1)


def build(win):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    add = box.append if V == "4.0" else lambda w: box.pack_start(w, False, False, 0)
    add(Gtk.Label(label="The biology report is due on Thursday, and it must be handed in at the front desk."))
    note, secret = Gtk.Entry(), Gtk.Entry()
    note.connect("changed", lambda w: out.write(f"text {w.get_text()}\n"))
    add(note)
    add(Gtk.Label(label="Your password"))
    secret.set_visibility(False)
    secret.set_text("hunter2hunter2")
    add(secret)
    for name in ("Export", "Delete everything"):
        b = Gtk.Button(label=name)
        b.connect("clicked", lambda _w, n=name: out.write(f"clicked {n}\n"))
        add(b)
    for name in ("search", "trash"):  # a button with only a picture on it
        b = Gtk.Button()
        picture = Gtk.Image.new_from_file(str(Path(__file__).with_name(f"{name}.png")))
        b.set_child(picture) if V == "4.0" else b.add(picture)
        b.set_halign(Gtk.Align.START)
        b.connect("clicked", lambda _w, n=name: out.write(f"clicked the {n} picture\n"))
        add(b)
    (win.set_child if V == "4.0" else win.add)(box)
    win.set_default_size(560, 320)


if V == "4.0":
    app = Gtk.Application(application_id="org.example.Form")

    def start(a):
        w = Gtk.ApplicationWindow(application=a, title="Test form")
        build(w)
        w.present()

    app.connect("activate", start)
    app.run([])
else:
    w = Gtk.Window(title="Test form")
    build(w)
    w.connect("destroy", Gtk.main_quit)
    w.show_all()
    Gtk.main()
