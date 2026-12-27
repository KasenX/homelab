#!/usr/bin/env bash
# Replaces the script on a Shelly plug and starts it again. If it fails halfway, the plug's
# script stays stopped: run it again.
# Usage: shelly/upload.sh shelly/main.js 192.168.0.210
set -euo pipefail
file=$1 host=$2

rpc() {
  curl --silent --show-error --fail --max-time 10 --data "$2" "http://$host/rpc/$1"
  echo
}

rpc Script.Stop '{"id": 1}'
# The plug takes the code in small pieces. The first one replaces the old script.
jq --raw-input --slurp --compact-output \
  'range(0; length; 1024) as $i | {id: 1, code: .[$i:$i + 1024], append: ($i > 0)}' "$file" |
  while read -r chunk; do
    rpc Script.PutCode "$chunk"
  done
rpc Script.Start '{"id": 1}'
