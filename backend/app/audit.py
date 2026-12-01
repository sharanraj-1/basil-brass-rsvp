from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from .models import AuditLog


def audit(s: Session, actor: str, action: str, *, event_id: Optional[int] = None, guest_id: Optional[int] = None, **detail: Any) -> None:
    s.add(AuditLog(actor=actor, action=action, event_id=event_id, guest_id=guest_id, detail=detail))
