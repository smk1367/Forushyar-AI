"""Add isolated AI call analytics, no changes to existing tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision='0009_ai_call_analytics'
down_revision='0008_grandstream_telephony'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('ai_phone_sessions',
        sa.Column('id',postgresql.UUID(as_uuid=True),primary_key=True),
        sa.Column('started_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('ended_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('duration_seconds',sa.Float(),nullable=False),
        sa.Column('end_reason',sa.String(32),nullable=False),
        sa.Column('turns',postgresql.JSONB(),nullable=False),
        sa.Column('quota',postgresql.JSONB(),nullable=False))
    op.create_index('ix_ai_phone_started','ai_phone_sessions',['started_at'])

def downgrade():
    op.drop_table('ai_phone_sessions')
