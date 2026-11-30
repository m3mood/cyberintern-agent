from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import config


def _norm(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


@contextmanager
def get_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_name TEXT NOT NULL,
                city TEXT NOT NULL,
                job_title TEXT,
                source TEXT,
                source_url TEXT,
                hr_email TEXT,
                notes TEXT,
                draft_subject TEXT,
                draft_body TEXT,
                status TEXT DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'sent', 'skipped')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                sent_at TIMESTAMP,
                UNIQUE(company_name, job_title, hr_email)
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_company_hr_email
            ON applications (LOWER(TRIM(company_name)), LOWER(TRIM(hr_email)))
            WHERE hr_email IS NOT NULL AND TRIM(hr_email) != ''
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_company_title_no_email
            ON applications (LOWER(TRIM(company_name)), LOWER(TRIM(job_title)))
            WHERE (hr_email IS NULL OR TRIM(hr_email) = '')
              AND job_title IS NOT NULL AND TRIM(job_title) != ''
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_source_url
            ON applications (LOWER(TRIM(source_url)))
            WHERE source_url IS NOT NULL AND TRIM(source_url) != ''
            """
        )


def _find_duplicate(
    conn: sqlite3.Connection,
    company_name: str,
    job_title: str | None,
    hr_email: str | None,
    source_url: str | None,
) -> bool:
    if hr_email:
        row = conn.execute(
            """
            SELECT id FROM applications
            WHERE LOWER(TRIM(company_name)) = LOWER(?)
              AND LOWER(TRIM(hr_email)) = LOWER(?)
            LIMIT 1
            """,
            (company_name, hr_email),
        ).fetchone()
        if row:
            return True

    if source_url:
        row = conn.execute(
            """
            SELECT id FROM applications
            WHERE LOWER(TRIM(source_url)) = LOWER(?)
            LIMIT 1
            """,
            (source_url,),
        ).fetchone()
        if row:
            return True

    if job_title:
        row = conn.execute(
            """
            SELECT id FROM applications
            WHERE LOWER(TRIM(company_name)) = LOWER(?)
              AND LOWER(TRIM(job_title)) = LOWER(?)
              AND (
                  ? IS NULL
                  OR hr_email IS NULL
                  OR TRIM(hr_email) = ''
              )
            LIMIT 1
            """,
            (company_name, job_title, hr_email),
        ).fetchone()
        if row:
            return True

    return False


def insert_application(
    company_name: str,
    city: str,
    job_title: str | None = None,
    source: str | None = None,
    source_url: str | None = None,
    hr_email: str | None = None,
    notes: str | None = None,
    status: str = "pending",
    db_path: Path | None = None,
) -> tuple[bool, int | None, str]:
    clean_company = _norm(company_name)
    clean_city = _norm(city) or "Cairo"
    clean_title = _norm(job_title)
    clean_source = _norm(source)
    clean_url = _norm(source_url)
    clean_email = _norm(hr_email)
    clean_notes = _norm(notes)

    if not clean_company:
        return False, None, "missing_company"

    with get_connection(db_path) as conn:
        if _find_duplicate(conn, clean_company, clean_title, clean_email, clean_url):
            return False, None, "duplicate"

        try:
            cursor = conn.execute(
                """
                INSERT INTO applications (
                    company_name, city, job_title, source, source_url, hr_email, notes, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_company,
                    clean_city,
                    clean_title,
                    clean_source,
                    clean_url,
                    clean_email,
                    clean_notes,
                    status,
                ),
            )
            return True, cursor.lastrowid, "inserted"
        except sqlite3.IntegrityError:
            return False, None, "duplicate"


def get_application_by_id(app_id: int, db_path: Path | None = None) -> sqlite3.Row | None:
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT * FROM applications WHERE id = ?",
            (app_id,),
        ).fetchone()


