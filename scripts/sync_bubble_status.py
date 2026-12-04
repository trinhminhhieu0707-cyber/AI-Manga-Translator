"""
One-time, idempotent cleanup script to synchronize persisted `bubbles.status` and
`bubbles.geometry["review_reasons"]` with `resolve_bubble_review_state` (the
single source of truth).

Safe to re-run at any time. Does not modify `updated_at` on unchanged rows.

Usage:
    .\\backend\\.venv\\Scripts\\python.exe .\\scripts\\sync_bubble_status.py
    .\\backend\\.venv\\Scripts\\python.exe .\\scripts\\sync_bubble_status.py --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Default DATABASE_URL ("sqlite:///./comic_translator.db") is relative to backend/.
os.chdir(BACKEND_DIR)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.bubble import Bubble  # noqa: E402
from app.services.bubble_service import sync_bubble_review_state  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync persisted Bubble.status and review_reasons.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect mismatches without committing changes.")
    args = parser.parse_args()

    settings = get_settings()
    db = SessionLocal()
    scanned = 0
    updated_status = 0
    updated_reasons = 0

    try:
        bubbles = list(
            db.scalars(
                select(Bubble)
                .options(selectinload(Bubble.ocr_results))
                .order_by(Bubble.page_id.asc(), Bubble.reading_order.asc())
            ).all()
        )
        for b in bubbles:
            scanned += 1
            old_status = b.status
            old_reasons = list((b.geometry or {}).get("review_reasons") or [])

            _nr, new_reasons, _ip = sync_bubble_review_state(b, settings)

            status_changed = b.status != old_status
            reasons_changed = new_reasons != old_reasons
            if status_changed or reasons_changed:
                if status_changed:
                    updated_status += 1
                if reasons_changed:
                    updated_reasons += 1
                print(
                    f"[SYNC] page={b.page_id[:8]} #{b.reading_order} ({b.id[:8]}): "
                    f"status {old_status!r} -> {b.status!r}, reasons {old_reasons} -> {new_reasons}"
                )

        if args.dry_run:
            db.rollback()
            print(
                f"Dry-run complete: scanned={scanned}, "
                f"status_mismatches={updated_status}, reason_mismatches={updated_reasons} (no changes committed)."
            )
        else:
            db.commit()
            print(
                f"Sync complete: scanned={scanned}, "
                f"updated_status={updated_status}, updated_reasons={updated_reasons}."
            )
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

