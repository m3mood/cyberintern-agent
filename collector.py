from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any, Callable

import config
import database
import drafter


def _clean_value(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    text = str(val).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    return text


def _normalize_city(raw_location: str | None, query_location: str, is_remote: Any = False) -> str:
    loc = (raw_location or "").lower()
    if "assiut" in loc or "asyut" in loc:
        return "Assiut"
    if any(k in loc for k in ("cairo", "giza", "maadi", "nasr city", "6th of october", "sheikh zayed")):
        return "Cairo"
    if bool(is_remote) and str(is_remote).lower() not in {"false", "0", "nan", "none"}:
        return "Remote"
    if "remote" in loc:
        return "Remote"
    if "cairo" in query_location.lower():
        return "Cairo"
    if raw_location:
        first_part = raw_location.split(",")[0].strip()
        if first_part:
            return first_part
    return "Egypt"


def _extract_first_email(raw_emails: Any) -> str | None:
    if raw_emails is None:
        return None
    if isinstance(raw_emails, float) and math.isnan(raw_emails):
        return None
    if isinstance(raw_emails, (list, tuple, set)):
        for item in raw_emails:
            cleaned = _clean_value(item)
            if cleaned and "@" in cleaned:
                return cleaned
        return None
    text = _clean_value(raw_emails)
    if not text:
        return None
    for part in text.replace(";", ",").split(","):
        candidate = part.strip(" []'\"")
        if "@" in candidate:
            return candidate
    return None


def collect_from_jobspy(
    search_terms: list[str] | None = None,
    locations: list[str] | None = None,
    results_wanted: int | None = None,
    db_path: Path | None = None,
    status_callback: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Scrape entry-level cybersecurity listings from LinkedIn/Indeed via python-jobspy."""
    try:
        from jobspy import scrape_jobs
    except ImportError as exc:
        return {
            "found": 0,
            "excluded": 0,
            "inserted": 0,
            "duplicates": 0,
            "errors": [f"python-jobspy is not installed: {exc}"],
        }

    terms = search_terms or config.JOBSPY_SEARCH_TERMS
    locs = locations or config.JOBSPY_LOCATIONS
    limit = results_wanted or config.JOBSPY_RESULTS_WANTED

    found = 0
    excluded = 0
    inserted = 0
    duplicates = 0
    errors: list[str] = []

    for location in locs:
        for term in terms:
            if status_callback:
                status_callback(f"Scraping '{term}' in '{location}'...")
            try:
                jobs_df = scrape_jobs(
                    site_name=config.JOBSPY_SITES,
                    search_term=term,
                    location=location,
                    results_wanted=limit,
                    hours_old=config.JOBSPY_HOURS_OLD,
                    country_indeed="Egypt",
                )
            except Exception as exc:
                errors.append(f"{term} @ {location}: {exc}")
                continue

            if jobs_df is None or jobs_df.empty:
                continue

            for _, row in jobs_df.iterrows():
                found += 1
                title = _clean_value(row.get("title"))
                company = _clean_value(row.get("company"))
                if not company:
                    continue

                if drafter.is_excluded_role(title):
                    excluded += 1
                    continue

                raw_loc = _clean_value(row.get("location"))
                city = _normalize_city(raw_loc, location, row.get("is_remote", False))
                job_url = _clean_value(row.get("job_url_direct")) or _clean_value(row.get("job_url"))
                hr_email = _extract_first_email(row.get("emails"))

                description = _clean_value(row.get("description"))
                notes = description[:240].replace("\n", " ") if description else None

                ok, _, reason = database.insert_application(
                    company_name=company,
                    city=city,
                    job_title=title or "Cybersecurity Intern",
                    source="jobspy",
                    source_url=job_url,
                    hr_email=hr_email,
                    notes=notes,
                    db_path=db_path,
                )
                if ok:
                    inserted += 1
                elif reason == "duplicate":
                    duplicates += 1

    return {
        "found": found,
        "excluded": excluded,
        "inserted": inserted,
        "duplicates": duplicates,
        "errors": errors,
    }


def import_csv_file(csv_path: Path, db_path: Path | None = None) -> dict[str, int]:
    """Import cold outreach targets from a single CSV file."""
    total_rows = 0
    inserted = 0
    duplicates = 0
    excluded = 0
    skipped_invalid = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return {
                "total_rows": 0,
                "inserted": 0,
                "duplicates": 0,
                "excluded": 0,
                "skipped_invalid": 0,
            }

        for raw_row in reader:
            total_rows += 1
            row = {
                (k.strip().lower() if k else ""): (v.strip() if isinstance(v, str) else v)
                for k, v in raw_row.items()
            }

            company_name = _clean_value(row.get("company_name"))
            city = _clean_value(row.get("city")) or "Assiut"
            hr_email = _clean_value(row.get("hr_email"))
            website = _clean_value(row.get("website")) or _clean_value(row.get("source_url"))
            notes = _clean_value(row.get("notes"))
            job_title = _clean_value(row.get("job_title")) or "Cybersecurity Intern"

            if not company_name:
                skipped_invalid += 1
                continue

            if drafter.is_excluded_role(job_title):
                excluded += 1
                continue

            ok, _, reason = database.insert_application(
                company_name=company_name,
                city=city,
                job_title=job_title,
                source="csv",
                source_url=website,
                hr_email=hr_email,
                notes=notes,
                db_path=db_path,
            )
            if ok:
                inserted += 1
            elif reason == "duplicate":
                duplicates += 1
            else:
                skipped_invalid += 1

    return {
        "total_rows": total_rows,
        "inserted": inserted,
        "duplicates": duplicates,
        "excluded": excluded,
        "skipped_invalid": skipped_invalid,
    }


def import_all_csvs(
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Import all CSV files from data/*.csv."""
    target_dir = data_dir or config.DATA_DIR
    if not target_dir.exists():
        return {
            "files_processed": 0,
            "total_rows": 0,
            "inserted": 0,
            "duplicates": 0,
            "excluded": 0,
            "skipped_invalid": 0,
            "files": [],
        }

    csv_files = sorted(target_dir.glob("*.csv"))
    summary: dict[str, Any] = {
        "files_processed": len(csv_files),
        "total_rows": 0,
        "inserted": 0,
        "duplicates": 0,
        "excluded": 0,
        "skipped_invalid": 0,
        "files": [],
    }

    for csv_file in csv_files:
        res = import_csv_file(csv_file, db_path=db_path)
        summary["total_rows"] += res["total_rows"]
        summary["inserted"] += res["inserted"]
        summary["duplicates"] += res["duplicates"]
        summary["excluded"] += res["excluded"]
        summary["skipped_invalid"] += res["skipped_invalid"]
        summary["files"].append({"file": csv_file.name, **res})

    return summary
