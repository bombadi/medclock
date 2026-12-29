#!/usr/bin/env bash
# Run as the regular MedClock user. sudo is used only to install service files.
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
    echo "Bitte als normaler Benutzer ohne sudo starten: bash install-systemd.sh" >&2
    exit 1
fi

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
user="$(id -un)"
home="$(getent passwd "$user" | cut -d: -f6)"
# Template replacement and systemd parameter expansion must not introduce syntax.
if [[ ! "$user" =~ ^[a-zA-Z0-9_-]+$ || ! "$repo" =~ ^/[a-zA-Z0-9_./-]+$ || ! "$home" =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
    echo "Benutzer und Pfade dürfen keine Leer- oder Sonderzeichen enthalten." >&2
    exit 1
fi
if [[ "$HOME" != "$home" ]]; then
    echo "HOME stimmt nicht mit dem Benutzerprofil überein." >&2
    exit 1
fi

/usr/bin/python3 -c 'import pygame, evdev, gpiozero, flask, waitress'
for group in video input gpio audio; do
    if ! id -nG | tr ' ' '\n' | grep -qx "$group"; then
        echo "Gruppe $group fehlt. Bitte README (Gruppen und erneutes Login) beachten." >&2
        exit 1
    fi
done

tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
for unit in medclock.service medclock-web.service; do
    sed -e "s|@USER@|$user|g" -e "s|@REPO@|$repo|g" -e "s|@HOME@|$home|g" \
        "$repo/systemd/$unit" > "$tmp/$unit"
done
systemd-analyze verify "$tmp/medclock.service" "$tmp/medclock-web.service"

sudo install -m 0644 "$tmp/medclock.service" /etc/systemd/system/medclock.service
sudo install -m 0644 "$tmp/medclock-web.service" /etc/systemd/system/medclock-web.service

if [[ ! -c /dev/watchdog0 ]]; then
    sudo modprobe bcm2835_wdt || true
fi
if [[ -c /dev/watchdog0 ]] && ! systemctl is-active --quiet watchdog.service; then
    sudo install -d -m 0755 /etc/systemd/system.conf.d
    sudo install -m 0644 "$repo/systemd/90-medclock-watchdog.conf" /etc/systemd/system.conf.d/90-medclock-watchdog.conf
    echo "Hardware-Watchdog für den nächsten Neustart konfiguriert."
else
    echo "WARNUNG: Hardware-Watchdog nicht automatisch aktiviert (Gerät fehlt oder separater Watchdog-Dienst aktiv)." >&2
fi

sudo systemctl daemon-reload
sudo systemctl enable medclock.service medclock-web.service
# Restart also applies new units on an update; never delete or move user data.
sudo systemctl restart medclock.service medclock-web.service
echo "MedClock-Dienste installiert. Hardware-Watchdog nach Neustart prüfen."
systemctl --no-pager status medclock.service medclock-web.service
