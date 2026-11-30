from __future__ import annotations

import webbrowser
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

import collector
import config
import database
import drafter
import sender

console = Console()


def _progress_bar(current: int, target: int, width: int = 16) -> str:
    if target <= 0:
        return ""
    ratio = min(1.0, max(0.0, current / target))
    filled = int(round(ratio * width))
    return f"[green]{'█' * filled}[/green][dim]{'░' * (width - filled)}[/dim]"


def render_dashboard() -> dict[str, int]:
    stats = database.get_dashboard_stats()
    cairo = stats["cairo_total"]
    assiut = stats["assiut_total"]
    sent_today = stats["sent_today"]

    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="bold cyan")
    table.add_column("Progress")
    table.add_column("Count", style="bold white")

    table.add_row(
        "Total Cairo",
        _progress_bar(cairo, config.CAIRO_TARGET),
        f"{cairo}/{config.CAIRO_TARGET}",
    )
    table.add_row(
        "Total Assiut",
        _progress_bar(assiut, config.ASSIUT_TARGET),
        f"{assiut}/{config.ASSIUT_TARGET}",
    )
    limit_style = "bold red" if sent_today >= config.DAILY_SEND_LIMIT else "bold green"
    table.add_row(
        "Sent Today",
        _progress_bar(sent_today, config.DAILY_SEND_LIMIT),
        f"[{limit_style}]{sent_today}/{config.DAILY_SEND_LIMIT}[/{limit_style}]",
    )

    queue_summary = (
        f"[yellow]Pending:[/yellow] {stats['pending']}  |  "
        f"[green]Sent:[/green] {stats['sent']}  |  "
        f"[dim]Skipped:[/dim] {stats['skipped']}  |  "
        f"[cyan]Total:[/cyan] {stats['total']}"
    )

    panel = Panel(
        table,
        title="[bold white]CyberIntern-Agent Dashboard[/bold white]",
        subtitle=queue_summary,
        border_style="bright_blue",
    )
    console.print(panel)
    return stats


def run_collect_flow() -> None:
    console.print("\n[bold cyan]Collect Opportunities[/bold cyan]")
    console.print("  [1] Both (JobSpy Cairo/Egypt + data/*.csv)")
    console.print("  [2] JobSpy Scraper only (LinkedIn / Indeed)")
    console.print("  [3] CSV Importer only (data/*.csv)")
    console.print("  [0] Back")

    choice = Prompt.ask("Select collection mode", choices=["1", "2", "3", "0"], default="1")
    if choice == "0":
        return

    if choice in {"1", "2"}:
        console.print("\n[bold]Running JobSpy scraper...[/bold]")
        with console.status("[cyan]Scraping Cairo & Egypt internships...[/cyan]"):
            js_res = collector.collect_from_jobspy(
                status_callback=lambda msg: console.log(f"[dim]{msg}[/dim]")
            )
        console.print(
            Panel(
                f"Found: [cyan]{js_res['found']}[/cyan] | "
                f"Excluded (Senior/Lead): [yellow]{js_res['excluded']}[/yellow] | "
                f"Inserted: [green]{js_res['inserted']}[/green] | "
                f"Duplicates: [dim]{js_res['duplicates']}[/dim]",
                title="JobSpy Results",
                border_style="cyan",
            )
        )
        if js_res["errors"]:
            console.print("[yellow]Warnings/Errors during scraping:[/yellow]")
            for err in js_res["errors"]:
                console.print(f"  [dim]- {err}[/dim]")

    if choice in {"1", "3"}:
        console.print("\n[bold]Importing CSV files from data/*.csv...[/bold]")
        csv_res = collector.import_all_csvs()
        console.print(
            Panel(
                f"Files: [cyan]{csv_res['files_processed']}[/cyan] | "
                f"Rows: [cyan]{csv_res['total_rows']}[/cyan] | "
                f"Inserted: [green]{csv_res['inserted']}[/green] | "
                f"Duplicates: [dim]{csv_res['duplicates']}[/dim] | "
                f"Excluded: [yellow]{csv_res['excluded']}[/yellow]",
                title="CSV Import Results",
                border_style="green",
            )
        )


