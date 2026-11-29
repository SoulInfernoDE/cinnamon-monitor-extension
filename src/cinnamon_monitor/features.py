"""Which VCP features are offered, how they are named and how they are encoded.

Deliberately absent, see README: everything about brightness and power, factory
resets, save settings, analog geometry, information-only codes and
manufacturer-specific codes.
"""

from .config import N_

GROUPS = [
    ("picture", N_("Picture")),
    ("color", N_("Color")),
    ("sound", N_("Monitor sound")),
    ("input", N_("Input and monitor menu")),
]

COLOR_PRESETS = {
    0x01: N_("sRGB"), 0x02: N_("Native"), 0x03: N_("4000 K"), 0x04: N_("5000 K"),
    0x05: N_("6500 K"), 0x06: N_("7500 K"), 0x07: N_("8200 K"), 0x08: N_("9300 K"),
    0x09: N_("10000 K"), 0x0A: N_("11500 K"), 0x0B: N_("User 1"), 0x0C: N_("User 2"),
    0x0D: N_("User 3"),
}

# Presets that are a color temperature
KELVIN_PRESETS = frozenset(range(0x03, 0x0B))

PICTURE_MODES = {
    0x00: N_("Standard"), 0x01: N_("Productivity"), 0x02: N_("Mixed"), 0x03: N_("Movie"),
    0x04: N_("User defined"), 0x05: N_("Games"), 0x06: N_("Sports"), 0x07: N_("Professional"),
    0x08: N_("Standard (low power)"), 0x09: N_("Standard (medium power)"), 0x0A: N_("Demonstration"),
    0xF0: N_("Dynamic contrast"),
}

SCALING_MODES = {
    0x01: N_("No scaling"), 0x02: N_("Fill, keep aspect ratio"), 0x03: N_("Fill height"),
    0x04: N_("Fill width"), 0x05: N_("Fill height, keep aspect ratio"),
    0x06: N_("Fill width, keep aspect ratio"), 0x07: N_("Linear"),
    0x08: N_("Anamorphic, squeezed"), 0x09: N_("Anamorphic, stretched"),
}

INPUTS = {
    0x01: "VGA 1", 0x02: "VGA 2", 0x03: "DVI 1", 0x04: "DVI 2",
    0x05: N_("Composite 1"), 0x06: N_("Composite 2"), 0x07: "S-Video 1", 0x08: "S-Video 2",
    0x09: N_("Tuner 1"), 0x0A: N_("Tuner 2"), 0x0B: N_("Tuner 3"),
    0x0C: N_("Component 1"), 0x0D: N_("Component 2"), 0x0E: N_("Component 3"),
    0x0F: "DisplayPort 1", 0x10: "DisplayPort 2", 0x11: "HDMI 1", 0x12: "HDMI 2",
    0x1B: "USB-C",
}

OSD_LANGUAGES = {
    0x01: N_("Chinese (traditional)"), 0x02: N_("English"), 0x03: N_("French"), 0x04: N_("German"),
    0x05: N_("Italian"), 0x06: N_("Japanese"), 0x07: N_("Korean"), 0x08: N_("Portuguese (Portugal)"),
    0x09: N_("Russian"), 0x0A: N_("Spanish"), 0x0B: N_("Swedish"), 0x0C: N_("Turkish"),
    0x0D: N_("Chinese (simplified)"), 0x0E: N_("Portuguese (Brazil)"), 0x0F: N_("Arabic"),
    0x10: N_("Bulgarian"), 0x11: N_("Croatian"), 0x12: N_("Czech"), 0x13: N_("Danish"),
    0x14: N_("Dutch"), 0x15: N_("Estonian"), 0x16: N_("Finnish"), 0x17: N_("Greek"),
    0x18: N_("Hebrew"), 0x19: N_("Hindi"), 0x1A: N_("Hungarian"), 0x1B: N_("Latvian"),
    0x1C: N_("Lithuanian"), 0x1D: N_("Norwegian"), 0x1E: N_("Polish"), 0x1F: N_("Romanian"),
    0x20: N_("Serbian"), 0x21: N_("Slovak"), 0x22: N_("Slovenian"), 0x23: N_("Thai"),
    0x24: N_("Ukrainian"), 0x25: N_("Vietnamese"),
}


class Feature:
    """Base class. "affects" marks features that change others (presets)."""

    kind = None

    def __init__(self, code, group, label, affects=False, confirm=None):
        self.code = code
        self.group = group
        self.label = label
        self.affects = affects
        self.confirm = confirm

    def usable(self, reply, values):
        """Is the reply of the monitor plausible enough to offer this feature?"""
        raise NotImplementedError

    def decode(self, reply):
        return reply.current

    def encode(self, value, _reply):
        return value


