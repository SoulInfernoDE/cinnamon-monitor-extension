<h1 align="center">Cinnamon Monitor Extension</h1>

<p align="center">
  <img src="docs/logo.svg" width="128" alt="Logo der Cinnamon Monitor Extension">
</p>

<p align="center">
  <a href="README.md">English</a>
</p>

Inoffiziell, nicht mit Linux Mint verbunden.

Ergänzt **Systemeinstellungen → Bildschirm** in Linux Mint Cinnamon um einen Reiter **Monitor**. Er bietet die Werte
an, mit denen sich der Monitor über **DDC/CI** steuern lässt, soweit der Monitor sie meldet:

| Gruppe | Werte |
| --- | --- |
| Bild | Bildmodus, Kontrast, Schärfe, Gamma, Bildskalierung |
| Farbe | Farbvoreinstellung, Farbtemperatur (sofern die Voreinstellungen keine Temperaturen sind), RGB-Verstärkung, RGB-Schwarzwert, Sättigung, Farbton, Sättigung und Farbton in sechs Achsen |
| Ton des Monitors | Lautstärke, Stummschalten, Mikrofonlautstärke, Höhen, Bässe |
| Eingang und Monitormenü | Eingangsquelle, Sprache des Monitormenüs, Menüsperre |

![Reiter Monitor in den Bildschirmeinstellungen](docs/screenshot.de.png)

- Jeder Monitor hat eigene Werte; bei mehreren Monitoren erscheint oben eine Auswahl.
- Vor dem Öffnen des Reiters wird nichts an den Monitor gesendet. *Ansicht* und *Einstellungen* bleiben, wie sie sind.
- Das Mausrad scrollt die Seite und verstellt nie versehentlich einen Wert.
- Vor dem Umschalten des Eingangs und dem Sperren des Monitormenüs wird nachgefragt.

## Was bewusst fehlt

- **Helligkeit, Abdunkeln und Energiemodus**: dafür gibt es die
  [cinnamon-energy-extension](https://github.com/SoulInfernoDE/cinnamon-energy-extension). Beide Pakete sind
  unabhängig und lassen sich nebeneinander installieren.
- **Werksreset und „Einstellungen speichern“**, herstellereigene Codes (0xE0–0xFF) und reine Anzeigewerte. Die
  Schreibfunktion verweigert diese Codes (ebenso Helligkeit und Energie) auch dann, wenn das Programm sie anfordert.
- **Werte, auf die der Monitor antwortet, die er aber nicht meldet.** Viele Monitore antworten auf jede Anfrage mit
  erfundenen Zahlen.

## Voraussetzungen

- Linux Mint 22 mit Cinnamon 6.x, **X11-Sitzung** (Wayland wird nicht unterstützt)
- ein Monitor mit DDC/CI; eingebaute Notebook-Bildschirme haben das in der Regel nicht
- `python3-xlib`, `python3-xapp`, `python3-gi` (werden als Paketabhängigkeiten mitinstalliert)

## Installation

Das `.deb` aus der [neuesten Version](https://github.com/SoulInfernoDE/cinnamon-monitor-extension/releases/latest) laden und installieren:

```bash
wget https://github.com/SoulInfernoDE/cinnamon-monitor-extension/releases/download/v0.1.3/cinnamon-monitor-extension_0.1.3_all.deb
sudo apt install ./cinnamon-monitor-extension_0.1.3_all.deb
```

Oder selbst mit `make deb` bauen (das Paket liegt danach in `build/`). Offene Systemeinstellungen vor dem nächsten
Öffnen schließen; meldet der Reiter fehlenden Zugriff, einmal ab- und wieder anmelden.

Das Paket

- leitet Cinnamons `cs_display.py` mit `dpkg-divert` um und installiert einen kleinen Wrapper, der das Originalmodul
  unverändert lädt und nur den neuen Reiter ergänzt – Cinnamon-Updates funktionieren weiter und können den Wrapper
  nicht überschreiben. Geht beim Ergänzen etwas schief, läuft das Originalmodul weiter,
- installiert eine udev-Regel, die dem angemeldeten Benutzer Zugriff auf die i2c-Busse der Grafikkarten gibt (DDC/CI),
  und lädt das Kernelmodul `i2c-dev`.

## Deinstallation

```bash
sudo apt remove cinnamon-monitor-extension
```

Die originale `cs_display.py` wird automatisch wiederhergestellt. Im Monitor gesetzte Werte bleiben dort.

## Andere Programme, die den Monitor ansprechen

Jede Übertragung hält einen `flock()` auf das i2c-Gerät, was auch `ddcutil` kann. Jede Antwort wird vollständig
geprüft (Absender, Länge, Wertcode, Prüfsumme) und die Anfrage wiederholt, wenn sie nicht passt.

Die Sperre hilft nur gegen Programme, die sie ebenfalls benutzen. Der Helligkeitsdienst der cinnamon-energy-extension
1.1.0 tut das noch nicht. Im Normalbetrieb vertragen sich beide; sprechen beide den Monitor pausenlos an, kann das
Öffnen des Reiters scheitern (dann neu einlesen) und der Dienst kurz melden, dass der Monitor nicht antwortet.

## Entwicklung

```bash
make            # Übersetzungen kompilieren
make check      # Tests gegen virtuelle Monitore ausführen (braucht xvfb)
make pot        # po/cinnamon-monitor-extension.pot aktualisieren und in die .po-Dateien übernehmen
make deb        # Paket bauen
make sync-energy ENERGY=../cinnamon-energy-extension   # Korrekturen des Schwesterprojekts übernehmen
```

`src/cinnamon_monitor/energy_shared/` enthält unveränderte Kopien aus der cinnamon-energy-extension; `ORIGIN` nennt den
Commit. Alles Projekteigene baut darauf auf.

Der Reiter lässt sich ohne Installation ausprobieren:

```bash
cp -r /usr/share/cinnamon/cinnamon-settings /tmp/cs-test
cp src/cs_display.py /tmp/cs-test/modules/
CINNAMON_MONITOR_ORIGINAL_CS_DISPLAY=/usr/share/cinnamon/cinnamon-settings/modules/cs_display.py \
CINNAMON_MONITOR_LIBDIR=$PWD/src CINNAMON_MONITOR_LOCALE_DIR=$PWD/build/locale \
python3 /tmp/cs-test/cinnamon-settings.py display -t 2
```

Übersetzungen liegen in `po/`; Englisch ist Ausgangs- und Rückfallsprache.

## Lizenz

GPL-3.0-or-later, siehe [LICENSE](LICENSE).
