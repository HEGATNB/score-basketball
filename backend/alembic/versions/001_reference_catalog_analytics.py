from migrations.runner import run_sql

revision = "score001"
down_revision = "score000"
branch_labels = None
depends_on = None


def upgrade():
    run_sql("001_reference_catalog_analytics.sql")


def downgrade():
    raise NotImplementedError("Restore from the pre-migration backup")
