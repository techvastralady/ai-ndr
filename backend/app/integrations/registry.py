from app.core.config import Settings
from app.core.crypto import decrypt_json
from app.integrations.base import IntegrationAdapter
from app.integrations.courier import CourierAdapter
from app.integrations.generic_rest import GenericRestAdapter
from app.integrations.mock import MockAdapter
from app.integrations.shopify import ShopifyAdapter
from app.integrations.unicommerce import UnicommerceAdapter
from app.models import IntegrationConfig

ADAPTERS: dict[str, type[IntegrationAdapter]] = {
    a.provider: a for a in (MockAdapter, GenericRestAdapter, CourierAdapter, ShopifyAdapter, UnicommerceAdapter)
}


def build_adapter(config: IntegrationConfig, settings: Settings) -> IntegrationAdapter:
    cls = ADAPTERS[config.provider]
    # Live only if BOTH the integration and the platform allow it (platform default: mock).
    live = config.mode == "live" and settings.integrations_mode == "live"
    return cls(
        settings=config.settings or {},
        credentials=decrypt_json(settings, config.credentials_encrypted),
        live=live,
    )
