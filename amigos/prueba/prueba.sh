#!/bin/bash
set -x
OUT=$1
adb install -r amigos/MiCartera.apk
adb shell am start -n cl.micartera.app/.MainActivity
sleep 25
adb exec-out screencap -p > $OUT/emulador_arranque.png
SOCK=$(adb shell cat /proc/net/unix | grep -o 'webview_devtools_remote_[0-9]*' | head -1)
echo "socket: $SOCK"
adb forward tcp:9222 localabstract:$SOCK
curl -s http://127.0.0.1:9222/json
node amigos/prueba/prueba.js $OUT || true
adb logcat -d | grep -i -E "Capacitor|chromium|Console" | tail -80 > $OUT/logcat.txt
