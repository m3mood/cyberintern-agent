from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

import requests

import config
import database


def is_excluded_role(title: str | None) -> bool:
    """Return True if the job title indicates a senior/lead/experienced role."""
    if not title:
        return False
    lowered = title.lower()
    return any(keyword.lower() in lowered for keyword in config.EXCLUDED_TITLE_KEYWORDS)


def filter_senior_pending_roles(db_path: Path | None = None) -> int:
    """Mark any pending applications with excluded senior/lead titles as skipped."""
    skipped_count = 0
    for app in database.get_pending_applications(db_path):
        if is_excluded_role(app["job_title"]):
            database.update_status(app["id"], "skipped", db_path=db_path)
            skipped_count += 1
    return skipped_count


def _build_signature() -> str:
    lines = [config.CANDIDATE_NAME]
    if config.CANDIDATE_PHONE:
        lines.append(f"Phone: {config.CANDIDATE_PHONE}")
    if config.CANDIDATE_LINKEDIN:
        lines.append(f"LinkedIn: {config.CANDIDATE_LINKEDIN}")
    if config.CANDIDATE_GITHUB:
        lines.append(f"GitHub: {config.CANDIDATE_GITHUB}")
    return "\n".join(lines)


def _build_fallback_draft(app: Any) -> tuple[str, str]:
    company = app["company_name"]
    city = app["city"] or "Egypt"
    role = app["job_title"] or "Cybersecurity Intern"
    notes = (app["notes"] if "notes" in app.keys() else None) or ""
    skills = ", ".join(config.CANDIDATE_SKILLS)

    subject = f"Cybersecurity Internship Inquiry - {config.CANDIDATE_NAME} ({company})"

    context_line = (
        f"I have been following {company}'s work ({notes.rstrip('.')}) and am very interested in contributing to your engineering and security team in {city}."
        if notes
        else f"I am writing to express my strong interest in an entry-level {role} opportunity with {company} in {city}."
    )

    body = (
        f"Dear {company} Hiring Team,\n\n"
        f"{context_line} "
        f"I am a motivated cybersecurity student with hands-on foundations in {skills}, and I enjoy analyzing vulnerabilities, automating security tasks, and hardening Linux environments. "
        f"Through practical labs and personal projects, I have built a solid grasp of TCP/IP networking, OWASP Top 10 web security risks, and Python scripting. "
        f"I have attached my CV for your review and would welcome the chance to contribute and learn with your team during an internship.\n\n"
        f"Best regards,\n"
        f"{_build_signature()}"
    )
    return subject, body


def _build_prompt(app: Any) -> str:
    company = app["company_name"]
    city = app["city"] or "Egypt"
    role = app["job_title"] or "Cybersecurity Intern"
    notes = (app["notes"] if "notes" in app.keys() else None) or "Tech / software company"
    skills = ", ".join(config.CANDIDATE_SKILLS)

    return (
        "Write a concise, professional cold internship inquiry email in English.\n"
        f"Candidate Name: {config.CANDIDATE_NAME}\n"
        f"Candidate Core Skills: {skills}\n"
        f"Target Company: {company}\n"
        f"Company City: {city}\n"
        f"Target Role: {role}\n"
        f"Company Context: {notes}\n\n"
        "Requirements:\n"
        "- Body must be 4 to 5 sentences total (concise, polite, authentic, no fluff).\n"
        "- Explicitly mention the candidate's skills: Python, Linux, Networking, and Web Security.\n"
        "- Tailor it specifically to the company and role/context.\n"
        "- Mention that the CV is attached.\n"
        "- Return ONLY valid JSON with keys \"subject\" and \"body\" (plain text body without markdown).\n"
    )


def _parse_ollama_response(raw_text: str, app: Any) -> tuple[str, str] | None:
    cleaned = raw_text.strip()
    if not cleaned:
        return None

    # Strip markdown code fences if the model wrapped JSON
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)

    try:
        data = json.loads(cleaned)
        subject = str(data.get("subject", "")).strip()
        body = str(data.get("body", "")).strip()
        if subject and len(body) >= 60:
            if config.CANDIDATE_NAME and config.CANDIDATE_NAME not in body:
                body = f"{body}\n\nBest regards,\n{_build_signature()}"
            return subject, body
    except (json.JSONDecodeError, TypeError, AttributeError):
        pass

    # Fallback regex extraction for Subject:/Body: plain text responses
    subj_match = re.search(r"^Subject:\s*(.+)$", raw_text, re.MULTILINE | re.IGNORECASE)
    if subj_match:
        subject = subj_match.group(1).strip()
        body = raw_text[subj_match.end():].strip()
        body = re.sub(r"^Body:\s*", "", body, flags=re.IGNORECASE).strip()
        if subject and len(body) >= 60:
            return subject, body

    return None


def generate_email_draft(app: Any) -> tuple[str, str, bool]:
    """
    Generate a tailored internship inquiry email using local Ollama.
    Returns (subject, body, used_ollama).
    """
    payload = {
        "model": config.OLLAMA_MODEL,
        "prompt": _build_prompt(app),
        "stream": False,
        "format": "json",
    }

    try:
        response = requests.post(
            config.OLLAMA_URL,
            json=payload,
            timeout=config.OLLAMA_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
        raw_output = str(data.get("response", ""))
        parsed = _parse_ollama_response(raw_output, app)
        if parsed:
            return parsed[0], parsed[1], True
    except (requests.RequestException, OSError, ValueError, KeyError):
        pass

    subject, body = _build_fallback_draft(app)
    return subject, body, False


def draft_pending_applications(
    db_path: Path | None = None,
    progress_callback: Callable[[int, int, str, bool], None] | None = None,
) -> dict[str, int]:
    """
    Filter senior roles and draft tailored emails for pending records
    that have an hr_email and no draft_body yet.
    """
    filtered_senior = filter_senior_pending_roles(db_path=db_path)
    pending = database.get_pending_for_drafting(db_path=db_path)

    ollama_drafted = 0
    fallback_drafted = 0
    total = len(pending)

    for idx, app in enumerate(pending, start=1):
        subject, body, used_ollama = generate_email_draft(app)
        database.update_draft(app["id"], subject, body, db_path=db_path)
        if used_ollama:
            ollama_drafted += 1
        else:
            fallback_drafted += 1
        if progress_callback:
            progress_callback(idx, total, app["company_name"], used_ollama)

    return {
        "filtered_senior": filtered_senior,
        "total_to_draft": total,
        "ollama_drafted": ollama_drafted,
        "fallback_drafted": fallback_drafted,
    }
