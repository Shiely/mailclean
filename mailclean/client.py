"""Core IMAP client for Yahoo Mail using imap-tools."""

from __future__ import annotations

import os
import re
import socket
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator, List, Optional

from dotenv import load_dotenv
from imap_tools import AND, MailBox, MailMessage, OR
from imap_tools.errors import MailboxLoginError
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

IMAP_SERVER = "imap.mail.yahoo.com"

console = Console()


@dataclass
class EmailCriteria:
    """Search criteria for filtering emails."""

    folder: str = "INBOX"
    older_than_days: Optional[int] = None
    newer_than_days: Optional[int] = None
    from_contains: List[str] = field(default_factory=list)
    to_contains: List[str] = field(default_factory=list)
    subject_contains: Optional[str] = None
    has_photo: bool = False
    limit: Optional[int] = None
    max_scan: Optional[int] = None  # Safety cap for expensive operations like has-photo

    def to_and_query(self) -> AND:
        """Convert criteria to imap_tools query (supports OR for multiple from/to)."""
        conditions = []

        if self.from_contains:
            conditions.append(OR(from_=self.from_contains))

        if self.to_contains:
            conditions.append(OR(to=self.to_contains))

        if self.older_than_days is not None:
            cutoff = date.today() - timedelta(days=self.older_than_days)
            conditions.append(AND(date_lt=cutoff))

        if self.newer_than_days is not None:
            cutoff = date.today() - timedelta(days=self.newer_than_days)
            conditions.append(AND(date_gte=cutoff))

        if self.subject_contains:
            conditions.append(AND(subject=self.subject_contains))

        if not conditions:
            return AND(all=True)

        if len(conditions) == 1:
            return conditions[0]
        return AND(*conditions)


@dataclass
class MessageSummary:
    """Lightweight summary of a message for preview/reporting."""

    uid: str
    from_: str
    subject: str
    date: datetime
    size: int = 0


