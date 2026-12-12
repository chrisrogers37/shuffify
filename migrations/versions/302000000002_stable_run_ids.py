"""Keep SQLite from reusing an erased execution's public run ID."""

from alembic import op

revision = "302000000002"
down_revision = "302000000001"
branch_labels = None
depends_on = None


def _configure_rowids(autoincrement):
    conn = op.get_bind()
    if conn.dialect.name != "sqlite":
        return

    # SQLite changes this PK option by rebuilding the table. Its DROP applies
    # foreign-key actions even in a batch migration. Temporarily detach and
    # restore the two nullable inbound references within the same transaction.
    # The first DML starts a write transaction with SQLite's legacy driver.
    refs = (("playlist_snapshots", "job_execution_id"), ("workspace_feed_events", "execution_id"))
    conn.exec_driver_sql("UPDATE job_executions SET id = id WHERE 0")
    for table, column in refs:
        conn.exec_driver_sql(f"CREATE TEMP TABLE saved_{table}_run (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL)")
        conn.exec_driver_sql(
            f"INSERT INTO saved_{table}_run SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL"
        )
        conn.exec_driver_sql(f"UPDATE {table} SET {column} = NULL WHERE {column} IS NOT NULL")

    # Alembic cannot reflect SQLite expression indexes during a table rebuild.
    # Preserve such indexes when upgrading a database with starter execution proof.
    indexes = conn.exec_driver_sql(
        "SELECT name, sql FROM sqlite_master WHERE type = 'index' "
        "AND tbl_name = 'job_executions' AND sql IS NOT NULL"
    ).all()
    with op.batch_alter_table(
        "job_executions", recreate="always", table_kwargs={"sqlite_autoincrement": autoincrement},
    ):
        pass
    for name, ddl in indexes:
        if not conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?", (name,)).first():
            conn.exec_driver_sql(ddl)

    for table, column in refs:
        conn.exec_driver_sql(
            f"UPDATE {table} SET {column} = (SELECT run_id FROM saved_{table}_run WHERE id = {table}.id) "
            f"WHERE id IN (SELECT id FROM saved_{table}_run)"
        )
        conn.exec_driver_sql(f"DROP TABLE saved_{table}_run")


def upgrade():
    _configure_rowids(True)


def downgrade():
    _configure_rowids(False)
