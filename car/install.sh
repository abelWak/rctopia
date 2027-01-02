#!/usr/bin/env bash
# RCTopia car setup for Raspberry Pi OS (Bookworm or later). Run on the Pi from this folder:
#   bash install.sh
# Installs the car server and MediaMTX (camera video) and starts both now and on every boot.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="$(id -un)"

echo "== System packages"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip i2c-tools curl
sudo raspi-config nonint do_i2c 0 || true          # turn on I2C for the PCA9685 board

echo "== Python packages"
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q aiohttp pyserial adafruit-circuitpython-pca9685 adafruit-circuitpython-mpu6050

echo "== MediaMTX (camera video)"
case "$(uname -m)" in
  aarch64) ARCHES="arm64 arm64v8" ;;
  armv7l)  ARCHES="armv7" ;;
  armv6l)  ARCHES="armv6" ;;
  *) echo "Unsupported CPU $(uname -m)"; exit 1 ;;
esac
VER="${MEDIAMTX_VERSION:-$(curl -fsSI https://github.com/bluenviron/mediamtx/releases/latest | sed -n 's#^[Ll]ocation: .*/tag/\(v[0-9.]*\).*#\1#p' | tr -d '\r')}"
[ -n "$VER" ] || { echo "Could not find the MediaMTX version. Run again with MEDIAMTX_VERSION=v1.x.y"; exit 1; }
mkdir -p "$DIR/mediamtx"
ok=""
for A in $ARCHES; do
  if curl -fsSL "https://github.com/bluenviron/mediamtx/releases/download/$VER/mediamtx_${VER}_linux_${A}.tar.gz" -o /tmp/mediamtx.tgz; then ok=1; break; fi
done
[ -n "$ok" ] || { echo "Could not download MediaMTX $VER"; exit 1; }
tar -xzf /tmp/mediamtx.tgz -C "$DIR/mediamtx" mediamtx
echo "MediaMTX $VER installed"

echo "== Settings"
if [ ! -f "$DIR/config.json" ]; then
  CODE="$(tr -dc 'a-z0-9' </dev/urandom | head -c 8)"
  sed "s/\"change-me\"/\"$CODE\"/" "$DIR/config.example.json" > "$DIR/config.json"
  echo "Created config.json. Driver access code: $CODE"
fi

echo "== Services"
sudo tee /etc/systemd/system/rctopia-video.service >/dev/null <<UNIT
[Unit]
Description=RCTopia camera video (MediaMTX)
After=network-online.target
Wants=network-online.target
[Service]
User=$USER_NAME
WorkingDirectory=$DIR
ExecStart=$DIR/mediamtx/mediamtx $DIR/mediamtx.yml
Restart=always
RestartSec=2
[Install]
WantedBy=multi-user.target
UNIT
sudo tee /etc/systemd/system/rctopia-car.service >/dev/null <<UNIT
[Unit]
Description=RCTopia car control server
After=network-online.target
Wants=network-online.target
[Service]
User=$USER_NAME
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python $DIR/server.py
Restart=always
RestartSec=2
[Install]
WantedBy=multi-user.target
UNIT
sudo usermod -aG i2c,video,dialout "$USER_NAME" || true
sudo systemctl daemon-reload
sudo systemctl enable --now rctopia-video rctopia-car
sleep 2
systemctl --no-pager --lines=0 status rctopia-video rctopia-car | grep -E "●|Active:"
IP="$(hostname -I | awk '{print $1}')"
echo
echo "Done. On a phone or computer on the same network, open:  http://$IP:8000"
echo "Access code is in $DIR/config.json"
