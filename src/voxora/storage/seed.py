"""Idempotent seed data for Voxora AI e-commerce tenants, staff, customers, orders, and escalations."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from voxora.domain.models import utc_now_iso
from voxora.storage.database import Database, json_dumps


def hash_password(password: str, salt: str = "voxora-ai-salt") -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        120_000,
    ).hex()


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _days_ago_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _days_ahead_date(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")


DEMO_TENANTS = [
    {
        "tenant_id": "novamart",
        "name": "NovaMart Retail",
        "slug": "novamart",
        "sla_target_min": 15,
        "api_key": "vxr_novamart_demo_key",
    },
    {
        "tenant_id": "veloxgear",
        "name": "VeloxGear Store",
        "slug": "veloxgear",
        "sla_target_min": 30,
        "api_key": "vxr_veloxgear_demo_key",
    },
]

DEMO_USERS = [
    ("u-nm-admin", "novamart", "admin@novamart.com", "Aarav Mehta (VP Support)", "admin", "Admin@Voxora!"),
    ("u-nm-lead", "novamart", "lead@novamart.com", "Priya Nair (Support Lead)", "supervisor", "Lead@Voxora!"),
    ("u-nm-agent", "novamart", "agent@novamart.com", "Marcus Chen (Voice Agent)", "agent", "Agent@Voxora!"),
    ("u-nm-viewer", "novamart", "audit@novamart.com", "Elena Vance (QA Auditor)", "viewer", "Audit@Voxora!"),
    ("u-vg-admin", "veloxgear", "ops@veloxgear.com", "Sofia Alvarez (Ops Admin)", "admin", "Ops@Voxora!"),
]

# Demo customers callers can authenticate as during live voice demos:
# - maya.sharma@gmail.com | PIN: 4821 | phone_last4: 7319 (has a processing laptop ORD-88421 -> address change ALLOWED!)
# - rohan.kapoor@gmail.com | PIN: 9104 | phone_last4: 5520 (has a shipped laptop ORD-88109 -> address change BLOCKED, escalate!)
# - alex.rivera@gmail.com | PIN: 3340 | phone_last4: 8844 (has a delivered monitor ORD-87950 -> eligible for return/refund!)
DEMO_CUSTOMERS = [
    ("CUST-1001", "novamart", "maya.sharma@gmail.com", "Maya Sharma", "7319", "4821", "gold", "221 MG Road, Bengaluru 560001"),
    ("CUST-1002", "novamart", "rohan.kapoor@gmail.com", "Rohan Kapoor", "5520", "9104", "silver", "48 Park Street, Mumbai 400016"),
    ("CUST-1003", "novamart", "alex.rivera@gmail.com", "Alex Rivera", "8844", "3340", "platinum", "742 Evergreen Ave, Austin 78701"),
    ("CUST-2001", "veloxgear", "k.kim@veloxgear.io", "Kenji Kim", "2091", "6150", "gold", "19 Harbor Way, Seattle 98101"),
]


def seed_database(db: Database) -> None:
    now = utc_now_iso()
    with db.connection() as conn:
        for t in DEMO_TENANTS:
            conn.execute(
                """
                INSERT OR IGNORE INTO tenants (tenant_id, name, slug, sla_target_min, api_key_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (t["tenant_id"], t["name"], t["slug"], t["sla_target_min"], hash_api_key(t["api_key"]), now),
            )

        for uid, tid, email, name, role, pwd in DEMO_USERS:
            conn.execute(
                """
                INSERT OR IGNORE INTO users (user_id, tenant_id, email, full_name, role, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, tid, email, name, role, hash_password(pwd), now),
            )

        for cid, tid, email, name, last4, pin, tier, addr in DEMO_CUSTOMERS:
            conn.execute(
                """
                INSERT OR IGNORE INTO customers (
                    customer_id, tenant_id, email, full_name, phone_last4,
                    verification_pin_hash, loyalty_tier, default_address, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, tid, email, name, last4, hash_password(pin), tier, addr, now),
            )

        orders = [
            (
                "ORD-88421", "novamart", "CUST-1001",
                "NovaBook Pro 14 Laptop (M3 / 16GB / 512GB)", "laptop", 1, 1299.00,
                "processing", "BlueDart Express", "BD-99482104IN", _days_ahead_date(2),
                "221 MG Road, Bengaluru 560001", _days_ago_iso(3), now,
            ),
            (
                "ORD-88488", "novamart", "CUST-1001",
                "USB-C 100W GaN Charger", "accessory", 1, 49.00,
                "delivered", "BlueDart Express", "BD-99488019IN", _days_ago_iso(1)[:10],
                "221 MG Road, Bengaluru 560001", _days_ago_iso(6), now,
            ),
            (
                "ORD-88109", "novamart", "CUST-1002",
                "AeroSlim 15 Gaming Laptop (RTX 4060)", "laptop", 1, 1549.00,
                "shipped", "FedEx Priority", "FX-771294801", _days_ahead_date(1),
                "48 Park Street, Mumbai 400016", _days_ago_iso(3), now,
            ),
            (
                "ORD-87950", "novamart", "CUST-1003",
                "UltraView 27\" 4K Monitor", "monitor", 1, 429.00,
                "delivered", "UPS Ground", "1Z999AA10123456784", _days_ago_iso(2)[:10],
                "742 Evergreen Ave, Austin 78701", _days_ago_iso(8), now,
            ),
            (
                "ORD-91002", "veloxgear", "CUST-2001",
                "CarbonPro Mechanical Keyboard", "peripheral", 1, 189.00,
                "processing", "DHL Express", "DHL-55201922", _days_ahead_date(3),
                "19 Harbor Way, Seattle 98101", _days_ago_iso(1), now,
            ),
        ]
        for o in orders:
            conn.execute(
                """
                INSERT OR IGNORE INTO orders (
                    order_id, tenant_id, customer_id, product_name, category, quantity,
                    amount_usd, status, carrier, tracking_number, estimated_delivery,
                    shipping_address, ordered_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                o,
            )

        existing_evts = conn.execute("SELECT COUNT(*) AS cnt FROM order_events").fetchone()["cnt"]
        if existing_evts == 0:
            order_events = [
                ("ORD-88421", "novamart", "Order placed & payment authorized", "Online Checkout", _days_ago_iso(3)),
                ("ORD-88421", "novamart", "Inventory reserved at fulfillment center", "Bengaluru Hub #2", _days_ago_iso(2)),
                ("ORD-88421", "novamart", "Awaiting courier pickup — address change still eligible", "Bengaluru Hub #2", _days_ago_iso(0)),
                ("ORD-88109", "novamart", "Order placed & payment authorized", "Online Checkout", _days_ago_iso(3)),
                ("ORD-88109", "novamart", "Packed & handed over to FedEx Priority", "Mumbai Gateway", _days_ago_iso(2)),
                ("ORD-88109", "novamart", "In transit — carrier intercept required for reroute", "Pune Sort Facility", _days_ago_iso(0)),
                ("ORD-87950", "novamart", "Delivered & signed at front desk", "Austin, TX", _days_ago_iso(2)),
                ("ORD-91002", "veloxgear", "Order placed & queued for packing", "Seattle FC", _days_ago_iso(1)),
            ]
            conn.executemany(
                "INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)",
                order_events,
            )

        services = [
            ("orders-api", "novamart", "Order Management API", "operational", 34, "Healthy", now),
            ("shipping-carriers", "novamart", "Carrier Tracking Gateway", "operational", 68, "All carriers syncing nominally", now),
            ("payments", "novamart", "Payments & Refunds Service", "operational", 49, "Healthy", now),
            ("warehouse-wms", "novamart", "Fulfillment WMS", "degraded", 210, "Slightly elevated pack queue in Bengaluru Hub #2", now),
            ("orders-api", "veloxgear", "Velox Order API", "operational", 29, "Healthy", now),
            ("payments", "veloxgear", "Velox Payments", "operational", 41, "Healthy", now),
        ]
        for s in services:
            conn.execute(
                """
                INSERT OR IGNORE INTO service_status (
                    service_id, tenant_id, display_name, status, latency_ms, incident_note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                s,
            )

        sample_tickets = [
            (
                "SUP-1001", "novamart", None,
                "Carrier Intercept Request: ORD-88109 in transit",
                "Customer requested delivery address change after FedEx Priority dispatch. Requires logistics specialist reroute.",
                "P2", "shipping", "escalated", "rohan.kapoor@gmail.com", "logistics-tier2",
                json_dumps(["address-change-policy", "order-tracking-wismo"]),
                "Order already transitioned to 'shipped'. Self-service address update blocked by policy; carrier intercept fee check pending.",
                json_dumps({"seeded": True, "order_id": "ORD-88109"}),
                "seed-sup-1001", now, now,
            ),
            (
                "SUP-1002", "novamart", None,
                "Damaged Box Claim: Monitor ORD-87950",
                "Customer reported cracked outer box upon delivery and requested replacement inspection.",
                "P2", "returns", "open", "alex.rivera@gmail.com", "returns-desk",
                json_dumps(["returns-refunds-warranty"]),
                "",
                json_dumps({"seeded": True, "order_id": "ORD-87950"}),
                "seed-sup-1002", now, now,
            ),
            (
                "SUP-2001", "veloxgear", None,
                "Bulk Invoice Request: ORD-91002",
                "Customer needs VAT-compliant PDF invoice sent after dispatch.",
                "P4", "billing", "open", "k.kim@veloxgear.io", "billing-care",
                json_dumps(["billing-invoices-payments"]),
                "",
                json_dumps({"seeded": True, "order_id": "ORD-91002"}),
                "seed-sup-2001", now, now,
            ),
        ]
        for tk in sample_tickets:
            conn.execute(
                """
                INSERT OR IGNORE INTO tickets (
                    ticket_id, tenant_id, session_id, title, description, severity, category,
                    status, caller_email, assigned_queue, kb_refs_json, rca_draft,
                    handoff_packet_json, idempotency_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tk,
            )
