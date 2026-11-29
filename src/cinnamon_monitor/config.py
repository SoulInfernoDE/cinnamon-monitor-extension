"""Shared constants and translation setup."""

import gettext
import os

NAME = "cinnamon-monitor-extension"
LOCALE_DIR = os.environ.get("CINNAMON_MONITOR_LOCALE_DIR", "/usr/share/locale")

_translation = gettext.translation(NAME, LOCALE_DIR, fallback=True)


def _(message):
    return _translation.gettext(message)


def N_(message):
    return message