def run_draft_flow() -> None:
    console.print("\n[bold cyan]Drafting Cold Emails (Ollama + Fallback)[/bold cyan]")

    def _on_progress(idx: int, total: int, company: str, used_ollama: bool) -> None:
        engine = "[green]Ollama[/green]" if used_ollama else "[yellow]Fallback Template[/yellow]"
        console.print(f"  [{idx}/{total}] Drafted for [bold]{company}[/bold] via {engine}")

    with console.status("[cyan]Filtering senior roles and generating email drafts...[/cyan]"):
        res = drafter.draft_pending_applications(progress_callback=_on_progress)

    console.print(
        Panel(
            f"Senior/Lead roles skipped: [yellow]{res['filtered_senior']}[/yellow] | "
            f"Drafted total: [cyan]{res['total_to_draft']}[/cyan] | "
            f"Ollama: [green]{res['ollama_drafted']}[/green] | "
            f"Fallback: [yellow]{res['fallback_drafted']}[/yellow]",
            title="Drafting Summary",
            border_style="magenta",
        )
    )


def _edit_draft_interactive(current_subject: str, current_body: str) -> tuple[str, str]:
    console.print("\n[bold yellow]Edit Draft[/bold yellow] (leave Subject blank to keep current)")
    new_subject = Prompt.ask("New Subject", default=current_subject).strip() or current_subject

    console.print(
        "[dim]Enter new email body line-by-line. Type 'END' on its own line to save, "
        "or type 'KEEP' on the first line to keep the existing body:[/dim]"
    )
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not lines and line.strip().upper() == "KEEP":
            return new_subject, current_body
        if line.strip().upper() == "END":
            break
        lines.append(line)

    new_body = "\n".join(lines).strip()
    if not new_body:
        new_body = current_body
    return new_subject, new_body


def _render_review_item(app: Any, index: int, total: int) -> None:
    hr_email = app["hr_email"] or "[dim]None (Portal-only)[/dim]"
    source_url = app["source_url"] or "[dim]None[/dim]"
    job_title = app["job_title"] or "Cybersecurity Intern"
    notes = app["notes"] if "notes" in app.keys() and app["notes"] else None

    meta_lines = [
        f"[bold cyan]Item:[/bold cyan] {index}/{total}   [bold cyan]ID:[/bold cyan] #{app['id']}",
        f"[bold cyan]Company:[/bold cyan] {app['company_name']}   [bold cyan]City:[/bold cyan] {app['city']}",
        f"[bold cyan]Role:[/bold cyan] {job_title}   [bold cyan]Source:[/bold cyan] {app['source'] or 'unknown'}",
        f"[bold cyan]HR Email:[/bold cyan] {hr_email}",
        f"[bold cyan]Source URL:[/bold cyan] {source_url}",
    ]
    if notes:
        meta_lines.append(f"[bold cyan]Notes:[/bold cyan] [dim]{notes[:180]}[/dim]")

    console.print(
        Panel(
            "\n".join(meta_lines),
            title=f"[bold white]Reviewing: {app['company_name']}[/bold white]",
            border_style="cyan",
        )
    )

    if app["hr_email"]:
        subject = app["draft_subject"] or "[dim](No subject drafted yet)[/dim]"
        body = app["draft_body"] or "[dim](No email body drafted yet — press [e] to write or run Draft first)[/dim]"
        draft_text = Text()
        draft_text.append("Subject: ", style="bold yellow")
        draft_text.append(f"{subject}\n\n", style="bold white")
        draft_text.append(body)
        console.print(
            Panel(
                draft_text,
                title="[bold green]Drafted Email[/bold green]",
                border_style="green",
            )
        )
    else:
        console.print(
            Panel(
                "No HR email is attached to this job listing.\n"
                "Use [bold][o][/bold] to open the listing URL in your browser and mark as sent, or [bold][s][/bold] to skip.",
                title="[bold yellow]Portal Application[/bold yellow]",
                border_style="yellow",
            )
        )


