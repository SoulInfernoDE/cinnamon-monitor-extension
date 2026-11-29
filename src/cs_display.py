#!/usr/bin/python3
"""Display module with an additional page for the controls of the monitor.

Installed by cinnamon-monitor-extension via dpkg-divert. The original module of
the cinnamon package lives next to this file as cs_display.py.distrib and is
loaded unchanged; this file only extends it. If anything goes wrong while
extending, the original module keeps working as before.
"""

import importlib.machinery
import importlib.util
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_ORIGINAL = os.environ.get("CINNAMON_MONITOR_ORIGINAL_CS_DISPLAY",
                           os.path.join(_HERE, "cs_display.py.distrib"))
_LIBDIR = os.environ.get("CINNAMON_MONITOR_LIBDIR", "/usr/lib/cinnamon-monitor-extension")

_loader = importlib.machinery.SourceFileLoader("cs_display_original", _ORIGINAL)
_spec = importlib.util.spec_from_loader("cs_display_original", _loader)
_original = importlib.util.module_from_spec(_spec)
sys.modules["cs_display_original"] = _original
_loader.exec_module(_original)

# Re-export everything so other code importing cs_display still finds it
globals().update({k: v for k, v in vars(_original).items() if not k.startswith("__")})


def _report(text):
    print("cinnamon-monitor-extension: %s" % text, file=sys.stderr)
    traceback.print_exc()


class Module(_original.Module):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            if _LIBDIR not in sys.path:
                # Appended, so nothing of Cinnamon itself can be shadowed
                sys.path.append(_LIBDIR)
            from cinnamon_monitor import settings_page
            settings_page.add_keywords(self)
        except Exception:
            _report("could not add the search terms")

    def on_module_selected(self):
        first_time = not self.loaded
        super().on_module_selected()
        if not first_time:
            return
        try:
            from cinnamon_monitor import settings_page
            settings_page.integrate(self)
        except Exception:
            _report("could not add the monitor page")
