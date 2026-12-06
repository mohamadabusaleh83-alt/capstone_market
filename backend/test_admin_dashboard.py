"""
Phase 2 Admin Dashboard, Supervisor Management, Audit Log, CLI Provisioning,
and Strict Authorization Tests.
"""
import os
import sys
import tempfile
import uuid

_TEMP_DB = os.path.join(tempfile.gettempdir(), f"capstone_admin_dash_{os.getpid()}.db").replace("\\", "/")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEMP_DB}")
os.environ.setdefault("SECRET_KEY", "admin-dashboard-test-secret-key-0123456789abcdef")
os.environ.setdefault("DEV_INSECURE_KEY", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest
from fastapi.testclient import TestClient

import create_admin
import main
import models
import ratelimit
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
        ratelimit.PASSWORD_CHANGE_LIMITER,
    ):
        limiter.clear()
    yield


def _mk_user(db, *, email: str, role: str, full_name: str, is_active: bool = True, password: str = "StrongPass#2026"):
    u = models.User(
        full_name=full_name,
        email=email,
        password_hash=utils.hash_password(password),
        role=role,
        skills="Python, FastAPI",
        is_active=is_active,
    )
    db.add(u)
    db.flush()
    if role == "student":
        db.add(models.StudentProfile(user_id=u.id, major="Software Engineering", skills="Python", interests=""))
    db.commit()
    db.refresh(u)
    return u


def _hdr(user: models.User) -> dict:
    return {"Authorization": f"Bearer {main.issue_token(user)}"}


def _cleanup(db, *, user_ids=None, project_ids=None):
    if project_ids:
        db.query(models.AuditLog).filter(models.AuditLog.target_type == "project", models.AuditLog.target_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Notification).filter(models.Notification.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Message).filter(models.Message.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Report).filter(models.Report.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Favorite).filter(models.Favorite.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Application).filter(models.Application.project_id.in_(project_ids)).delete(synchronize_session=False)
        db.query(models.Project).filter(models.Project.id.in_(project_ids)).delete(synchronize_session=False)
    if user_ids:
        db.query(models.AuditLog).filter(models.AuditLog.actor_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.AuditLog).filter(models.AuditLog.target_type == "user", models.AuditLog.target_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.Notification).filter(models.Notification.user_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.StudentProfile).filter(models.StudentProfile.user_id.in_(user_ids)).delete(synchronize_session=False)
        db.query(models.User).filter(models.User.id.in_(user_ids)).delete(synchronize_session=False)
    db.commit()


