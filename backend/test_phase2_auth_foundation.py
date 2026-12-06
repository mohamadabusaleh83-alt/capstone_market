"""
Phase 2 / Stage A (P2-02-A): Centralized Authorization Foundation Tests.
Verifies centralized helpers and boundary conditions across separate roles:
Admin, Supervisor A, Supervisor B, Student A, Student B, Company A, Company B.
"""
import os
import sys
import tempfile
import uuid

_TEMP_DB = os.path.join(tempfile.gettempdir(), f"capstone_p2_02a_{os.getpid()}.db").replace("\\", "/")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEMP_DB}")
os.environ.setdefault("SECRET_KEY", "phase2-stage-a-auth-foundation-test-key-0123456789abcdef")
os.environ.setdefault("DEV_INSECURE_KEY", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest
from fastapi.testclient import TestClient

import main
import models
import ratelimit
import storage
import utils
from database import SessionLocal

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


def _create_user(db, *, email: str, role: str, full_name: str, is_active: bool = True) -> models.User:
    user = models.User(
        full_name=full_name,
        email=email,
        password_hash=utils.hash_password("StrongPass#2026"),
        role=role,
        skills="Python",
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    if role == "student":
        db.add(models.StudentProfile(user_id=user.id, skills="Python", interests=""))
    db.commit()
    db.refresh(user)
    return user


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


def test_p2_02_a_supervisor_can_manage_and_invalid_objects():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _create_user(db, email=f"a_adm_{tag}@example.com", role="admin", full_name="Admin")
        sup_a = _create_user(db, email=f"a_sa_{tag}@example.com", role="supervisor", full_name="Sup A")
        sup_b = _create_user(db, email=f"a_sb_{tag}@example.com", role="supervisor", full_name="Sup B")
        sup_inactive = _create_user(db, email=f"a_si_{tag}@example.com", role="supervisor", full_name="Sup Inactive", is_active=False)
        stu_a = _create_user(db, email=f"a_st_{tag}@example.com", role="student", full_name="Stu A")
        comp_a = _create_user(db, email=f"a_co_{tag}@example.com", role="partner", full_name="Comp A")
        user_ids = [admin.id, sup_a.id, sup_b.id, sup_inactive.id, stu_a.id, comp_a.id]

        p_a = models.Project(
            title=f"Proj A {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_a.id,
        )
        p_b = models.Project(
            title=f"Proj B {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_b.id,
        )
        p_unassigned = models.Project(
            title=f"Proj None {tag}", description="d", required_skills="Python",
            status="pending", max_members=4, created_by=comp_a.id, supervisor_id=None,
        )
        db.add_all([p_a, p_b, p_unassigned])
        db.commit()
        for p in (p_a, p_b, p_unassigned):
            db.refresh(p)
            project_ids.append(p.id)

        # Admin manages all valid projects regardless of supervisor_id (never needs admin.id in supervisor_id)
        assert main.supervisor_can_manage(p_a, admin) is True
        assert main.supervisor_can_manage(p_b, admin) is True
        assert main.supervisor_can_manage(p_unassigned, admin) is True

        # Assigned supervisor manages only explicitly assigned project
        assert main.supervisor_can_manage(p_a, sup_a) is True
        assert main.supervisor_can_manage(p_b, sup_a) is False
        assert main.supervisor_can_manage(p_unassigned, sup_a) is False
        assert main.supervisor_can_manage(p_b, sup_b) is True
        assert main.supervisor_can_manage(p_a, sup_b) is False
        assert main.supervisor_can_manage(p_unassigned, sup_b) is False

        # Invalid project or invalid/inactive/unsaved user rejected
        assert main.supervisor_can_manage(None, admin) is False
        assert main.supervisor_can_manage(None, sup_a) is False
        assert main.supervisor_can_manage(p_a, None) is False
        assert main.supervisor_can_manage(p_unassigned, models.User(id=None, role="supervisor", is_active=True)) is False
        assert main.supervisor_can_manage(p_a, sup_inactive) is False
        assert main.supervisor_can_manage(p_a, stu_a) is False
        assert main.supervisor_can_manage(p_a, comp_a) is False

        # Valid assignee helper: active supervisor only (never admin, student, company, or inactive)
        assert main.is_valid_supervisor_assignee(sup_a) is True
        assert main.is_valid_supervisor_assignee(sup_b) is True
        assert main.is_valid_supervisor_assignee(admin) is False
        assert main.is_valid_supervisor_assignee(sup_inactive) is False
        assert main.is_valid_supervisor_assignee(stu_a) is False
        assert main.is_valid_supervisor_assignee(comp_a) is False
        assert main.is_valid_supervisor_assignee(None) is False
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_02_a_can_view_student_cv_academic_relationships(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _create_user(db, email=f"b_adm_{tag}@example.com", role="admin", full_name="Admin")
        sup_a = _create_user(db, email=f"b_sa_{tag}@example.com", role="supervisor", full_name="Sup A")
        sup_b = _create_user(db, email=f"b_sb_{tag}@example.com", role="supervisor", full_name="Sup B")
        comp_a = _create_user(db, email=f"b_ca_{tag}@example.com", role="partner", full_name="Comp A")
        comp_b = _create_user(db, email=f"b_cb_{tag}@example.com", role="partner", full_name="Comp B")

        stu_applied = _create_user(db, email=f"b_s_app_{tag}@example.com", role="student", full_name="Stu Applied")
        stu_accepted = _create_user(db, email=f"b_s_acc_{tag}@example.com", role="student", full_name="Stu Accepted")
        stu_creator = _create_user(db, email=f"b_s_cre_{tag}@example.com", role="student", full_name="Stu Creator")
        stu_rejected = _create_user(db, email=f"b_s_rej_{tag}@example.com", role="student", full_name="Stu Rejected")
        stu_other_sup = _create_user(db, email=f"b_s_ob_{tag}@example.com", role="student", full_name="Stu OtherSup")
        stu_unassigned = _create_user(db, email=f"b_s_un_{tag}@example.com", role="student", full_name="Stu Unassigned")
        user_ids = [
            admin.id, sup_a.id, sup_b.id, comp_a.id, comp_b.id,
            stu_applied.id, stu_accepted.id, stu_creator.id, stu_rejected.id, stu_other_sup.id, stu_unassigned.id,
        ]

        # Give students CV files via upload endpoint
        for stu in (stu_applied, stu_rejected, stu_other_sup):
            r_up = client.post(
                "/users/me/cv-upload",
                files={"file": ("cv.pdf", b"%PDF-1.4 cv test", "application/pdf")},
                headers=_auth(stu),
            )
            assert r_up.status_code == 200

        p_a = models.Project(
            title=f"SupA Main {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_a.id,
        )
        p_a_creator = models.Project(
            title=f"SupA Creator {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=stu_creator.id, supervisor_id=sup_a.id,
        )
        p_b = models.Project(
            title=f"SupB Main {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_b.id, supervisor_id=sup_b.id,
        )
        p_unassigned = models.Project(
            title=f"Unassigned {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=None,
        )
        db.add_all([p_a, p_a_creator, p_b, p_unassigned])
        db.commit()
        for p in (p_a, p_a_creator, p_b, p_unassigned):
            db.refresh(p)
            project_ids.append(p.id)

        db.add_all([
            models.Application(project_id=p_a.id, student_id=stu_applied.id, status="applied"),
            models.Application(project_id=p_a.id, student_id=stu_accepted.id, status="academically_approved"),
            models.Application(project_id=p_a.id, student_id=stu_rejected.id, status="rejected"),
            models.Application(project_id=p_b.id, student_id=stu_other_sup.id, status="academically_approved"),
            models.Application(project_id=p_unassigned.id, student_id=stu_unassigned.id, status="applied"),
        ])
        db.commit()

        # Allowed for Sup A: active applicant, accepted member, student project creator
        assert main.can_view_student_cv(sup_a, stu_applied.id, db) is True
        assert main.can_view_student_cv(sup_a, stu_accepted.id, db) is True
        assert main.can_view_student_cv(sup_a, stu_creator.id, db) is True

        # Denied for Sup A: rejected student, student in Sup B's project, student in unassigned project, company user
        assert main.can_view_student_cv(sup_a, stu_rejected.id, db) is False
        assert main.can_view_student_cv(sup_a, stu_other_sup.id, db) is False
        assert main.can_view_student_cv(sup_a, stu_unassigned.id, db) is False
        assert main.can_view_student_cv(sup_a, comp_a.id, db) is False

        # Sup B only sees Stu on p_b
        assert main.can_view_student_cv(sup_b, stu_other_sup.id, db) is True
        assert main.can_view_student_cv(sup_b, stu_applied.id, db) is False
        assert main.can_view_student_cv(sup_b, stu_creator.id, db) is False

        # Student sees self only; Companies never see student CVs; Admin sees all
        assert main.can_view_student_cv(stu_applied, stu_applied.id, db) is True
        assert main.can_view_student_cv(stu_applied, stu_accepted.id, db) is False
        assert main.can_view_student_cv(comp_a, stu_accepted.id, db) is False
        assert main.can_view_student_cv(admin, stu_rejected.id, db) is True
        assert main.can_view_student_cv(admin, stu_unassigned.id, db) is True
        assert main.can_view_student_cv(None, stu_applied.id, db) is False
        assert main.can_view_student_cv(sup_a, 999999999, db) is False
        assert main.can_view_student_cv(sup_a, None, db) is False

        # Rejected on p_a PLUS active on another Sup A project p_a_creator -> allowed via p_a_creator
        db.add(models.Application(project_id=p_a_creator.id, student_id=stu_rejected.id, status="applied"))
        db.commit()
        assert main.can_view_student_cv(sup_a, stu_rejected.id, db) is True

        # HTTP verification: GET /users/{id}/cv
        assert client.get(f"/users/{stu_applied.id}/cv", headers=_auth(sup_a)).status_code == 200
        assert client.get(f"/users/{stu_other_sup.id}/cv", headers=_auth(sup_a)).status_code == 403
        assert client.get(f"/users/{stu_applied.id}/cv", headers=_auth(sup_b)).status_code == 403
        assert client.get(f"/users/{stu_applied.id}/cv", headers=_auth(comp_a)).status_code == 403
        assert client.get(f"/users/{stu_other_sup.id}/cv", headers=_auth(admin)).status_code == 200
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_02_a_can_view_and_review_report_separation(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _create_user(db, email=f"c_adm_{tag}@example.com", role="admin", full_name="Admin")
        sup_a = _create_user(db, email=f"c_sa_{tag}@example.com", role="supervisor", full_name="Sup A")
        sup_b = _create_user(db, email=f"c_sb_{tag}@example.com", role="supervisor", full_name="Sup B")
        comp_a = _create_user(db, email=f"c_ca_{tag}@example.com", role="partner", full_name="Comp A")
        comp_b = _create_user(db, email=f"c_cb_{tag}@example.com", role="partner", full_name="Comp B")
        stu_a = _create_user(db, email=f"c_sta_{tag}@example.com", role="student", full_name="Stu A")
        stu_team = _create_user(db, email=f"c_stt_{tag}@example.com", role="student", full_name="Stu Team")
        stu_b = _create_user(db, email=f"c_stb_{tag}@example.com", role="student", full_name="Stu B")
        user_ids = [admin.id, sup_a.id, sup_b.id, comp_a.id, comp_b.id, stu_a.id, stu_team.id, stu_b.id]

        p_a = models.Project(
            title=f"RepA {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_a.id,
        )
        p_unassigned = models.Project(
            title=f"RepNone {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_b.id, supervisor_id=None,
        )
        db.add_all([p_a, p_unassigned])
        db.commit()
        db.refresh(p_a)
        db.refresh(p_unassigned)
        project_ids = [p_a.id, p_unassigned.id]

        db.add_all([
            models.Application(project_id=p_a.id, student_id=stu_a.id, status="academically_approved"),
            models.Application(project_id=p_a.id, student_id=stu_team.id, status="academically_approved"),
            models.Application(project_id=p_unassigned.id, student_id=stu_b.id, status="academically_approved"),
        ])
        db.commit()

        up = client.post(
            "/reports/upload",
            files={"file": ("rep.pdf", b"%PDF-1.4 rep test", "application/pdf")},
            headers=_auth(stu_a),
        )
        assert up.status_code == 200
        rep_a = models.Report(
            project_id=p_a.id, student_id=stu_a.id, title="Rep A", file_key=up.json()["file_key"], status="pending"
        )
        rep_unassigned = models.Report(
            project_id=p_unassigned.id, student_id=stu_b.id, title="Rep Unassigned", status="pending"
        )
        db.add_all([rep_a, rep_unassigned])
        db.commit()
        db.refresh(rep_a)
        db.refresh(rep_unassigned)

        # View vs Review checks on p_a
        assert main.can_view_report(rep_a, p_a, admin, db) is True
        assert main.can_review_report(p_a, admin) is True

        assert main.can_view_report(rep_a, p_a, sup_a, db) is True
        assert main.can_review_report(p_a, sup_a) is True

        # Cross-supervisor and unassigned-supervisor access blocked for both viewing and reviewing
        assert main.can_view_report(rep_a, p_a, sup_b, db) is False
        assert main.can_review_report(p_a, sup_b) is False
        assert main.can_view_report(rep_unassigned, p_unassigned, sup_a, db) is False
        assert main.can_review_report(p_unassigned, sup_a) is False

        # Company A owns p_a -> view & review allowed; Company B blocked
        assert main.can_view_report(rep_a, p_a, comp_a, db) is True
        assert main.can_review_report(p_a, comp_a) is True
        assert main.can_view_report(rep_a, p_a, comp_b, db) is False
        assert main.can_review_report(p_a, comp_b) is False

        # Author & team member can VIEW, NEVER evaluate/review; unrelated student neither
        assert main.can_view_report(rep_a, p_a, stu_a, db) is True
        assert main.can_review_report(p_a, stu_a) is False
        assert main.can_view_report(rep_a, p_a, stu_team, db) is True
        assert main.can_review_report(p_a, stu_team) is False
        assert main.can_view_report(rep_a, p_a, stu_b, db) is False
        assert main.can_review_report(p_a, stu_b) is False

        # Guard invalid/mismatched objects
        assert main.can_view_report(rep_a, None, admin, db) is False
        assert main.can_view_report(None, p_a, admin, db) is False
        assert main.can_view_report(rep_a, p_unassigned, admin, db) is False
        assert main.can_review_report(None, admin) is False

        # HTTP /reports/{id}/file verification
        assert client.get(f"/reports/{rep_a.id}/file", headers=_auth(sup_a)).status_code == 200
        assert client.get(f"/reports/{rep_a.id}/file", headers=_auth(sup_b)).status_code == 403
        assert client.get(f"/reports/{rep_a.id}/file", headers=_auth(admin)).status_code == 200
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_02_a_visible_projects_and_channels_boundaries():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _create_user(db, email=f"d_adm_{tag}@example.com", role="admin", full_name="Admin")
        sup_a = _create_user(db, email=f"d_sa_{tag}@example.com", role="supervisor", full_name="Sup A")
        sup_b = _create_user(db, email=f"d_sb_{tag}@example.com", role="supervisor", full_name="Sup B")
        comp_a = _create_user(db, email=f"d_ca_{tag}@example.com", role="partner", full_name="Comp A")
        comp_b = _create_user(db, email=f"d_cb_{tag}@example.com", role="partner", full_name="Comp B")
        stu_a = _create_user(db, email=f"d_sta_{tag}@example.com", role="student", full_name="Stu A")
        user_ids = [admin.id, sup_a.id, sup_b.id, comp_a.id, comp_b.id, stu_a.id]

        p_pub_approved = models.Project(
            title=f"PubApproved {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_a.id,
        )
        p_b_pending = models.Project(
            title=f"SupBPending {tag}", description="d", required_skills="Python",
            status="pending", max_members=4, created_by=comp_b.id, supervisor_id=sup_b.id,
        )
        p_unassigned_pending = models.Project(
            title=f"UnassignedPending {tag}", description="d", required_skills="Python",
            status="pending", max_members=4, created_by=comp_a.id, supervisor_id=None,
        )
        db.add_all([p_pub_approved, p_b_pending, p_unassigned_pending])
        db.commit()
        for p in (p_pub_approved, p_b_pending, p_unassigned_pending):
            db.refresh(p)
            project_ids.append(p.id)

        # Approved project remains publicly visible to students, companies, and supervisors
        assert client.get(f"/projects/{p_pub_approved.id}", headers=_auth(stu_a)).status_code == 200
        assert client.get(f"/projects/{p_pub_approved.id}", headers=_auth(comp_b)).status_code == 200
        assert client.get(f"/projects/{p_pub_approved.id}", headers=_auth(sup_b)).status_code == 200

        # Sup A cannot see Sup B's pending or unassigned pending projects (404), Admin sees all (200)
        assert client.get(f"/projects/{p_b_pending.id}", headers=_auth(sup_a)).status_code == 404
        assert client.get(f"/projects/{p_unassigned_pending.id}", headers=_auth(sup_a)).status_code == 404
        assert client.get(f"/projects/{p_b_pending.id}", headers=_auth(sup_b)).status_code == 200
        assert client.get(f"/projects/{p_b_pending.id}", headers=_auth(admin)).status_code == 200
        assert client.get(f"/projects/{p_unassigned_pending.id}", headers=_auth(admin)).status_code == 200

        # Company A still sees its own pending project; Company B does not
        assert client.get(f"/projects/{p_unassigned_pending.id}", headers=_auth(comp_a)).status_code == 200
        assert client.get(f"/projects/{p_unassigned_pending.id}", headers=_auth(comp_b)).status_code == 404

        # Channel access rejects None/inactive users and unassigned supervisors
        assert main.check_channel_access(None, "company_student", admin, db) is False
        assert main.check_channel_access(p_pub_approved, "company_student", None, db) is False
        assert main.check_channel_access(p_unassigned_pending, "supervisor_student", sup_a, db) is False
        assert main.check_channel_access(p_pub_approved, "supervisor_student", sup_a, db) is True
        assert main.check_channel_access(p_pub_approved, "supervisor_student", sup_b, db) is False
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()
