from app.core.config import Settings
from app.core.phone import is_indian_mobile
from app.telephony.base import CallRequest, LiveCallsBlocked, TelephonyProvider
from app.telephony.mock import MockTelephonyProvider

SIMULATED = {"mock", "simulated"}  # never touch a phone network


def get_provider(settings: Settings) -> TelephonyProvider:
    if settings.telephony_provider == "mock":
        return MockTelephonyProvider()
    if settings.telephony_provider == "simulated":
        from app.telephony.simulated import SimulatedVoiceProvider

        return SimulatedVoiceProvider()
    # Real providers arrive in Phase 7, and only after owner approval of provider, pricing and compliance.
    raise LiveCallsBlocked(f"Telephony provider '{settings.telephony_provider}' is not available/approved")


def assert_call_allowed(settings: Settings, provider: TelephonyProvider, request: CallRequest) -> None:
    """Last safety gate before any call. Mock calls are always allowed; real calls need every switch on."""
    if provider.name in SIMULATED:
        return
    if not settings.telephony_live_calls_enabled:
        raise LiveCallsBlocked("Live calls are disabled (TELEPHONY_LIVE_CALLS_ENABLED=false)")
    if not is_indian_mobile(request.to_phone):
        raise LiveCallsBlocked("Refusing to dial a number that is not a valid Indian mobile")
