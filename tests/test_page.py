"""Drives the real GTK page against virtual monitors; needs an X display."""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

try:
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    HAVE_DISPLAY = Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    HAVE_DISPLAY = False

import virtual_monitor as vm

if os.environ.get("TESTS_NEED_DISPLAY") and not HAVE_DISPLAY:
    raise RuntimeError("no X display, the page cannot be tested")
if HAVE_DISPLAY:
    from cinnamon_monitor import settings_page, monitor as monitor_mod


@unittest.skipUnless(HAVE_DISPLAY, "needs an X display")
class Page(unittest.TestCase):
    def setUp(self):
        self.monitors = [vm.full_monitor(20, name="First"), vm.full_monitor(21, name="Second")]
        context = vm.installed(self.monitors, skip_sleep=True)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        # GTK only prints exceptions of callbacks, they have to fail the test
        errors = []
        hook = mock.patch.object(sys, "excepthook", lambda _type, value, _tb: errors.append(value))
        hook.start()
        self.addCleanup(lambda: self.assertEqual(errors, []))
        self.addCleanup(hook.stop)

    def open(self):
        self.page = settings_page.MonitorPage()
        self.window = Gtk.Window()
        self.window.add(self.page)
        self.window.show_all()
        self.addCleanup(self.window.destroy)
        self.wait(lambda: self.page.loaded and not self.page.busy)

    def wait(self, condition, seconds=10):
        end = time.monotonic() + seconds
        context = GLib.MainContext.default()
        while not condition():
            if time.monotonic() > end:
                self.fail("timeout, status: %s" % self.page.status_label.get_text())
            context.iteration(False)
            time.sleep(0.005)

    def settle(self, seconds=0.8):
        end = time.monotonic() + seconds
        self.wait(lambda: time.monotonic() > end)

    def row(self, code):
        return next(r for r in self.page.rows if r.control.feature.code == code)

    def answer(self, response):
        return mock.patch.object(Gtk.MessageDialog, "run", lambda _d: response)

    def test_rows_and_no_writes(self):
        self.open()
        self.assertEqual(len(self.page.rows), len(self.page.current.controls))
        self.settle()
        self.assertEqual([m.writes for m in self.monitors], [[], []])

    def test_nothing_is_read_before_the_page_is_shown(self):
        with mock.patch.object(monitor_mod, "discover", side_effect=AssertionError):
            page = settings_page.MonitorPage()
            page.show_all()
            self.assertFalse(page.loaded)

    def test_slider_writes_only_the_last_value(self):
        self.open()
        for value in (10, 20, 30, 40):
            self.row(0x12).scale.set_value(value)
        self.settle()
        self.assertEqual(self.monitors[0].writes, [(0x12, 40)])
        self.assertEqual(self.monitors[1].writes, [])

    def test_slider_returns_when_monitor_refuses(self):
        self.open()
        self.monitors[0].on_set = lambda code, value: None
        self.row(0x12).scale.set_value(10)
        self.settle()
        self.assertEqual(self.row(0x12).scale.get_value(), 50)
        self.assertEqual(self.row(0x12).value_label.get_text(), "50")

    def test_preset_updates_dependent_values(self):
        self.open()
        virtual = self.monitors[0]

        def on_set(code, value):
            virtual.values[code][0] = value
            if code == 0x14:
                virtual.values[0x16][0] = 77
        virtual.on_set = on_set
        self.row(0x14).combo.set_active_id("8")
        self.settle(1.2)
        self.assertEqual(self.row(0x16).scale.get_value(), 77)
        self.assertEqual(virtual.writes, [(0x14, 8)])  # syncing must not write again

    def test_input_needs_confirmation(self):
        self.open()
        with self.answer(Gtk.ResponseType.CANCEL):
            self.row(0x60).combo.set_active_id("17")
        with self.answer(Gtk.ResponseType.DELETE_EVENT):
            self.row(0x60).combo.set_active_id("17")
        self.settle()
        self.assertEqual(self.monitors[0].writes, [])
        self.assertEqual(self.row(0x60).combo.get_active_id(), "15")
        with self.answer(Gtk.ResponseType.OK):
            self.row(0x60).combo.set_active_id("17")
        self.settle()
        self.assertEqual(self.monitors[0].writes, [(0x60, 0x11)])

    def test_display_follows_when_the_monitor_returns_by_itself(self):
        # Without a signal on the new input the monitor of the first user goes back after 2-3 s
        with mock.patch.object(settings_page, "INPUT_RECHECK_MS", (300, 1200)):
            self.open()
            with self.answer(Gtk.ResponseType.OK):
                self.row(0x60).combo.set_active_id("17")
            self.settle(0.6)
            self.assertEqual(self.row(0x60).combo.get_active_id(), "17")
            self.monitors[0].values[0x60][0] = 0x0F
            self.settle(1.2)
            self.assertEqual(self.row(0x60).combo.get_active_id(), "15")
            self.assertEqual(self.page.recheck_sources, [])
            self.assertEqual(self.monitors[0].writes, [(0x60, 0x11)])

    def test_only_the_last_input_change_is_followed(self):
        with mock.patch.object(settings_page, "INPUT_RECHECK_MS", (400, 800)):
            self.open()
            with self.answer(Gtk.ResponseType.OK):
                self.row(0x60).combo.set_active_id("17")
                self.settle(0.3)
                self.row(0x60).combo.set_active_id("18")
                self.settle(0.3)
            self.assertEqual(len(self.page.recheck_sources), 2)
            self.settle(1.0)
            self.assertEqual(self.page.recheck_sources, [])
            self.assertEqual(self.monitors[0].writes, [(0x60, 0x11), (0x60, 0x12)])

    def test_unreachable_after_switching_the_input(self):
        with mock.patch.object(settings_page, "INPUT_RECHECK_MS", (200,)):
            self.open()
            with self.answer(Gtk.ResponseType.OK):
                self.row(0x60).combo.set_active_id("17")
            self.settle(0.1)
            self.monitors[0].dead = True
            self.settle(0.8)
            self.assertEqual(self.row(0x60).combo.get_active_id(), "17")
            self.assertEqual(self.page.recheck_sources, [])

    def test_osd_lock_needs_confirmation_but_unlocking_does_not(self):
        self.open()
        with self.answer(Gtk.ResponseType.CANCEL):
            self.row(0xCA).switch.set_active(True)
        self.settle()
        self.assertEqual(self.monitors[0].writes, [])
        self.assertFalse(self.row(0xCA).switch.get_active())
        self.monitors[0].values[0xCA][0] = 0x0101
        self.page.read_values(self.page.current)
        self.settle()
        self.assertTrue(self.row(0xCA).switch.get_active())
        with self.answer(Gtk.ResponseType.CANCEL):  # must not be asked
            self.row(0xCA).switch.set_active(False)
        self.settle()
        self.assertEqual(self.monitors[0].writes, [(0xCA, 0x0102)])

    def test_mute(self):
        self.open()
        self.row(0x8D).switch.set_active(True)
        self.settle()
        self.assertEqual(self.monitors[0].writes, [(0x8D, 1)])

    def test_wheel_does_not_change_values(self):
        self.open()
        for row in self.page.rows:
            widget = getattr(row, "scale", None) or getattr(row, "combo", None)
            if widget is None:
                continue
            event = Gdk.Event.new(Gdk.EventType.SCROLL)
            event.scroll.window = widget.get_window() or self.window.get_window()
            event.scroll.direction = Gdk.ScrollDirection.DOWN
            widget.event(event)
        self.settle()
        self.assertEqual(self.monitors[0].writes, [])

    def test_switching_monitors(self):
        self.open()
        self.page.combo.set_active(1)
        self.wait(lambda: not self.page.busy)
        self.row(0x12).scale.set_value(60)
        self.settle()
        self.assertEqual([m.writes for m in self.monitors], [[], [(0x12, 60)]])

    def test_pending_change_survives_switching_monitors(self):
        self.open()
        self.row(0x12).scale.set_value(60)
        self.page.combo.set_active(1)
        self.settle()
        self.assertEqual([m.writes for m in self.monitors], [[(0x12, 60)], []])

    def test_values_changed_with_the_buttons_of_the_monitor(self):
        self.open()
        self.page.hide()
        self.monitors[0].values[0x12][0] = 33
        self.page.show()
        self.settle()
        self.assertEqual(self.row(0x12).scale.get_value(), 33)
        self.assertEqual(self.monitors[0].writes, [])

    def test_unplugged_while_open_and_search_again(self):
        self.open()
        self.monitors[0].dead = True
        self.row(0x12).scale.set_value(60)
        self.settle()
        self.assertIn("set", self.page.status_label.get_text())
        self.assertEqual(self.row(0x12).scale.get_value(), 50)
        self.page.refresh_button.clicked()
        self.wait(lambda: not self.page.busy)
        self.assertEqual([m.title for m in self.page.monitors], ["TST Second (i2c-21)"])
        self.assertFalse(self.page.combo.get_sensitive())

    def test_no_monitor(self):
        for monitor in self.monitors:
            monitor.silent = True
        self.open()
        self.assertEqual(self.page.rows, [])
        self.assertTrue(self.page.status_label.get_text())


if __name__ == "__main__":
    unittest.main()
