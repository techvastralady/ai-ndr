"""Import every model so Base.metadata is complete (used by Alembic and tests)."""

from app.models.api_key import ApiKey
from app.models.audit import AuditLog
from app.models.brand import Brand
from app.models.lab import (
    BenchmarkRun,
    CatalogModel,
    ConsentRecord,
    Dataset,
    DatasetItem,
    DatasetVersion,
    ModelVersion,
)
from app.models.ndr import (
    CallAttempt,
    CallTask,
    Campaign,
    Customer,
    DeliveryAction,
    ImportJob,
    IntegrationConfig,
    NdrEvent,
    OptOut,
    Order,
    Shipment,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.models.settings import BrandSettings
from app.models.user import Membership, RefreshToken, User

__all__ = [
    "BenchmarkRun",
    "BrandSettings",
    "CatalogModel",
    "ConsentRecord",
    "Dataset",
    "DatasetItem",
    "DatasetVersion",
    "ModelVersion",
    "ApiKey",
    "AuditLog",
    "Brand",
    "CallAttempt",
    "CallTask",
    "Campaign",
    "Customer",
    "DeliveryAction",
    "ImportJob",
    "IntegrationConfig",
    "Membership",
    "NdrEvent",
    "OptOut",
    "Order",
    "RefreshToken",
    "Shipment",
    "User",
    "WebhookDelivery",
    "WebhookEndpoint",
]

# Tables protected by PostgreSQL row-level security (must all have a brand_id column).
RLS_TABLES = (
    "api_keys",
    "audit_logs",
    "customers",
    "orders",
    "shipments",
    "ndr_events",
    "delivery_actions",
    "campaigns",
    "call_tasks",
    "call_attempts",
    "opt_outs",
    "integration_configs",
    "webhook_endpoints",
    "webhook_deliveries",
    "import_jobs",
    "datasets",
    "dataset_items",
    "consent_records",
    "dataset_versions",
    "model_versions",
    "benchmark_runs",
    "brand_settings",
)
