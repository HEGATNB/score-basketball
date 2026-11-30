from migrations.runner import run_sql

revision = "score000"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    run_sql("000_service_tables.sql")


def downgrade():
    raise NotImplementedError("Restore from the pre-migration backup")
