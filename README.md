<h1 align="center">Cinnamon Monitor Extension</h1>

<p align="center">
  <img src="docs/logo.svg" width="128" alt="Cinnamon Monitor Extension logo">
</p>

<p align="center">
  <a href="README.de.md">Deutsch</a>
</p>

Unofficial, not affiliated with Linux Mint.

Adds a **Monitor** tab to **System Settings → Display** in Linux Mint Cinnamon. It offers the values your monitor
can be controlled with over **DDC/CI**, as far as the monitor announces them:

| Group | Values |
| --- | --- |
| Picture | picture mode, contrast, sharpness, gamma, image scaling |
| Color | color preset, color temperature (unless the presets are temperatures), RGB gain, RGB black level, saturation, hue, six-axis saturation and hue |
| Monitor sound | volume, mute, microphone volume, treble, bass |
| Input and monitor menu | input source, language of the monitor menu, menu lock |

![Monitor tab in the display settings](docs/screenshot.png)

- Every monitor has its own values; with several monitors a selector appears at the top.
- Nothing is sent to the monitor before the tab is opened. The *Layout* and *Settings* tabs stay as they are.
- The mouse wheel scrolls the page and never changes a value by accident.
- Switching the input and locking the monitor menu ask for confirmation.

## What is left out on purpose

- **Brightness, dimming and power mode**: that is what
  [cinnamon-energy-extension](https://github.com/SoulInfernoDE/cinnamon-energy-extension) is for. Both packages are
  independent and can be installed side by side.
- **Factory resets and "save settings"**, manufacturer-specific codes (0xE0–0xFF) and information-only values.
  The write function refuses these codes (as well as brightness and power) even if the program asked for them.
- **Values the monitor answers but does not announce.** Many monitors reply to every request with made-up numbers.

## Requirements

- Linux Mint 22 with Cinnamon 6.x, **X11 session** (Wayland is not supported)
- a monitor with DDC/CI; built-in laptop displays usually have none
- `python3-xlib`, `python3-xapp`, `python3-gi` (installed automatically as package dependencies)

## Installation

Download the `.deb` from the [latest release](https://github.com/SoulInfernoDE/cinnamon-monitor-extension/releases/latest) and install it:

```bash
wget https://github.com/SoulInfernoDE/cinnamon-monitor-extension/releases/download/v0.1.3/cinnamon-monitor-extension_0.1.3_all.deb
sudo apt install ./cinnamon-monitor-extension_0.1.3_all.deb
```

Or build it yourself with `make deb` (the package ends up in `build/`). Close System Settings before opening it
again; if the tab reports missing access, log out and back in once.

The package

- diverts Cinnamon's `cs_display.py` with `dpkg-divert` and installs a small wrapper that loads the original
  module unchanged and only adds the new tab – Cinnamon updates keep working and cannot overwrite the wrapper.
  If anything goes wrong while adding the tab, the original module keeps working,
- installs a udev rule that gives the logged-in user access to the i2c buses of graphics adapters (DDC/CI)
  and loads the `i2c-dev` kernel module.

## Uninstallation

```bash
sudo apt remove cinnamon-monitor-extension
```

The original `cs_display.py` is restored automatically. Values set in the monitor stay there.

## Other programs talking to the monitor

Every transfer holds an `flock()` on the i2c device, as `ddcutil` can do, too. Every reply is checked completely
(sender, length, value code, checksum) and the request is repeated if it does not match.

The lock only helps against programs that use it, too. The brightness service of cinnamon-energy-extension 1.1.0 does
not yet. In normal use both get along; if both talk to the monitor without a pause, opening the tab can fail (press the
refresh button then) and the service can briefly report that the monitor does not respond.

## Development

```bash
make            # compile translations
make check      # run the tests against virtual monitors (needs xvfb)
make pot        # update po/cinnamon-monitor-extension.pot and merge it into the .po files
make deb        # build the package
make sync-energy ENERGY=../cinnamon-energy-extension   # pull fixes of the sister project
```

`src/cinnamon_monitor/energy_shared/` holds unmodified copies from cinnamon-energy-extension; `ORIGIN` records the
commit. Everything specific to this project builds on top of it.

The tab can be tried without installing anything:

```bash
cp -r /usr/share/cinnamon/cinnamon-settings /tmp/cs-test
cp src/cs_display.py /tmp/cs-test/modules/
CINNAMON_MONITOR_ORIGINAL_CS_DISPLAY=/usr/share/cinnamon/cinnamon-settings/modules/cs_display.py \
CINNAMON_MONITOR_LIBDIR=$PWD/src CINNAMON_MONITOR_LOCALE_DIR=$PWD/build/locale \
python3 /tmp/cs-test/cinnamon-settings.py display -t 2
```

Translations live in `po/`; English is the source and fallback language.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
