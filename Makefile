# Cinnamon Monitor Extension

NAME      := cinnamon-monitor-extension
VERSION   := 0.1.3
DESTDIR   ?=
PREFIX    ?= /usr
LIBDIR    := $(PREFIX)/lib/$(NAME)
LOCALEDIR := $(PREFIX)/share/locale
CS_MODULE := /usr/share/cinnamon/cinnamon-settings/modules/cs_display.py
DOMAIN    := $(NAME)
ENERGY    ?= ../cinnamon-energy-extension

LANGUAGES := $(basename $(notdir $(wildcard po/*.po)))
MO_FILES  := $(foreach l,$(LANGUAGES),build/locale/$(l)/LC_MESSAGES/$(DOMAIN).mo)

.PHONY: all pot install deb check sync-energy clean

all: $(MO_FILES)

build/locale/%/LC_MESSAGES/$(DOMAIN).mo: po/%.po
	mkdir -p $(dir $@)
	msgfmt -c -o $@ $<

pot:
	xgettext --language=Python --keyword=_ --keyword=N_ --from-code=UTF-8 \
		--package-name=$(NAME) --package-version=$(VERSION) \
		-o po/$(NAME).pot src/cinnamon_monitor/*.py
	sed -i 's/ <[^<>]*@[^<>]*>//' po/$(NAME).pot
	for po in po/*.po; do msgmerge --update --backup=none $$po po/$(NAME).pot; done

# Installs the files only. The divert of cs_display.py and the udev reload are
# done by the .deb maintainer scripts - use "make deb".
install: all
	install -d $(DESTDIR)$(LIBDIR)/cinnamon_monitor/energy_shared
	install -m 644 src/cinnamon_monitor/*.py $(DESTDIR)$(LIBDIR)/cinnamon_monitor/
	install -m 644 src/cinnamon_monitor/energy_shared/*.py src/cinnamon_monitor/energy_shared/ORIGIN \
		$(DESTDIR)$(LIBDIR)/cinnamon_monitor/energy_shared/
	install -D -m 644 src/cs_display.py $(DESTDIR)$(CS_MODULE)
	install -D -m 644 data/60-cinnamon-monitor-i2c.rules \
		$(DESTDIR)$(PREFIX)/lib/udev/rules.d/60-cinnamon-monitor-i2c.rules
	install -D -m 644 data/cinnamon-monitor-extension.conf \
		$(DESTDIR)$(PREFIX)/lib/modules-load.d/cinnamon-monitor-extension.conf
	for l in $(LANGUAGES); do \
		install -D -m 644 build/locale/$$l/LC_MESSAGES/$(DOMAIN).mo \
			$(DESTDIR)$(LOCALEDIR)/$$l/LC_MESSAGES/$(DOMAIN).mo; \
	done
	install -D -m 644 README.md $(DESTDIR)$(PREFIX)/share/doc/$(NAME)/README.md
	install -D -m 644 README.de.md $(DESTDIR)$(PREFIX)/share/doc/$(NAME)/README.de.md
	install -D -m 644 LICENSE $(DESTDIR)$(PREFIX)/share/doc/$(NAME)/copyright

deb: all
	./packaging/build-deb.sh $(VERSION)

check:
	cd tests && PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8 TESTS_NEED_DISPLAY=1 xvfb-run -a python3 -m unittest -v

# Pulls fixes of the sister project into src/cinnamon_monitor/energy_shared
sync-energy:
	install -m 644 $(ENERGY)/src/cinnamon_energy/ddc.py $(ENERGY)/src/cinnamon_energy/edid.py \
		src/cinnamon_monitor/energy_shared/
	sed -i "s/^commit: .*/commit: $$(git -C $(ENERGY) rev-parse HEAD)/" src/cinnamon_monitor/energy_shared/ORIGIN

clean:
	rm -rf build
