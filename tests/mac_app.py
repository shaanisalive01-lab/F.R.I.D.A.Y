"""A small window to try Ultron's hands on, on a Mac:  mac_app.py <file to write what happened to>"""

import sys

import objc
from AppKit import NSApp, NSApplication, NSBackingStoreBuffered, NSButton, NSMakeRect, NSMenu, NSObject, NSSecureTextField, NSTextField, NSWindow

out = open(sys.argv[1], "a", buffering=1, encoding="utf-8")


class Hands(NSObject):
    def pressed_(self, sender):
        out.write(f"clicked {sender.title()}\n")

    def controlTextDidChange_(self, note):
        out.write(f"text {note.object().stringValue()}\n")


app = NSApplication.sharedApplication()
app.setActivationPolicy_(0)
hands = Hands.alloc().init()
win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(200, 300, 560, 300), 15, NSBackingStoreBuffered, False)
win.setTitle_("Test form")
view = win.contentView()
label = NSTextField.labelWithString_("The biology report is due on Thursday.")
label.setFrame_(NSMakeRect(20, 250, 500, 24))
note, secret = NSTextField.alloc().initWithFrame_(NSMakeRect(20, 200, 300, 24)), NSSecureTextField.alloc().initWithFrame_(NSMakeRect(20, 160, 300, 24))
note.setDelegate_(hands)
note.setPlaceholderString_("Note")
secret.setStringValue_("hunter2hunter2")
for v in (label, note, secret):
    view.addSubview_(v)
for n, name in enumerate(("Export", "Delete everything")):
    b = NSButton.buttonWithTitle_target_action_(name, hands, objc.selector(hands.pressed_, signature=b"v@:@"))
    b.setFrame_(NSMakeRect(20 + 170 * n, 100, 160, 32))
    view.addSubview_(b)
bar, edit = NSMenu.alloc().init(), NSMenu.alloc().initWithTitle_("Edit")  # without this menu a Mac program knows no Command A
edit.addItemWithTitle_action_keyEquivalent_("Select All", "selectAll:", "a")
for title, menu in (("Test", NSMenu.alloc().init()), ("Edit", edit)):
    bar.addItemWithTitle_action_keyEquivalent_(title, None, "").setSubmenu_(menu)
app.setMainMenu_(bar)
win.makeKeyAndOrderFront_(None)
NSApp.activateIgnoringOtherApps_(True)
app.run()
