from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from swimplatform.models import (
    AthleteProfile,
    CoachAthleteRelation,
    Site,
    Tenant,
    TrainingSession,
    User,
    uid,
)
from test_media_migration_guards import alembic_config

PREVIOUS = "20261223_0008"
HEAD = "20261226_0009"


def test_athlete_increment(request, cloud_backend, tmp_path, monkeypatch):
    url = (
        request.getfixturevalue("pg_databases")(
            migrate=False, grant=False
        ).migration_url
        if cloud_backend == "postgresql"
        else f"sqlite:///{tmp_path}/athlete.db"
    )
    config = alembic_config(url)
    engine = create_engine(url)

    def version():
        with engine.connect() as c:
            return c.scalar(text("SELECT version_num FROM alembic_version"))

    try:
        command.upgrade(config, PREVIOUS)
        t, u, s = uid(), uid(), uid()
        with engine.begin() as c:
            c.execute(
                User.__table__.insert().values(
                    id=u,
                    email="coach@example.com",
                    display_name="教练甲",
                    password_hash="x",
                )
            )
            c.execute(
                Tenant.__table__.insert().values(id=t, name="机构甲", slug="tenant-a")
            )
            c.execute(Site.__table__.insert().values(id=s, tenant_id=t, name="场馆甲"))
            c.execute(
                TrainingSession.__table__.insert().values(
                    tenant_id=t, site_id=s, created_by_user_id=u
                )
            )
        with monkeypatch.context() as patch:

            def interrupt(*args, **kw):
                raise RuntimeError("中断")

            patch.setattr(Operations, "add_column", interrupt)
            with pytest.raises(RuntimeError, match="中断"):
                command.upgrade(config, HEAD)
        assert version() == PREVIOUS
        assert not inspect(engine).has_table("athlete_profiles")
        assert "uq_inbox_ownership_source" not in {
            i["name"] for i in inspect(engine).get_indexes("sync_inbox")
        }
        command.upgrade(config, HEAD)
        command.downgrade(config, PREVIOUS)
        assert version() == PREVIOUS
        command.upgrade(config, HEAD)
        with engine.begin() as c:
            assert c.scalar(select(TrainingSession.roster_version)) == 0
            c.execute(text("UPDATE training_sessions SET roster_version=2"))
        with pytest.raises(RuntimeError, match="roster_version=1"):
            command.downgrade(config, PREVIOUS)
        assert version() == HEAD
        aid = uid()
        with engine.begin() as c:
            c.execute(text("UPDATE training_sessions SET roster_version=0"))
            c.execute(
                AthleteProfile.__table__.insert().values(
                    athlete_id=aid,
                    tenant_id=t,
                    display_name="学员甲",
                    created_at=datetime.now(UTC),
                )
            )
        with pytest.raises(RuntimeError, match="athlete_profiles=1"):
            command.downgrade(config, PREVIOUS)
        assert version() == HEAD
        with engine.connect() as c:
            assert c.scalar(select(AthleteProfile.athlete_id)) == aid
    finally:
        engine.dispose()


def test_database_active_uniqueness(app, tenant, seeded_account):
    with app.state.sessions() as db:
        tid = tenant(seeded_account("教练甲")[1])["id"]
        user = db.scalar(select(User))
        now = datetime.now(UTC)

        def profile():
            return AthleteProfile(
                tenant_id=tid, user_id=user.id, display_name="学员甲", created_at=now
            )

        a = profile()
        db.add(a)
        db.commit()
        db.add(profile())
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        def link():
            return CoachAthleteRelation(
                tenant_id=tid,
                athlete_id=a.athlete_id,
                coach_user_id=user.id,
                started_at=now,
                started_by=user.id,
            )

        r = link()
        db.add(r)
        db.commit()
        db.add(link())
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        r.ended_at, r.ended_by = now, user.id
        db.flush()
        db.add(link())
        db.commit()