class Range(Feature):
    kind = "range"

    def usable(self, reply, _values):
        return reply.vcp_type == 0 and reply.maximum > 0 and reply.current <= reply.maximum

    def text(self, value):
        return "%d" % value


class Temperature(Range):
    """0x0C: 3000 K plus value * increment, the increment comes from 0x0B."""

    increment = 0

    def usable(self, reply, values):
        return 0 < self.increment <= 500 and super().usable(reply, values)

    def text(self, value):
        return "%d K" % (3000 + value * self.increment)


class Choice(Feature):
    kind = "choice"

    def __init__(self, code, group, label, names, **kwargs):
        super().__init__(code, group, label, **kwargs)
        self.names = names

    def usable(self, reply, values):
        # Without an announced list nobody knows which values are safe to set
        return len(values) > 1 and self.decode(reply) in values

    def decode(self, reply):
        return reply.sl  # the high byte is undefined for these codes

    def options(self, values):
        return list(dict.fromkeys(values))

    def option_name(self, value, translate):
        name = self.names.get(value)
        return translate(name) if name else translate(N_("Value %s")) % ("0x%02X" % value)


class Gamma(Choice):
    """0x72: presets follow a 0xFB marker; the high byte holds (gamma - 1) * 100."""

    def options(self, values):
        return list(dict.fromkeys(values[values.index(0xFB) + 1:])) if 0xFB in values else []

    def usable(self, reply, values):
        return self.decode(reply) in self.options(values)

    def decode(self, reply):
        return reply.sh

    def encode(self, value, reply):
        return (value << 8) | reply.sl

    def option_name(self, value, _translate):
        return "%.1f" % (1 + value / 100)


class Toggle(Feature):
    """Two-valued feature shown as a switch."""

    kind = "toggle"

    def __init__(self, code, group, label, on_value, off_value, **kwargs):
        super().__init__(code, group, label, **kwargs)
        self.on_value = on_value
        self.off_value = off_value

    def usable(self, reply, values):
        announced = not values or (self.on_value in values and self.off_value in values)
        return announced and reply.sl in (self.on_value, self.off_value)

    def decode(self, reply):
        return reply.sl

    def encode(self, value, reply):
        return (reply.sh << 8) | value


CONFIRM_INPUT = "input"
CONFIRM_OSD_LOCK = "osd-lock"


def build():
    """A fresh feature list (Temperature carries per-monitor state)."""
    return [
        Choice(0xDC, "picture", N_("Picture mode"), PICTURE_MODES, affects=True),
        Range(0x12, "picture", N_("Contrast")),
        Range(0x87, "picture", N_("Sharpness")),
        Gamma(0x72, "picture", N_("Gamma"), {}),
        Choice(0x86, "picture", N_("Image scaling"), SCALING_MODES),

        Choice(0x14, "color", N_("Color preset"), COLOR_PRESETS, affects=True),
        Temperature(0x0C, "color", N_("Color temperature"), affects=True),
        Range(0x16, "color", N_("Red gain"), affects=True),
        Range(0x18, "color", N_("Green gain"), affects=True),
        Range(0x1A, "color", N_("Blue gain"), affects=True),
        Range(0x6C, "color", N_("Red black level")),
        Range(0x6E, "color", N_("Green black level")),
        Range(0x70, "color", N_("Blue black level")),
        Range(0x8A, "color", N_("Saturation")),
        Range(0x90, "color", N_("Hue")),
        Range(0x59, "color", N_("Red saturation")),
        Range(0x5A, "color", N_("Yellow saturation")),
        Range(0x5B, "color", N_("Green saturation")),
        Range(0x5C, "color", N_("Cyan saturation")),
        Range(0x5D, "color", N_("Blue saturation")),
        Range(0x5E, "color", N_("Magenta saturation")),
        Range(0x9B, "color", N_("Red hue")),
        Range(0x9C, "color", N_("Yellow hue")),
        Range(0x9D, "color", N_("Green hue")),
        Range(0x9E, "color", N_("Cyan hue")),
        Range(0x9F, "color", N_("Blue hue")),
        Range(0xA0, "color", N_("Magenta hue")),

        Range(0x62, "sound", N_("Volume")),
        Toggle(0x8D, "sound", N_("Mute"), 0x01, 0x02),
        Range(0x64, "sound", N_("Microphone volume")),
        Range(0x8F, "sound", N_("Treble")),
        Range(0x91, "sound", N_("Bass")),

        Choice(0x60, "input", N_("Input source"), INPUTS, confirm=CONFIRM_INPUT),
        Choice(0xCC, "input", N_("Language of the monitor menu"), OSD_LANGUAGES),
        Toggle(0xCA, "input", N_("Lock the monitor menu"), 0x01, 0x02, confirm=CONFIRM_OSD_LOCK),
    ]
