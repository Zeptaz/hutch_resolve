from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_migration_revision_ids_fit_alembic_version_column():
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    revisions = list(scripts.walk_revisions())

    assert revisions
    assert all(len(revision.revision) <= 32 for revision in revisions)


def test_readiness_expects_the_latest_migration():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from backend.resolve.app.database import EXPECTED_SCHEMA_REVISION

    root = Path(__file__).resolve().parents[1]
    script = ScriptDirectory.from_config(Config(str(root / "alembic.ini")))
    assert script.get_heads() == [EXPECTED_SCHEMA_REVISION]
