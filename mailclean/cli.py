"""Typer CLI for mailclean."""

from __future__ import annotations

import os
import time
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from .client import EmailCriteria, YahooMailClient, get_credentials
from . import __version__

app = typer.Typer(
    help="Safely clean your Yahoo Mail inbox. Always defaults to dry-run mode.",
    add_completion=False,
    rich_markup_mode="markdown",
)

console = Console()


def _load_patterns_from_file(path: Optional[str]) -> list[str]:
    """Load one pattern per line from a file. Lines starting with # are ignored."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as f:
            return [
                line.strip()
                for line in f
                if line.strip() and not line.strip().startswith("#")
            ]
    except FileNotFoundError:
        console.print(f"[red]File not found:[/red] {path}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Error reading {path}:[/red] {e}")
        raise typer.Exit(1)


def _get_client(quiet: bool = False) -> YahooMailClient:
    try:
        email, pw = get_credentials()
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    return YahooMailClient(email, pw, quiet=quiet)


def _run_safely(fn):
    """Run a function that uses the mail client and print friendly errors."""
    try:
        return fn()
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Unexpected error:[/red] {e}")
        raise typer.Exit(1)


@app.command()
def stats(
    folder: Optional[str] = typer.Option(None, "--folder", "-f", help="Show stats for a specific folder only"),
):
    """Show email counts per folder (and grand total)."""
    client = _get_client()

    def _do():
        with client:
            stats_data = client.get_folder_stats(folder)
            table = Table(title="Yahoo Mail Folder Stats")
            table.add_column("Folder", style="cyan")
            table.add_column("Messages", justify="right", style="magenta")

            total = 0
            for name, count in sorted(stats_data.items()):
                if count >= 0:
                    total += count
                table.add_row(name, str(count) if count >= 0 else "error")

            table.add_row("TOTAL", str(total), style="bold")
            console.print(table)

    _run_safely(_do)


@app.command("list-folders")
def list_folders():
    """List all available folders."""
    client = _get_client()

    def _do():
        with client:
            folders = client.list_folders()
            console.print("\n[bold]Folders:[/bold]")
            for f in folders:
                console.print(f"  • {f}")

    _run_safely(_do)


@app.command()
def count(
    folder: str = typer.Option("INBOX", "--folder", "-f"),
    older_than: Optional[int] = typer.Option(None, "--older-than"),
    newer_than: Optional[int] = typer.Option(None, "--newer-than"),
    from_contains: Optional[List[str]] = typer.Option(None, "--from", metavar="TEXT"),
    to_contains: Optional[List[str]] = typer.Option(None, "--to", metavar="TEXT"),
    subject_contains: Optional[str] = typer.Option(None, "--subject"),
    has_photo: bool = typer.Option(False, "--has-photo"),
    max_scan: Optional[int] = typer.Option(None, "--max-scan"),
    limit: Optional[int] = typer.Option(None, "--limit", help="Max number to count (after filtering)"),
    from_file: Optional[str] = typer.Option(
        None, "--from-file", help="Text file with one sender pattern per line (generated from top-senders or manually)"
    ),
):
    """Quickly count matching messages (fast, does not download message bodies).

    Excellent for understanding scale before running heavier preview/delete.
    Note: --has-photo still requires scanning messages for attachments.
    """
    file_patterns = _load_patterns_from_file(from_file)
    all_from = (from_contains or []) + file_patterns
    criteria = _build_criteria(folder, older_than, newer_than, all_from, to_contains, subject_contains, has_photo, limit, max_scan)
    client = _get_client()

    def _do():
        with client:
            uids = client.search_uids(criteria)
            label = "with photos" if has_photo else "matching"
            console.print(f"[bold]{len(uids)}[/bold] {label} messages in '{folder}'")

    _run_safely(_do)


@app.command()
def archive(
    folder: str = typer.Option("INBOX", "--folder", "-f"),
    older_than: Optional[int] = typer.Option(None, "--older-than"),
    newer_than: Optional[int] = typer.Option(None, "--newer-than"),
    from_contains: Optional[List[str]] = typer.Option(None, "--from", metavar="TEXT"),
    to_contains: Optional[List[str]] = typer.Option(None, "--to", metavar="TEXT"),
    subject_contains: Optional[str] = typer.Option(None, "--subject"),
    has_photo: bool = typer.Option(False, "--has-photo"),
    max_scan: Optional[int] = typer.Option(None, "--max-scan"),
    from_file: Optional[str] = typer.Option(None, "--from-file"),
    to_file: Optional[str] = typer.Option(None, "--to-file", help="File with one recipient pattern per line (for archiving responses)"),
    output_dir: str = typer.Option("archive", "--dir", "-d", help="Directory to save .eml files"),
):
    """Download and save full matching emails locally as .eml files.

    Use this to archive keepers (family, friends, photos, travel) BEFORE deleting waste.
    Supports same filters as preview/delete. Use --from-file and --to-file for responses.
    """
    from_patterns = _load_patterns_from_file(from_file)
    to_patterns = _load_patterns_from_file(to_file)
    all_from = (from_contains or []) + from_patterns
    all_to = (to_contains or []) + to_patterns
    criteria = _build_criteria(folder, older_than, newer_than, all_from, all_to, subject_contains, has_photo, None, max_scan)
    client = _get_client()

    def _do():
        with client:
            client.archive(criteria, output_dir)

    _run_safely(_do)


@app.command("generate-waste")
def generate_waste(
    candidates: str = typer.Argument(..., help="Input file from 'top-senders --plain'"),
    keepers: Optional[str] = typer.Option(
        "keepers.txt", "--keepers", "-k", help="File with patterns to protect (same format as for archive)"
    ),
    output: str = typer.Option(
        "waste-business.txt", "--output", "-o", help="Output waste list file for deletion"
    ),
    extra_protect: Optional[str] = typer.Option(
        None, "--extra-protect", help="Additional file with patterns to protect (e.g. airlines/travel)"
    ),
    max_lines: Optional[int] = typer.Option(
        None, "--max", help="Limit number of waste senders written (useful for testing)"
    ),
):
    """Generate an aggressive waste-business list from top-senders candidates.

    Automatically excludes anything matching your keepers.txt (family, personal domains,
    specific shiely addresses, etc.) and any extra protect file.

    This produces a ready-to-use list for bulk delete with minimal manual review.

    Typical aggressive flow:
        python3 -m mailclean top-senders --limit 200 --plain > candidates.txt
        python3 -m mailclean generate-waste candidates.txt
        python3 -m mailclean preview --from-file waste-business.txt --limit 15
        python3 -m mailclean delete --from-file waste-business.txt --live --yes
    """
    protect_patterns: List[str] = []

    for fpath in [keepers, extra_protect]:
        if fpath and os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as f:
                for line in f:
                    line = line.strip().lower()
                    if line and not line.startswith("#"):
                        protect_patterns.append(line)

    # Always auto-include examples/protected.example.txt (airlines/travel/hotels etc)
    # if present. This prevents common travel senders from leaking into waste lists
    # even when --extra-protect is not passed explicitly.
    auto_protected = "examples/protected.example.txt"
    if os.path.exists(auto_protected):
        with open(auto_protected, encoding="utf-8") as f:
            for line in f:
                line = line.strip().lower()
                if line and not line.startswith("#") and line not in protect_patterns:
                    protect_patterns.append(line)

    if not protect_patterns:
        console.print("[yellow]No protect patterns found. Everything will be considered waste.[/yellow]")

    with open(candidates, encoding="utf-8") as f:
        candidates_lines = [line.strip() for line in f if line.strip()]

    waste = []
    for line in candidates_lines:
        # Only treat lines that look like sender addresses (must contain @) as candidates.
        # This keeps --plain output clean even if progress/status text leaked into input file.
        if "@" not in line:
            continue
        l = line.lower()
        protected = any(p in l for p in protect_patterns)
        if not protected:
            waste.append(line)

    if max_lines is not None:
        waste = waste[:max_lines]

    with open(output, "w", encoding="utf-8") as f:
        f.write("\n".join(waste) + "\n")

    console.print(f"[green]Wrote {len(waste)} waste senders to {output}[/green]")
    console.print(f"Next: python3 -m mailclean preview --from-file {output} --limit 20")
    console.print(f"Then:   python3 -m mailclean delete --from-file {output} --live --yes")


@app.command()
def check():
    """Verify that credentials can be loaded (does not connect to Yahoo)."""
    try:
        email, _ = get_credentials()
        console.print(f"[green]✓[/green] Credentials found for: [bold]{email}[/bold]")
        console.print("Ready to connect. Try: [bold]python3 -m mailclean stats[/bold]")
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)


@app.command("top-senders")
def top_senders(
    folder: str = typer.Option("INBOX", "--folder", "-f"),
    limit: int = typer.Option(500, "--limit", "-l", min=1, max=2000),
    sample: Optional[int] = typer.Option(None, "--sample", help="Only analyze the first N messages (faster on huge folders)"),
    plain: bool = typer.Option(False, "--plain", help="Print only sender names, one per line (easy to save or pipe)"),
):
    """Show the top senders by volume (helps find newsletters/promotions).

    Use --plain to get a clean list you can save to a file and feed to --from-file.
    """
    client = _get_client(quiet=plain)

    def _do():
        with client:
            tops = client.get_top_senders(folder, limit=limit, sample_size=sample, quiet=plain)

        if not tops:
            console.print("No senders found.")
            return

        if plain:
            for sender, _ in tops:
                print(sender)
            return

        table = Table(title=f"Top {len(tops)} senders in '{folder}'")
        table.add_column("#", justify="right", style="dim")
        table.add_column("Sender", style="cyan")
        table.add_column("Count", justify="right", style="magenta")

        for i, (sender, count) in enumerate(tops, 1):
            table.add_row(str(i), sender, f"{count:,}")

        console.print(table)
        console.print("\n[dim]Tip: Use these with `--from` or `--from-file`:[/dim]")
        console.print("  python3 -m mailclean preview --from 'exact sender here' --older-than 180")
        console.print("  python3 -m mailclean delete --from-file senders-to-delete.txt --older-than 180 --live --yes")
        console.print("\n[dim]Tip: Use --plain > senders.txt then --from-file senders.txt[/dim]")

    _run_safely(_do)


def _build_criteria(
    folder: str,
    older_than: Optional[int],
    newer_than: Optional[int],
    from_contains: Optional[List[str]],
    to_contains: Optional[List[str]],
    subject_contains: Optional[str],
    has_photo: bool,
    limit: Optional[int],
    max_scan: Optional[int] = None,
) -> EmailCriteria:
    return EmailCriteria(
        folder=folder,
        older_than_days=older_than,
        newer_than_days=newer_than,
        from_contains=from_contains or [],
        to_contains=to_contains or [],
        subject_contains=subject_contains,
        has_photo=has_photo,
        limit=limit,
        max_scan=max_scan,
    )


@app.command()
def preview(
    folder: str = typer.Option("INBOX", "--folder", "-f"),
    older_than: Optional[int] = typer.Option(None, "--older-than", help="Emails older than N days"),
    newer_than: Optional[int] = typer.Option(None, "--newer-than", help="Emails newer than N days"),
    from_contains: Optional[List[str]] = typer.Option(
        None, "--from", help="Sender address contains (repeatable for multiple)", metavar="TEXT"
    ),
    to_contains: Optional[List[str]] = typer.Option(
        None, "--to", help="Recipient (To) contains (good for Sent folder)", metavar="TEXT"
    ),
    subject_contains: Optional[str] = typer.Option(None, "--subject", help="Subject contains"),
    has_photo: bool = typer.Option(False, "--has-photo", help="Only messages that contain photo/image attachments"),
    limit: Optional[int] = typer.Option(100, "--limit", "-l", help="Max results to preview"),
    max_scan: Optional[int] = typer.Option(None, "--max-scan", help="Cap the number of messages inspected (safety for large mailboxes)"),
    from_file: Optional[str] = typer.Option(
        None, "--from-file", help="Text file with one sender pattern per line (e.g. from top-senders output)"
    ),
):
    """Preview emails matching filters (safe, read-only).

    Use multiple --from or --to for OR logic (e.g. family members).
    You can also use --from-file with a list of senders (one per line).
    """
    file_patterns = _load_patterns_from_file(from_file)
    all_from = (from_contains or []) + file_patterns
    criteria = _build_criteria(folder, older_than, newer_than, all_from, to_contains, subject_contains, has_photo, limit, max_scan)
    client = _get_client()

    def _do():
        with client:
            client.preview(criteria)

    _run_safely(_do)


@app.command()
def delete(
    folder: str = typer.Option("INBOX", "--folder", "-f"),
    older_than: Optional[int] = typer.Option(None, "--older-than", help="Delete emails older than N days"),
    newer_than: Optional[int] = typer.Option(None, "--newer-than"),
    from_contains: Optional[List[str]] = typer.Option(
        None, "--from", help="Sender address contains (repeatable)", metavar="TEXT"
    ),
    to_contains: Optional[List[str]] = typer.Option(
        None, "--to", help="Recipient contains (repeatable)", metavar="TEXT"
    ),
    subject_contains: Optional[str] = typer.Option(None, "--subject", help="Subject contains"),
    has_photo: bool = typer.Option(False, "--has-photo", help="Only messages that contain photo/image attachments"),
    limit: Optional[int] = typer.Option(None, "--limit", help="Max number of emails to delete"),
    max_scan: Optional[int] = typer.Option(None, "--max-scan", help="Cap the number of messages inspected (safety for large mailboxes + has-photo)"),
    from_file: Optional[str] = typer.Option(
        None, "--from-file", help="Text file with one sender pattern per line (e.g. from top-senders)"
    ),
    live: bool = typer.Option(False, "--live", help="Actually perform deletions (default is dry-run)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip interactive confirmation"),
    batch_size: int = typer.Option(100, "--batch-size", help="Emails per IMAP batch"),
):
    """Delete emails matching filters.

    When using --from-file with a list of senders (from top-senders etc.) and no other filters,
    it processes ONE SENDER AT A TIME. This is much more reliable on large lists and
    Yahoo's limits. You can interrupt and resume by removing completed senders from the file.

    SAFETY: Defaults to dry-run. You must pass --live AND --yes (or confirm) to actually delete.
    """
    file_patterns = _load_patterns_from_file(from_file)
    all_from = (from_contains or []) + file_patterns
    criteria = _build_criteria(folder, older_than, newer_than, all_from, to_contains, subject_contains, has_photo, limit, max_scan)

    has_filter = bool(
        older_than or newer_than or all_from or to_contains or subject_contains or has_photo
    )
    if not has_filter and folder.upper() == "INBOX":
        console.print("[red]Error:[/red] Refusing to delete everything in INBOX without filters.")
        console.print("Add at least one filter, or target a different folder like Spam/Trash.")
        raise typer.Exit(1)

    client = _get_client()

    def _do():
        with client:
            # Special efficient path for curated sender lists (e.g. from top-senders --plain + --from-file)
            # Process one sender at a time. This is kinder to Yahoo rate limits, gives per-sender progress,
            # and makes it easy to stop/restart by editing the file.
            if all_from and len(all_from) > 0 and not (to_contains or subject_contains or has_photo):
                console.print(f"[dim]Bulk sender list mode: processing {len(all_from)} senders individually for better reliability on large lists / Yahoo limits.[/dim]")
                dry_run = not live
                if dry_run:
                    # For dry-run on list, just report per sender quickly without full scan if possible
                    console.print(f"\n[bold yellow]Would delete from these senders (use preview for counts):[/bold yellow]")
                    for s in all_from[:10]:
                        console.print(f"  - {s}")
                    if len(all_from) > 10:
                        console.print(f"  ... and {len(all_from)-10} more")
                    return

                if not yes:
                    age_note = ""
                    if older_than or newer_than:
                        age_note = f" (respecting age filters)"
                    confirm = typer.confirm(
                        f"Delete emails from {len(all_from)} senders in the list{age_note}? This will run unattended.",
                        default=False
                    )
                    if not confirm:
                        console.print("Aborted.")
                        raise typer.Exit(0)

                total_deleted = 0
                for idx, sender in enumerate(all_from, 1):
                    single_crit = _build_criteria(
                        folder, older_than, newer_than, [sender], None, None, False, limit, max_scan
                    )
                    uids = client.search_uids(single_crit)
                    if not uids:
                        console.print(f"[{idx}/{len(all_from)}] {sender}: 0 messages")
                        continue

                    console.print(f"\n[{idx}/{len(all_from)}] {sender}: {len(uids)} messages")
                    try:
                        deleted = client.delete_uids(uids, folder, dry_run=False, batch_size=batch_size)
                        total_deleted += deleted
                    except Exception as e:
                        console.print(f"  [yellow]⚠ Error on {sender}: {e} — continuing with next sender[/yellow]")
                        continue

                    # Be nice to Yahoo's rate limits
                    time.sleep(1.2)

                console.print(f"\n[green]Done. Total deleted across list: {total_deleted} messages.[/green]")
                return

            # Normal path (mixed filters, single from, date limited, etc.)
            uids = client.search_uids(criteria)

            if not uids:
                console.print("[green]Nothing to delete.[/green]")
                return

            console.print(f"\n[bold yellow]Matched {len(uids)} messages[/bold yellow]")

            # Show a small sample
            sample = list(client.fetch_summaries(uids[:5], folder))
            if sample:
                console.print("Sample:")
                for s in sample:
                    console.print(f"  • {s.date.strftime('%Y-%m-%d')}: {s.from_[:40]} | {s.subject[:50]}")

            dry_run = not live

            if dry_run:
                console.print("\n[bold cyan]DRY RUN[/bold cyan] — nothing will be deleted.")
                console.print("Add [bold]--live --yes[/bold] to actually delete.")
                return

            # Live mode
            if not yes:
                confirm = typer.confirm(f"Delete {len(uids)} messages from '{folder}'?", default=False)
                if not confirm:
                    console.print("Aborted.")
                    raise typer.Exit(0)

            deleted = client.delete_uids(uids, folder, dry_run=False, batch_size=batch_size)
            console.print(f"[green]Done. Deleted {deleted} messages.[/green]")

    _run_safely(_do)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        None, "--version", is_eager=True, help="Show the version and exit."
    ),
):
    """mailclean — clean your Yahoo inbox safely."""
    if version:
        console.print(f"mailclean {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
        console.print("\n[bold]Start with:[/bold]  mailclean stats   or   mailclean preview --help")


if __name__ == "__main__":
    app()
