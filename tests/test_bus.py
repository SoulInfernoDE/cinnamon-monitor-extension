import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import virtual_monitor as vm
from cinnamon_monitor import bus as bus_mod, features, monitor as monitor_mod
from cinnamon_monitor.capabilities import Capabilities

BLOCKED = [0x04, 0x05, 0x06, 0x08, 0x0A, 0xB0, 0xD6, 0x10, 0x13, 0x6B]


class Base(unittest.TestCase):
    def use(self, *monitors, **kwargs):
        context = vm.installed(list(monitors), skip_sleep=True, **kwargs)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def load(self, virtual):
        self.use(virtual)
        monitor, = monitor_mod.discover()
        monitor.load()
        return monitor, {c.feature.code: c for c in monitor.controls}


class Transfers(Base):
    def test_every_single_fault_is_survived(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        bus = bus_mod.MonitorBus(20)
        good = vm.frame([0x02, 0, 0x12, 0, 0, 100, 0, 50])
        for fault in (lambda r: vm.NULL_MESSAGE,
                      lambda r: b"\x00" * 11,
                      lambda r: r[:5],
                      lambda r: b"\x6f" + r[1:],
                      lambda r: r[:-1] + bytes([r[-1] ^ 1]),
                      lambda r: vm.frame([0x02, 0, 0x10, 0, 0, 100, 0, 99]),
                      lambda r: vm.frame([0x02, 1, 0x10, 0, 0, 0, 0, 0]),
                      lambda r: vm.frame([0xE3, 0, 0, 0x61]),
                      lambda r: good[:9] + bytes([77]) + good[10:],
                      lambda r: vm.VirtualMonitor._raise()):
            virtual.faults = [fault]
            reply = bus.read_vcp(0x12)
            self.assertEqual((reply.current, reply.maximum), (50, 100))

    def test_constant_disturbance_never_returns_wrong_values(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        bus = bus_mod.MonitorBus(20)
        virtual.fault_rate = 0.5
        failed = 0
        for _i in range(500):
            try:
                self.assertEqual(bus.read_vcp(0x12).current, 50)
            except bus_mod.DDCError:
                failed += 1
        self.assertLess(failed, 25)

    def test_capabilities_with_disturbance(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        virtual.fault_rate = 0.4
        self.assertEqual(bus_mod.MonitorBus(20).read_capabilities(), vm.FULL_CAPS)

    def test_capabilities_survive_a_long_disturbance(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        virtual.faults = [lambda reply: vm.NULL_MESSAGE] * (bus_mod.READ_ATTEMPTS + 5)
        self.assertEqual(bus_mod.MonitorBus(20).read_capabilities(), vm.FULL_CAPS)

    def test_unsupported_code(self):
        self.use(vm.full_monitor())
        with self.assertRaises(bus_mod.UnsupportedVCP):
            bus_mod.MonitorBus(20).read_vcp(0x7A)

    def test_lock_held_by_another_program(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        bus = bus_mod.MonitorBus(20)
        virtual.locked_by_other = True
        with self.assertRaises(bus_mod.DDCError):
            bus.read_vcp(0x12)
        with self.assertRaises(bus_mod.DDCError):
            bus.write_vcp(0x12, 10)
        self.assertEqual(virtual.writes, [])

    def test_dangerous_codes_are_never_written(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        bus = bus_mod.MonitorBus(20)
        for code in BLOCKED + list(range(0xE0, 0x100)):
            with self.assertRaises(bus_mod.DDCError):
                bus.write_vcp(code, 1)
        self.assertEqual(virtual.writes, [])

    def test_closed_bus(self):
        virtual = vm.full_monitor()
        self.use(virtual)
        bus = bus_mod.MonitorBus(20)
        bus.close()
        bus.close()
        self.assertIsNone(bus.read_edid())
        for call in (lambda: bus.read_vcp(0x12), bus.read_capabilities, lambda: bus.write_vcp(0x12, 1)):
            with self.assertRaises(bus_mod.DDCError):
                call()
        self.assertEqual(virtual.writes, [])

    def test_unplugged(self):
        virtual = vm.full_monitor()
        monitor, _controls = self.load(virtual)
        virtual.dead = True
        with self.assertRaises(bus_mod.DDCError):
            monitor.bus.read_vcp(0x12)
        monitor.refresh()  # keeps the last values
        self.assertEqual(len(monitor.controls), len(features.build()) - 1)


class Offered(Base):
    def test_full_monitor_offers_everything(self):
        _monitor, controls = self.load(vm.full_monitor())
        # no 0x0C: the presets of this monitor are temperatures already
        self.assertEqual(set(controls), {f.code for f in features.build()} - {0x0C})

    def test_temperature_without_temperature_presets(self):
        for presets in ("14(01 02 0B)", ""):
            virtual = vm.full_monitor()
            virtual.caps = virtual.caps.replace(b"14(01 05 08 0B)", presets.encode())
            virtual.values[0x14] = [0x0B, 0x0B]
            with vm.installed([virtual], skip_sleep=True):
                monitor, = monitor_mod.discover()
                monitor.load()
            control, = [c for c in monitor.controls if c.feature.code == 0x0C]
            self.assertEqual(control.feature.text(control.value), "6500 K")
            self.assertEqual(control.value, 35)

    def test_temperature_needs_a_plausible_increment(self):
        for increment in (0, 501):
            virtual = vm.full_monitor()
            virtual.caps = virtual.caps.replace(b"14(01 05 08 0B)", b"14(01 0B)")
            virtual.values[0x0B] = [increment, 0]
            with vm.installed([virtual], skip_sleep=True):
                monitor, = monitor_mod.discover()
                monitor.load()
            self.assertNotIn(0x0C, [c.feature.code for c in monitor.controls])

    def test_no_brightness_power_reset_or_vendor_code(self):
        for feature in features.build():
            self.assertNotIn(feature.code, BLOCKED)
            self.assertLess(feature.code, 0xE0)

    def test_answering_but_not_announced_is_hidden(self):
        # The monitor of the first user answers 0x62, 0x6C, 0xCA and others without announcing them
        virtual = vm.VirtualMonitor(
            20, "(vcp(0B 0C 10 12 14(05 06 08 0B) 16 18 1A 60(01 03 04 0F 10 11 12) 87 D6(01 04 05))mccs_ver(2.2))",
            {0x0B: [100, 0], 0x0C: [35, 63], 0x10: [100, 100], 0x12: [50, 100], 0x14: [11, 11],
             0x16: [45, 100], 0x18: [48, 100], 0x1A: [50, 100], 0x60: [15, 18], 0x62: [50, 100],
             0x6C: [80, 100], 0x6E: [80, 100], 0x70: [80, 100], 0x87: [4, 4], 0xCA: [1, 2],
             0xCC: [3, 13], 0xD6: [1, 5]})
        _monitor, controls = self.load(virtual)
        self.assertEqual(sorted(controls), [0x12, 0x14, 0x16, 0x18, 0x1A, 0x60, 0x87])

    def test_announced_but_unsupported_or_implausible_is_hidden(self):
        virtual = vm.full_monitor(vcp_types={0x87: 1})
        del virtual.values[0x12]
        virtual.values[0x8A] = [0, 0]
        virtual.values[0x90] = [120, 100]
        virtual.values[0x14] = [0x30, 0x0B]
        virtual.values[0x0B] = [0, 0]
        virtual.values[0x72] = [0, 0xFFFF]
        virtual.values[0x8D] = [0, 2]
        _monitor, controls = self.load(virtual)
        for code in (0x12, 0x87, 0x8A, 0x90, 0x14, 0x0C, 0x72, 0x8D):
            self.assertNotIn(code, controls)

    def test_broken_capabilities(self):
        for text in ("", "(", "(prot(monitor)", "(vcp(", "(vcp(zz)", "()vcp(12 14(", "garbage"):
            self.assertIsInstance(Capabilities(text).vcp, dict)
        self.assertEqual(Capabilities("(vcp(12 14(05 08").vcp, {0x12: [], 0x14: [5, 8]})
        self.assertEqual(Capabilities("(vcp(121416(0508))").vcp, {0x12: [], 0x14: [], 0x16: [5, 8]})

    def test_empty_capabilities_offer_nothing(self):
        virtual = vm.full_monitor()
        virtual.caps = b"()"
        monitor, controls = self.load(virtual)
        self.assertEqual(controls, {})

    def test_reading_never_writes(self):
        virtual = vm.full_monitor()
        monitor, _controls = self.load(virtual)
        monitor.refresh()
        self.assertEqual(virtual.writes, [])


class Writing(Base):
    def test_encodings(self):
        virtual = vm.full_monitor()
        monitor, controls = self.load(virtual)
        for code, value in ((0x12, 30), (0x14, 0x08), (0x60, 0x11), (0x8D, 1)):
            monitor.write(controls[code], value)
        monitor.write(controls[0x72], 0x64)
        monitor.write(controls[0xCA], 0x01)
        self.assertEqual(virtual.writes, [(0x12, 30), (0x14, 8), (0x60, 0x11), (0x8D, 1),
                                          (0x72, 0x6405), (0xCA, 0x0101)])

    def test_read_back_shows_what_the_monitor_accepted(self):
        virtual = vm.full_monitor()
        virtual.on_set = lambda code, value: None  # ignores every change
        monitor, controls = self.load(virtual)
        monitor.write(controls[0x12], 10)
        monitor.refresh([controls[0x12]])
        self.assertEqual(controls[0x12].value, 50)


class Discovery(Base):
    def test_two_identical_monitors(self):
        first, second = vm.full_monitor(20), vm.full_monitor(21)
        self.use(first, second, outputs=[("DP-1", first.edid, False), ("DP-2", first.edid, True)])
        found = monitor_mod.discover()
        self.assertEqual([(m.output, m.bus.number) for m in found], [("DP-2", 21), ("DP-1", 20)])
        self.assertEqual(found[0].title, "TST Full 27 (DP-2)")

    def test_identical_monitors_are_matched_in_natural_order(self):
        first, second = vm.full_monitor(20), vm.full_monitor(21)
        self.use(first, second, outputs=[("DisplayPort-10", first.edid, False),
                                         ("DisplayPort-8", first.edid, True)])
        found = {m.bus.number: m.output for m in monitor_mod.discover()}
        self.assertEqual(found, {20: "DisplayPort-8", 21: "DisplayPort-10"})

    def test_identical_monitors_are_not_guessed(self):
        first, second = vm.full_monitor(20), vm.full_monitor(21)
        first.silent = True
        self.use(first, second, connectors={20: ("DP-1", True), 21: ("DP-2", True)},
                 outputs=[("DisplayPort-0", first.edid, True), ("DisplayPort-1", first.edid, False)])
        self.assertEqual([m.title for m in monitor_mod.discover()], ["TST Full 27 (DP-2)"])

    def test_two_channels_of_one_connector(self):
        aux, legacy = vm.full_monitor(20), vm.full_monitor(21)
        self.use(aux, legacy, connectors={20: ("DP-1", True), 21: ("DP-1", True)})
        self.assertEqual(len(monitor_mod.discover()), 1)

    def test_disconnected_is_not_touched(self):
        virtual = vm.full_monitor()
        virtual.read = virtual.write = None
        self.use(virtual, connectors={20: ("DP-1", False)})
        self.assertEqual(monitor_mod.discover(), [])

    def test_silent_monitor(self):
        virtual = vm.full_monitor()
        virtual.silent = True
        self.use(virtual)
        self.assertEqual(monitor_mod.discover(), [])


if __name__ == "__main__":
    unittest.main()
