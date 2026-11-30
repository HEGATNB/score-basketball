from migrations.runner import run_sql

revision = "score004"
down_revision = "score003"
branch_labels = None
depends_on = None


def upgrade():
    run_sql("004_typed_game_dates.sql")


def downgrade():
    raise NotImplementedError("Restore from the pre-migration backup")
