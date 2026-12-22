"""Machine-to-machine endpoints authenticated with a brand API key (X-API-Key)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import ApiKeyContext, api_key_auth

router = APIRouter(prefix="/integration/v1", tags=["integration"])


class WhoAmI(BaseModel):
    brand_id: uuid.UUID
    brand_slug: str
    api_key_name: str


@router.get("/whoami", response_model=WhoAmI)
async def whoami(ctx: Annotated[ApiKeyContext, Depends(api_key_auth)]) -> WhoAmI:
    return WhoAmI(brand_id=ctx.brand.id, brand_slug=ctx.brand.slug, api_key_name=ctx.api_key.name)