def run_review_loop() -> None:
    pending = database.get_pending_applications()
    if not pending:
        console.print("\n[yellow]No pending applications to review. Collect or import targets first.[/yellow]")
        return

    total = len(pending)
    idx = 0
    while idx < total:
        current = database.get_application_by_id(pending[idx]["id"])
        if not current or current["status"] != "pending":
            idx += 1
            continue

        # Auto-draft on the fly if hr_email exists and draft is missing
        if current["hr_email"] and not (current["draft_body"] or "").strip():
            subj, body, used_ollama = drafter.generate_email_draft(current)
            database.update_draft(current["id"], subj, body)
            current = database.get_application_by_id(current["id"])
            tag = "Ollama" if used_ollama else "Fallback"
            console.print(f"[dim]Auto-drafted email via {tag} for {current['company_name']}.[/dim]")

        console.print()
        render_dashboard()
        _render_review_item(current, idx + 1, total)

        sent_today, limit, remaining = sender.get_remaining_daily_quota()
        console.print(
            "[bold]Actions:[/bold] "
            "[green][a][/green] Approve & Send  |  "
            "[yellow][e][/yellow] Edit  |  "
            "[cyan][o][/cyan] Open URL & mark sent  |  "
            "[magenta][s][/magenta] Skip  |  "
            "[red][q][/red] Quit review"
        )

        action = Prompt.ask(
            "Choose action",
            choices=["a", "e", "o", "s", "q"],
            default="a" if current["hr_email"] and remaining > 0 else ("o" if current["source_url"] else "s"),
        ).lower()

        if action == "q":
            console.print("[dim]Exiting review loop.[/dim]")
            break

        if action == "s":
            database.update_status(current["id"], "skipped")
            console.print(f"[dim]Skipped {current['company_name']}.[/dim]")
            idx += 1
            continue

        if action == "o":
            url = current["source_url"]
            if not url:
                console.print("[red]No source_url available for this record.[/red]")
                continue
            webbrowser.open(url)
            database.update_status(current["id"], "sent")
            console.print(f"[green]Opened {url} and marked {current['company_name']} as sent.[/green]")
            idx += 1
            continue

        if action == "e":
            curr_subj = current["draft_subject"] or f"Cybersecurity Internship Inquiry - {config.CANDIDATE_NAME}"
            curr_body = current["draft_body"] or ""
            new_subj, new_body = _edit_draft_interactive(curr_subj, curr_body)
            database.update_draft(current["id"], new_subj, new_body)
            console.print("[green]Draft updated.[/green]")
            continue

        if action == "a":
            if not current["hr_email"]:
                console.print("[red]Cannot send email: hr_email is missing. Use [o] or [s].[/red]")
                continue
            if remaining <= 0:
                console.print(
                    f"[bold red]Daily send limit reached ({sent_today}/{limit}). "
                    "Cannot send more emails today.[/bold red]"
                )
                continue

            subj = (current["draft_subject"] or "").strip()
            body = (current["draft_body"] or "").strip()
            if not subj or not body:
                console.print("[red]Draft subject or body is empty. Press [e] to edit first.[/red]")
                continue

            database.update_status(current["id"], "approved")
            ok, msg = sender.send_email(
                to_email=current["hr_email"],
                subject=subj,
                body=body,
                require_cv=True,
            )

            if not ok and "CV file not found" in msg:
                console.print(f"[yellow]{msg}[/yellow]")
                if Confirm.ask("Send anyway WITHOUT attaching a CV?", default=False):
                    ok, msg = sender.send_email(
                        to_email=current["hr_email"],
                        subject=subj,
                        body=body,
                        require_cv=False,
                    )

            if ok:
                database.update_status(current["id"], "sent")
                console.print(f"[bold green]✓ {msg}[/bold green]")
                idx += 1
            else:
                database.update_status(current["id"], "pending")
                console.print(f"[bold red]✗ {msg}[/bold red]")


