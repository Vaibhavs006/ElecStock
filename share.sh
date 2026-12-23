#!/bin/bash
# Share a demo of ElecStock on a real https link, for as long as this window stays open.
#   ./share.sh        Stop with Ctrl+C: the link stops working at once.
# Visitors get a separate demo copy with sample data. Your own data is never shared.
cd "$(dirname "$0")" || exit 1
export PORT="${PORT:-5060}"
command -v mysql >/dev/null || export MYSQL_CLIENT=/opt/homebrew/opt/mysql/bin/mysql
if ! command -v cloudflared >/dev/null; then
  echo "This needs Cloudflare's tunnel program. Install it once with:  brew install cloudflared"; exit 1
fi
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null; then
  echo "Port $PORT is busy. Is another share.sh still running?"; exit 1
fi
work=$(mktemp -d); app=""; tunnel=""
trap 'kill $app $tunnel 2>/dev/null; rm -rf "$work"; echo; echo "Stopped. The link no longer works."' EXIT
trap 'exit 0' INT TERM

echo "Preparing a fresh demo copy..."
.venv/bin/python serve_demo.py >"$work/app.log" 2>&1 & app=$!
for _ in $(seq 60); do curl -sf -o /dev/null "http://127.0.0.1:$PORT/login" && break; kill -0 $app 2>/dev/null || break; sleep 0.5; done
if ! curl -sf -o /dev/null "http://127.0.0.1:$PORT/login"; then echo "The demo could not start:"; tail -5 "$work/app.log"; exit 1; fi

echo "Getting a public link..."
link=""
for try in 1 2 3; do
  cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" >"$work/tunnel.log" 2>&1 & tunnel=$!
  url=""
  for _ in $(seq 60); do
    url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$work/tunnel.log" | head -1); [ -n "$url" ] && break
    kill -0 $tunnel 2>/dev/null || break; sleep 0.5
  done
  # Ask Cloudflare over https whether the address exists yet. Looking it up the normal way too early
  # makes many internet providers remember "not found" for 10 minutes.
  if [ -n "$url" ]; then
    for _ in $(seq 20); do
      if curl -s -m 5 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=${url#https://}&type=A" | grep -q '"data":"[0-9]'; then link=$url; break; fi
      sleep 1.5
    done
  fi
  [ -n "$link" ] && break
  echo "That one didn't work, asking for another..."
  kill $tunnel 2>/dev/null; wait $tunnel 2>/dev/null
done
if [ -z "$link" ]; then echo "No link was given. Check your internet connection, then try again."; tail -5 "$work/tunnel.log"; exit 1; fi

echo
echo "  Your link:   $link"
echo
awk '/^LOGIN/ {printf "  %-8s %s\n", $2, $3}' "$work/app.log"
echo
echo "Keep this window open and the laptop awake. Press Ctrl+C to stop sharing."
if command -v caffeinate >/dev/null; then caffeinate -i -w $tunnel & fi
wait $tunnel
