"""The "Monitor" page of the Cinnamon display settings module.

Built from the widgets cinnamon-settings itself uses. Nothing is read from the
monitor before the page is shown for the first time, so the layout and settings
pages behave exactly as without this extension.
"""

import logging

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from xapp.SettingsWidgets import SettingsLabel, SettingsPage, SettingsWidget

from . import features, monitor as monitor_mod
from .config import _
from .energy_shared import ddc
from .worker import Worker

log = logging.getLogger(__name__)

PAGE_NAME = "monitor"
APPLY_DELAY_MS = 120
# Some values (presets) take a moment until the dependent ones are updated
SETTLE_MS = 400
# A monitor that finds no signal on the new input returns by itself after some seconds
INPUT_RECHECK_MS = (2000, 4000, 7000, 11000)


def ignore_scrolling(widget):
    """The mouse wheel scrolls the page and never changes a value by accident."""
    def on_scroll(w, _event):
        w.stop_emission_by_name("scroll-event")
        return False
    widget.connect("scroll-event", on_scroll)


class RangeRow(SettingsWidget):
    def __init__(self, page, monitor, control, size_group):
        super().__init__()
        self.control = control
        self.timer = None
        self.feature = control.feature
        label = SettingsLabel(_(self.feature.label))
        size_group.add_widget(label)
        maximum = control.reply.maximum
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, maximum, 1)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(200, -1)
        self.scale.get_adjustment().set_page_increment(max(1, maximum // 10))
        self.scale.set_value(control.value)
        self.value_label = Gtk.Label(xalign=1, width_chars=7)
        self.value_label.get_style_context().add_class("dim-label")
        self.show_value()
        ignore_scrolling(self.scale)
        self.pack_start(label, False, False, 0)
        self.pack_start(self.scale, True, True, 0)
        self.pack_start(self.value_label, False, False, 0)
        self.changed_id = self.scale.connect("value-changed", self.on_changed)
        self.page, self.monitor = page, monitor
        self.connect("destroy", self.on_destroy)

    def show_value(self):
        self.value_label.set_text(self.feature.text(round(self.scale.get_value())))

    def on_changed(self, _scale):
        self.show_value()
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(APPLY_DELAY_MS, self.apply)

    def apply(self):
        self.timer = None
        self.page.apply(self.monitor, self.control, int(round(self.scale.get_value())))
        return False

    def on_destroy(self, _widget):
        if self.timer:
            # Leaving within the delay must not lose the last movement
            GLib.source_remove(self.timer)
            self.apply()

    def sync(self):
        if self.timer:
            return  # the user is moving the slider
        with self.scale.handler_block(self.changed_id):
            self.scale.set_value(self.control.value)
        self.show_value()


class ChoiceRow(SettingsWidget):
    def __init__(self, page, monitor, control, size_group):
        super().__init__()
        self.page, self.monitor, self.control = page, monitor, control
        feature = control.feature
        label = SettingsLabel(_(feature.label))
        size_group.add_widget(label)
        self.combo = Gtk.ComboBoxText()
        for value in feature.options(control.values):
            self.combo.append(str(value), feature.option_name(value, _))
        self.combo.set_active_id(str(control.value))
        ignore_scrolling(self.combo)
        self.combo.set_valign(Gtk.Align.CENTER)
        self.pack_start(label, False, False, 0)
        self.pack_end(self.combo, False, False, 0)
        self.changed_id = self.combo.connect("changed", self.on_changed)

    def on_changed(self, combo):
        value = int(combo.get_active_id())
        if value == self.control.value:
            return
        if self.page.confirmed(self.monitor, self.control, value):
            self.page.apply(self.monitor, self.control, value)
        else:
            self.sync()

    def sync(self):
        with self.combo.handler_block(self.changed_id):
            self.combo.set_active_id(str(self.control.value))


class ToggleRow(SettingsWidget):
    def __init__(self, page, monitor, control, size_group):
        super().__init__()
        self.page, self.monitor, self.control = page, monitor, control
        label = SettingsLabel(_(control.feature.label))
        size_group.add_widget(label)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.switch.set_active(control.value == control.feature.on_value)
        self.pack_start(label, False, False, 0)
        self.pack_end(self.switch, False, False, 0)
        self.changed_id = self.switch.connect("notify::active", self.on_changed)

    def on_changed(self, switch, _pspec):
        feature = self.control.feature
        value = feature.on_value if switch.get_active() else feature.off_value
        if value == self.control.value:
            return
        if self.page.confirmed(self.monitor, self.control, value):
            self.page.apply(self.monitor, self.control, value)
        else:
            self.sync()

    def sync(self):
        with self.switch.handler_block(self.changed_id):
            self.switch.set_active(self.control.value == self.control.feature.on_value)


ROWS = {"range": RangeRow, "choice": ChoiceRow, "toggle": ToggleRow}


class MonitorPage(SettingsPage):
    def __init__(self):
        super().__init__()
        self.worker = Worker()
        self.monitors = []
        self.current = None
        self.rows = []
        self.sections = []
        self.busy = False
        self.loaded = False
        self.settle_source = None
        self.recheck_sources = []

        section = self.add_section(_("Monitor"))
        self.combo = Gtk.ComboBoxText()
        ignore_scrolling(self.combo)
        self.combo_id = self.combo.connect("changed", self.on_monitor_selected)
        self.refresh_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh_button.set_tooltip_text(_("Search for monitors and read their values again"))
        self.refresh_button.set_valign(Gtk.Align.CENTER)
        self.refresh_button.connect("clicked", lambda _b: self.search())
        row = SettingsWidget()
        row.pack_start(self.combo, True, True, 0)
        row.pack_end(self.refresh_button, False, False, 0)
        section.add_row(row)

        status = Gtk.Box(spacing=8)
        self.spinner = Gtk.Spinner()
        self.status_label = Gtk.Label(xalign=0)
        self.status_label.set_line_wrap(True)
        self.status_label.get_style_context().add_class("dim-label")
        status.pack_start(self.spinner, False, False, 0)
        status.pack_start(self.status_label, True, True, 0)
        section.add(status)

        self.connect("map", self.on_map)

    # ---- reading -----------------------------------------------------------

    def on_map(self, _widget):
        if not self.loaded:
            self.loaded = True
            self.search()
        elif self.current and not self.busy:
            # The values may have been changed with the buttons of the monitor
            self.read_values(self.current)

    def set_status(self, text, busy=False):
        self.busy = busy
        self.status_label.set_text(text)
        self.refresh_button.set_sensitive(not busy)
        self.combo.set_sensitive(not busy and len(self.monitors) > 1)
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.spinner.set_visible(busy)

    def search(self):
        self.clear()
        old = self.monitors
        self.monitors = []
        self.current = None
        with self.combo.handler_block(self.combo_id):
            self.combo.remove_all()
        self.set_status(_("Searching for monitors…"), busy=True)

        def job():
            for monitor in old:
                monitor.close()
            return monitor_mod.discover()

        self.worker.submit(job, self.on_found)

    def on_found(self, monitors, error):
        if error:
            self.set_status(_("The monitors could not be read: %s") % error)
            return
        self.monitors = monitors
        if not monitors:
            if ddc.accessible():
                self.set_status(_("No monitor answers over DDC/CI. Enable DDC/CI in the on-screen menu "
                                  "of the monitor. Built-in laptop displays do not support it."))
            else:
                self.set_status(_("No access to the monitor connections. Log out and back in after the "
                                  "installation; the i2c-dev kernel module must be loaded."))
            return
        with self.combo.handler_block(self.combo_id):
            for monitor in monitors:
                self.combo.append_text(monitor.title)
            self.combo.set_active(0)
        self.select(monitors[0])

    def on_monitor_selected(self, combo):
        index = combo.get_active()
        if 0 <= index < len(self.monitors):
            self.select(self.monitors[index])

    def select(self, monitor):
        self.clear()
        self.current = monitor
        self.set_status(_("Reading the values of the monitor…"), busy=True)
        self.worker.submit(monitor.load, lambda _r, error: self.on_loaded(monitor, error))

    def on_loaded(self, monitor, error):
        if monitor is not self.current:
            return
        if error:
            self.set_status(_("The monitor could not be read: %s") % error)
            return
        self.build(monitor)
        if monitor.controls:
            self.set_status(_("Changes take effect immediately and are stored in the monitor."))
        else:
            self.set_status(_("This monitor does not offer any adjustable values."))

    def read_values(self, monitor, controls=None):
        def done(_result, error):
            if error:
                self.set_status(_("The monitor could not be read: %s") % error)
            self.sync(monitor)
        self.worker.submit(lambda: monitor.refresh(controls), done)

    # ---- controls ----------------------------------------------------------

    def clear(self):
        for section in self.sections:
            section.destroy()
        self.sections = []
        self.rows = []

    def build(self, monitor):
        size_group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for group, title in features.GROUPS:
            controls = [c for c in monitor.controls if c.feature.group == group]
            if not controls:
                continue
            section = self.add_section(_(title))
            self.sections.append(section)
            for control in controls:
                row = ROWS[control.feature.kind](self, monitor, control, size_group)
                section.add_row(row)
                self.rows.append(row)
            section.show_all()

    def sync(self, monitor):
        if monitor is not self.current:
            return
        for row in self.rows:
            if not self.worker.pending(self.job_key(monitor, row.control)):
                row.sync()

    @staticmethod
    def job_key(monitor, control):
        return (monitor, control.feature.code)

    def apply(self, monitor, control, value):
        key = self.job_key(monitor, control)

        def job():
            monitor.write(control, value)
            monitor.refresh([control])

        def done(_result, error):
            if monitor is self.current and error:
                self.set_status(_("The value could not be set: %s") % error)
            if self.worker.pending(key):
                return
            self.sync(monitor)
            if control.feature.affects and not error:
                self.refresh_later(monitor)
            if control.feature.confirm == features.CONFIRM_INPUT and not error:
                self.recheck_input(monitor, control)

        self.worker.submit(job, done, key=key)

    def refresh_later(self, monitor):
        def fire():
            self.settle_source = None
            if monitor is self.current:
                self.read_values(monitor)
            return False

        if self.settle_source:
            GLib.source_remove(self.settle_source)
        self.settle_source = GLib.timeout_add(SETTLE_MS, fire)

    def recheck_input(self, monitor, control):
        def fire(source):
            self.recheck_sources.remove(source[0])
            if monitor is self.current:
                self.read_values(monitor, [control])
            return False

        for source in self.recheck_sources:
            GLib.source_remove(source)
        self.recheck_sources = []
        for delay in INPUT_RECHECK_MS:
            source = []
            source.append(GLib.timeout_add(delay, fire, source))
            self.recheck_sources.append(source[0])

    def confirmed(self, monitor, control, value):
        """Ask before doing something that is hard to undo without a picture or menu."""
        feature = control.feature
        if feature.confirm == features.CONFIRM_INPUT:
            question = _("Switch %(monitor)s to the input %(input)s?") % {
                "monitor": monitor.title, "input": feature.option_name(value, _)}
            hint = _("The monitor will no longer show this computer. If nothing is connected there, some monitors "
                     "return by themselves. Otherwise the screen stays black and you have to switch back "
                     "with the buttons of the monitor.")
            button = _("Switch input")
        elif feature.confirm == features.CONFIRM_OSD_LOCK and value == feature.on_value:
            question = _("Lock the menu of %s?") % monitor.title
            hint = _("The buttons of the monitor will no longer open its menu until you unlock it here. "
                     "Without this computer you may not be able to unlock it.")
            button = _("Lock menu")
        else:
            return True
        dialog = Gtk.MessageDialog(transient_for=self.get_toplevel(), modal=True,
                                   message_type=Gtk.MessageType.WARNING, text=question)
        dialog.format_secondary_text(hint)
        dialog.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(button, Gtk.ResponseType.OK).get_style_context().add_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK


def add_keywords(module):
    side_page = module.sidePage
    side_page.keywords = "%s, %s" % (
        side_page.keywords, _("contrast, sharpness, color, saturation, volume, input, hdmi, DDC"))


def integrate(module):
    """Append the monitor page to an already built display module."""
    stack = module.sidePage.stack
    if stack is None or stack.get_child_by_name(PAGE_NAME):
        return
    # Last position: cinnamon-settings addresses the original tabs by index
    page = MonitorPage()
    stack.add_titled(page, PAGE_NAME, _("Monitor"))
