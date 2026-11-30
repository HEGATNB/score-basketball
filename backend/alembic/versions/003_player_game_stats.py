from migrations.runner import run_sql

revision = "score003"
down_revision = "score002"
branch_labels = None
depends_on = None


def upgrade():
    run_sql("003_player_game_stats.sql")


def downgrade():
    raise NotImplementedError("Restore from the pre-migration backup")
