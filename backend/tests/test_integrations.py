import base64
import hashlib
import hmac
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.core.crypto import decrypt_json, encrypt_json
from app.core.phone import is_indian_mobile, mask_phone, normalize_phone
from app.core.webhooks import sign, verify
from app.integrations.courier import CourierAdapter
from app.integrations.csv_import import parse_csv, template_csv
from app.integrations.generic_rest import GenericRestAdapter
from app.integrations.mock_actions import simulate_action
from app.integrations.reasons import classify_reason
from app.integrations.schemas import ActionRequest, NormalizedAddress
from app.integrations.shopify import ShopifyAdapter
from app.integrations.synthetic import generate_ndrs
from app.integrations.unicommerce import UnicommerceAdapter
from app.models.enums import ActionStatus, ActionType, NdrReason

FIX = Path(__file__).parent / "fixtures"
S = Settings(_env_file=None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Customer not available at home", NdrReason.CUSTOMER_UNAVAILABLE),
        ("customer ghar pe nahi tha", NdrReason.CUSTOMER_UNAVAILABLE),
        ("ग्राहक घर पर नहीं", NdrReason.CUSTOMER_UNAVAILABLE),
        ("ગ્રાહક ઘરે નથી", NdrReason.CUSTOMER_UNAVAILABLE),
        ("Consignee refused to accept", NdrReason.REFUSED),
        ("mujhe nahi chahiye", NdrReason.REFUSED),
        ("Address incomplete, landmark missing", NdrReason.ADDRESS_ISSUE),
        ("COD amount not ready", NdrReason.COD_NOT_READY),
        ("deliver kal please", NdrReason.CUSTOMER_RESCHEDULED),
        ("Delivered to Kalyan hub", NdrReason.OTHER),  # 'kal' must not match inside 'Kalyan'
        ("promo code applied", NdrReason.OTHER),  # 'cod' must not match inside 'code'
        ("", NdrReason.OTHER),
    ],
)
def test_reason_classifier(text: str, expected: NdrReason) -> None:
    assert classify_reason(text) == expected


def test_reason_code_map_beats_text() -> None:
    assert classify_reason("whatever", "cna", {"CNA": "customer_unavailable"}) == NdrReason.CUSTOMER_UNAVAILABLE