def run_view_applications() -> None:
    status_filter = Prompt.ask(
        "Filter by status (all/pending/approved/sent/skipped)",
        choices=["all", "pending", "approved", "sent", "skipped"],
        default="all",
    )
    city_filter = Prompt.ask("Filter by city (leave blank for all)", default="").strip()

    rows = database.list_applications(
        status=None if status_filter == "all" else status_filter,
        city=city_filter or None,
    )

    if not rows:
        console.print("[yellow]No matching applications found.[/yellow]")
        return

    table = Table(title=f"Applications ({len(rows)})", show_lines=False)
    table.add_column("ID", style="dim", justify="right")
    table.add_column("Company", style="bold white")
    table.add_column("City", style="cyan")
    table.add_column("Role")
    table.add_column("Source", style="dim")
    table.add_column("HR Email / URL", overflow="fold")
    table.add_column("Status", style="bold")

    status_colors = {
        "pending": "yellow",
        "approved": "blue",
        "sent": "green",
        "skipped": "dim",
    }

    for r in rows[:100]:
        contact = r["hr_email"] or r["source_url"] or "-"
        st = r["status"]
        color = status_colors.get(st, "white")
        table.add_row(
            str(r["id"]),
            r["company_name"],
            r["city"],
            r["job_title"] or "-",
            r["source"] or "-",
            contact,
            f"[{color}]{st}[/{color}]",
        )

    console.print(table)
    if len(rows) > 100:
        console.print(f"[dim]Showing first 100 of {len(rows)} rows.[/dim]")


def run_add_manual() -> None:
    console.print("\n[bold cyan]Add Company Manually[/bold cyan]")
    company = Prompt.ask("Company Name").strip()
    city = Prompt.ask("City", default="Assiut").strip()
    hr_email = Prompt.ask("HR Email (optional)", default="").strip() or None
    source_url = Prompt.ask("Website / Job URL (optional)", default="").strip() or None
    job_title = Prompt.ask("Job Title", default="Cybersecurity Intern").strip()
    notes = Prompt.ask("Notes / Context (optional)", default="").strip() or None

    if drafter.is_excluded_role(job_title):
        console.print("[yellow]Role title matches excluded senior/lead keywords and was not added.[/yellow]")
        return

    ok, row_id, reason = database.insert_application(
        company_name=company,
        city=city,
        job_title=job_title,
        source="csv",
        source_url=source_url,
        hr_email=hr_email,
        notes=notes,
    )
    if ok:
        console.print(f"[green]Added {company} (ID #{row_id}).[/green]")
    else:
        console.print(f"[yellow]Not added ({reason}).[/yellow]")


def run_cli() -> None:
    while True:
        console.print()
        render_dashboard()
        console.print(
            Panel(
                "[bold cyan][1][/bold cyan] Collect Jobs & CSV Targets\n"
                "[bold cyan][2][/bold cyan] Draft Tailored Emails (Ollama / Fallback)\n"
                "[bold cyan][3][/bold cyan] Review & Send Queue (Human-in-the-Loop)\n"
                "[bold cyan][4][/bold cyan] View Applications Table\n"
                "[bold cyan][5][/bold cyan] Add Company Manually\n"
                "[bold red][0][/bold red] Exit",
                title="[bold white]Main Menu[/bold white]",
                border_style="blue",
            )
        )

        choice = Prompt.ask("Select an option", choices=["1", "2", "3", "4", "5", "0"], default="3")
        if choice == "1":
            run_collect_flow()
        elif choice == "2":
            run_draft_flow()
        elif choice == "3":
            run_review_loop()
        elif choice == "4":
            run_view_applications()
        elif choice == "5":
            run_add_manual()
        elif choice == "0":
            console.print("[bold cyan]Goodbye! Stay safe and good luck with your internship hunt.[/bold cyan]")
            break
