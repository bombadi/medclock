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
for unit in medclock-rtc.service medclock-rtc-refresh.service medclock-rtc-refresh.timer medclock.service medclock-web.service; do
    sed -e "s|@USER@|$user|g" -e "s|@REPO@|$repo|g" -e "s|@HOME@|$home|g" \
        "$repo/systemd/$unit" > "$tmp/$unit"
done
systemd-analyze verify "$tmp/"*.service "$tmp/"*.timer

# Install the standalone helper to a root-owned path, never execute user-repo
# Python as root at boot. Stage and fsync before replacing.
sudo install -d -m 0755 /usr/local/libexec
sudo install -m 0644 -o root -g root "$repo/medclock_rtc.py" /usr/local/libexec/.medclock-rtc.py.new
sudo sync -f /usr/local/libexec/.medclock-rtc.py.new
sudo mv -fT /usr/local/libexec/.medclock-rtc.py.new /usr/local/libexec/medclock-rtc.py

# Do not modify PID 1's hardware watchdog configuration during setup.
# Stage, flush and atomically replace each unit so a reset cannot leave
# a truncated unit file (systemd treats empty units as masked).
echo "Installiere systemd-Dienste ..."
for unit in medclock-rtc.service medclock-rtc-refresh.service medclock-rtc-refresh.timer medclock.service medclock-web.service; do
    staged="/etc/systemd/system/.$unit.medclock-new"
    sudo install -m 0644 "$tmp/$unit" "$staged"
    sudo sync -f "$staged"
    sudo mv -fT -- "$staged" "/etc/systemd/system/$unit"
done
sync
echo "Systemd-Konfiguration wird neu geladen (Hardware-Watchdog unverändert) ..."
sudo systemctl daemon-reload
sudo systemctl enable medclock.service medclock-web.service medclock-rtc-refresh.timer
sudo systemctl start medclock-rtc-refresh.timer
# Restart also applies new units on an update; never delete or move user data.
sudo systemctl restart medclock.service medclock-web.service
sync
echo "MedClock-Dienste installiert. Software-Watchdogs aktiv; Hardware-Watchdog separat prüfen."
systemctl --no-pager status medclock.service medclock-web.service
