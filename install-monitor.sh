#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID == 0 ]] || ! sudo test -s /etc/medclock-monitor.env; then
    echo "Als normaler Pi-Benutzer ausführen. Zuerst /etc/medclock-monitor.env einrichten."
    exit 1
fi
# Root-owned credentials are read by systemd only.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
for unit in medclock-monitor.service medclock-backup.service; do
    sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" "systemd/$unit" > "$tmp/$unit"
    sudo install -m 0644 "$tmp/$unit" "/etc/systemd/system/.$unit.new"
    sudo sync -f "/etc/systemd/system/.$unit.new"
    sudo mv -fT "/etc/systemd/system/.$unit.new" "/etc/systemd/system/$unit"
done
sudo systemctl daemon-reload
sudo systemctl enable medclock-monitor.service medclock-backup.service
sudo systemctl restart medclock-monitor.service medclock-backup.service
sync
