import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from app.api.deps import BrandContext, SessionDep, brand_access, client_ip
from app.core.rbac import Permission
from app.models import BenchmarkRun
from app.schemas.common import ORMModel
from app.schemas.lab import ModelOut
from app.services import audit
from app.services import benchmarks as svc
from app.tenancy.repository import TenantRepository

router = APIRouter(prefix="/brands/{brand_id}/benchmarks", tags=["ai lab"])
Lab = Annotated[BrandContext, Depends(brand_access(Permission.AI_LAB_MANAGE))]


class ImportIn(BaseModel):
    report: dict[str, Any]
    catalog_model_id: uuid.UUID | None = None
    notes: str = Field(default="", max_length=2000)


class RunOut(ORMModel):
    id: uuid.UUID
    run_id: str
    task: str
    engine: str
    model_id: str
    catalog_model_id: uuid.UUID | None
    is_mock: bool
    dataset_name: str | None
    dataset_license: str | None
    manifest_sha256: str | None
    items: int
    headline: dict[str, Any]
    hardware: dict[str, Any]
    notes: str
    created_at: datetime


class RunDetail(RunOut):
    report: dict[str, Any]


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)


@router.get("", response_model=list[RunOut])
async def list_runs(ctx: Lab, session: SessionDep, task: str | None = None) -> list[BenchmarkRun]:
    return list(
        await TenantRepository(session, BenchmarkRun, ctx.brand_id).list(
            *([BenchmarkRun.task == task] if task else []), order_by=BenchmarkRun.created_at.desc()
        )
    )


@router.post("", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def import_run(body: ImportIn, request: Request, ctx: Lab, session: SessionDep) -> BenchmarkRun:
    run = await svc.import_report(
        session,
        ctx.brand_id,
        body.report,
        catalog_model_id=body.catalog_model_id,
        notes=body.notes,
        user_id=ctx.user.id,
    )
    audit.record(
        session,
        "lab.benchmark_imported",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="benchmark_run",
        resource_id=run.id,
        ip=client_ip(request),
        details={"task": run.task, "model": run.model_id, "mock": run.is_mock},
    )
    await session.commit()
    return run


@router.get("/{run_pk}", response_model=RunDetail)
async def get_run(run_pk: uuid.UUID, ctx: Lab, session: SessionDep) -> BenchmarkRun:
    return await TenantRepository(session, BenchmarkRun, ctx.brand_id).get_or_404(run_pk)


@router.post("/{run_pk}/register", response_model=ModelOut, status_code=status.HTTP_201_CREATED)
async def register(run_pk: uuid.UUID, body: RegisterIn, request: Request, ctx: Lab, session: SessionDep) -> Any:
    run = await TenantRepository(session, BenchmarkRun, ctx.brand_id).get_or_404(run_pk)
    mv = await svc.register_from_run(session, run, body.name, ctx.user.id)
    audit.record(
        session,
        "lab.model_registered",
        brand_id=ctx.brand_id,
        actor_user_id=ctx.user.id,
        resource_type="model_version",
        resource_id=mv.id,
        ip=client_ip(request),
        details={"from_benchmark": run.run_id, "name": mv.name, "version": mv.version},
    )
    await session.commit()
    return mv
