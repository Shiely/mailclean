#!/bin/zsh
# Loop over time to build comprehensive waste senders list for large inboxes (200k+)
# Run with: zsh examples/loop_time_waste.sh
# It will create/update waste-business-time.txt with unique business candidates
# across date windows, filtered by keepers.

set -e

KEEPERS="keepers.txt"
PROTECTED="examples/protected.example.txt"
OUTPUT="waste-business-time.txt"
# Finer-grained windows for 10x larger iterations (more unique high-volume senders per full run).
# Adjust to cover full history; each small slice stays under Yahoo's ~10k visible UID limit.
WINDOWS=(30 60 90 120 180 240 365 500 730 1000 1500 2000)  # ~12 windows for deeper coverage

echo "Building time-scaled waste list for ~200k scale..."
echo "Protecting from: $KEEPERS + $PROTECTED"

# Load patterns
patterns=()
while read -r p; do
  [[ $p == \#* || -z $p ]] && continue
  patterns+=("${p:l}")  # lower
done < <(cat "$KEEPERS" "$PROTECTED" 2>/dev/null)

is_protected() {
  local s=${1:l}
  for p in $patterns; do
    [[ $s == *$p* ]] && return 0
  done
  return 1
}

all=()
for days in $WINDOWS; do
  cutoff=$(date -v-${days}d +%Y-%m-%d 2>/dev/null || date -d "$days days ago" +%Y-%m-%d)
  echo "\n=== Window: older than $cutoff (~${days}d) ==="
  python3 -c '
import os, sys, time
from datetime import datetime
from dotenv import load_dotenv
from imap_tools import MailBox, AND
from collections import Counter
load_dotenv()
email = os.getenv("YAHOO_EMAIL")
pw = os.getenv("YAHOO_APP_PASSWORD")
cutoff = sys.argv[1]
print(f"Fetching UIDs before {cutoff}...")
with MailBox("imap.mail.yahoo.com").login(email, pw) as mb:
  mb.folder.set("INBOX")
  try:
    uids = mb.uids(AND(date_lt=cutoff))
    print(f"  {len(uids)} UIDs")
    uids = uids[:10000]  # 10x larger cap per slice for bigger iterations
    senders = Counter()
    for i in range(0, len(uids), 200):
      batch = uids[i:i+200]
      try:
        for msg in mb.fetch(AND(uid=batch), headers_only=True, bulk=True):
          s = (msg.from_ or "").strip().lower()
          if s: senders[s] += 1
      except:
        time.sleep(2)
      time.sleep(0.2)
    for s, c in senders.most_common(200):  # 4x more per window
      print(f"SENDER|{s}|{c}")
  except Exception as e:
    print(f"ERR|{e}")
' "$cutoff" | while read line; do
    if [[ $line == SENDER\|* ]]; then
      s=${line#SENDER|}
      s=${s%%|*}
      if ! is_protected "$s"; then
        if [[ ! " ${all[@]} " =~ " ${s} " ]]; then
          all+=("$s")
          echo "  + $s"
        fi
      fi
    elif [[ $line == ERR\|* ]]; then
      echo "  Window error, skipping"
    fi
  done
done

# Write unique
printf "%s\n" "${all[@]}" | sort > "$OUTPUT"
echo "\n=== Done: $(wc -l < "$OUTPUT") unique waste candidates over time saved to $OUTPUT ==="
echo "This run targets 10x larger iterations (~1000+ senders possible with more windows)."
echo "Review: python3 -m mailclean preview --from-file $OUTPUT --limit 20"
echo "Delete: python3 -m mailclean delete --from-file $OUTPUT --live --yes"
