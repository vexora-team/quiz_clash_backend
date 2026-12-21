"""add coin_packages and payment_methods tables

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-21 12:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    coin_packages_table = op.create_table(
        "coin_packages",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("subtitle", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("coins", sa.Integer(), nullable=False),
        sa.Column("price_mmk", sa.Integer(), nullable=False),
        sa.Column("badge", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("badge_tone", sa.String(length=20), nullable=False, server_default="none"),
        sa.Column("featured", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("perks_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
    )
    op.create_index("ix_coin_packages_id", "coin_packages", ["id"], unique=False)
    op.create_index("ix_coin_packages_slug", "coin_packages", ["slug"], unique=True)

    payment_methods_table = op.create_table(
        "payment_methods",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("provider_key", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("account_name", sa.String(length=120), nullable=False),
        sa.Column("account_number", sa.String(length=60), nullable=False),
        sa.Column("qr_image", sa.Text(), nullable=True),
        sa.Column("note", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("accent_color", sa.String(length=20), nullable=False, server_default="#3B62D6"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
    )
    op.create_index("ix_payment_methods_id", "payment_methods", ["id"], unique=False)
    op.create_index(
        "ix_payment_methods_provider_key", "payment_methods", ["provider_key"], unique=True
    )

    op.bulk_insert(
        coin_packages_table,
        [
            {
                "slug": "starter_pack",
                "name": "Starter Pack",
                "subtitle": "A simple first top-up for trying more quiz styles.",
                "coins": 25,
                "price_mmk": 2500,
                "badge": "",
                "badge_tone": "none",
                "featured": False,
                "perks_json": json.dumps(
                    [
                        "About 1–2 mixed quizzes",
                        "Instant balance update after approval",
                        "Payment slip supported",
                    ]
                ),
                "is_active": True,
                "sort_order": 1,
            },
            {
                "slug": "standard_pack",
                "name": "Standard Pack",
                "subtitle": "The best everyday option for regular study sessions.",
                "coins": 60,
                "price_mmk": 5000,
                "badge": "MOST POPULAR",
                "badge_tone": "primary",
                "featured": True,
                "perks_json": json.dumps(
                    [
                        "About 4 mixed quizzes",
                        "Better value than Starter",
                        "Payment slip supported",
                    ]
                ),
                "is_active": True,
                "sort_order": 2,
            },
            {
                "slug": "pro_pack",
                "name": "Pro Pack",
                "subtitle": "More room for exam preparation and advanced questions.",
                "coins": 150,
                "price_mmk": 10000,
                "badge": "",
                "badge_tone": "none",
                "featured": False,
                "perks_json": json.dumps(
                    [
                        "About 10 mixed quizzes",
                        "Best value for frequent users",
                        "Payment slip supported",
                    ]
                ),
                "is_active": True,
                "sort_order": 3,
            },
            {
                "slug": "mega_pack",
                "name": "Mega Pack",
                "subtitle": "A high-value bundle for heavy quiz generation.",
                "coins": 350,
                "price_mmk": 20000,
                "badge": "BEST VALUE",
                "badge_tone": "dark",
                "featured": False,
                "perks_json": json.dumps(
                    [
                        "About 23 mixed quizzes",
                        "Lowest cost per coin",
                        "Payment slip supported",
                    ]
                ),
                "is_active": True,
                "sort_order": 4,
            },
        ],
    )

    op.bulk_insert(
        payment_methods_table,
        [
            {
                "provider_key": "kbzpay",
                "name": "KBZPay",
                "account_name": "QuizClash Official",
                "account_number": "09-7700-11223",
                "qr_image": None,
                "note": "Scan QR in KBZPay app and include your QuizClash email in memo.",
                "accent_color": "#1E64D8",
                "is_active": True,
                "sort_order": 1,
            },
            {
                "provider_key": "wavepay",
                "name": "WavePay",
                "account_name": "QuizClash Official",
                "account_number": "09-7900-33445",
                "qr_image": None,
                "note": "Upload screenshot showing the WavePay transaction ID clearly.",
                "accent_color": "#EAB308",
                "is_active": True,
                "sort_order": 2,
            },
            {
                "provider_key": "ayapay",
                "name": "AYA Pay",
                "account_name": "QuizClash Official",
                "account_number": "09-4400-55667",
                "qr_image": None,
                "note": "Scan AYA Pay QR and attach the payment receipt photo.",
                "accent_color": "#D92D3A",
                "is_active": True,
                "sort_order": 3,
            },
            {
                "provider_key": "uabpay",
                "name": "UAB Pay",
                "account_name": "QuizClash Official",
                "account_number": "09-9900-88776",
                "qr_image": None,
                "note": "Scan UAB Pay QR and enter the 6+ digit reference number.",
                "accent_color": "#16A34A",
                "is_active": True,
                "sort_order": 4,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_payment_methods_provider_key", table_name="payment_methods")
    op.drop_index("ix_payment_methods_id", table_name="payment_methods")
    op.drop_table("payment_methods")

    op.drop_index("ix_coin_packages_slug", table_name="coin_packages")
    op.drop_index("ix_coin_packages_id", table_name="coin_packages")
    op.drop_table("coin_packages")
