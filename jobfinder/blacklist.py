"""Employers whose jobs are never shown. A blacklisted employer's jobs are code-removed with the rule
"blacklisted": the ones stored now, and every one a later run finds (the runner checks the list).

Taking an employer off brings its jobs back where they were: a job the model has read is judged
again from its facts, one it never read goes to the model queue.

A company board that only blacklisted employers post on is blocked: its tier is "blocked" and no run
asks it again. A board another employer also posts on stays collected, so that employer's jobs are
still seen.
"""

from __future__ import annotations

import sqlite3
from typing import Any, NamedTuple

from jobfinder import db, score
from jobfinder.config import Config
from jobfinder.rules import BLACKLISTED, Gazetteer

BLOCKED = (
    "blocked"  # the tier of a company board that only blacklisted employers post on
)

# True for a companies row when the board has postings and every one is a blacklisted employer's.
_ONLY_BLACKLISTED_POST_HERE = """
    EXISTS (SELECT 1 FROM sightings s WHERE s.board_id = companies.id)
    AND NOT EXISTS (
        SELECT 1 FROM sightings s JOIN jobs j ON j.id = s.job_id
        WHERE s.board_id = companies.id
          AND (j.company_norm IS NULL OR j.company_norm NOT IN (SELECT company_norm FROM blacklist))
    )
"""


class Added(NamedTuple):
    hidden: int  # stored jobs that were hidden
    boards_blocked: int


class Removed(NamedTuple):
    restored: int  # jobs that came back
    boards_unblocked: int


def names(conn: sqlite3.Connection) -> frozenset[str]:
    """The blacklisted employers, as dedupe.company_norm keys."""
    return frozenset(
        row["company_norm"]
        for row in conn.execute("SELECT company_norm FROM blacklist")
    )


def sync_boards(conn: sqlite3.Connection) -> tuple[int, int]:
    """Make the boards' tiers match the blacklist: block each board that only blacklisted employers
    post on, and put a blocked board back once that stops being true. Returns (blocked, unblocked).
    A board put back is active: it had postings, and its next run sets its tier from its answer."""
    blocked = conn.execute(
        f"UPDATE companies SET tier = ? WHERE tier NOT IN (?, 'dropped') AND {_ONLY_BLACKLISTED_POST_HERE}",
        (BLOCKED, BLOCKED),
    ).rowcount
    unblocked = conn.execute(
        f"UPDATE companies SET tier = 'active' WHERE tier = ? AND NOT ({_ONLY_BLACKLISTED_POST_HERE})",
        (BLOCKED,),
    ).rowcount
    return blocked, unblocked


def add(conn: sqlite3.Connection, company_norm: str, company: str) -> Added:
    """Blacklist an employer, hide its stored jobs and block the boards only it posts on. A job another
    code rule already removed keeps that rule."""
    now = db.utc_now()
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO blacklist (company_norm, company, added_at) VALUES (?, ?, ?) "
            "ON CONFLICT (company_norm) DO NOTHING",
            (company_norm, company, now),
        )
        hidden = conn.execute(
            "UPDATE jobs SET stage = 'code_removed', removal_rule = ?, removal_quote = ?, changed_at = ? "
            "WHERE company_norm = ? AND stage != 'code_removed'",
            (BLACKLISTED, company, now, company_norm),
        ).rowcount
        boards_blocked, _ = sync_boards(conn)
        return Added(hidden, boards_blocked)


def remove(
    conn: sqlite3.Connection, cfg: Config, gaz: Gazetteer, company_norm: str
) -> Removed | None:
    """Take an employer off the list, bring its jobs back and unblock its boards. Returns None when the
    employer was not on the list."""
    with db.transaction(conn):
        if not conn.execute(
            "DELETE FROM blacklist WHERE company_norm = ?", (company_norm,)
        ).rowcount:
            return None
        jobs = conn.execute(
            "SELECT id, facts FROM jobs WHERE company_norm = ? AND stage = 'code_removed' AND removal_rule = ?",
            (company_norm, BLACKLISTED),
        ).fetchall()
        now = db.utc_now()
        for job in jobs:
            if job["facts"] is None:
                conn.execute(
                    "UPDATE jobs SET stage = 'queued', removal_rule = NULL, removal_quote = NULL, "
                    "changed_at = ? WHERE id = ?",
                    (now, job["id"]),
                )
                continue
            # The stage apply_facts starts from: a failed extraction stored empty facts.
            stage = "extract_failed" if job["facts"] == "{}" else "extracted"
            conn.execute(
                "UPDATE jobs SET stage = ?, changed_at = ? WHERE id = ?",
                (stage, now, job["id"]),
            )
            score.apply_facts(
                conn,
                conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job["id"],)
                ).fetchone(),
                cfg,
                gaz,
            )
        _, boards_unblocked = sync_boards(conn)
        return Removed(len(jobs), boards_unblocked)


def entries(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every blacklisted employer, newest first, with how many jobs it hides and the company boards its
    jobs came from, each with whether it is blocked."""
    boards: dict[str, list[dict[str, Any]]] = {}
    for board in conn.execute(
        "SELECT DISTINCT j.company_norm, c.ats, c.slug, c.tier FROM blacklist b "
        "JOIN jobs j ON j.company_norm = b.company_norm "
        "JOIN sightings s ON s.job_id = j.id "
        "JOIN companies c ON c.id = s.board_id ORDER BY c.ats, c.slug"
    ):
        boards.setdefault(board["company_norm"], []).append(
            {
                "ats": board["ats"],
                "slug": board["slug"],
                "blocked": board["tier"] == BLOCKED,
            }
        )
    return [
        dict(row) | {"boards": boards.get(row["company_norm"], [])}
        for row in conn.execute(
            "SELECT b.company_norm, b.company, b.added_at, "
            "(SELECT COUNT(*) FROM jobs j WHERE j.company_norm = b.company_norm AND j.removal_rule = ?) AS hidden "
            "FROM blacklist b ORDER BY b.added_at DESC",
            (BLACKLISTED,),
        )
    ]
