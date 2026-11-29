"""Finding monitors and reading which of their features can be controlled."""

import glob
import logging
import os

from . import features
from .bus import DDCError, MonitorBus, UnsupportedVCP
from .capabilities import Capabilities
from .energy_shared import ddc, edid as edid_mod

log = logging.getLogger(__name__)


def connector_of_bus():
    """Map i2c bus number to (connector name, connected) using sysfs."""
    result = {}
    for path in glob.glob("/sys/class/drm/card*-*"):
        try:
            with open(os.path.join(path, "status")) as f:
                connected = f.read().strip() == "connected"
        except OSError:
            continue
        name = os.path.basename(path).split("-", 1)[1]
        links = [os.path.basename(p) for p in glob.glob(os.path.join(path, "i2c-*"))]
        ddc_link = os.path.join(path, "ddc")
        if os.path.exists(ddc_link):
            links.append(os.path.basename(os.path.realpath(ddc_link)))
        for link in links:
            number = link.rpartition("-")[2]
            if number.isdigit():
                # DP has an AUX and a legacy channel; with MST a bus may be listed twice
                result.setdefault(int(number), (name, connected))
    return result


def x11_outputs():
    """[(output name, EDID base block, primary)] in X, empty without RandR."""
    try:
        from Xlib import X, display as xdisplay
        from Xlib.ext import randr
        display = xdisplay.Display()
    except Exception as e:
        log.info("no X connection: %s", e)
        return []
    result = []
    try:
        root = display.screen().root
        atom = display.intern_atom("EDID")
        res = root.xrandr_get_screen_resources_current()
        primary = root.xrandr_get_output_primary().output
        for output in res.outputs:
            info = display.xrandr_get_output_info(output, res.config_timestamp)
            if info.connection != randr.Connected:
                continue
            prop = display.xrandr_get_output_property(output, atom, X.AnyPropertyType, 0, 64)
            block = edid_mod.base_block(bytes(prop.value)) if prop and prop.value else None
            if block:
                result.append((info.name, block, output == primary))
    except Exception as e:
        log.info("could not read the outputs from X: %s", e)
    finally:
        display.close()
    return result


class Control:
    """One offered feature of one monitor with its last known value."""

    def __init__(self, feature, reply, values):
        self.feature = feature
        self.reply = reply
        self.values = values

    @property
    def value(self):
        return self.feature.decode(self.reply)


class Monitor:
    def __init__(self, bus, block, connector):
        self.bus = bus
        self.block = block
        self.output = connector or "i2c-%d" % bus.number
        self.primary = False
        self.capabilities = None
        self.controls = []

    @property
    def title(self):
        name = edid_mod.display_name(self.block, self.output)
        vendor = edid_mod.vendor_id(self.block)
        if not name.upper().startswith(vendor):
            name = "%s %s" % (vendor, name)
        return "%s (%s)" % (name, self.output)

    def load(self):
        """Read the capabilities once, then everything the monitor offers."""
        if self.capabilities is None:
            self.capabilities = Capabilities(self.bus.read_capabilities())
            log.info("%s: %s", self.title, self.capabilities.text)
        controls = []
        for feature in features.build():
            control = self._load_feature(feature)
            if control:
                controls.append(control)
        self.controls = controls

    def _load_feature(self, feature):
        # Only what the monitor announces: many answer reads of any code with made-up values
        vcp = self.capabilities.vcp
        if feature.code not in vcp:
            return None
        try:
            if isinstance(feature, features.Temperature):
                # Where the presets are temperatures, 0x0C only jumps between them: it silently
                # leaves the user preset and accepts no value in between
                if 0x0B not in vcp or features.KELVIN_PRESETS.intersection(vcp.get(0x14, ())):
                    return None
                feature.increment = self.bus.read_vcp(0x0B).current
            reply = self.bus.read_vcp(feature.code)
        except UnsupportedVCP:
            return None
        except DDCError as e:
            log.warning("%s: VCP 0x%02x: %s", self.title, feature.code, e)
            return None
        values = vcp[feature.code]
        if not feature.usable(reply, values):
            log.info("%s: VCP 0x%02x not plausible: %r", self.title, feature.code, reply)
            return None
        return Control(feature, reply, values)

    def refresh(self, controls=None):
        """Read the current values again."""
        for control in controls or self.controls:
            try:
                reply = self.bus.read_vcp(control.feature.code)
            except DDCError as e:
                log.info("%s: %s", self.title, e)
                continue
            # Keep the last good value if the monitor reports nonsense for a moment
            if control.feature.usable(reply, control.values):
                control.reply = reply

    def write(self, control, value):
        feature = control.feature
        self.bus.write_vcp(feature.code, feature.encode(value, control.reply))

    def close(self):
        self.bus.close()


def discover():
    """All monitors that can be talked to, primary one first."""
    connectors = connector_of_bus()
    outputs = x11_outputs()
    monitors = []
    seen = set()
    for number in ddc.candidate_buses():
        connector, connected = connectors.get(number, (None, True))
        if not connected or (connector and connector in seen):
            continue
        try:
            bus = MonitorBus(number)
        except OSError as e:
            log.info("i2c-%d: %s", number, e)
            continue
        block = bus.read_edid()
        if not block or not answers(bus):
            bus.close()
            continue
        if connector:
            seen.add(connector)
        monitors.append(Monitor(bus, block, connector))
    assign_outputs(monitors, outputs)
    monitors.sort(key=lambda m: (not m.primary, m.output))
    return monitors


def assign_outputs(monitors, outputs):
    """Give the monitors the names of their X outputs, matched by EDID.

    Identical monitors are told apart by bus order, as the sister project does.
    If some of them do not answer that would be guesswork, so they keep the
    name of their connector.
    """
    for block in {m.block for m in monitors}:
        same = [m for m in monitors if m.block == block]
        names = sorted((o for o in outputs if o[1] == block), key=lambda o: ddc.natural_key(o[0]))
        if len(same) == len(names):
            for monitor, (name, _block, primary) in zip(same, names):
                monitor.output, monitor.primary = name, primary


def answers(bus):
    """Does anything speak DDC/CI here? "Unsupported" is an answer, too."""
    for code in (0xDF, 0x12):
        try:
            bus.read_vcp(code)
            return True
        except UnsupportedVCP:
            return True
        except DDCError:
            continue
    return False
