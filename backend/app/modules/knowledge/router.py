"""Module 11: Hospital Management Knowledge Base API (HI 2.0, DEMO_ONLY)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.tables import User
from app.modules.hi2_models import Hi2KnowledgeArticle

router = APIRouter(prefix="/api/v1/knowledge", tags=["医院经营知识库"])


@router.get("")
def list_knowledge_articles(
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Hi2KnowledgeArticle).order_by(Hi2KnowledgeArticle.id.asc())
    if category:
        query = query.filter(Hi2KnowledgeArticle.category == category)
    rows = query.all()
    if q:
        kw = q.strip().lower()
        rows = [
            r
            for r in rows
            if kw in r.title.lower() or kw in r.summary.lower() or kw in r.content.lower()
        ]
    return {
        "demo_only": True,
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "article_code": r.article_code,
                "category": r.category,
                "title": r.title,
                "summary": r.summary,
                "content": r.content,
                "source_ref": r.source_ref,
                "applicable_scope": r.applicable_scope,
                "version": r.version,
                "demo_only": r.demo_only,
            }
            for r in rows
        ],
    }
