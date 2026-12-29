#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID == 0 ]] || ! sudo test -s /etc/medclock-monitor.env; then
    echo "Als normaler Pi-Benutzer ausführen. Zuerst /etc/medclock-monitor.env einrichten."
    exit 1
fi
# Root-owned credentials are read by systemd only.
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" systemd/medclock-monitor.service > "$tmp"
sudo install -m 0644 "$tmp" /etc/systemd/system/medclock-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now medclock-monitor.service
