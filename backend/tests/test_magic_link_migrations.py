import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from backend import models


@pytest.mark.parametrize("existing", ["none", "partial", "all"])
def test_upgrade_with_preexisting_magic_link_tables(tmp_path, existing):
    database = tmp_path / "app.db"
    url = f"sqlite:///{database}"
    engine = create_engine(url)
    models.Base.metadata.create_all(engine)

    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE node_identity DROP COLUMN hub_node_id")
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('20261030_0009')")
        if existing == "none":
            models.EmailSettings.__table__.drop(connection)
            for table in reversed(models.Base.metadata.sorted_tables):
                if table.name.startswith("magic_link"):
                    table.drop(connection)
        else:
            connection.exec_driver_sql(
                "INSERT INTO magic_link_delegation_uses "
                "(jti, hub_id, spoke_id, action, payload_hash, expires_at) "
                "VALUES ('kept', 'hub', 'spoke', 'create', 'hash', '2030-01-01')"
            )
            if existing == "partial":
                connection.exec_driver_sql("DROP TABLE magic_link_access")
                connection.exec_driver_sql("DROP INDEX ix_magic_links_token_hash")
    engine.dispose()

    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
        text=True,
    )

    engine = create_engine(url)
    with engine.connect() as connection:
        inspector = inspect(connection)
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "20261230_0013"
        assert "email_settings" in inspector.get_table_names()
        assert "hub_node_id" in {column["name"] for column in inspector.get_columns("node_identity")}
        assert "magic_link_access" in inspector.get_table_names()
        assert "ix_magic_links_token_hash" in {index["name"] for index in inspector.get_indexes("magic_links")}
        if existing != "none":
            assert connection.exec_driver_sql("SELECT jti FROM magic_link_delegation_uses").scalar_one() == "kept"
    engine.dispose()
