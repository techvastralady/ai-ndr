"""Map an NDR to the agent kit's reason code (N00-N16)."""

import structlog

from app.models.enums import NdrReason

log = structlog.get_logger()

FALLBACK = {
    NdrReason.CUSTOMER_UNAVAILABLE: "N01",
    NdrReason.REFUSED: "N05",
    NdrReason.ADDRESS_ISSUE: "N03",
    NdrReason.COD_NOT_READY: "N06",
    NdrReason.CUSTOMER_RESCHEDULED: "N07",
    NdrReason.PREMISES_CLOSED: "N09",
    NdrReason.OTHER: "N00",
}


def reason_code_for(reason: NdrReason | str, remark: str | None) -> str:
    """Courier remark via the kit's courier_remark_map first; our normalised reason as the fallback."""
    if remark:
        try:
            from app.agent.kit import get_kit

            code = get_kit().remark_to_reason(remark)
            if code:
                return code
        except (OSError, ValueError) as exc:  # kit missing in this deployment: fall back, never break ingest
            log.warning("agent_kit_unavailable", error=str(exc))
    try:
        return FALLBACK[NdrReason(reason)]
    except ValueError:
        return "N00"
