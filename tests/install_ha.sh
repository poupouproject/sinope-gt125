#!/bin/sh
# Installe la version de Home Assistant à tester par-dessus celle que fixe le plugin,
# avec les bibliothèques dans les versions qu'elle demande.
# Usage : tests/install_ha.sh homeassistant==2026.12.4 [options de pip]
set -eu
cd "$(dirname "$0")/.."
PIP=${PIP:-python -m pip install}
$PIP -r tests/requirements.txt
$PIP "$@"
CONSTRAINTS=$(python -c 'import homeassistant, pathlib; print(pathlib.Path(homeassistant.__file__).parent / "package_constraints.txt")')
$PIP "$@" -c "$CONSTRAINTS" \
  aiodhcpwatcher aiodiscover aiousbwatcher async-upnp-client bleak bleak-retry-connector \
  bluetooth-adapters bluetooth-auto-recovery bluetooth-data-tools cached-ipaddress \
  dbus-fast fnv-hash-fast habluetooth ifaddr psutil-home-assistant serialx SQLAlchemy zeroconf
