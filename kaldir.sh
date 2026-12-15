#!/bin/bash
# Zamanlanmış görevi tamamen kaldırır.
LABEL="com.radar-etkinlik.mail"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
rm -rf "$HOME/Library/Application Support/radar-etkinlik"
echo "Kaldırıldı."
