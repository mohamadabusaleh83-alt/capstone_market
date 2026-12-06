"""
Phase 1 Regression & Security Hardening Tests (SEC-01 .. SEC-06, BE-01)
Uses an isolated SQLite DB in %TEMP% and resets rate limiters per test.
"""
import os
import sys
import uuid
import tempfile

# Isolated temp DB (never pollutes repo root or production)
_TEMP_DB = os.path.join(tempfile.gettempdir(), f"capstone_phase1_sec_{os.getpid()}.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEMP_DB}"
os.environ["SECRET_KEY"] = "phase1-security-hardening-test-key-0123456789abcdef-0123456789"
os.environ["DEV_INSECURE_KEY"] = "1"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest
from fastapi.testclient import TestClient

import main
import models
import utils
import ratelimit
import storage
from database import SessionLocal, Base, engine


client = TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_limiters():
    ratelimit.LOGIN_IP_LIMITER = ratelimit.SlidingWindowLimiter(100, 300)
    ratelimit.LOGIN_ACCOUNT_LIMITER = ratelimit.SlidingWindowLimiter(20, 900)
    ratelimit.REGISTER_IP_LIMITER = ratelimit.SlidingWindowLimiter(100, 3600)
    ratelimit.REPORT_UPLOAD_LIMITER = ratelimit.SlidingWindowLimiter(50, 600)
    ratelimit.CV_UPLOAD_LIMITER = ratelimit.SlidingWindowLimiter(50, 600)
    if hasattr(main, "_analyzer_rate_limit"):
        main._analyzer_rate_limit.clear()
    yield


def _create_user(db, *, email: str, role: str, full_name: str = "Test User", skills: str = "Python", is_active: bool = True):
    user = models.User(
        full_name=full_name,
        email=email,
        password_hash=utils.hash_password("StrongPass#2026"),
        role=role,
        skills=skills,
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _auth_headers(user: models.User) -> dict:
    token = main.issue_token(user)
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# Step A: SEC-01 — GET /projects/{id}/members Auth, Visibility & PII Redaction
# ==============================================================================
def test_sec01_project_members_access_and_email_redaction():
    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup_assigned = _create_user(db, email=f"sup1_{tag}@example.com", role="supervisor", full_name="Sup One")
        sup_other = _create_user(db, email=f"sup2_{tag}@example.com", role="supervisor", full_name="Sup Two")
        admin = _create_user(db, email=f"admin_{tag}@example.com", role="admin", full_name="Admin User")
        comp_owner = _create_user(db, email=f"comp1_{tag}@example.com", role="partner", full_name="Owner Co")
        comp_other = _create_user(db, email=f"comp2_{tag}@example.com", role="partner", full_name="Other Co")
        stu_member = _create_user(db, email=f"stu_m_{tag}@example.com", role="student", full_name="Member Student")
        stu_other = _create_user(db, email=f"stu_o_{tag}@example.com", role="student", full_name="Other Student")

        approved_proj = models.Project(
            title=f"Approved {tag}",
            description="Approved project",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp_owner.id,
            supervisor_id=sup_assigned.id,
        )
        pending_proj = models.Project(
            title=f"Pending {tag}",
            description="Pending project",
            required_skills="Python",
            status="pending",
            max_members=4,
            created_by=comp_owner.id,
            supervisor_id=sup_assigned.id,
        )
        db.add_all([approved_proj, pending_proj])
        db.commit()
        db.refresh(approved_proj)
        db.refresh(pending_proj)

        app_row = models.Application(
            project_id=approved_proj.id,
            student_id=stu_member.id,
            status="academically_approved",
        )
        pending_app = models.Application(
            project_id=pending_proj.id,
            student_id=stu_member.id,
            status="academically_approved",
        )
        db.add_all([app_row, pending_app])
        db.commit()

        # 1. Anonymous user blocked (401) on both approved & pending
        assert client.get(f"/projects/{approved_proj.id}/members").status_code == 401
        assert client.get(f"/api/projects/{pending_proj.id}/members").status_code == 401

        # 2. Unrelated student and unrelated company get 404 on pending, 403 on approved
        assert client.get(f"/projects/{pending_proj.id}/members", headers=_auth_headers(stu_other)).status_code == 404
        assert client.get(f"/projects/{pending_proj.id}/members", headers=_auth_headers(comp_other)).status_code == 404
        assert client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(stu_other)).status_code == 403
        assert client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(comp_other)).status_code == 403

        # 3. Unassigned supervisor gets 403 (supervisor_can_manage enforced)
        assert client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(sup_other)).status_code == 403

        # 4. Owning company sees member names/skills WITHOUT exposing student email PII
        r_comp = client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(comp_owner))
        assert r_comp.status_code == 200
        comp_members = r_comp.json()
        assert len(comp_members) == 1
        assert comp_members[0]["full_name"] == "Member Student"
        assert comp_members[0]["email"] is None

        # 5. Approved student member sees self/team
        r_stu = client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(stu_member))
        assert r_stu.status_code == 200
        assert len(r_stu.json()) == 1

        # 6. Assigned supervisor & admin get full member details including email
        for actor in (sup_assigned, admin):
            r_auth = client.get(f"/projects/{approved_proj.id}/members", headers=_auth_headers(actor))
            assert r_auth.status_code == 200
            data = r_auth.json()
            assert len(data) == 1
            assert data[0]["email"] == stu_member.email
    finally:
        db.close()