def test_admin_analytics_supervisors_workload_and_audit_trail():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _mk_user(db, email=f"adm_{tag}@u.edu", role="admin", full_name=f"Adm {tag}")
        sup_inactive = _mk_user(db, email=f"supi_{tag}@u.edu", role="supervisor", full_name=f"Sup Inactive {tag}", is_active=False)
        comp = _mk_user(db, email=f"comp_{tag}@u.edu", role="partner", full_name=f"Comp {tag}")
        stu = _mk_user(db, email=f"stu_{tag}@u.edu", role="student", full_name=f"Stu {tag}")
        user_ids = [admin.id, sup_inactive.id, comp.id, stu.id]

        # Non-admin roles must be rejected from Admin-only endpoints
        assert client.get("/admin/supervisors").status_code == 401
        assert client.get("/admin/audit-logs").status_code == 401
        assert client.get("/analytics/overview").status_code == 401
        for non_admin in (stu, comp):
            assert client.get("/admin/supervisors", headers=_hdr(non_admin)).status_code == 403
            assert client.get("/admin/users", headers=_hdr(non_admin)).status_code == 403
            assert client.get("/admin/audit-logs", headers=_hdr(non_admin)).status_code == 403
            assert client.get("/analytics/overview", headers=_hdr(non_admin)).status_code == 403

        # 1. Admin creates two active supervisors via /admin/users
        s1_email = f"sup1_{tag}@u.edu"
        s2_email = f"sup2_{tag}@u.edu"
        r_s1 = client.post(
            "/admin/users",
            json={"full_name": f"Sup One {tag}", "email": s1_email, "password": "SupStrong#2026", "role": "supervisor"},
            headers=_hdr(admin),
        )
        r_s2 = client.post(
            "/admin/users",
            json={"full_name": f"Sup Two {tag}", "email": s2_email, "password": "SupStrong#2026", "role": "supervisor"},
            headers=_hdr(admin),
        )
        assert r_s1.status_code == 201 and r_s2.status_code == 201
        sup1_id = r_s1.json()["id"]
        sup2_id = r_s2.json()["id"]
        sup1 = db.query(models.User).filter(models.User.id == sup1_id).first()
        sup2 = db.query(models.User).filter(models.User.id == sup2_id).first()
        user_ids.extend([sup1_id, sup2_id])

        # Supervisors must also be denied Admin-only routes
        assert client.get("/admin/supervisors", headers=_hdr(sup1)).status_code == 403
        assert client.get(f"/admin/supervisors/{sup1_id}/projects", headers=_hdr(sup1)).status_code == 403
        assert client.get("/admin/audit-logs", headers=_hdr(sup1)).status_code == 403

        # 2. Find supervisors with search and is_active filter
        r_sup_active = client.get(f"/admin/supervisors?q={tag}&is_active=true", headers=_hdr(admin))
        assert r_sup_active.status_code == 200
        assert {s["id"] for s in r_sup_active.json()} == {sup1_id, sup2_id}

        r_sup_disabled = client.get(f"/admin/supervisors?q={tag}&is_active=false", headers=_hdr(admin))
        assert r_sup_disabled.status_code == 200
        assert [s["id"] for s in r_sup_disabled.json()] == [sup_inactive.id]

        # 3. Company creates an unassigned pending project
        r_proj = client.post(
            "/projects/",
            json={"title": f"Admin Assign Flow {tag}", "description": "Testing full flow", "required_skills": "Python", "max_members": 3},
            headers=_hdr(comp),
        )
        assert r_proj.status_code == 201
        pid = r_proj.json()["id"]
        project_ids.append(pid)

        # Admin analytics overview reflects real unassigned + admin counts; Supervisor overview stays scoped
        ov_adm = client.get("/analytics/overview", headers=_hdr(admin)).json()
        assert ov_adm["unassigned_projects"] >= 1
        assert ov_adm["total_admins"] >= 1
        assert ov_adm["inactive_users"] >= 1
        ov_sup1 = client.get("/analytics/overview", headers=_hdr(sup1)).json()
        assert ov_sup1["unassigned_projects"] == 0
        assert ov_sup1["total_admins"] == 0
        assert ov_sup1["recent_audit_logs"] == []

        # 4. Admin assigns project to Sup 1
        r_assign = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup1_id}, headers=_hdr(admin))
        assert r_assign.status_code == 200
        assert r_assign.json()["supervisor_id"] == sup1_id

        # Sup 1 approves project, student applies, Sup 1 approves student & receives a pending report
        assert client.put(f"/projects/{pid}/status", json={"status": "approved", "seats": 3}, headers=_hdr(sup1)).status_code == 200
        assert client.post("/applications/", json={"project_id": pid, "message": "Join"}, headers=_hdr(stu)).status_code == 201
        sup1_apps = client.get(f"/projects/{pid}/applications", headers=_hdr(sup1)).json()
        assert len(sup1_apps) == 1
        assert client.put(
            f"/applications/{sup1_apps[0]['id']}/status",
            json={"status": "academically_approved"},
            headers=_hdr(sup1),
        ).status_code == 200
        assert client.post("/reports/", json={"project_id": pid, "title": "Milestone 1"}, headers=_hdr(stu)).status_code == 201

        # Verify workload counters on /admin/supervisors and /admin/supervisors/{id}/projects
        sup1_row = next(s for s in client.get(f"/admin/supervisors?q={s1_email}", headers=_hdr(admin)).json() if s["id"] == sup1_id)
        assert sup1_row["assigned_projects_count"] == 1
        assert sup1_row["approved_projects_count"] == 1
        assert sup1_row["active_students_count"] == 1
        assert sup1_row["pending_reports_count"] == 1
        sup1_projs = client.get(f"/admin/supervisors/{sup1_id}/projects", headers=_hdr(admin)).json()
        assert [p["id"] for p in sup1_projs] == [pid]

        # Non-supervisor rejected from /admin/supervisors/{id}/projects
        assert client.get(f"/admin/supervisors/{admin.id}/projects", headers=_hdr(admin)).status_code == 400

        # 5. Reassign project to Sup 2 -> Sup 1 loses access immediately; Sup 2 gains access; both notified
        r_re = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup2_id}, headers=_hdr(admin))
        assert r_re.status_code == 200
        assert r_re.json()["supervisor_id"] == sup2_id

        assert client.get(f"/projects/{pid}/applications", headers=_hdr(sup1)).status_code == 403
        assert client.get("/reports/", headers=_hdr(sup1)).json() == []
        assert client.get(f"/projects/{pid}/applications", headers=_hdr(sup2)).status_code == 200
        assert len(client.get("/reports/", headers=_hdr(sup2)).json()) == 1

        sup1_notifs = client.get("/notifications", headers=_hdr(sup1)).json()
        assert any(n["project_id"] == pid for n in sup1_notifs)
        sup2_notifs = client.get("/notifications", headers=_hdr(sup2)).json()
        assert any(n["project_id"] == pid for n in sup2_notifs)

        # 6. Remove assignment -> Sup 2 loses access immediately; Admin never stored as supervisor_id
        r_rem = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": None}, headers=_hdr(admin))
        assert r_rem.status_code == 200
        assert r_rem.json()["supervisor_id"] is None
        assert client.get(f"/projects/{pid}/applications", headers=_hdr(sup2)).status_code == 403
        assert client.get(f"/projects/{pid}", headers=_hdr(admin)).json()["supervisor_id"] is None

        # 7. Deactivated account loses active JWT immediately
        sup2_token = main.issue_token(sup2)
        assert client.get("/me", headers={"Authorization": f"Bearer {sup2_token}"}).status_code == 200
        assert client.patch(f"/admin/users/{sup2_id}", json={"is_active": False}, headers=_hdr(admin)).status_code == 200
        assert client.get("/me", headers={"Authorization": f"Bearer {sup2_token}"}).status_code == 401

        # 8. Audit logs record operations and contain NO passwords, hashes, or tokens
        r_logs = client.get(f"/admin/audit-logs?limit=50", headers=_hdr(admin))
        assert r_logs.status_code == 200
        logs = r_logs.json()
        actions_seen = {entry["action"] for entry in logs}
        assert {"user_created", "supervisor_assigned", "supervisor_reassigned", "supervisor_removed", "user_status_changed"} <= actions_seen
        serialized = r_logs.text
        assert "SupStrong#2026" not in serialized
        assert "$2b$" not in serialized
        assert sup2_token not in serialized
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_last_active_admin_protection_and_cli_provisioning():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    created_ids = []
    try:
        # Provision initial admin safely via CLI helper
        cli_email = f"cli_admin_{tag}@u.edu"
        adm = create_admin.provision_admin(full_name=f"CLI Admin {tag}", email=cli_email, password="CliStrong#Password1", db=db)
        created_ids.append(adm.id)
        assert adm.role == "admin"
        assert adm.is_active is True
        assert utils.verify_password("CliStrong#Password1", adm.password_hash)

        # Duplicate email or weak password must be rejected cleanly
        with pytest.raises(ValueError, match="already exists"):
            create_admin.provision_admin(full_name="Dup", email=cli_email, password="Another#Password1", db=db)
        with pytest.raises(ValueError, match="between 8 and 128"):
            create_admin.provision_admin(full_name="ShortPwd", email=f"weak_{tag}@u.edu", password="123", db=db)

        # Deactivating another active admin works while a second exists,
        # but self-disable is blocked with 400.
        adm2 = _mk_user(db, email=f"adm2_{tag}@u.edu", role="admin", full_name=f"Adm Two {tag}")
        created_ids.append(adm2.id)
        assert client.patch(f"/admin/users/{adm.id}", json={"is_active": False}, headers=_hdr(adm)).status_code == 400
        assert client.delete(f"/admin/users/{adm.id}", headers=_hdr(adm)).status_code == 400
    finally:
        _cleanup(db, user_ids=created_ids)
        db.close()