@pytest.mark.parametrize(
    ("raw", "e164"),
    [
        ("98765 43210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("+91-98765-43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+14155550123", "+14155550123"),
        ("12345", None),
        ("", None),
    ],
)
def test_phone_normalisation(raw: str, e164: str | None) -> None:
    assert normalize_phone(raw) == e164


def test_mobile_detection_and_masking() -> None:
    assert is_indian_mobile("+919876543210")
    assert not is_indian_mobile("+915555501234")
    assert mask_phone("+919876543210") == "+91******3210"


def test_synthetic_numbers_can_never_ring_a_real_mobile() -> None:
    items = generate_ndrs(200, seed=1)
    assert all(not is_indian_mobile(i.customer.phone) for i in items)
    assert all(i.is_synthetic for i in items)
    fixed = datetime(2026, 12, 21, tzinfo=UTC)
    assert generate_ndrs(3, seed=7, now=fixed) == generate_ndrs(3, seed=7, now=fixed)  # deterministic


def test_webhook_signature_roundtrip_tamper_and_replay() -> None:
    body = b'{"a":1}'
    header = sign("whsec_test", body, timestamp=1_000_000)
    assert verify("whsec_test", body, header, now=1_000_010)
    assert not verify("whsec_test", b'{"a":2}', header, now=1_000_010)
    assert not verify("other", body, header, now=1_000_010)
    assert not verify("whsec_test", body, header, now=1_000_000 + 301)  # replay window
    assert not verify("whsec_test", body, "garbage", now=1_000_000)
    assert not verify("whsec_test", body, None)


def test_credentials_encryption_roundtrip() -> None:
    token = encrypt_json(S, {"api_token": "abc"})
    assert "abc" not in token
    assert decrypt_json(S, token) == {"api_token": "abc"}
    other = Settings(_env_file=None, app_secret_key="another-secret-key-of-enough-length-123")
    with pytest.raises(ValueError):
        decrypt_json(other, token)


def test_csv_template_parses_cleanly() -> None:
    good, bad = parse_csv(template_csv().encode())
    assert len(good) == 1 and bad == []
    _, ndr = good[0]
    assert ndr.customer.phone == "+915000000001" and ndr.reason == NdrReason.CUSTOMER_UNAVAILABLE


def test_csv_row_errors_reported_by_row_number() -> None:
    rows = [
        "order_id,customer_name,phone,ndr_reason,pincode,payment_mode,amount,attempt,ndr_date,language",
        "A1,Neha Gupta,9876543210,Customer not available,302017,cod,499,1,2026-12-20,hi",
        "A2,,9876543210,refused,302017,cod,499,1,2026-12-20,hi",
        "A3,Amit,12,refused,30201,upi,abc,0,20/20/2026,fr",
        ",,,,,,,,,",
    ]
    good, bad = parse_csv(("\ufeff" + "\n".join(rows)).encode())  # with Excel BOM
    assert [n for n, _ in good] == [2]
    assert [e.row for e in bad] == [3, 4]
    assert "customer_name is required" in bad[0].errors
    assert len(bad[1].errors) >= 6


def test_csv_missing_columns_and_encoding() -> None:
    _, bad = parse_csv(b"order_id,phone\nA,1")
    assert "Missing required column" in bad[0].errors[0]
    _, bad = parse_csv("order_id,customer_name,phone,ndr_reason\n1,Zoë,9876543210,x".encode("utf-16"))
    assert bad[0].errors == ["File must be UTF-8 encoded CSV"]


def test_shopify_hmac_and_mapping() -> None:
    body = (FIX / "shopify_fulfillment_event.json").read_bytes()
    a = ShopifyAdapter(settings={}, credentials={"client_secret": "shpss_test"}, live=False)
    good = base64.b64encode(hmac.new(b"shpss_test", body, hashlib.sha256).digest()).decode()
    assert a.verify_webhook({"X-Shopify-Hmac-Sha256": good}, body, None)
    assert not a.verify_webhook({"X-Shopify-Hmac-Sha256": good}, body + b" ", None)
    [ndr] = a.parse_webhook(json.loads(body))
    assert ndr.order.order_number == "#1042" and ndr.order.payment_mode == "cod"
    assert ndr.customer.phone == "+915555501234" and ndr.order.address.pincode == "380015"
    assert ndr.reason == NdrReason.CUSTOMER_UNAVAILABLE and ndr.shipment and ndr.shipment.awb == "SR123456789"
    assert a.parse_webhook({**json.loads(body), "status": "delivered"}) == []


def test_unicommerce_mapping_skips_non_ndr_packages() -> None:
    a = UnicommerceAdapter(settings={}, credentials={}, live=False)
    [ndr] = a.parse_webhook(json.loads((FIX / "unicommerce_package.json").read_text()))
    assert ndr.order.external_id == "UC-SO-7781" and ndr.attempt_number == 2
    assert ndr.reason == NdrReason.REFUSED and ndr.customer.phone == "+915555502468"


def test_courier_adapter_uses_code_map() -> None:
    a = CourierAdapter(settings={"reason_code_map": {"X9": "address_issue"}}, credentials={}, live=False)
    payload = {
        "awb": "AWB1",
        "courier": "mock-express",
        "order_id": "O1",
        "ndr_reason_code": "X9",
        "ndr_reason": "odd text",
        "customer": {"name": "A", "phone": "9876543210"},
    }
    [ndr] = a.parse_webhook(payload)
    assert ndr.reason == NdrReason.ADDRESS_ISSUE
    assert a.parse_webhook({"awb": "AWB2", "customer": {"phone": "bad"}}) == []


@pytest.mark.parametrize(
    ("days", "expected"),
    [(0, ActionStatus.REJECTED), (1, ActionStatus.CONFIRMED), (8, ActionStatus.REJECTED)],
)
def test_mock_reschedule_rules(days: int, expected: ActionStatus) -> None:
    today = date(2026, 12, 21)  # Monday
    from datetime import timedelta

    req = ActionRequest(
        action_type=ActionType.RESCHEDULE, order_external_id="O1", preferred_date=today + timedelta(days=days)
    )
    assert simulate_action(req, provider="mock", today=today).status == expected


def test_mock_rejects_sunday_and_bad_pincode() -> None:
    today = date(2026, 12, 21)
    sunday = ActionRequest(action_type=ActionType.RESCHEDULE, order_external_id="O1", preferred_date=date(2026, 12, 27))
    assert simulate_action(sunday, provider="mock", today=today).status == ActionStatus.REJECTED
    bad = ActionRequest(
        action_type=ActionType.UPDATE_ADDRESS, order_external_id="O1", new_address=NormalizedAddress(pincode="12")
    )
    assert simulate_action(bad, provider="mock").status == ActionStatus.REJECTED


async def test_unsupported_action_is_reported_not_faked() -> None:
    a = ShopifyAdapter(settings={}, credentials={}, live=False)
    r = await a.submit_action(ActionRequest(action_type=ActionType.REATTEMPT, order_external_id="O1"))
    assert r.status == ActionStatus.UNSUPPORTED


async def test_generic_rest_live_submit_with_mock_transport() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"status": "confirmed", "message": "ok", "reference": "R1"})

    a = GenericRestAdapter(settings={"base_url": "https://oms.example.com"}, credentials={"api_token": "t"}, live=True)
    a.transport = httpx.MockTransport(handler)
    r = await a.submit_action(ActionRequest(action_type=ActionType.REATTEMPT, order_external_id="O1"))
    assert r.status == ActionStatus.CONFIRMED and r.external_ref == "R1"
    assert seen["auth"] == "Bearer t" and seen["body"]["order_external_id"] == "O1"

    a.transport = httpx.MockTransport(lambda req: httpx.Response(500))
    r = await a.submit_action(ActionRequest(action_type=ActionType.REATTEMPT, order_external_id="O1"))
    assert r.status == ActionStatus.FAILED


async def test_generic_rest_refuses_plain_http() -> None:
    a = GenericRestAdapter(settings={"base_url": "http://oms.example.com"}, credentials={}, live=True)
    r = await a.submit_action(ActionRequest(action_type=ActionType.REATTEMPT, order_external_id="O1"))
    assert r.status == ActionStatus.FAILED


def test_dedupe_key_stable() -> None:
    [n] = generate_ndrs(1, seed=3, now=datetime(2026, 12, 21, tzinfo=UTC))
    assert n.dedupe_key("mock") == generate_ndrs(1, seed=3, now=datetime(2026, 12, 22, tzinfo=UTC))[0].dedupe_key(
        "mock"
    )