# ==============================================================================
# Step B: SEC-02 — Report & Storage Key Path-Traversal / Ownership Hardening
# ==============================================================================
def test_sec02_storage_key_validation_and_report_upload_flow(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path / "private"))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    # Direct storage.py validation against traversal, backslashes, and malformed keys
    for bad_key in [
        "",
        "../secret.pdf",
        "reports/1/../../cvs/2/abc.pdf",
        "reports\\1\\file.pdf",
        "/abs/path.pdf",
        "reports/1/file.pdf/",
        "reports/1/bad space.pdf",
        "reports/1/\x00evil.pdf",
    ]:
        with pytest.raises(storage.StorageError):
            storage.validate_key(bad_key)
        with pytest.raises(storage.StorageError):
            storage.signed_url(bad_key)
        with pytest.raises(storage.StorageError):
            storage.save(bad_key, b"%PDF-1.4", "application/pdf")

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        comp = _create_user(db, email=f"sec02_c_{tag}@example.com", role="partner", full_name="Co")
        sup = _create_user(db, email=f"sec02_s_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"sec02_st1_{tag}@example.com", role="student", full_name="Stu1")
        stu2 = _create_user(db, email=f"sec02_st2_{tag}@example.com", role="student", full_name="Stu2")

        proj = models.Project(
            title=f"ReportProj {tag}",
            description="Project",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)

        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        # Malicious keys rejected with 400
        malicious_keys = [
            f"reports/{stu.id}/../../cvs/{stu2.id}/{'a'*32}.pdf",
            f"reports/{stu.id}\\{'a'*32}.pdf",
            f"reports/{stu2.id}/{'a'*32}.pdf",
            f"cvs/{stu.id}/{'a'*32}.pdf",
            f"reports/{stu.id}/arbitrary_name.pdf",
            f"reports/{stu.id}/{'a'*32}.exe",
        ]
        for fk in malicious_keys:
            res = client.post(
                "/reports/",
                json={"project_id": proj.id, "title": "Bad Key", "file_key": fk},
                headers=_auth_headers(stu),
            )
            assert res.status_code == 400, f"Key {fk!r} should be rejected, got {res.status_code}"

        # Legitimate upload + submit + signed link + local download still work end-to-end
        up = client.post(
            "/reports/upload",
            files={"file": ("report.pdf", b"%PDF-1.4 valid report body", "application/pdf")},
            headers=_auth_headers(stu),
        )
        assert up.status_code == 200, up.text
        valid_key = up.json()["file_key"]

        rep_res = client.post(
            "/reports/",
            json={"project_id": proj.id, "title": "Milestone 1", "file_key": valid_key},
            headers=_auth_headers(stu),
        )
        assert rep_res.status_code == 201, rep_res.text
        rep_id = rep_res.json()["id"]

        dl_link = client.get(f"/reports/{rep_id}/file", headers=_auth_headers(stu))
        assert dl_link.status_code == 200
        dl_res = client.get(dl_link.json()["url"])
        assert dl_res.status_code == 200
        assert dl_res.content.startswith(b"%PDF-1.4")
    finally:
        db.close()


# ==============================================================================
# Step C: SEC-03 — DELETE /projects/{id} Auth, Active-Team Guard & Safe File Cleanup
# ==============================================================================
def test_sec03_delete_project_permissions_and_safe_file_cleanup(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path / "private"))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup_assigned = _create_user(db, email=f"sec03_s1_{tag}@example.com", role="supervisor", full_name="Sup 1")
        sup_other = _create_user(db, email=f"sec03_s2_{tag}@example.com", role="supervisor", full_name="Sup 2")
        comp = _create_user(db, email=f"sec03_c_{tag}@example.com", role="partner", full_name="Comp")
        stu = _create_user(db, email=f"sec03_st_{tag}@example.com", role="student", full_name="Stu")

        proj = models.Project(
            title=f"Protected Approved {tag}",
            description="Project with member & report",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup_assigned.id,
        )
        pending_proj = models.Project(
            title=f"Pending Owner Deletable {tag}",
            description="Pending project",
            required_skills="Python",
            status="pending",
            max_members=4,
            created_by=comp.id,
            supervisor_id=None,
        )
        db.add_all([proj, pending_proj])
        db.commit()
        db.refresh(proj)
        db.refresh(pending_proj)

        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        # Upload & attach a report file to `proj`
        up = client.post(
            "/reports/upload",
            files={"file": ("doc.pdf", b"%PDF-1.4 cleanup test", "application/pdf")},
            headers=_auth_headers(stu),
        )
        assert up.status_code == 200
        file_key = up.json()["file_key"]
        stored_path = storage._local_path(file_key)
        assert os.path.exists(stored_path)

        rep = client.post(
            "/reports/",
            json={"project_id": proj.id, "title": "Rep 1", "file_key": file_key},
            headers=_auth_headers(stu),
        )
        assert rep.status_code == 201

        # 1. Unassigned supervisor CANNOT delete project assigned to sup_assigned (403)
        assert client.delete(f"/projects/{proj.id}", headers=_auth_headers(sup_other)).status_code == 403

        # 2. Owner CANNOT delete approved project with accepted students (400)
        assert client.delete(f"/projects/{proj.id}", headers=_auth_headers(comp)).status_code == 400

        # 3. Owner CAN delete their own pending project (204)
        assert client.delete(f"/projects/{pending_proj.id}", headers=_auth_headers(comp)).status_code == 204

        # 4. Failed DB commit must NOT delete report file
        deleted_keys = []
        orig_delete = storage.delete
        monkeypatch.setattr(storage, "delete", lambda k: deleted_keys.append(k))

        from sqlalchemy.orm import Session as SASession
        orig_commit = SASession.commit

        def failing_commit(self):
            raise RuntimeError("simulated db commit failure")

        monkeypatch.setattr(SASession, "commit", failing_commit)
        r_fail = client.delete(f"/projects/{proj.id}", headers=_auth_headers(sup_assigned))
        assert r_fail.status_code == 500
        assert deleted_keys == []
        assert os.path.exists(stored_path)

        # 5. Restore commit & real storage.delete -> assigned supervisor deletes project -> file cleaned up after commit
        monkeypatch.setattr(SASession, "commit", orig_commit)
        monkeypatch.setattr(storage, "delete", orig_delete)
        r_ok = client.delete(f"/projects/{proj.id}", headers=_auth_headers(sup_assigned))
        assert r_ok.status_code == 204
        assert not os.path.exists(stored_path)
    finally:
        db.close()


