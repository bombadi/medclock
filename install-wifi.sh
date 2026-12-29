#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID == 0 ]]; then
    echo "Bitte als normaler MedClock-Benutzer starten."
    exit 1
fi
cd "$(dirname "$0")"
user="$(id -un)"
[[ "$user" =~ ^[a-zA-Z0-9_-]+$ ]]
/usr/bin/python3 -c 'import dbus'
systemctl is-active --quiet NetworkManager || { echo "NetworkManager ist nicht aktiv."; exit 1; }
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
for unit in medclock-wifi.socket medclock-wifi.service; do
    sed "s|@USER@|$user|g" "systemd/$unit" > "$tmp/$unit"
done
sudo install -d -m0755 /usr/local/libexec
sudo install -m0644 -o root -g root medclock_wifi_service.py /usr/local/libexec/.medclock-wifi-service.py.new
sudo sync -f /usr/local/libexec/.medclock-wifi-service.py.new
sudo mv -fT /usr/local/libexec/.medclock-wifi-service.py.new /usr/local/libexec/medclock-wifi-service.py
for unit in medclock-wifi.socket medclock-wifi.service; do
    sudo install -m0644 "$tmp/$unit" "/etc/systemd/system/.$unit.new"
    sudo sync -f "/etc/systemd/system/.$unit.new"
    sudo mv -fT "/etc/systemd/system/.$unit.new" "/etc/systemd/system/$unit"
done
sudo systemctl daemon-reload
# Reload code without altering the current NetworkManager connection.
sudo systemctl stop medclock-wifi.service medclock-wifi.socket
sudo systemctl enable --now medclock-wifi.socket
sudo systemctl restart medclock.service medclock-web.service
if systemctl is-active --quiet medclock-monitor.service; then
    sudo systemctl restart medclock-monitor.service
fi
sync
systemctl --no-pager status medclock-wifi.socket
