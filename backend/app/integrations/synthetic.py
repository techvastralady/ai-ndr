"""Synthetic NDR generator for mock mode, demos and tests. NO real people.

Phone numbers use the +91 5XXXXXXXXX range: Indian mobile numbers start with 6-9, so these can never ring a
real phone, and the live dialer refuses non-mobile numbers anyway.
"""

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.integrations.reasons import classify_reason
from app.integrations.schemas import (
    NormalizedAddress,
    NormalizedCustomer,
    NormalizedNdr,
    NormalizedOrder,
    NormalizedShipment,
)

FIRST = {
    "hi": ["Aarav", "Priya", "Rohit", "Sunita", "Vikram", "Neha", "Amit", "Pooja", "Rahul", "Kavita"],
    "gu": ["Hetal", "Jignesh", "Krupa", "Bhavesh", "Nirali", "Parth", "Dhruvi", "Mehul", "Komal", "Chirag"],
    "en": ["Anita", "Rajesh", "Meera", "Arjun", "Sneha", "Karan", "Divya", "Nikhil", "Ritu", "Sanjay"],
}
LAST = {
    "hi": ["Sharma", "Verma", "Gupta", "Singh", "Yadav", "Mishra"],
    "gu": ["Patel", "Shah", "Desai", "Mehta", "Joshi", "Parmar"],
    "en": ["Iyer", "Nair", "Reddy", "Kapoor", "Menon", "Das"],
}
CITIES = [
    ("Ahmedabad", "Gujarat", "380015", "hi"),
    ("Surat", "Gujarat", "395007", "hi"),
    ("Vadodara", "Gujarat", "390007", "hi"),
    ("Rajkot", "Gujarat", "360001", "hi"),
    ("Jaipur", "Rajasthan", "302017", "hi"),
    ("Lucknow", "Uttar Pradesh", "226010", "hi"),
    ("Indore", "Madhya Pradesh", "452010", "hi"),
    ("Delhi", "Delhi", "110017", "hi"),
    ("Mumbai", "Maharashtra", "400053", "en"),
    ("Bengaluru", "Karnataka", "560034", "en"),
]
REASONS = [
    "Customer not available at home",
    "Customer ghar pe nahi tha, phone switched off",
    "Customer refused delivery - not interested",
    "Address incomplete, landmark missing",
    "COD amount not ready",
    "Customer asked to deliver kal",
    "Office closed",
    "Customer not at home, gate locked",
    "ग्राहक घर पर नहीं",
    "Customer said nahi chahiye",
]
COURIERS = ["mock-express", "mock-logistics", "mock-courier"]
PRODUCTS = [
    ("Cotton Kurta", 799),
    ("Bluetooth Earbuds", 1499),
    ("Steel Water Bottle", 349),
    ("Running Shoes", 2199),
    ("Saree", 1899),
    ("Phone Cover", 249),
]


def generate_ndrs(
    count: int, *, seed: int | None = None, start_index: int = 0, now: datetime | None = None
) -> list[NormalizedNdr]:
    rng = random.Random(seed)  # noqa: S311 - synthetic test data, not security-sensitive
    now = now or datetime.now(UTC)
    out: list[NormalizedNdr] = []
    for i in range(start_index, start_index + count):
        city, state, pin, lang = rng.choice(CITIES)
        names = "gu" if state == "Gujarat" else lang  # regional names; calls are in Hindi/Hinglish or English
        name = f"{rng.choice(FIRST[names])} {rng.choice(LAST[names])}"
        product, price = rng.choice(PRODUCTS)
        qty = rng.randint(1, 2)
        reason_text = rng.choice(REASONS)
        cod = rng.random() < 0.6
        awb = f"MK{rng.randint(10**9, 10**10 - 1)}"
        out.append(
            NormalizedNdr(
                customer=NormalizedCustomer(
                    name=name,
                    phone=f"+915{rng.randint(10**8, 10**9 - 1)}",
                    preferred_language=lang,
                ),
                order=NormalizedOrder(
                    external_id=f"SYN-{i:06d}",
                    order_number=f"#{100000 + i}",
                    amount=Decimal(price * qty),
                    payment_mode="cod" if cod else "prepaid",
                    address=NormalizedAddress(
                        line1=f"{rng.randint(1, 250)}, Sample Society", city=city, state=state, pincode=pin
                    ),
                    items=[{"name": product, "qty": qty, "price": price}],
                    placed_at=now - timedelta(days=rng.randint(3, 8)),
                ),
                shipment=NormalizedShipment(courier=rng.choice(COURIERS), awb=awb),
                reason=classify_reason(reason_text),
                reason_text=reason_text,
                attempt_number=rng.choice([1, 1, 1, 2]),
                occurred_at=now - timedelta(hours=rng.randint(1, 30)),
                is_synthetic=True,
            )
        )
    return out