# ==============================================================================
# Step D: SEC-04 — Analytics Auth, Supervisor /users/ Scoping & Report Consistency
# ==============================================================================
def test_sec04_analytics_users_and_report_consistency():
    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup = _create_user(db, email=f"sec04_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        admin = _create_user(db, email=f"sec04_adm_{tag}@example.com", role="admin", full_name="Adm")
        comp = _create_user(db, email=f"sec04_co_{tag}@example.com", role="partner", full_name="Co")
        stu_active = _create_user(db, email=f"sec04_st1_{tag}@example.com", role="student", full_name="ActiveStu")
        stu_unrelated = _create_user(db, email=f"sec04_stu_{tag}@example.com", role="student", full_name="UnrelatedStu")
        stu_inactive = _create_user(
            db, email=f"sec04_st2_{tag}@example.com", role="student", full_name="InactiveStu", is_active=False
        )

        # 1. Analytics requires supervisor or admin
        assert client.get("/analytics/overview").status_code == 401
        assert client.get("/api/analytics/overview", headers=_auth_headers(stu_active)).status_code == 403
        assert client.get("/analytics/overview", headers=_auth_headers(comp)).status_code == 403
        assert client.get("/analytics/overview", headers=_auth_headers(sup)).status_code == 200
        assert client.get("/analytics/overview", headers=_auth_headers(admin)).status_code == 200

        # 2. Student creator of approved project can submit report & gets can_review=False
        stu_proj = models.Project(
            title=f"Student Approved {tag}",
            description="Student project",
            required_skills="Python",
            status="approved",
            max_members=3,
            created_by=stu_active.id,
            supervisor_id=sup.id,
        )
        db.add(stu_proj)
        db.commit()
        db.refresh(stu_proj)

        # 3. GET /users/ excludes admin, inactive, and unrelated students for supervisors (P2-02-B isolation)
        assert client.get("/users/", headers=_auth_headers(stu_active)).status_code == 403
        assert client.get("/users/?role=admin", headers=_auth_headers(sup)).status_code == 403

        r_sup_users = client.get("/users/", headers=_auth_headers(sup))
        assert r_sup_users.status_code == 200
        sup_user_emails = {u["email"] for u in r_sup_users.json()}
        assert stu_active.email in sup_user_emails
        assert stu_unrelated.email not in sup_user_emails
        assert admin.email not in sup_user_emails
        assert stu_inactive.email not in sup_user_emails

        r_adm_users = client.get("/users/", headers=_auth_headers(admin))
        assert r_adm_users.status_code == 200
        adm_user_emails = {u["email"] for u in r_adm_users.json()}
        assert admin.email in adm_user_emails
        assert stu_unrelated.email in adm_user_emails
        assert stu_inactive.email in adm_user_emails

        rep_res = client.post(
            "/reports/",
            json={"project_id": stu_proj.id, "title": "Self Proposal"},
            headers=_auth_headers(stu_active),
        )
        assert rep_res.status_code == 201, rep_res.text
        rep_data = rep_res.json()
        assert rep_data["can_review"] is False
        assert client.put(
            f"/reports/{rep_data['id']}/status",
            json={"status": "approved"},
            headers=_auth_headers(stu_active),
        ).status_code == 403
    finally:
        db.close()


# ==============================================================================
# Step E: SEC-05 — SECRET_KEY Enforcement in Staging, Cloud & Unset Environments
# ==============================================================================
def test_sec05_secret_key_validation_across_environments(monkeypatch, caplog):
    import importlib
    import logging

    caplog.set_level(logging.INFO)
    orig_secret = utils.SECRET_KEY

    try:
        # 1. Staging rejects DEV_INSECURE_KEY=1 and weak keys, without leaking values
        monkeypatch.setenv("ENVIRONMENT", "staging")
        monkeypatch.setenv("DEV_INSECURE_KEY", "1")
        monkeypatch.setenv("SECRET_KEY", "")
        with pytest.raises(RuntimeError, match="missing or empty"):
            importlib.reload(utils)

        weak = "weak-staging-secret-123"
        monkeypatch.setenv("SECRET_KEY", weak)
        with pytest.raises(RuntimeError, match="length is 23 characters"):
            importlib.reload(utils)
        assert weak not in caplog.text

        # 2. Cloud env var (e.g. RAILWAY_ENVIRONMENT) rejects weak/missing SECRET_KEY
        monkeypatch.delenv("ENVIRONMENT", raising=False)
        monkeypatch.setenv("RAILWAY_ENVIRONMENT", "preview")
        monkeypatch.setenv("SECRET_KEY", "secret")
        with pytest.raises(RuntimeError, match="insecure/example"):
            importlib.reload(utils)
        assert "secret" not in caplog.text.lower().replace("secret_key", "")

        # 3. Unset ENVIRONMENT still rejects an explicitly weak/example SECRET_KEY
        monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
        monkeypatch.setenv("SECRET_KEY", "capstone_secret_key_change_in_production")
        with pytest.raises(RuntimeError, match="insecure/example"):
            importlib.reload(utils)

        monkeypatch.setenv("SECRET_KEY", "too_short_local_secret")
        with pytest.raises(RuntimeError, match="length is 22 characters"):
            importlib.reload(utils)
    finally:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
        monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
        monkeypatch.setenv("DEV_INSECURE_KEY", "1")
        if orig_secret == utils.DEV_DEFAULT_SECRET:
            monkeypatch.delenv("SECRET_KEY", raising=False)
        else:
            monkeypatch.setenv("SECRET_KEY", orig_secret)
        importlib.reload(utils)


# ==============================================================================
# Step F: SEC-06 — Upload Authorization, Rate-Limit Eviction/Thread Safety & AI Payload Bounds
# ==============================================================================
def test_sec06_upload_protection_payload_bounds_and_limiter_eviction(monkeypatch, tmp_path):
    import concurrent.futures

    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path / "private"))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    # 1. SlidingWindowLimiter bounded max_keys eviction & thread-safety
    bounded = ratelimit.SlidingWindowLimiter(limit=5, window=60, max_keys=5)
    for i in range(12):
        bounded.hit(f"user_{i}")
    assert len(bounded._events) <= 5

    concurrent_lim = ratelimit.SlidingWindowLimiter(limit=20, window=60, max_keys=50)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: concurrent_lim.hit("shared_key"), range(20)))
    assert concurrent_lim.retry_after("shared_key") is not None

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        comp = _create_user(db, email=f"sec06_co_{tag}@example.com", role="partner", full_name="Comp")
        stu_unassigned = _create_user(db, email=f"sec06_st1_{tag}@example.com", role="student", full_name="StuUnassigned")
        stu_member = _create_user(db, email=f"sec06_st2_{tag}@example.com", role="student", full_name="StuMember")

        proj = models.Project(
            title=f"SEC06 {tag}",
            description="Proj",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        db.add(models.Application(project_id=proj.id, student_id=stu_member.id, status="academically_approved"))
        db.commit()

        # 2. Student without approved membership cannot upload report files (403)
        r_unauth_up = client.post(
            "/reports/upload",
            files={"file": ("r.pdf", b"%PDF-1.4 test", "application/pdf")},
            headers=_auth_headers(stu_unassigned),
        )
        assert r_unauth_up.status_code == 403

        # 3. Repeated report uploads trigger 429 rate limit
        monkeypatch.setattr(ratelimit, "REPORT_UPLOAD_LIMITER", ratelimit.SlidingWindowLimiter(2, 60))
        for _ in range(2):
            assert client.post(
                "/reports/upload",
                files={"file": ("r.pdf", b"%PDF-1.4 ok", "application/pdf")},
                headers=_auth_headers(stu_member),
            ).status_code == 200
        r_429 = client.post(
            "/reports/upload",
            files={"file": ("r.pdf", b"%PDF-1.4 blocked", "application/pdf")},
            headers=_auth_headers(stu_member),
        )
        assert r_429.status_code == 429
        assert "Retry-After" in r_429.headers

        # 4. Repeated CV uploads trigger 429 rate limit
        monkeypatch.setattr(ratelimit, "CV_UPLOAD_LIMITER", ratelimit.SlidingWindowLimiter(1, 60))
        assert client.post(
            "/users/me/cv-upload",
            files={"file": ("cv.pdf", b"%PDF-1.4 cv", "application/pdf")},
            headers=_auth_headers(stu_member),
        ).status_code == 200
        assert client.post(
            "/users/me/cv-upload",
            files={"file": ("cv2.pdf", b"%PDF-1.4 cv", "application/pdf")},
            headers=_auth_headers(stu_member),
        ).status_code == 429

        # 5. Oversized ai_analysis payload (> 32KB) rejected with 422
        oversized_ai = {"summary": "A" * 40000}
        r_big_ai = client.post(
            "/projects/",
            json={"title": f"BigAI {tag}", "description": "desc", "ai_analysis": oversized_ai},
            headers=_auth_headers(comp),
        )
        assert r_big_ai.status_code == 422
    finally:
        db.close()


# ==============================================================================
# Step G: BE-01 — IntegrityError Handling & Seat Reduction Locking
# ==============================================================================
def test_be01_integrity_errors_and_seat_locking(monkeypatch):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session as SASession, Query as SAQuery

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup = _create_user(db, email=f"be01_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        admin = _create_user(db, email=f"be01_adm_{tag}@example.com", role="admin", full_name="Admin")
        comp = _create_user(db, email=f"be01_co_{tag}@example.com", role="partner", full_name="Comp")
        stu1 = _create_user(db, email=f"be01_st1_{tag}@example.com", role="student", full_name="Stu1")
        stu2 = _create_user(db, email=f"be01_st2_{tag}@example.com", role="student", full_name="Stu2")

        proj = models.Project(
            title=f"BE01 {tag}",
            description="Proj",
            required_skills="Python",
            status="approved",
            max_members=3,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        db.add(models.Application(project_id=proj.id, student_id=stu1.id, status="academically_approved"))
        db.add(models.Application(project_id=proj.id, student_id=stu2.id, status="academically_approved"))
        db.commit()

        # 1. Seats bounds (<=10) & cannot reduce below 2 accepted members
        assert client.put(
            f"/projects/{proj.id}/seats", json={"seats": 11}, headers=_auth_headers(sup)
        ).status_code == 422
        assert client.put(
            f"/projects/{proj.id}/seats", json={"seats": 1}, headers=_auth_headers(sup)
        ).status_code == 400
        assert client.put(
            f"/projects/{proj.id}", json={"max_members": 1}, headers=_auth_headers(sup)
        ).status_code == 400

        # 2. Verify with_for_update() is invoked on seat modifications
        for_update_calls = []
        orig_wfu = SAQuery.with_for_update

        def spy_wfu(self, *args, **kwargs):
            for_update_calls.append(True)
            return orig_wfu(self, *args, **kwargs)

        monkeypatch.setattr(SAQuery, "with_for_update", spy_wfu)
        assert client.put(
            f"/projects/{proj.id}/seats", json={"seats": 4}, headers=_auth_headers(sup)
        ).status_code == 200
        assert len(for_update_calls) >= 1

        # 3. Simulated IntegrityError on concurrent apply, favorite, and admin user create -> no 500
        stu3 = _create_user(db, email=f"be01_st3_{tag}@example.com", role="student", full_name="Stu3")
        orig_commit = SASession.commit

        def raise_integrity(self):
            raise IntegrityError("INSERT", {}, Exception("unique constraint"))

        monkeypatch.setattr(SASession, "commit", raise_integrity)

        r_dup_app = client.post(
            "/applications/",
            json={"project_id": proj.id, "message": "race"},
            headers=_auth_headers(stu3),
        )
        assert r_dup_app.status_code == 400

        r_dup_fav = client.put(f"/users/me/favorites/{proj.id}", headers=_auth_headers(stu3))
        assert r_dup_fav.status_code == 204

        r_dup_adm = client.post(
            "/admin/users",
            json={
                "full_name": "Race Sup",
                "email": f"be01_race_{tag}@example.com",
                "password": "StrongPassword#2026",
                "role": "supervisor",
            },
            headers=_auth_headers(admin),
        )
        assert r_dup_adm.status_code == 400

        monkeypatch.setattr(SASession, "commit", orig_commit)
    finally:
        db.close()


# ==============================================================================
# Step H: Independent Code Review Remediation Tests (FIX-01 .. FIX-06)
# ==============================================================================
def test_fix01_row_lock_populates_existing_refreshes_stale_identity_map(monkeypatch):
    """Verify .populate_existing() + .with_for_update() refresh stale ORM Project attributes."""
    from sqlalchemy import text as sa_text
    from sqlalchemy.orm import Query as SAQuery

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup1 = _create_user(db, email=f"fix01_s1_{tag}@example.com", role="supervisor", full_name="Sup 1")
        sup2 = _create_user(db, email=f"fix01_s2_{tag}@example.com", role="supervisor", full_name="Sup 2")
        comp = _create_user(db, email=f"fix01_co_{tag}@example.com", role="partner", full_name="Company")
        stu1 = _create_user(db, email=f"fix01_st1_{tag}@example.com", role="student", full_name="Stu 1")
        stu2 = _create_user(db, email=f"fix01_st2_{tag}@example.com", role="student", full_name="Stu 2")
        stu3 = _create_user(db, email=f"fix01_st3_{tag}@example.com", role="student", full_name="Stu 3")

        proj = models.Project(
            title=f"FIX01 Lock {tag}",
            description="Lock test",
            required_skills="Python",
            status="approved",
            max_members=2,
            created_by=comp.id,
            supervisor_id=sup1.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)

        app1 = models.Application(project_id=proj.id, student_id=stu1.id, status="academically_approved")
        app2 = models.Application(project_id=proj.id, student_id=stu2.id, status="applied")
        app3 = models.Application(project_id=proj.id, student_id=stu3.id, status="applied")
        db.add_all([app1, app2, app3])
        db.commit()
        db.refresh(app2)
        db.refresh(app3)

        # Spy on populate_existing and with_for_update calls
        pop_calls = []
        wfu_calls = []
        orig_pop = SAQuery.populate_existing
        orig_wfu = SAQuery.with_for_update

        def spy_pop(self, *args, **kwargs):
            pop_calls.append(True)
            return orig_pop(self, *args, **kwargs)

        def spy_wfu(self, *args, **kwargs):
            wfu_calls.append(True)
            return orig_wfu(self, *args, **kwargs)

        monkeypatch.setattr(SAQuery, "populate_existing", spy_pop)
        monkeypatch.setattr(SAQuery, "with_for_update", spy_wfu)

        # Simulate external committed UPDATE right before lock_project_for_update runs
        # while pre-lock ORM instance in the request session still holds stale max_members=2.
        orig_lock = main.lock_project_for_update
        pending_sql = {"stmt": None, "params": {}}

        def simulate_concurrent_commit_before_lock(project_id: int, req_db):
            if pending_sql["stmt"] is not None:
                ext_db = SessionLocal()
                try:
                    ext_db.execute(sa_text(pending_sql["stmt"]), pending_sql["params"])
                    ext_db.commit()
                finally:
                    ext_db.close()
                pending_sql["stmt"] = None
            return orig_lock(project_id, req_db)

        monkeypatch.setattr(main, "lock_project_for_update", simulate_concurrent_commit_before_lock)

        # Case A: Concurrent max_members reduction (2 -> 1) before lock -> capacity check MUST see 1 and return 400
        pending_sql["stmt"] = "UPDATE projects SET max_members = 1 WHERE id = :pid"
        pending_sql["params"] = {"pid": proj.id}
        r_cap = client.put(
            f"/applications/{app2.id}/status",
            json={"status": "academically_approved"},
            headers=_auth_headers(sup1),
        )
        assert r_cap.status_code == 400
        assert len(pop_calls) >= 1 and len(wfu_calls) >= 1

        # Case B: Concurrent project status revert (approved -> pending) before lock -> MUST reject 400
        pending_sql["stmt"] = "UPDATE projects SET max_members = 3, status = 'pending' WHERE id = :pid"
        pending_sql["params"] = {"pid": proj.id}
        r_unapproved = client.put(
            f"/applications/{app2.id}/status",
            json={"status": "academically_approved"},
            headers=_auth_headers(sup1),
        )
        assert r_unapproved.status_code == 400

        # Case C: Restore approved status & max_members=3, then concurrently assign supervisor to sup2 before lock
        # so sup1 (whose pre-lock read saw supervisor_id=None) must now be rejected with 403.
        pending_sql["stmt"] = "UPDATE projects SET status = 'approved', supervisor_id = :sid WHERE id = :pid"
        pending_sql["params"] = {"sid": sup2.id, "pid": proj.id}
        r_sup_race = client.put(
            f"/applications/{app3.id}/status",
            json={"status": "academically_approved"},
            headers=_auth_headers(sup1),
        )
        assert r_sup_race.status_code == 403

        # Verify update_project and update_project_seats also use populate_existing + with_for_update
        pop_calls.clear()
        wfu_calls.clear()
        assert client.put(
            f"/projects/{proj.id}/seats",
            json={"seats": 4},
            headers=_auth_headers(sup2),
        ).status_code == 200
        assert len(pop_calls) >= 1 and len(wfu_calls) >= 1

        pop_calls.clear()
        wfu_calls.clear()
        assert client.put(
            f"/projects/{proj.id}",
            json={"title": f"Updated Lock {tag}"},
            headers=_auth_headers(sup2),
        ).status_code == 200
        assert len(pop_calls) >= 1 and len(wfu_calls) >= 1
    finally:
        db.close()


@pytest.mark.skipif(
    not os.getenv("POSTGRES_TEST_URL"),
    reason="Requires PostgreSQL (POSTGRES_TEST_URL) for real FOR UPDATE row-lock concurrency",
)
def test_fix01_postgresql_concurrent_seat_acceptance_and_reduction():
    """Real PostgreSQL concurrent row-lock verification across separate connections/transactions."""
    import concurrent.futures
    import threading
    import time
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

    def override_get_db():
        s = PgSession()
        try:
            yield s
        finally:
            s.close()

    try:
        sup = _create_user(db, email=f"pg_sup_{tag}@example.com", role="supervisor", full_name="PG Sup")
        sup2 = _create_user(db, email=f"pg_sup2_{tag}@example.com", role="supervisor", full_name="PG Sup 2")
        comp = _create_user(db, email=f"pg_co_{tag}@example.com", role="partner", full_name="PG Co")
        stu1 = _create_user(db, email=f"pg_st1_{tag}@example.com", role="student", full_name="PG S1")
        stu2 = _create_user(db, email=f"pg_st2_{tag}@example.com", role="student", full_name="PG S2")
        stu3 = _create_user(db, email=f"pg_st3_{tag}@example.com", role="student", full_name="PG S3")

        # 1. Real HTTP/endpoint race: 2 concurrent approvals competing for 1 seat
        proj = models.Project(
            title=f"PG Race {tag}",
            description="PG concurrent test",
            required_skills="Python",
            status="approved",
            max_members=1,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)

        app1 = models.Application(project_id=proj.id, student_id=stu1.id, status="applied")
        app2 = models.Application(project_id=proj.id, student_id=stu2.id, status="applied")
        db.add_all([app1, app2])
        db.commit()
        db.refresh(app1)
        db.refresh(app2)

        main.app.dependency_overrides[main.get_db] = override_get_db
        barrier = threading.Barrier(2)
        sup_headers = _auth_headers(sup)

        def call_accept(app_id: int):
            with TestClient(main.app) as thread_client:
                barrier.wait(timeout=5)
                resp = thread_client.put(
                    f"/applications/{app_id}/status",
                    json={"status": "academically_approved"},
                    headers=sup_headers,
                )
                return resp.status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(call_accept, [app1.id, app2.id]))
        assert sorted(statuses) == [200, 400]
        assert main.get_project_accepted_members(proj.id, db) == 1

        # 2. Concurrent seat reduction vs blocked FOR UPDATE acceptance with pre-loaded stale identity map
        proj2 = models.Project(
            title=f"PG SeatReduce {tag}",
            description="Seat reduction race",
            required_skills="Python",
            status="approved",
            max_members=2,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj2)
        db.commit()
        db.refresh(proj2)
        db.add(models.Application(project_id=proj2.id, student_id=stu1.id, status="academically_approved"))
        app_wait = models.Application(project_id=proj2.id, student_id=stu3.id, status="applied")
        db.add(app_wait)
        db.commit()
        db.refresh(app_wait)

        lock_acquired = threading.Event()
        stale_preloaded = threading.Event()

        def seat_reducer():
            rs = PgSession()
            try:
                locked = main.lock_project_for_update(proj2.id, rs)
                lock_acquired.set()
                assert stale_preloaded.wait(timeout=5)
                time.sleep(0.15)
                locked.max_members = 1
                rs.commit()
            finally:
                rs.close()

        def delayed_acceptor():
            asess = PgSession()
            try:
                assert lock_acquired.wait(timeout=5)
                pre = asess.query(models.Project).filter(models.Project.id == proj2.id).first()
                assert pre.max_members == 2  # Stale value in identity map before FOR UPDATE
                stale_preloaded.set()
                locked = main.lock_project_for_update(proj2.id, asess)
                assert locked.max_members == 1  # Refreshed from committed PostgreSQL row after lock!
                count = main.get_project_accepted_members(proj2.id, asess)
                assert count >= (locked.max_members or 4)
                asess.rollback()
                return False
            finally:
                asess.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(seat_reducer)
            f2 = pool.submit(delayed_acceptor)
            f1.result(timeout=10)
            accepted = f2.result(timeout=10)
        assert accepted is False
        assert main.get_project_accepted_members(proj2.id, db) == 1

        # 3. Verify refreshed status and supervisor_id after FOR UPDATE in separate transactions
        proj3 = models.Project(
            title=f"PG RefreshFields {tag}",
            description="Status and supervisor refresh",
            required_skills="Python",
            status="approved",
            max_members=3,
            created_by=comp.id,
            supervisor_id=None,
        )
        db.add(proj3)
        db.commit()
        db.refresh(proj3)

        l3 = threading.Event()
        p3 = threading.Event()

        def updater():
            us = PgSession()
            try:
                locked = main.lock_project_for_update(proj3.id, us)
                l3.set()
                assert p3.wait(timeout=5)
                time.sleep(0.15)
                locked.status = "pending"
                locked.supervisor_id = sup2.id
                locked.max_members = 5
                us.commit()
            finally:
                us.close()

        def reader_after_lock():
            rs = PgSession()
            try:
                assert l3.wait(timeout=5)
                stale = rs.query(models.Project).filter(models.Project.id == proj3.id).first()
                assert stale.status == "approved" and stale.supervisor_id is None and stale.max_members == 3
                p3.set()
                refreshed = main.lock_project_for_update(proj3.id, rs)
                assert refreshed.status == "pending"
                assert refreshed.supervisor_id == sup2.id
                assert refreshed.max_members == 5
                rs.rollback()
            finally:
                rs.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            u = pool.submit(updater)
            r = pool.submit(reader_after_lock)
            u.result(timeout=10)
            r.result(timeout=10)
    finally:
        main.app.dependency_overrides.clear()
        db.close()
        pg_engine.dispose()


def test_fix02_storage_keys_reject_newline_and_carriage_return(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup = _create_user(db, email=f"fix02_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"fix02_st_{tag}@example.com", role="student", full_name="Stu")
        proj = models.Project(
            title=f"FIX02 {tag}",
            description="Report key validation",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=sup.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        good_key = f"reports/{stu.id}/" + ("a" * 32) + ".pdf"
        assert storage.validate_key(good_key) == good_key
        assert storage.is_valid_user_report_key(good_key, stu.id) is True

        for bad_key in [
            good_key + "\n",
            good_key + "\r",
            good_key + "\r\n",
            f"reports\n/{stu.id}/" + ("a" * 32) + ".pdf",
            f"cvs/{stu.id}/" + ("b" * 32) + ".pdf\n",
            f"cvs/{stu.id}/file\rname.pdf",
        ]:
            with pytest.raises(storage.StorageError):
                storage.validate_key(bad_key)
            with pytest.raises(storage.StorageError):
                storage._local_path(bad_key)
            assert storage.is_valid_user_report_key(bad_key, stu.id) is False

        r_nl = client.post(
            "/reports/",
            json={"project_id": proj.id, "title": "Newline Bypass", "file_key": good_key + "\n"},
            headers=_auth_headers(stu),
        )
        assert r_nl.status_code == 400
    finally:
        db.close()


def test_fix03_admin_delete_user_cleans_cv_and_reports_safely(monkeypatch, tmp_path):
    from sqlalchemy.orm import Session as SASession

    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        admin = _create_user(db, email=f"fix03_adm_{tag}@example.com", role="admin", full_name="Admin")
        sup = _create_user(db, email=f"fix03_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"fix03_st_{tag}@example.com", role="student", full_name="Student")

        proj = models.Project(
            title=f"FIX03 {tag}",
            description="User cleanup test",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=sup.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        db.add(models.Application(project_id=proj.id, student_id=stu.id, status="academically_approved"))
        db.commit()

        # Upload student CV and 2 report files
        r_cv = client.post(
            "/users/me/cv-upload",
            files={"file": ("cv.pdf", b"%PDF-1.4 student cv", "application/pdf")},
            headers=_auth_headers(stu),
        )
        assert r_cv.status_code == 200

        report_keys = []
        for idx in range(2):
            up = client.post(
                "/reports/upload",
                files={"file": (f"rep{idx}.pdf", b"%PDF-1.4 report content", "application/pdf")},
                headers=_auth_headers(stu),
            )
            assert up.status_code == 200
            fkey = up.json()["file_key"]
            report_keys.append(fkey)
            rep = client.post(
                "/reports/",
                json={"project_id": proj.id, "title": f"Report {idx}", "file_key": fkey},
                headers=_auth_headers(stu),
            )
            assert rep.status_code == 201

        db.expire_all()
        prof = db.query(models.StudentProfile).filter(models.StudentProfile.user_id == stu.id).first()
        cv_key = prof.cv_key
        assert cv_key is not None
        cv_path = storage._local_path(cv_key)
        rep_paths = [storage._local_path(k) for k in report_keys]
        assert os.path.exists(cv_path) and all(os.path.exists(p) for p in rep_paths)

        # 1. Failed DB commit must NOT delete CV or Report storage files
        deleted_calls = []
        orig_delete = storage.delete
        orig_commit = SASession.commit

        monkeypatch.setattr(storage, "delete", lambda k: deleted_calls.append(k))
        monkeypatch.setattr(SASession, "commit", lambda self: (_ for _ in ()).throw(RuntimeError("commit fail")))
        r_fail = client.delete(f"/admin/users/{stu.id}", headers=_auth_headers(admin))
        assert r_fail.status_code == 500
        assert deleted_calls == []
        assert os.path.exists(cv_path) and all(os.path.exists(p) for p in rep_paths)

        # 2. Individual storage deletion failure on one key must NOT break 204 or skip remaining keys
        monkeypatch.setattr(SASession, "commit", orig_commit)

        def flaky_delete(k):
            if k == report_keys[0]:
                raise RuntimeError("transient storage failure")
            return orig_delete(k)

        monkeypatch.setattr(storage, "delete", flaky_delete)
        r_ok = client.delete(f"/admin/users/{stu.id}", headers=_auth_headers(admin))
        assert r_ok.status_code == 204
        assert db.query(models.User).filter(models.User.id == stu.id).first() is None
        assert not os.path.exists(cv_path)
        assert not os.path.exists(rep_paths[1])
    finally:
        db.close()


def test_fix04_student_created_approved_project_deletion(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        sup = _create_user(db, email=f"fix04_sup_{tag}@example.com", role="supervisor", full_name="Sup")
        stu = _create_user(db, email=f"fix04_st_{tag}@example.com", role="student", full_name="Stu Owner")

        # 1. Student-created approved project WITH 0 Application rows + 1 submitted report -> BLOCKED for student
        p_with_rep = models.Project(
            title=f"Student Approved With Report {tag}",
            description="Has reports",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=stu.id,
            supervisor_id=sup.id,
        )
        # 2. Student-created approved project WITH 0 Application rows, 0 reports, 0 academic messages -> ALLOWED
        p_clean = models.Project(
            title=f"Student Approved Empty {tag}",
            description="No activity",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=stu.id,
            supervisor_id=sup.id,
        )
        # 3. Student-created approved project WITH 0 Application rows + academic supervision message -> BLOCKED
        p_with_msg = models.Project(
            title=f"Student Approved With Msg {tag}",
            description="Has academic message",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=stu.id,
            supervisor_id=sup.id,
        )
        db.add_all([p_with_rep, p_clean, p_with_msg])
        db.commit()
        db.refresh(p_with_rep)
        db.refresh(p_clean)
        db.refresh(p_with_msg)

        up = client.post(
            "/reports/upload",
            files={"file": ("progress.pdf", b"%PDF-1.4 student creator report", "application/pdf")},
            headers=_auth_headers(stu),
        )
        assert up.status_code == 200
        rep_key = up.json()["file_key"]
        rep_path = storage._local_path(rep_key)

        r_rep = client.post(
            "/reports/",
            json={"project_id": p_with_rep.id, "title": "Milestone 1", "file_key": rep_key},
            headers=_auth_headers(stu),
        )
        assert r_rep.status_code == 201

        db.add(models.Message(
            project_id=p_with_msg.id,
            sender_id=sup.id,
            conversation_type="supervisor_student",
            text="Academic supervision feedback",
        ))
        db.commit()

        # Student cannot delete approved project with submitted report (even with 0 Applications)
        assert client.delete(f"/projects/{p_with_rep.id}", headers=_auth_headers(stu)).status_code == 400
        assert os.path.exists(rep_path)

        # Student cannot delete approved project with academic supervision messages
        assert client.delete(f"/projects/{p_with_msg.id}", headers=_auth_headers(stu)).status_code == 400

        # Student CAN delete approved project that has zero members and zero protected activity
        assert client.delete(f"/projects/{p_clean.id}", headers=_auth_headers(stu)).status_code == 204

        # Assigned supervisor CAN delete the approved project with reports -> file cleaned up
        assert client.delete(f"/projects/{p_with_rep.id}", headers=_auth_headers(sup)).status_code == 204
        assert not os.path.exists(rep_path)
    finally:
        db.close()


def test_fix05_atomic_rate_limiter_under_concurrency():
    import concurrent.futures
    import threading

    limiter = ratelimit.SlidingWindowLimiter(limit=5, window=60, max_keys=50)
    threads = 30
    barrier = threading.Barrier(threads)

    def attempt(_):
        barrier.wait(timeout=5)
        return limiter.consume("concurrent-client")

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
        outcomes = list(pool.map(attempt, range(threads)))

    allowed = [r for r in outcomes if r is None]
    blocked = [r for r in outcomes if r is not None]
    assert len(allowed) == 5
    assert len(blocked) == 25
    assert all(isinstance(w, int) and w >= 1 for w in blocked)


def test_fix06_create_user_rolls_back_on_profile_failure(monkeypatch):
    from sqlalchemy.orm import Session as SASession

    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    fail_email = f"fix06_fail_{tag}@example.com"
    ok_email = f"fix06_ok_{tag}@example.com"
    try:
        orig_commit = SASession.commit

        def fail_on_student_commit(self):
            if any(isinstance(obj, models.StudentProfile) for obj in self.new):
                raise RuntimeError("simulated StudentProfile failure")
            return orig_commit(self)

        monkeypatch.setattr(SASession, "commit", fail_on_student_commit)
        r_fail = client.post(
            "/users/",
            json={
                "full_name": "Rollback Student",
                "email": fail_email,
                "password": "StrongPassword#2026",
                "role": "student",
                "major": "CS",
            },
        )
        assert r_fail.status_code == 400
        assert db.query(models.User).filter(models.User.email == fail_email).first() is None

        # Restore commit -> normal student registration persists User + StudentProfile atomically
        monkeypatch.setattr(SASession, "commit", orig_commit)
        r_ok = client.post(
            "/users/",
            json={
                "full_name": "Valid Student",
                "email": ok_email,
                "password": "StrongPassword#2026",
                "role": "student",
                "major": "CS",
            },
        )
        assert r_ok.status_code == 201
        created = db.query(models.User).filter(models.User.email == ok_email).first()
        assert created is not None
        prof = db.query(models.StudentProfile).filter(models.StudentProfile.user_id == created.id).first()
        assert prof is not None and prof.major == "CS"

        # Duplicate email still returns 400
        r_dup = client.post(
            "/users/",
            json={
                "full_name": "Dup Student",
                "email": ok_email,
                "password": "StrongPassword#2026",
                "role": "student",
            },
        )
        assert r_dup.status_code == 400
    finally:
        db.close()