class YahooMailClient:
    """High-level client for cleaning Yahoo Mail."""

    def __init__(self, email: str, app_password: str, timeout: int = 120, quiet: bool = False):
        self.email = email
        self.app_password = app_password
        self.timeout = timeout
        self.quiet = quiet
        self._mailbox: Optional[MailBox] = None
        socket.setdefaulttimeout(timeout)

    def connect(self) -> None:
        """Connect (or reconnect) to Yahoo IMAP."""
        if self._mailbox is not None:
            try:
                self._mailbox.logout()
            except Exception:
                pass

        def _connect():
            return MailBox(IMAP_SERVER).login(self.email, self.app_password)

        try:
            self._mailbox = self._retry(_connect, operation_name="connect")
        except MailboxLoginError as e:
            raise RuntimeError(
                f"Login failed for {self.email}.\n\n"
                "This is almost always because you used your regular Yahoo password instead of an App Password.\n"
                "→ Go to Yahoo Account Security and generate a new 16-character App Password.\n"
                "→ Make sure Two-Step Verification is enabled.\n\n"
                f"Original error: {e}"
            ) from e
        except Exception as e:
            raise RuntimeError(f"Failed to connect to Yahoo Mail: {e}") from e

        if not getattr(self, "quiet", False):
            console.print(f"[dim]Using account: {self.email}[/dim]")
            console.print(f"[green]✓[/green] Connected to {self.email}")

    def disconnect(self) -> None:
        if self._mailbox is not None:
            try:
                self._mailbox.logout()
            except Exception:
                pass
            self._mailbox = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()

    def _retry(self, func, max_retries: int = 3, delay: float = 4.0, operation_name: str = "operation"):
        """Simple exponential backoff retry for flaky IMAP ops."""
        last_exc = None
        for attempt in range(1, max_retries + 1):
            try:
                return func()
            except (socket.timeout, TimeoutError, OSError) as e:
                last_exc = e
                if attempt < max_retries:
                    wait = delay * (2 ** (attempt - 1))
                    console.print(
                        f"[yellow]⚠[/yellow] {operation_name} timed out (attempt {attempt}/{max_retries}). "
                        f"Retrying in {wait:.0f}s..."
                    )
                    time.sleep(wait)
                else:
                    raise
            except Exception:
                # Non-transient errors: re-raise immediately
                raise
        if last_exc:
            raise last_exc

    @property
    def mailbox(self) -> MailBox:
        if self._mailbox is None:
            raise RuntimeError("Not connected. Call connect() or use context manager.")
        return self._mailbox

    def list_folders(self) -> list[str]:
        """Return list of folder names."""
        # imap_tools folders() returns FolderInfo objects
        return [f.name for f in self._retry(self.mailbox.folder.list, operation_name="list folders")]

    def get_folder_stats(self, folder: Optional[str] = None) -> dict[str, int]:
        """Return email counts per folder (or for a single folder)."""
        folders = [folder] if folder else self.list_folders()
        stats = {}
        for f in folders:
            try:
                self.mailbox.folder.set(f)
                # Use uids() which is fast for counting without full fetch
                uids = self._retry(lambda: self.mailbox.uids(AND(all=True)), operation_name=f"count {f}")
                stats[f] = len(uids)
            except Exception as e:
                console.print(f"[yellow]⚠[/yellow] Could not count {f}: {e}")
                stats[f] = -1
        return stats

    def search_uids(self, criteria: EmailCriteria) -> list[str]:
        """Return UIDs matching criteria. Respects limit. Applies has_photo filter if requested."""
        self.mailbox.folder.set(criteria.folder)

        query = criteria.to_and_query()
        uids = self._retry(
            lambda: self.mailbox.uids(query),
            operation_name=f"search in {criteria.folder}",
        )

        # Apply max_scan cap early if set (for expensive follow-up work)
        if criteria.max_scan and len(uids) > criteria.max_scan:
            console.print(f"[yellow]⚠[/yellow] Capping scan to first {criteria.max_scan} matches (out of {len(uids)}).")
            uids = uids[: criteria.max_scan]

        if criteria.has_photo:
            broad = not any([criteria.from_contains, criteria.to_contains, criteria.older_than_days, criteria.subject_contains])
            if len(uids) > 500 and broad:
                console.print(
                    "[yellow]⚠[/yellow] --has-photo on a broad search over hundreds/thousands of messages will be slow. "
                    "Strongly recommend combining with --from, --to, --older-than, or --max-scan."
                )
            uids = self._filter_uids_with_photos(uids, criteria.folder)

        if criteria.limit and len(uids) > criteria.limit:
            uids = uids[: criteria.limit]
        return uids

    def _filter_uids_with_photos(self, uids: list[str], folder: str) -> list[str]:
        """Given UIDs, return only those that have image attachments. Shows progress for large sets."""
        if not uids:
            return []
        self.mailbox.folder.set(folder)

        photo_uids: list[str] = []
        total = len(uids)
        chunk_size = 150  # Slightly smaller for photo work (more data per fetch)

        if total > 200:
            console.print(f"[dim]Scanning {total} messages for photos (this can take a while on large sets)...[/dim]")

        progress = None
        task_id = None
        if total > 50:
            progress = Progress(console=console)
            task_id = progress.add_task("Scanning for photos", total=total)
            progress.start()

        try:
            for i in range(0, total, chunk_size):
                batch = uids[i : i + chunk_size]
                try:
                    for msg in self.mailbox.fetch(AND(uid=batch), bulk=True):
                        if self._message_has_photo(msg):
                            photo_uids.append(msg.uid)
                except Exception as e:
                    console.print(f"[yellow]⚠[/yellow] Error scanning batch: {e}. Continuing...")

                if progress and task_id is not None:
                    progress.update(task_id, advance=len(batch))
        finally:
            if progress:
                progress.stop()

        if total > 200:
            console.print(f"[dim]Photo scan complete: {len(photo_uids)} photos found out of {total} scanned.[/dim]")

        return photo_uids

    def _message_has_photo(self, msg: MailMessage) -> bool:
        """Return True if the message has one or more image attachments."""
        attachments = getattr(msg, "attachments", []) or []
        for att in attachments:
            ctype = (getattr(att, "content_type", "") or "").lower()
            fname = (getattr(att, "filename", "") or "").lower()
            if ctype.startswith("image/"):
                return True
            if any(fname.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".tiff", ".bmp")):
                return True
        # Some emails embed images in HTML body or as related parts.
        # As a heuristic also check if there are any "image" related parts.
        # For now the attachment check catches most user-visible photos.
        return False

    def fetch_summaries(self, uids: list[str], folder: str = "INBOX") -> Iterator[MessageSummary]:
        """Yield lightweight summaries for the given UIDs."""
        if not uids:
            return
        self.mailbox.folder.set(folder)

        # Fetch only needed headers for speed
        for msg in self.mailbox.fetch(AND(uid=uids), headers_only=True, bulk=True):
            yield MessageSummary(
                uid=msg.uid,
                from_=msg.from_ or "",
                subject=msg.subject or "",
                date=msg.date or datetime.min,
            )

    def preview(self, criteria: EmailCriteria, max_show: int = 50) -> list[MessageSummary]:
        """Search and return up to max_show summaries + print a preview table."""
        uids = self.search_uids(criteria)
        total = len(uids)

        label = "with photos" if criteria.has_photo else "matching"
        console.print(f"\n[bold]Found {total} {label} message(s)[/bold] in folder '{criteria.folder}'")

        if total == 0:
            return []

        # For very large result sets, avoid pulling a bunch of summaries automatically
        show_count = min(max_show, total)
        if total > 500 and not criteria.limit:
            console.print(
                f"[yellow]⚠[/yellow] Large result set ({total}). Showing only first {show_count} as preview. "
                "Use --limit or the 'count' command for scale info."
            )

        summaries = list(self.fetch_summaries(uids[:show_count], criteria.folder))

        # Simple table output
        from rich.table import Table

        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("Date", style="dim", width=12)
        table.add_column("From", overflow="fold")
        table.add_column("Subject", overflow="fold")
        if criteria.has_photo:
            table.add_column("Photos?", justify="center")

        for s in summaries:
            d = s.date.strftime("%Y-%m-%d") if s.date else "?"
            row = [d, s.from_[:60], (s.subject or "")[:80]]
            if criteria.has_photo:
                row.append("📷")
            table.add_row(*row)

        console.print(table)

        if total > len(summaries):
            console.print(f"[dim]... and {total - len(summaries)} more (use --limit to see more or delete)[/dim]")

        return summaries

    def archive(self, criteria: EmailCriteria, output_dir: str = "archive") -> int:
        """Download and save full emails matching criteria to local .eml files.

        Useful for backing up keepers (family, friends, photos) before bulk deletes.
        """
        self.mailbox.folder.set(criteria.folder)
        uids = self.search_uids(criteria)
        if not uids:
            console.print("No messages to archive.")
            return 0

        os.makedirs(output_dir, exist_ok=True)
        total = len(uids)
        console.print(f"Archiving {total} messages to {output_dir}/ ...")

        saved = 0
        failed = 0

        progress = Progress(console=console)
        task = progress.add_task("Archiving emails", total=total)
        progress.start()

        try:
            for i, uid in enumerate(uids):
                try:
                    # Fetch full raw message
                    typ, data = self.mailbox.client.uid("fetch", uid, "(RFC822)")
                    if typ != "OK" or not data or not data[0]:
                        failed += 1
                        continue

                    raw = data[0][1] if isinstance(data[0], tuple) else data[0]

                    # Get metadata for nice filename (use headers_only fetch for speed)
                    # But since we may have summaries already? For simplicity fetch small info
                    # Use a quick headers fetch
                    try:
                        htyp, hdata = self.mailbox.client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (DATE FROM SUBJECT)])")
                        headers = ""
                        if htyp == "OK" and hdata and hdata[0]:
                            headers = hdata[0][1].decode(errors="replace") if isinstance(hdata[0], tuple) else str(hdata[0])
                    except Exception:
                        headers = ""

                    # Parse simple fields
                    date_str = "nodate"
                    from_str = "unknown"
                    subj_str = "nosubject"
                    for line in headers.splitlines():
                        line = line.strip()
                        if line.lower().startswith("date:"):
                            date_str = re.sub(r"[^0-9a-zA-Z]", "_", line[5:20]).strip("_")[:20]
                        elif line.lower().startswith("from:"):
                            from_str = re.sub(r"[^0-9a-zA-Z@._-]", "_", line[5:60]).strip("_")[:40]
                        elif line.lower().startswith("subject:"):
                            subj_str = re.sub(r"[^0-9a-zA-Z ._-]", "_", line[8:70]).strip("_")[:50]

                    fname = f"{date_str}_{from_str}_{uid}_{subj_str}.eml"
                    # dedup if exists
                    fpath = os.path.join(output_dir, fname)
                    base, ext = os.path.splitext(fpath)
                    counter = 1
                    while os.path.exists(fpath):
                        fpath = f"{base}_{counter}{ext}"
                        counter += 1

                    with open(fpath, "wb") as f:
                        f.write(raw)

                    saved += 1
                except Exception as e:
                    failed += 1
                    if failed < 5:
                        console.print(f"[yellow]⚠[/yellow] Failed UID {uid}: {e}")

                progress.update(task, advance=1)

                # Gentle on Yahoo during large archive
                if total > 200 and i % 10 == 0:
                    time.sleep(0.2)
        finally:
            progress.stop()

        console.print(f"[green]Archived {saved} messages to {output_dir} ({failed} failures).[/green]")
        return saved

    def delete_uids(self, uids: list[str], folder: str, dry_run: bool = True, batch_size: int = 100) -> int:
        """Delete the given UIDs in safe batches. Returns count attempted.

        For large bulk operations (Yahoo especially), we continue on individual batch failures.
        """
        if not uids:
            return 0

        self.mailbox.folder.set(folder)
        total = len(uids)
        action = "Would delete" if dry_run else "Deleting"

        console.print(f"\n[bold]{action} {total} message(s) from '{folder}'[/bold]")

        if dry_run:
            # Just report
            return total

        deleted = 0
        failed_batches = 0
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            console=console,
        ) as progress:
            task = progress.add_task("Deleting batches", total=total)

            for i in range(0, total, batch_size):
                batch = uids[i : i + batch_size]

                def _delete_batch():
                    self.mailbox.delete(batch)
                    return len(batch)

                try:
                    count = self._retry(_delete_batch, operation_name="delete batch", max_retries=4)
                    deleted += count
                except Exception as e:
                    failed_batches += 1
                    console.print(f"[yellow]⚠[/yellow] Failed a batch of {len(batch)} (continuing): {e}")
                    # small pause after error
                    time.sleep(3)

                progress.update(task, advance=len(batch))

                # Gentle rate limiting for Yahoo during big jobs
                if total > 500:
                    time.sleep(0.3)

        if failed_batches:
            console.print(f"[yellow]Some batches failed ({failed_batches}). Total deleted: {deleted}[/yellow]")
        else:
            console.print(f"[green]✓[/green] Deleted {deleted} messages")
        return deleted

    def get_top_senders(self, folder: str = "INBOX", limit: int = 50, sample_size: Optional[int] = None, quiet: bool = None) -> list[tuple[str, int]]:
        """Return list of (sender, count) sorted by count descending.

        Note: for very large mailboxes, consider a smaller sample_size.
        """
        if quiet is None:
            quiet = getattr(self, "quiet", False)
        self.mailbox.folder.set(folder)
        query = AND(all=True)
        uids = self._retry(lambda: self.mailbox.uids(query), operation_name="fetch all uids")

        if sample_size:
            uids = uids[:sample_size]

        from collections import Counter

        senders: Counter[str] = Counter()

        if not quiet:
            console.print(f"Analyzing senders in {folder} ({len(uids)} messages)...")

        # Fetch in reasonable chunks to avoid memory blowup
        chunk = 500
        for start in range(0, len(uids), chunk):
            batch_uids = uids[start : start + chunk]
            for msg in self.mailbox.fetch(AND(uid=batch_uids), headers_only=True, bulk=True):
                sender = (msg.from_ or "").strip().lower()
                if sender:
                    senders[sender] += 1

            if not quiet and (start // chunk) % 5 == 0:
                console.print(f"  scanned {min(start + chunk, len(uids))}/{len(uids)}...")

        return senders.most_common(limit)


def get_credentials() -> tuple[str, str]:
    """Load credentials from environment or .env file.

    Returns (email, app_password).
    Raises RuntimeError with helpful message if missing.
    """
    load_dotenv()

    email = os.getenv("YAHOO_EMAIL") or os.getenv("YAHOO_EMAIL_ADDRESS")
    password = os.getenv("YAHOO_APP_PASSWORD") or os.getenv("YAHOO_PASSWORD")

    if not email or not password:
        raise RuntimeError(
            "Missing Yahoo credentials.\n"
            "Set YAHOO_EMAIL and YAHOO_APP_PASSWORD environment variables, or create a .env file.\n"
            "See README.md for App Password setup instructions."
        )

    # Clean up common formatting
    password = password.replace(" ", "").replace("-", "")

    return email.strip(), password
