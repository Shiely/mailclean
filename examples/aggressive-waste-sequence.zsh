#!/usr/bin/env zsh
#
# Aggressive waste-business filter sequence for mailclean
# 
# Usage:
#   1. Make sure you have keepers.txt set up (see keepers.example.txt)
#   2. Copy this file or just paste the whole block below into your terminal
#   3. Review the preview output carefully
#   4. Only run the final delete if it looks safe
#
# This automates:
# - Getting a large list of top senders
# - Filtering to aggressive waste (excluding your keepers + airlines/travel)
# - One quick preview sample
# - The delete command you can then run

set -e

echo "=== mailclean Aggressive Waste Filter ==="
echo ""

# Step 1: Get a big list of busy senders
echo "Step 1: Fetching top 200 senders (this can take a while on large folders)..."
python3 -m mailclean top-senders --limit 200 --plain > /tmp/candidates.txt
echo "Found $(wc -l < /tmp/candidates.txt) candidate senders"

# Step 2: Generate the aggressive waste list
echo ""
echo "Step 2: Generating aggressive waste-business.txt..."
python3 -m mailclean generate-waste /tmp/candidates.txt \
  --keepers keepers.txt \
  --extra-protect examples/protected.example.txt \
  --output waste-business.txt

echo "Created waste-business.txt with $(wc -l < waste-business.txt) senders"

# Step 3: Quick preview sample
echo ""
echo "Step 3: Previewing first 15 senders from the waste list..."
echo "(Review this output — these are the kinds of things that will be deleted)"
python3 -m mailclean preview --from-file waste-business.txt --limit 15

echo ""
echo "=== NEXT STEPS ==="
echo ""
echo "If the preview looks like pure business junk you want to eradicate:"
echo ""
echo "    python3 -m mailclean delete --from-file waste-business.txt --live --yes"
echo ""
echo "The delete runs sender-by-sender with rate limiting and will continue on errors."
echo "You can interrupt (Ctrl-C) and re-run later — just edit waste-business.txt to remove already-processed senders."
echo ""
echo "Otherwise, edit waste-business.txt manually, then run the delete command above."
echo ""
echo "Done with generation. waste-business.txt is ready."
