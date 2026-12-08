from alembic import op

revision = "edge_0002"
down_revision = "edge_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX outbox_pending ON outbox(assignment_id, sequence) WHERE receipt IS NULL")
    op.get_context().config.attributes["fault"]("migration_during_ddl")
    op.execute("CREATE INDEX file_stage ON file_record(state)")
    op.get_context().config.attributes["fault"]("migration_pre_revision")
