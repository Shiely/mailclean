# mailclean

A safe, scriptable utility for cleaning out your Yahoo Mail inbox using IMAP.

## Features

- Preview and delete emails with powerful filters (by date, sender, subject, folder)
- Always defaults to **dry-run** mode for safety
- Batch operations with progress reporting and retries
- Discover top senders and potential newsletters
- Folder statistics and summaries
- Works with Yahoo's specific IMAP quirks

## Prerequisites

- Python 3.10+
- A Yahoo account with **Two-Step Verification enabled** (required for App Passwords)

## Quick Start

### 1. Generate a Yahoo App Password

Yahoo does **not** allow your regular password for IMAP access.

1. Go to your [Yahoo Account Security page](https://login.yahoo.com/account/security)
2. Make sure **Two-Step Verification** is turned **ON**
3. Find **Generate and manage app passwords** (or search for "app password")
4. Select **Other App** (or "Mail" / "Outlook Desktop")
5. Give it a name like "mailclean"
6. **Copy the 16-character password** it shows you — you won't see it again

Store it securely. You will use this instead of your regular password.

### 2. Install mailclean

We recommend a recent Python (3.10+ preferred). The system Python that comes with Xcode on macOS is old and puts scripts in a location that is usually **not on your PATH**.

**Recommended (easiest long term):**

```bash
# Option A: Use Homebrew Python (recommended)
brew install python

# Option B: Use uv (very fast, great for tools)
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then install:

```bash
cd /path/to/mailclean
python3 -m pip install -e .
# or with uv:
uv pip install -e .
```

If you see a warning like:

> WARNING: The script mailclean is installed in '/Users/you/Library/Python/3.9/bin' which is not on PATH.

...then the `mailclean` command won't work directly. Use the module form instead (see below).

### 3. Configure credentials

Copy the example and fill it in:

```bash
cp .env.example .env
```

Edit `.env` and set:

```env
YAHOO_EMAIL=you@yahoo.com
YAHOO_APP_PASSWORD=abcd efgh ijkl mnop
```

(Spaces or dashes are usually fine; the library normalizes them.)

**Alternative:** pass credentials via environment variables at runtime (no .env file needed).

### 4. Try it out (safe by default)

If `mailclean` command is not found, use one of these instead:

```bash
# Preferred when the global script isn't on PATH
python3 -m mailclean stats

# Alternative (also works)
python3 -m mailclean.cli stats
```

Full examples:

```bash
# See what folders you have and roughly how many emails
python3 -m mailclean stats

# Preview emails older than 1 year (dry-run by default)
python3 -m mailclean preview --older-than 365

# Preview emails from a specific sender (case-insensitive contains)
python3 -m mailclean preview --from "newsletter" --limit 30

# See top 20 senders by volume (great for finding bulk mail)
python3 -m mailclean top-senders --limit 20

# Actually delete (you will be asked to confirm) — after previewing!
python3 -m mailclean delete --older-than 730 --live --yes
```

**Pro tip:** Once you have credentials set up, start every session with `python3 -m mailclean stats`.

### Troubleshooting "command not found"

```bash
# This almost always works right after install
python3 -m mailclean stats

# Full path version (from the pip warning)
/Users/YOURNAME/Library/Python/3.9/bin/mailclean stats
```

To make the bare `mailclean` command work permanently, add the scripts directory to your PATH (add to `~/.zshrc`):

```bash
export PATH="$HOME/Library/Python/3.9/bin:$PATH"
```

Then restart your terminal or `source ~/.zshrc`.

**Better long-term fix:** Use Homebrew Python or `uv` so scripts go into a location that's already on PATH.

## Common Cleaning Tasks

| Task | Command |
|------|---------|
| Empty Spam folder | `mailclean delete --folder Spam --yes` |
| Delete very old mail | `mailclean delete --older-than 1095 --yes` (3 years) |
| Preview before deleting promotions | `mailclean preview --from "promo\|offer\|deal" --subject "unsubscribe" --dry-run` |
| Delete everything in a custom folder | `mailclean delete --folder "Bulk Mail" --yes` |
| Limit deletions to first N matches | `mailclean delete --older-than 180 --limit 5000 --yes` |

## Working with Large Mailboxes (10k–100k+ emails)

The tool is designed to work on real-sized inboxes, but some operations are more expensive than others.

### What scales well

- Narrow `--from` / `--to` searches (your family names, specific senders) — these are server-side IMAP searches and return small result sets quickly even across many years.
- Date-bounded searches (`--older-than`, `--newer-than`).
- The `count` command for quick sizing: `python3 -m mailclean count --from shiely ...`
- Batched deletes (the tool deletes in batches of 100 by default with progress).

### What is slower

- `--has-photo` without other filters: It must fetch attachment metadata for every candidate message. On a 10k+ inbox this can take minutes.
- Broad "ALL" searches on very large folders.

### Recommended strategies for tens of thousands of emails

1. **Use `count` first** to understand the size of each category.
   ```bash
   python3 -m mailclean count --from shiely --from bortz --from maier --from thomley
   python3 -m mailclean count --folder Sent --to shiely --to bortz ...
   python3 -m mailclean count --has-photo --max-scan 500
   ```

2. **Always combine `--has-photo`** with family filters or date ranges:
   ```bash
   python3 -m mailclean preview --from shiely --from bortz --from maier --from thomley --has-photo
   ```

3. **Use `--max-scan`** as a safety brake when experimenting:
   ```bash
   python3 -m mailclean preview --has-photo --max-scan 1000
   ```

4. **Process by time buckets** instead of the whole history at once:
   ```bash
   # Oldest first
   python3 -m mailclean delete --older-than 2000 --limit 3000 --live --yes
   # Then next bucket, etc.
   ```

5. **Work folder by folder** (`INBOX`, `Sent`, `Archive`, `Bulk Mail`, etc.).

6. **For keepers (family + photos)**: Use the preview/count commands above to audit. Then delete the non-keepers using other rules (old promos, big senders you don't care about, etc.) rather than trying to delete "everything except X" in one shot.

7. Start with `--limit` when testing new combinations.

If you run into timeouts or slowness, narrow the search further or run the tool in smaller date ranges.

## Command Reference

```bash
mailclean --help
mailclean stats
mailclean list-folders
mailclean count [OPTIONS]          # Fast counting, great for large mailboxes
mailclean top-senders [OPTIONS]
mailclean archive [OPTIONS]        # Download/save .eml files locally (for keepers)
mailclean generate-waste [OPTIONS] # Build aggressive waste list from top-senders (low babysitting)
mailclean preview [OPTIONS]
mailclean delete [OPTIONS]
```

New useful options for scale: `--max-scan`, `--limit`, repeatable `--from`/`--to`, `--has-photo` (use carefully).

See the "Large Mailboxes" section above for strategy.

## Recommended Cleanup Heuristic (Family + Waste Business + Personal Domains)

This is a safe, high-volume workflow for large inboxes. It also works if you want to keep **all** emails from personal domains (e.g. @gmail.com, @yahoo.com, @aol.com, etc.) in addition to family/friends.

### 1. Archive (download + store locally) family/friend + personal domain emails first

Create a file `keepers.txt` with your family/friend patterns **plus** any domains you want to keep entirely (e.g. personal accounts from yahoo/gmail/aol):

```
# Patterns that target the actual email address (not display name)
shiely@
@shiely
jpshiely
shiely76
@gmail.com
@yahoo.com
@aol.com
# Add any other family patterns you know.
# "jpshiely" will catch jpshiely@yahoo.com, jpshiely@anything
# "shiely76" will catch shiely76@gmail.com etc.
# "shiely@" catches most *shiely@* addresses
```

Then archive **everything** matching (from + to for responses, plus personal domains). Do this **before** any deletes.

```bash
# Archive family/friends + personal domains (from them)
python3 -m mailclean archive --from-file keepers.txt --dir ./archive/keepers/

# Archive responses *to* them (use same file for to patterns)
python3 -m mailclean archive --to-file keepers.txt --dir ./archive/responses/

# Optionally also archive photos you want to keep (even from business)
python3 -m mailclean archive --has-photo --dir ./archive/photos/ --max-scan 5000
```

Files are saved as `.eml` (standard email format) with decent names. You can open them in any mail client.

### 2. Build waste list (aggressive version - minimal babysitting)

Use the built-in `generate-waste` command. It automatically protects everything matching your `keepers.txt` (family addresses, personal domains, your shiely patterns, etc.) plus an optional extra protect file for airlines/travel.

```bash
# Get a large set of candidates (higher = more aggressive)
python3 -m mailclean top-senders --limit 200 --plain > candidates.txt

# Generate the waste list (very little manual work)
python3 -m mailclean generate-waste candidates.txt \
  --extra-protect examples/protected.example.txt \
  --output waste-business.txt
```

Copy `examples/protected.example.txt` and add anything else you want to spare.

Quick sanity check on a sample:

```bash
python3 -m mailclean preview --from-file waste-business.txt --limit 15
```

If it looks good (pure business junk), nuke it:

```bash
python3 -m mailclean delete --from-file waste-business.txt --live --yes
```

The delete runs per-sender with retries and rate limiting, so you can mostly walk away. Interrupt anytime and just remove finished senders from the file if you need to resume.

### 3. Preview the waste list

```bash
python3 -m mailclean preview --from-file waste-business.txt --limit 30
```

(Or use `count` first.)

### 4. Delete the entire waste list (regardless of age)

```bash
python3 -m mailclean delete --from-file waste-business.txt --live --yes
```

The tool will process sender-by-sender (good for Yahoo limits), delete **all** matching emails from the business waste list only, show per-sender progress, and continue on errors. 

Emails from your keepers.txt domains (gmail.com, yahoo.com, etc.) and family names will **not** be in the waste list, so they are left alone.

You can interrupt and resume by removing finished senders from the file.

### Tips for this workflow
- Always archive keepers **first**.
- Curate the waste list carefully — the delete step has no age safety net.
- Use `--batch-size 50` if Yahoo complains.
- Run in tmux/screen so it can run for hours.
- After big deletes, check Trash folder too if you want it emptied.

This gives you local copies of keepers + clean removal of the business noise.

## Command Reference

### Filter Options (used by preview / delete)

- `--folder TEXT`        Folder to operate on (default: INBOX). Use `list-folders` to see names.
- `--older-than DAYS`    Emails older than this many days
- `--newer-than DAYS`    Emails newer than this many days (rarely useful for cleaning)
- `--from TEXT`          Sender address contains this (case-insensitive)
- `--subject TEXT`       Subject contains this (case-insensitive)
- `--limit INT`          Max number of messages to consider
- `--dry-run / --live`   Dry-run is default and safe. Use `--live` + `--yes` to actually delete.

`delete` always requires `--yes` (or interactive confirmation) in addition to `--live` to reduce accidents.

## Safety Notes

- **Never** run delete commands without first previewing.
- Yahoo IMAP can be slow on very large folders. Use `--limit` when experimenting.
- Deleted emails go to Trash. You can still recover them for a while.
- The tool deletes in batches and includes basic retry logic.
- This tool only uses IMAP. It never sends email.

## Development

```bash
# Install with dev deps
pip install -e ".[dev]"

# Run the CLI directly during dev
python -m mailclean.cli stats
```

## Roadmap Ideas

- Support for saved cleaning "rules" (JSON config)
- Move to folder instead of delete (archive)
- macOS Keychain integration for credentials
- Parallel folder scanning
- Better handling of very large mailboxes (pagination)

## Acknowledgments

Built on top of the excellent [imap-tools](https://github.com/ikvk/imap_tools) library.

Contributions and ideas welcome!

**Use at your own risk.** Always preview first.
