"""Store an uploaded order export: customers (phone, name), orders (address, amount, items) and tracking numbers.

Upserts, never duplicates: a customer is found by phone, an order by its order number (whatever source created it),
a shipment by its tracking number. No NDR event or call is created here.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.order_export import ExportOrder
from app.models import Customer, Order, Shipment
from app.tenancy.repository import TenantRepository

SOURCE = "order_file"


@dataclass
class OrderImportResult:
    orders_created: int = 0
    orders_updated: int = 0
    customers_created: int = 0
    shipments_added: int = 0


async def import_orders(session: AsyncSession, brand_id: uuid.UUID, orders: list[ExportOrder]) -> OrderImportResult:
    customers = TenantRepository(session, Customer, brand_id)
    order_repo = TenantRepository(session, Order, brand_id)
    shipments = TenantRepository(session, Shipment, brand_id)
    res = OrderImportResult()
    for x in orders:
        c = await customers.first(Customer.phone == x.phone)
        if c is None:
            c = customers.add(Customer(phone=x.phone, name=x.name, email=x.email))
            res.customers_created += 1
        else:
            c.name = x.name or c.name
            c.email = x.email or c.email
        await session.flush()

        o = await order_repo.first(
            or_(Order.order_number == x.order_number, Order.order_number == f"#{x.order_number}")
        )
        if o is None:
            o = order_repo.add(
                Order(source=SOURCE, external_id=x.order_number, order_number=x.order_number, customer_id=c.id)
            )
            res.orders_created += 1
        else:
            res.orders_updated += 1
        o.customer_id = c.id
        o.address_line1 = x.address1 or o.address_line1 or ""
        o.address_line2 = x.address2 or o.address_line2
        o.city, o.state = x.city or o.city or "", x.state or o.state or ""
        o.pincode = x.pincode or o.pincode or ""
        if x.amount:
            o.amount, o.payment_mode = x.amount, x.payment_mode
        o.items = x.items or o.items or []
        await session.flush()

        if x.awb and await shipments.first(Shipment.awb == x.awb) is None:
            shipments.add(Shipment(order_id=o.id, courier=x.courier, awb=x.awb, status="in_transit"))
            res.shipments_added += 1
            await session.flush()
    return res