def get_pending_for_drafting(db_path: Path | None = None) -> list[sqlite3.Row]:
    with get_connection(db_path) as conn:
        return conn.execute(
            """
            SELECT * FROM applications
            WHERE status = 'pending'
              AND hr_email IS NOT NULL
              AND TRIM(hr_email) != ''
              AND (draft_body IS NULL OR TRIM(draft_body) = '')
            ORDER BY id ASC
            """
        ).fetchall()


def get_pending_applications(db_path: Path | None = None) -> list[sqlite3.Row]:
    with get_connection(db_path) as conn:
        return conn.execute(
            """
            SELECT * FROM applications
            WHERE status = 'pending'
            ORDER BY
                CASE WHEN hr_email IS NOT NULL AND TRIM(hr_email) != '' THEN 0 ELSE 1 END,
                id ASC
            """
        ).fetchall()


def list_applications(
    status: str | None = None,
    city: str | None = None,
    db_path: Path | None = None,
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    params: list[str] = []

    if status:
        clauses.append("LOWER(status) = LOWER(?)")
        params.append(status.strip())
    if city:
        clauses.append("LOWER(city) LIKE LOWER(?)")
        params.append(f"%{city.strip()}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(db_path) as conn:
        return conn.execute(
            f"SELECT * FROM applications {where_sql} ORDER BY id DESC",
            params,
        ).fetchall()


def update_draft(
    app_id: int,
    subject: str,
    body: str,
    db_path: Path | None = None,
) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE applications
            SET draft_subject = ?, draft_body = ?
            WHERE id = ?
            """,
            (subject.strip(), body.strip(), app_id),
        )


def update_status(
    app_id: int,
    status: str,
    db_path: Path | None = None,
) -> None:
    with get_connection(db_path) as conn:
        if status == "sent":
            conn.execute(
                """
                UPDATE applications
                SET status = 'sent', sent_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (app_id,),
            )
        else:
            conn.execute(
                """
                UPDATE applications
                SET status = ?
                WHERE id = ?
                """,
                (status, app_id),
            )


def get_sent_today_count(db_path: Path | None = None) -> int:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM applications
            WHERE status = 'sent'
              AND hr_email IS NOT NULL
              AND TRIM(hr_email) != ''
              AND sent_at IS NOT NULL
              AND DATE(sent_at, 'localtime') = DATE('now', 'localtime')
            """
        ).fetchone()
        return int(row["cnt"]) if row else 0


def get_dashboard_stats(db_path: Path | None = None) -> dict[str, int]:
    with get_connection(db_path) as conn:
        cairo_row = conn.execute(
            """
            SELECT COUNT(DISTINCT LOWER(TRIM(company_name))) AS cnt
            FROM applications
            WHERE LOWER(city) LIKE '%cairo%'
              AND status != 'skipped'
            """
        ).fetchone()
        assiut_row = conn.execute(
            """
            SELECT COUNT(DISTINCT LOWER(TRIM(company_name))) AS cnt
            FROM applications
            WHERE (LOWER(city) LIKE '%assiut%' OR LOWER(city) LIKE '%asyut%')
              AND status != 'skipped'
            """
        ).fetchone()
        counts = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped
            FROM applications
            """
        ).fetchone()
        sent_today_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM applications
            WHERE status = 'sent'
              AND hr_email IS NOT NULL
              AND TRIM(hr_email) != ''
              AND sent_at IS NOT NULL
              AND DATE(sent_at, 'localtime') = DATE('now', 'localtime')
            """
        ).fetchone()
        sent_today = int(sent_today_row["cnt"] or 0) if sent_today_row else 0

        return {
            "cairo_total": int(cairo_row["cnt"] or 0) if cairo_row else 0,
            "assiut_total": int(assiut_row["cnt"] or 0) if assiut_row else 0,
            "sent_today": sent_today,
            "total": int(counts["total"] or 0) if counts else 0,
            "pending": int(counts["pending"] or 0) if counts else 0,
            "approved": int(counts["approved"] or 0) if counts else 0,
            "sent": int(counts["sent"] or 0) if counts else 0,
            "skipped": int(counts["skipped"] or 0) if counts else 0,
        }
