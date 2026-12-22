"""Brand-scoped data access. Route handlers get tenant data ONLY through this class.

Every query is filtered by brand_id in application code. On PostgreSQL, row-level security
(see app/db/rls.py) enforces the same rule a second time inside the database.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.base import Base


class TenantRepository[M: Base]:
    def __init__(self, session: AsyncSession, model: type[M], brand_id: uuid.UUID) -> None:
        if not hasattr(model, "brand_id"):
            raise TypeError(f"{model.__name__} is not tenant-owned (no brand_id column)")
        self.session = session
        self.model = model
        self.brand_id = brand_id
        self._m: Any = model  # column access without per-model typing

    def query(self) -> Select[M]:
        return select(self.model).where(self._m.brand_id == self.brand_id)

    async def get(self, obj_id: uuid.UUID) -> M | None:
        result = await self.session.execute(self.query().where(self._m.id == obj_id))
        return result.scalar_one_or_none()

    async def get_or_404(self, obj_id: uuid.UUID) -> M:
        obj = await self.get(obj_id)
        if obj is None:
            raise NotFound(f"{self.model.__name__} not found")
        return obj

    async def list(
        self,
        *where: ColumnElement[bool],
        order_by: Any = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[M]:
        q = self.query().where(*where).limit(limit).offset(offset)
        if order_by is not None:
            q = q.order_by(order_by)
        return (await self.session.execute(q)).scalars().all()

    async def first(self, *where: ColumnElement[bool]) -> M | None:
        result = await self.session.execute(self.query().where(*where).limit(1))
        return result.scalars().first()

    async def count(self, *where: ColumnElement[bool]) -> int:
        q = select(func.count()).select_from(self.query().where(*where).subquery())
        return int((await self.session.execute(q)).scalar_one())

    def add(self, obj: M) -> M:
        current = getattr(obj, "brand_id", None)
        if current is not None and current != self.brand_id:
            raise ValueError("Refusing to write a row for a different brand")
        setattr(obj, "brand_id", self.brand_id)  # noqa: B010
        self.session.add(obj)
        return obj

    async def delete(self, obj: M) -> None:
        if getattr(obj, "brand_id", None) != self.brand_id:
            raise NotFound(f"{self.model.__name__} not found")
        await self.session.delete(obj)
