"""add shop_prospects and banner fields

Revision ID: e1112c5f4682
Revises: d0005b4e3571
Create Date: 2026-08-03 16:30:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'e1112c5f4682'
down_revision = 'd0005b4e3571'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('shop_prospects',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('shop_name', sa.String(length=150), nullable=True),
        sa.Column('address', sa.String(length=300), nullable=True),
        sa.Column('phone_number', sa.String(length=20), nullable=True),
        sa.Column('gst_number', sa.String(length=30), nullable=True),
        sa.Column('banner_image_url', sa.String(length=500), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_shop_prospects_phone_number'), 'shop_prospects', ['phone_number'], unique=False)
    op.create_index(op.f('ix_shop_prospects_status'), 'shop_prospects', ['status'], unique=False)

    op.add_column('shops', sa.Column('gst_number', sa.String(length=30), nullable=True))
    op.add_column('shops', sa.Column('banner_image_url', sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column('shops', 'banner_image_url')
    op.drop_column('shops', 'gst_number')
    op.drop_index(op.f('ix_shop_prospects_status'), table_name='shop_prospects')
    op.drop_index(op.f('ix_shop_prospects_phone_number'), table_name='shop_prospects')
    op.drop_table('shop_prospects')
