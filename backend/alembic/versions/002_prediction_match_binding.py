from migrations.runner import run_sql

revision = "score002"
down_revision = "score001"
branch_labels = None
depends_on = None


def upgrade():
    run_sql("002_prediction_match_binding.sql")


def downgrade():
    raise NotImplementedError("Restore from the pre-migration backup")
