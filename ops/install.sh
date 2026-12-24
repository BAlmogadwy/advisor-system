#!/bin/sh
# Install or update the caretaker on the server, from the folder this file is in:
#     sudo sh install.sh [address for the messages]
# The address is needed once; an update keeps it. Whenever an address is given, a first message
# goes there. The first time, a backup is made at once.
# The looks, and so the messages, start when the owner's computer has fetched a backup:
# run fetch_backups.py there, then this file once more.
set -eu
cd "$(dirname "$0")"
SETTINGS=/etc/advisor-caretaker.env
NIGHTLY=/home/ubuntu/ovh-migration/private/nightly
if [ "$#" -gt 0 ]; then
  (umask 077 && printf 'CARETAKER_MAIL_TO=%s\n' "$1" > "$SETTINGS")
fi
[ -s "$SETTINGS" ] || { echo "ABORT: say the address for the messages: sudo sh install.sh <address>"; exit 1; }
install -D -m 644 caretaker.py /opt/advisor-caretaker/caretaker.py
for unit in advisor-backup.service advisor-backup.timer advisor-watch.service advisor-watch.timer; do
  install -m 644 "$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
if [ "$#" -gt 0 ]; then
  systemd-run --quiet --wait --collect --pipe --uid=ubuntu -p "EnvironmentFile=$SETTINGS" \
    /usr/bin/python3 /opt/advisor-caretaker/caretaker.py message \
    "From now on a message comes to this address when something is wrong with the website."
  echo "A first message has left. Has it arrived?"
fi
systemctl enable --quiet --now advisor-backup.timer
ls "$NIGHTLY"/advisor-*.json > /dev/null 2>&1 || systemctl start advisor-backup.service
if [ -e "$NIGHTLY/copied.json" ]; then
  systemctl enable --quiet --now advisor-watch.timer
else
  echo "NEXT: run fetch_backups.py on the owner's computer, then this file again: it starts the looks."
fi
systemctl list-timers 'advisor-*' --no-pager
