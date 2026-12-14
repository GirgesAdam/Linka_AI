"""Bootstrap two empty synthetic clinics in a disposable test database only."""

import subprocess
import sys

from app.core.config import settings
from app.models.workspace import Workspace
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


def isolated(engine):
    url = engine.url
    if (
        settings.environment != "test"
        or url.host not in ("127.0.0.1", "localhost")
        or url.database != "linka_w1_test"
        or url.query
    ):
        raise RuntimeError("W1 requires a disposable local linka_w1_test database")


if __name__ == "__main__":
    engine = create_engine(settings.database_url)
    isolated(engine)
    with Session(engine) as db:
        if db.scalar(select(Workspace.id).limit(1)):
            raise RuntimeError("Expected an empty database")
        slugs = ("w1-a", "w1-b")
        db.add_all(Workspace(name=slug, slug=slug, is_demo=True) for slug in slugs)
        db.commit()
    for slug in slugs:
        subprocess.run(
            [
                sys.executable,
                "scripts/seed_realistic_aesthetic_clinic.py",
                "--workspace-slug",
                slug,
            ],
            check=True,
        )
