"""
Phase 2 / Stage 1A Regression Tests: P2-01 Project Deletion Bypass Remediation.
Uses an isolated SQLite DB in %TEMP% and optionally runs real PostgreSQL
FOR UPDATE concurrency tests when POSTGRES_TEST_URL is provided.
"""
import concurrent.futures
import os
import sys
import tempfile
import threading
import time
import uuid

_TEMP_DB = os.path.join(tempfile.gettempdir(), f"capstone_p2_del_{os.getpid()}.db").replace("\\", "/")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEMP_DB}")
os.environ.setdefault("SECRET_KEY", "phase2-stage1a-deletion-bypass-test-key-0123456789abcdef")
os.environ.setdefault("DEV_INSECURE_KEY", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest
from fastapi.testclient import TestClient

import main
import models
import ratelimit
import utils
from database import Base, SessionLocal

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_limiters():
    for limiter in (
        ratelimit.LOGIN_IP_LIMITER,
        ratelimit.LOGIN_ACCOUNT_LIMITER,
        ratelimit.REGISTER_IP_LIMITER,
        ratelimit.REPORT_UPLOAD_LIMITER,
        ratelimit.CV_UPLOAD_LIMITER,
        ratelimit.AI_ANALYZER_LIMITER,
    ):
        limiter.clear()
    yield


def _create_user(db, *, email: str, role: str, full_name: str = "User") -> models.User:
    u = models.User(
        full_name=full_name,
        email=email,
        password_hash=utils.hash_password("StrongPass#2026"),
        role=role,
        skills="Python",
        is_active=True,
    )
    db.add(u)
    db.flush()
    if role == "student":
        db.add(models.StudentProfile(user_id=u.id, skills="Python", interests=""))
    db.commit()
    db.refresh(u)
    return u


def _auth(user: models.User) -> dict:
    return {"Authorization": f"Bearer {main.issue_token(user)}"}


def _cleanup(db, *, user_ids=None, project_ids=None):
    if project_ids:
        db.query(models.Notification).filter(models.Notification.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Message).filter(models.Message.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Report).filter(models.Report.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Favorite).filter(models.Favorite.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Application).filter(models.Application.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Project).filter(models.Project.id.in_(project_ids)).delete(synchronize_session=False)
    if user_ids:
        db.query(models.Notification).filter(models.Notification.user_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.StudentProfile).filter(models.StudentProfile.user_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.User).filter(models.User.id.in_(user_ids)).delete(synchronize_session=False)
    db.commit()


def test_p2_01_owner_cannot_delete_projects_with_protected_activity():
    """Owner cannot delete projects with accepted students, reports, or academic messages (any status)."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"p201_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, stu.id]

        # 1. Approved project with accepted student
        p_member = models.Project(
            title=f"Members {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        # 2. Approved project with submitted report (0 accepted applications)
        p_report = models.Project(
            title=f"Reports {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        # 3. Approved project with supervisor_student message (0 accepted applications)
        p_msg = models.Project(
            title=f"Messages {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        # 4. Pending project that somehow already has protected activity (status-agnostic guard)
        p_pending_active = models.Project(
            title=f"PendingActive {tag}", description="d", required_skills="Python",
            status="pending", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        db.add_all([p_member, p_report, p_msg, p_pending_active])
        db.commit()
        for p in (p_member, p_report, p_msg, p_pending_active):
            db.refresh(p)
            project_ids.append(p.id)

        db.add(models.Application(project_id=p_member.id, student_id=stu.id, status="academically_approved"))
        db.add(models.Report(project_id=p_report.id, student_id=stu.id, title="Deliverable 1", status="pending"))
        db.add(models.Message(
            project_id=p_msg.id, sender_id=sup.id, conversation_type="supervisor_student", text="Academic review"
        ))
        db.add(models.Message(
            project_id=p_pending_active.id, sender_id=sup.id, conversation_type="supervisor_student", text="Pre-existing note"
        ))
        db.commit()

        assert client.delete(f"/projects/{p_member.id}", headers=_auth(comp)).status_code == 400
        assert client.delete(f"/projects/{p_report.id}", headers=_auth(comp)).status_code == 400
        assert client.delete(f"/projects/{p_msg.id}", headers=_auth(comp)).status_code == 400
        assert client.delete(f"/projects/{p_pending_active.id}", headers=_auth(comp)).status_code == 400
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_01_title_and_description_edits_cannot_bypass_deletion_or_hide_workspace():
    """Editing title or description cannot drop protection or hide an active project from accepted students."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201b_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201b_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        sup_other = _create_user(db, email=f"p201b_so_{tag}@example.com", role="supervisor", full_name="Sup Other")
        admin = _create_user(db, email=f"p201b_adm_{tag}@example.com", role="admin", full_name="Admin")
        stu = _create_user(db, email=f"p201b_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, sup_other.id, admin.id, stu.id]

        proj = models.Project(
            title=f"Active Project {tag}",
            description="Original approved specification",
            required_skills="Python, FastAPI",
            category="Software",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_ids.append(proj.id)
        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        # 1. Owner edits title -> blocked (400), status remains approved, deletion remains blocked (400)
        r_title = client.put(
            f"/projects/{proj.id}",
            json={"title": f"Bypass Attempt {tag}"},
            headers=_auth(comp),
        )
        assert r_title.status_code == 400
        assert client.delete(f"/projects/{proj.id}", headers=_auth(comp)).status_code == 400

        # 2. Owner edits description -> blocked (400), status remains approved, deletion remains blocked (400)
        r_desc = client.put(
            f"/projects/{proj.id}",
            json={"description": "Changed specification"},
            headers=_auth(comp),
        )
        assert r_desc.status_code == 400
        assert client.delete(f"/projects/{proj.id}", headers=_auth(comp)).status_code == 400

        # 3. Owner makes permitted non-content edit (stipend) -> 200, status remains approved, visible to accepted student
        r_stipend = client.put(
            f"/projects/{proj.id}",
            json={"stipend": "500 USD"},
            headers=_auth(comp),
        )
        assert r_stipend.status_code == 200
        assert r_stipend.json()["status"] == "approved"
        assert client.delete(f"/projects/{proj.id}", headers=_auth(comp)).status_code == 400

        # 4. Assigned supervisor makes permitted content edit -> 200, status stays approved, visible in student workspace
        r_sup_edit = client.put(
            f"/projects/{proj.id}",
            json={"title": f"Supervisor Updated {tag}", "description": "Refined by supervisor"},
            headers=_auth(sup),
        )
        assert r_sup_edit.status_code == 200
        assert r_sup_edit.json()["status"] == "approved"

        assert client.get("/projects/my", headers=_auth(stu)).json()["id"] == proj.id
        assert client.get(f"/projects/{proj.id}", headers=_auth(stu)).status_code == 200
        assert client.get(f"/projects/{proj.id}/members", headers=_auth(stu)).status_code == 200
        assert any(p["id"] == proj.id for p in client.get("/projects/", headers=_auth(stu)).json())

        # 5. Unassigned supervisor cannot delete (403); assigned supervisor CAN delete (204)
        assert client.delete(f"/projects/{proj.id}", headers=_auth(sup_other)).status_code == 403
        assert client.delete(f"/projects/{proj.id}", headers=_auth(sup)).status_code == 204
        db.expunge(proj)

        # 6. Admin can delete another active project directly (204)
        proj2 = models.Project(
            title=f"Admin Deletable {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        db.add(proj2)
        db.commit()
        db.refresh(proj2)
        project_ids.append(proj2.id)
        db.add(models.Application(project_id=proj2.id, student_id=stu.id, status="academically_approved"))
        db.commit()
        assert client.delete(f"/projects/{proj2.id}", headers=_auth(admin)).status_code == 204
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_01_legitimate_deletion_when_no_protected_activity():
    """Projects without accepted members, reports, or academic messages preserve legitimate deletion & lifecycle."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201c_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201c_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"p201c_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, stu.id]

        # 1. Pending project with zero activity -> owner can edit and delete
        p_pend = models.Project(
            title=f"PendingClean {tag}", description="d", required_skills="Python",
            status="pending", max_members=4, created_by=comp.id,
        )
        # 2. Unused approved project (with only a non-accepted/applied application) -> edit reverts to pending; owner can delete
        p_unused = models.Project(
            title=f"UnusedApproved {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        db.add_all([p_pend, p_unused])
        db.commit()
        db.refresh(p_pend)
        db.refresh(p_unused)
        project_ids = [p_pend.id, p_unused.id]

        db.add(models.Application(project_id=p_unused.id, student_id=stu.id, status="applied"))
        db.commit()

        assert client.delete(f"/projects/{p_pend.id}", headers=_auth(comp)).status_code == 204

        r_edit = client.put(
            f"/projects/{p_unused.id}",
            json={"title": f"UnusedEdited {tag}"},
            headers=_auth(comp),
        )
        assert r_edit.status_code == 200
        assert r_edit.json()["status"] == "pending"
        assert client.delete(f"/projects/{p_unused.id}", headers=_auth(comp)).status_code == 204
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_01_concurrent_activity_blocks_deletion_on_lock(monkeypatch):
    """Simulate external committed report/acceptance right before lock_project_for_update in delete_project."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201d_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201d_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"p201d_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, stu.id]

        proj = models.Project(
            title=f"RaceDelete {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_ids.append(proj.id)

        orig_lock = main.lock_project_for_update
        injected = {"done": False}

        def inject_report_before_lock(project_id: int, req_db):
            if not injected["done"] and project_id == proj.id:
                injected["done"] = True
                ext_db = SessionLocal()
                try:
                    ext_db.add(models.Report(
                        project_id=proj.id, student_id=stu.id, title="Concurrent Report", status="pending"
                    ))
                    ext_db.commit()
                finally:
                    ext_db.close()
            return orig_lock(project_id, req_db)

        monkeypatch.setattr(main, "lock_project_for_update", inject_report_before_lock)
        r_del = client.delete(f"/projects/{proj.id}", headers=_auth(comp))
        assert r_del.status_code == 400
        assert db.query(models.Project).filter(models.Project.id == proj.id).first() is not None
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


@pytest.mark.skipif(
    not os.getenv("POSTGRES_TEST_URL"),
    reason="Requires PostgreSQL (POSTGRES_TEST_URL) for real FOR UPDATE concurrency between delete and report/accept",
)
def test_p2_01_postgresql_concurrent_activity_and_deletion():
    """Real PostgreSQL multi-connection race between delete_project and submit_report / accept."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    pg_url = os.environ["POSTGRES_TEST_URL"]
    if pg_url.startswith("postgresql://"):
        pg_url = "postgresql+psycopg2://" + pg_url[len("postgresql://"):]

    pg_engine = create_engine(pg_url, pool_size=6, max_overflow=4)
    PgSession = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)
    Base.metadata.create_all(bind=pg_engine)

    tag = uuid.uuid4().hex[:8]
    db = PgSession()
    user_ids = []
    project_ids = []

    def override_get_db():
        s = PgSession()
        try:
            yield s
        finally:
            s.close()

    try:
        comp = _create_user(db, email=f"p201pg_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201pg_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"p201pg_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, stu.id]

        # Student-created approved project: submit_report races with delete_project
        proj = models.Project(
            title=f"PG Delete Race {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=stu.id, supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        pid = proj.id
        project_ids.append(pid)
        db.expunge(proj)

        main.app.dependency_overrides[main.get_db] = override_get_db
        barrier = threading.Barrier(2)
        stu_headers = _auth(stu)

        def call_submit():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                return c.post("/reports/", json={"project_id": pid, "title": "Race Report"}, headers=stu_headers).status_code

        def call_delete():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                time.sleep(0.01)
                return c.delete(f"/projects/{pid}", headers=stu_headers).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_rep = pool.submit(call_submit)
            f_del = pool.submit(call_delete)
            rep_status = f_rep.result(timeout=10)
            del_status = f_del.result(timeout=10)

        # Two valid serializations under FOR UPDATE:
        # 1) submit_report committed first (201) -> delete_project saw report and blocked (400)
        # 2) delete_project committed first (204) -> submit_report saw deleted project (404)
        assert (rep_status, del_status) in {(201, 400), (404, 204)}
        db.expire_all()
        proj_exists = db.query(models.Project).filter(models.Project.id == pid).first() is not None
        rep_count = db.query(models.Report).filter(models.Report.project_id == pid).count()
        assert (proj_exists and rep_count == 1) or (not proj_exists and rep_count == 0)
    finally:
        main.app.dependency_overrides.clear()
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()
        pg_engine.dispose()


def test_p2_01_skills_and_category_edits_cannot_bypass_deletion():
    """Owner cannot edit required_skills or category on a project with protected activity, nor delete it afterwards."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201e_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201e_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"p201e_stu_{tag}@example.com", role="student", full_name="Stu")
        user_ids = [comp.id, sup.id, stu.id]

        proj = models.Project(
            title=f"SkillsCat {tag}",
            description="Original description",
            required_skills="Python, FastAPI",
            category="Software Engineering",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_ids.append(proj.id)
        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        # 1. Owner edits required_skills -> blocked (400), delete blocked (400), English i18n works
        r_skills = client.put(
            f"/projects/{proj.id}",
            json={"required_skills": "Rust, C++"},
            headers={**_auth(comp), "Accept-Language": "en"},
        )
        assert r_skills.status_code == 400
        assert "Cannot edit content" in r_skills.json()["detail"]
        assert client.delete(f"/projects/{proj.id}", headers=_auth(comp)).status_code == 400

        # 2. Owner edits category -> blocked (400), delete blocked (400)
        r_cat = client.put(
            f"/projects/{proj.id}",
            json={"category": "Robotics"},
            headers=_auth(comp),
        )
        assert r_cat.status_code == 400
        assert client.delete(f"/projects/{proj.id}", headers=_auth(comp)).status_code == 400

        # 3. Project status stays approved and visible in accepted student's workspace
        assert client.get("/projects/my", headers=_auth(stu)).json()["id"] == proj.id
        assert client.get(f"/projects/{proj.id}", headers=_auth(stu)).json()["status"] == "approved"
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_01_channel_message_classification_for_deletion():
    """company_student alone does not block deletion; both supervisor and supervisor_student do (with EN i18n)."""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    project_ids = []
    user_ids = []
    try:
        comp = _create_user(db, email=f"p201f_co_{tag}@example.com", role="partner", full_name="Comp")
        sup = _create_user(db, email=f"p201f_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu_creator = _create_user(db, email=f"p201f_stu_{tag}@example.com", role="student", full_name="Stu Creator")
        user_ids = [comp.id, sup.id, stu_creator.id]

        # 1. Project with company_student message only (0 accepted members, 0 reports, 0 supervision messages) -> deletable
        p_tech = models.Project(
            title=f"TechChatOnly {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        # 2. Project with legacy conversation_type="supervisor" message -> blocked for owner
        p_legacy_sup = models.Project(
            title=f"LegacySupMsg {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=stu_creator.id, supervisor_id=sup.id,
        )
        # 3. Project with canonical conversation_type="supervisor_student" message -> blocked for owner
        p_canon_sup = models.Project(
            title=f"CanonSupMsg {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=stu_creator.id, supervisor_id=sup.id,
        )
        db.add_all([p_tech, p_legacy_sup, p_canon_sup])
        db.commit()
        for p in (p_tech, p_legacy_sup, p_canon_sup):
            db.refresh(p)
            project_ids.append(p.id)

        r_tech_msg = client.post(
            f"/projects/{p_tech.id}/messages",
            json={"text": "Technical scoping message", "conversation_type": "company_student"},
            headers=_auth(comp),
        )
        assert r_tech_msg.status_code == 201

        db.add(models.Message(
            project_id=p_legacy_sup.id,
            sender_id=sup.id,
            conversation_type="supervisor",
            text="Legacy supervision note",
        ))
        db.commit()

        r_canon_msg = client.post(
            f"/projects/{p_canon_sup.id}/messages",
            json={"text": "Academic milestone guidance", "conversation_type": "supervisor_student"},
            headers=_auth(sup),
        )
        assert r_canon_msg.status_code == 201

        # company_student alone does NOT block legitimate owner deletion
        assert client.delete(f"/projects/{p_tech.id}", headers=_auth(comp)).status_code == 204
        db.expunge(p_tech)

        # Legacy "supervisor" message blocks owner deletion
        r_del_legacy = client.delete(f"/projects/{p_legacy_sup.id}", headers=_auth(stu_creator))
        assert r_del_legacy.status_code == 400

        # Canonical "supervisor_student" message blocks owner deletion
        r_del_canon = client.delete(f"/projects/{p_canon_sup.id}", headers=_auth(stu_creator))
        assert r_del_canon.status_code == 400

        # Verify EN translations for channel permission errors
        r_comp_acad = client.post(
            f"/projects/{p_canon_sup.id}/messages",
            json={"text": "Unauthorized company post", "conversation_type": "supervisor_student"},
            headers={**_auth(comp), "Accept-Language": "en"},
        )
        assert r_comp_acad.status_code == 403
        assert "academic supervision channel" in r_comp_acad.json()["detail"].lower()

        r_comp_get = client.get(
            f"/projects/{p_canon_sup.id}/messages",
            params={"conversation_type": "supervisor_student"},
            headers={**_auth(comp), "Accept-Language": "en"},
        )
        assert r_comp_get.status_code == 403
        assert "academic supervision channel" in r_comp_get.json()["detail"].lower()
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def _open_pg_session_factory():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    pg_url = os.environ["POSTGRES_TEST_URL"]
    if pg_url.startswith("postgresql://"):
        pg_url = "postgresql+psycopg2://" + pg_url[len("postgresql://"):]
    pg_engine = create_engine(pg_url, pool_size=6, max_overflow=4)
    PgSession = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)
    Base.metadata.create_all(bind=pg_engine)
    return pg_engine, PgSession


@pytest.mark.skipif(
    not os.getenv("POSTGRES_TEST_URL"),
    reason="Requires PostgreSQL (POSTGRES_TEST_URL) for real FOR UPDATE concurrency",
)
def test_p2_01_postgresql_concurrent_supervision_message_and_deletion():
    """Real PostgreSQL concurrency race between supervisor_student message creation and project deletion."""
    pg_engine, PgSession = _open_pg_session_factory()
    tag = uuid.uuid4().hex[:8]
    db = PgSession()
    user_ids = []
    project_ids = []

    def override_get_db():
        s = PgSession()
        try:
            yield s
        finally:
            s.close()

    try:
        sup = _create_user(db, email=f"p201pg_m_sup_{tag}@example.com", role="supervisor", full_name="PG Sup")
        stu = _create_user(db, email=f"p201pg_m_stu_{tag}@example.com", role="student", full_name="PG Stu")
        user_ids = [sup.id, stu.id]

        proj = models.Project(
            title=f"PG Msg Race {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=stu.id, supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        pid = proj.id
        project_ids.append(pid)
        db.expunge(proj)

        main.app.dependency_overrides[main.get_db] = override_get_db
        barrier = threading.Barrier(2)
        sup_headers = _auth(sup)
        stu_headers = _auth(stu)

        def call_msg():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                return c.post(
                    f"/projects/{pid}/messages",
                    json={"text": "Concurrent academic guidance", "conversation_type": "supervisor_student"},
                    headers=sup_headers,
                ).status_code

        def call_delete():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                time.sleep(0.01)
                return c.delete(f"/projects/{pid}", headers=stu_headers).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_msg = pool.submit(call_msg)
            f_del = pool.submit(call_delete)
            msg_status = f_msg.result(timeout=10)
            del_status = f_del.result(timeout=10)

        assert (msg_status, del_status) in {(201, 400), (404, 204)}
        db.expire_all()
        proj_exists = db.query(models.Project).filter(models.Project.id == pid).first() is not None
        msg_count = db.query(models.Message).filter(models.Message.project_id == pid).count()
        assert (proj_exists and msg_count == 1) or (not proj_exists and msg_count == 0)
    finally:
        main.app.dependency_overrides.clear()
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()
        pg_engine.dispose()


@pytest.mark.skipif(
    not os.getenv("POSTGRES_TEST_URL"),
    reason="Requires PostgreSQL (POSTGRES_TEST_URL) for real FOR UPDATE concurrency",
)
def test_p2_01_postgresql_concurrent_application_accept_and_deletion():
    """Real PostgreSQL concurrency race between supervisor accepting a student application and owner deleting project."""
    pg_engine, PgSession = _open_pg_session_factory()
    tag = uuid.uuid4().hex[:8]
    db = PgSession()
    user_ids = []
    project_ids = []

    def override_get_db():
        s = PgSession()
        try:
            yield s
        finally:
            s.close()

    try:
        comp = _create_user(db, email=f"p201pg_a_co_{tag}@example.com", role="partner", full_name="PG Co")
        sup = _create_user(db, email=f"p201pg_a_sup_{tag}@example.com", role="supervisor", full_name="PG Sup")
        stu = _create_user(db, email=f"p201pg_a_stu_{tag}@example.com", role="student", full_name="PG Stu")
        user_ids = [comp.id, sup.id, stu.id]

        proj = models.Project(
            title=f"PG App Race {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp.id, supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        pid = proj.id
        project_ids.append(pid)
        db.expunge(proj)

        app_row = models.Application(project_id=pid, student_id=stu.id, status="applied")
        db.add(app_row)
        db.commit()
        db.refresh(app_row)
        aid = app_row.id
        db.expunge(app_row)

        main.app.dependency_overrides[main.get_db] = override_get_db
        barrier = threading.Barrier(2)
        sup_headers = _auth(sup)
        comp_headers = _auth(comp)

        def call_accept():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                return c.put(
                    f"/applications/{aid}/status",
                    json={"status": "academically_approved"},
                    headers=sup_headers,
                ).status_code

        def call_delete():
            with TestClient(main.app) as c:
                barrier.wait(timeout=5)
                time.sleep(0.01)
                return c.delete(f"/projects/{pid}", headers=comp_headers).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_acc = pool.submit(call_accept)
            f_del = pool.submit(call_delete)
            acc_status = f_acc.result(timeout=10)
            del_status = f_del.result(timeout=10)

        assert (acc_status, del_status) in {(200, 400), (404, 204)}
        db.expire_all()
        proj_exists = db.query(models.Project).filter(models.Project.id == pid).first() is not None
        acc_count = main.get_project_accepted_members(pid, db)
        assert (proj_exists and acc_count == 1) or (not proj_exists and acc_count == 0)
    finally:
        main.app.dependency_overrides.clear()
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()
        pg_engine.dispose()
