"""Saves and reads rulebook versions (like a Spring @Repository): the only place with SQL for
rules. Services get and give `Rulebook` (models.py), never table rows.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError
from app.rules.domain.models import Rule, Rulebook
from app.rules.persistence.tables import (
    ParameterRow,
    RulebookVersionRow,
    RuleReviewRow,
    RuleRow,
)


@dataclass(frozen=True)
class RulebookVersion:
    version: int  # 1, 2, 3… (not the row's id)
    approved_at: datetime  # UTC
    note: str | None
    rulebook: Rulebook


@dataclass(frozen=True)
class RuleReview:
    """The reviewer's decision on one suggested rule, and the judge's verdict on it."""

    rule: Rule
    judge_verdict: str | None  # correct, incorrect, uncertain; None: not judged
    judge_reasoning: str | None
    approved: bool


@dataclass(frozen=True)
class ReviewCount:
    judge_verdict: str | None
    approved: bool
    count: int


class RulebookVersionConflictError(ConflictError):
    """Two saves at the same moment got the same version. Answered with 409; saving again
    gives the next version."""


class RulebookRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self._sessions = sessions

    async def save_new_version(
        self, rulebook: Rulebook, note: str | None = None, reviews: list[RuleReview] = ()
    ) -> RulebookVersion:
        """Save the whole rulebook as the next version (1 if there's none yet), with the
        reviewer's decisions on the suggested rules, in one transaction."""
        try:
            async with self._sessions.begin() as session:
                latest = await session.scalar(select(func.max(RulebookVersionRow.version)))
                row = _to_row(rulebook, (latest or 0) + 1, note)
                session.add(row)
                session.add_all(_to_review_row(review, row.version) for review in reviews)
        except IntegrityError as error:  # the unique version: someone saved at the same moment
            raise RulebookVersionConflictError(
                "Another version was saved at the same time; save again"
            ) from error
        return _to_version(row)

    async def get_current(self) -> RulebookVersion | None:
        """The newest version, or None before the first save."""
        query = _with_children(select(RulebookVersionRow)).order_by(
            RulebookVersionRow.version.desc()
        )
        async with self._sessions() as session:
            row = await session.scalar(query.limit(1))
        return _to_version(row) if row else None

    async def count_reviews(self) -> list[ReviewCount]:
        """How many suggested rules were approved / rejected, per judge verdict."""
        query = select(RuleReviewRow.judge_verdict, RuleReviewRow.approved, func.count()).group_by(
            RuleReviewRow.judge_verdict, RuleReviewRow.approved
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [
            ReviewCount(judge_verdict=verdict, approved=approved, count=count)
            for verdict, approved, count in rows
        ]

    async def get_version(self, version: int) -> RulebookVersion | None:
        query = _with_children(select(RulebookVersionRow)).where(
            RulebookVersionRow.version == version
        )
        async with self._sessions() as session:
            row = await session.scalar(query)
        return _to_version(row) if row else None


def _with_children(query):
    # Load parameters and rules in the same session (async can't load them lazily later)
    return query.options(
        selectinload(RulebookVersionRow.parameters), selectinload(RulebookVersionRow.rules)
    )


def _to_row(rulebook: Rulebook, version: int, note: str | None) -> RulebookVersionRow:
    return RulebookVersionRow(
        version=version,
        approved_at=datetime.now(UTC).replace(tzinfo=None),  # stored as UTC
        note=note,
        parameters=[
            ParameterRow(
                name=p.name,
                kind=p.kind,
                value_type=p.value_type,
                description=p.description,
                allowed_values=p.allowed_values,
                unit=p.unit,
            )
            for p in rulebook.parameters
        ],
        rules=[
            RuleRow(
                name=r.name,
                description=r.description,
                rule_type=r.rule_type,
                conditions=(
                    r.conditions.model_dump(mode="json", exclude_none=True)
                    if r.conditions
                    else None
                ),
                outcome=r.outcome,
                source=r.source.model_dump(mode="json"),
            )
            for r in rulebook.rules
        ],
    )


def _to_review_row(review: RuleReview, version: int) -> RuleReviewRow:
    return RuleReviewRow(
        rulebook_version=version,
        document=review.rule.source.document,
        rule_name=review.rule.name,
        rule=review.rule.model_dump(mode="json", exclude_none=True),
        judge_verdict=review.judge_verdict,
        judge_reasoning=review.judge_reasoning,
        approved=review.approved,
        reviewed_at=datetime.now(UTC).replace(tzinfo=None),  # stored as UTC
    )


def _to_version(row: RulebookVersionRow) -> RulebookVersion:
    # Back through the pydantic models, so a stored rulebook is checked like a new one
    rulebook = Rulebook.model_validate(
        {
            "parameters": [
                {
                    "name": p.name,
                    "kind": p.kind,
                    "value_type": p.value_type,
                    "description": p.description,
                    "allowed_values": p.allowed_values,
                    "unit": p.unit,
                }
                for p in row.parameters
            ],
            "rules": [
                {
                    "name": r.name,
                    "description": r.description,
                    "rule_type": r.rule_type,
                    "conditions": r.conditions,
                    "outcome": r.outcome,
                    "source": r.source,
                }
                for r in row.rules
            ],
        }
    )
    return RulebookVersion(row.version, row.approved_at.replace(tzinfo=UTC), row.note, rulebook)
