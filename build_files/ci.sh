#!/bin/bash
# Tests and builds the macOS or Linux version. Run by .github/workflows/build.yml.
# usage: ci.sh setup|test|windows|build|start
set -eo pipefail
cd "$(dirname "$0")/.."
linux() { [ "$(uname)" = Linux ]; }

setup() {
  if linux; then
    sudo apt-get update -q
    sudo apt-get install -qy libgtk-3-0 libsdl2-2.0-0 libnotify4 libnotify-bin xvfb dbus-x11 at-spi2-core \
      openbox python3-gi gir1.2-atspi-2.0 speech-dispatcher > /dev/null
    pip install -q -f https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-22.04 wxPython==4.2.5
  fi
  if [ "$(uname -sm)" = "Darwin x86_64" ]; then
    # There is no ready-made cryptography for Intel Macs. Build it with OpenSSL inside:
    # otherwise the finished program would load the older OpenSSL that comes with Python.
    OPENSSL_STATIC=1 OPENSSL_DIR="$(brew --prefix openssl@3)" \
      pip install -q --no-cache-dir "$(grep '^cryptography==' requirements.txt | tr -d '\r')"
    rust=$(python -c "import cryptography.hazmat.bindings._rust as r; print(r.__file__)")
    if otool -L "$rust" | grep -E "libssl|libcrypto"; then echo "OpenSSL is not inside cryptography"; exit 1; fi
  fi
  pip install -q -r requirements.txt
  python build_files/get_rclone.py
}

test() {
  mkdir -p logs
  (bash tests/run.sh python "$PWD/logs" & bash tests/run_client.sh python "$PWD/logs" &
   (cd tests; python -m unittest test_updates > ../logs/upd.txt 2>&1; echo "upd exit $?") & wait) | tee logs/summary.log
  if grep -v "exit 0" logs/summary.log; then tail -n 40 logs/*.txt; exit 1; fi
}

windows() {  # the real windows on the screen; on Linux also read as Orca does
  if linux; then
    xvfb-run -a -s "-screen 0 1280x900x24" dbus-run-session -- bash build_files/ci.sh look
  else
    python tests/gui_smoke.py
  fi
}

look() {
  export GTK_MODULES=gail:atk-bridge NO_AT_BRIDGE=0
  gsettings set org.gnome.desktop.interface toolkit-accessibility true || true
  openbox & sleep 1
  SMOKE_WAIT=6 python tests/gui_smoke.py look & smoke=$!
  seen=0; /usr/bin/python3 tests/a11y_linux.py 25 || seen=$?
  worked=0; wait $smoke || worked=$?
  echo "windows: $worked, names: $seen"; [ $worked = 0 ] && [ $seen = 0 ]
}

build() {
  if linux; then xvfb-run -a python build_files/build_unix.py; else python build_files/build_unix.py; fi
}

start() {  # install what was built, and see that it starts and leaves nothing behind
  if linux; then
    sudo apt-get install -qy ./output/AccessibleFTP-Linux.deb > /dev/null
    xvfb-run -a /opt/accessible-ftp/accessible-ftp --client --data-dir "$PWD/d" > run.log 2>&1 &
  else
    mkdir unpacked; ditto -x -k output/AccessibleFTP-Mac-*.zip unpacked
    "unpacked/Accessible FTP Server.app/Contents/MacOS/AccessibleFTP" --client --data-dir "$PWD/d" > run.log 2>&1 &
  fi
  ok=0
  for _ in $(seq 30); do sleep 1; if pgrep -f "rclone rcd" > /dev/null; then ok=1; break; fi; done
  sleep 3; cat run.log; ls -l d d/client || true
  pgrep -fl "[Aa]ccessible-?FTP|rclone rcd" || true
  [ $ok = 1 ] || { echo "the program did not start"; exit 1; }
  pkill -9 -f -- "--client --data-dir" || true
  sleep 3
  if pgrep -f "rclone rcd"; then echo "the transfer engine stayed behind"; exit 1; fi
  echo "started, and left nothing behind"
}
"$1"
