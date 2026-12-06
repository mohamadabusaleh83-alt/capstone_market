"""
Phase 2 Comprehensive Security, Isolation, Workflow, and Regression Test Suite.
Covers P2-02 (B, C, D, E, F) through P2-15 across all roles:
Admin, Supervisor A, Supervisor B, Inactive Supervisor, Student A, Student B, Company A, Company B.
"""
import os
import sys
import tempfile
import uuid

_TEMP_DB = os.path.join(tempfile.gettempdir(), f"capstone_p2_comp_{os.getpid()}.db").replace("\\", "/")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEMP_DB}")
os.environ.setdefault("SECRET_KEY", "phase2-comprehensive-test-secret-key-0123456789abcdef")
os.environ.setdefault("DEV_INSECURE_KEY", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest
from fastapi.testclient import TestClient

import main
import models
import project_analyzer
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
        skills="Python, React",
        is_active=is_active,
    )
    db.add(u)
    db.flush()
    if role == "student":
        db.add(models.StudentProfile(user_id=u.id, major="Software Engineering", skills="Python, React", interests=""))
    db.commit()
    db.refresh(u)
    return u


def _hdr(user: models.User) -> dict:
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


def test_p2_02_e_06_admin_assignment_reassignment_removal_and_validation():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _mk_user(db, email=f"adm_{tag}@u.edu", role="admin", full_name="Admin")
        sup_a = _mk_user(db, email=f"sa_{tag}@u.edu", role="supervisor", full_name="Supervisor A")
        sup_b = _mk_user(db, email=f"sb_{tag}@u.edu", role="supervisor", full_name="Supervisor B")
        sup_inactive = _mk_user(db, email=f"si_{tag}@u.edu", role="supervisor", full_name="Inactive Sup", is_active=False)
        comp_a = _mk_user(db, email=f"ca_{tag}@u.edu", role="partner", full_name="Company A")
        stu_a = _mk_user(db, email=f"sta_{tag}@u.edu", role="student", full_name="Student A")
        user_ids = [admin.id, sup_a.id, sup_b.id, sup_inactive.id, comp_a.id, stu_a.id]

        # Company creates pending unassigned project
        cr = client.post(
            "/projects/",
            json={"title": f"Unassigned {tag}", "description": "Pending", "required_skills": "Python", "max_members": 3},
            headers=_hdr(comp_a),
        )
        assert cr.status_code == 201
        pid = cr.json()["id"]
        project_ids.append(pid)
        assert cr.json()["supervisor_id"] is None

        # P2-03: Unassigned pending project notifies Admin, NOT unrelated supervisors
        sup_notifs = client.get("/notifications", headers=_hdr(sup_a)).json()
        assert not any(n["project_id"] == pid for n in sup_notifs)
        adm_notifs = client.get("/notifications", headers=_hdr(admin)).json()
        assert any(n["project_id"] == pid for n in adm_notifs)

        # Unassigned supervisors & non-admins cannot see/manage pending project
        assert client.get(f"/projects/{pid}", headers=_hdr(sup_a)).status_code == 404
        assert client.put(f"/projects/{pid}/status", json={"status": "approved"}, headers=_hdr(sup_a)).status_code == 403
        assert client.put(f"/projects/{pid}/seats", json={"seats": 2}, headers=_hdr(sup_a)).status_code == 403

        # Non-admins (Company A, Student A, Supervisor A) cannot assign supervisor_id
        for actor in (comp_a, stu_a, sup_a):
            assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup_a.id}, headers=_hdr(actor)).status_code == 403
            assert client.put(f"/projects/{pid}", json={"supervisor_id": sup_a.id}, headers=_hdr(actor)).status_code == 403

        # Admin rejected invalid/inactive/wrong-role/nonexistent assignees
        assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": admin.id}, headers=_hdr(admin)).status_code == 400
        assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": stu_a.id}, headers=_hdr(admin)).status_code == 400
        assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": comp_a.id}, headers=_hdr(admin)).status_code == 400
        assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup_inactive.id}, headers=_hdr(admin)).status_code == 400
        assert client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": 999999999}, headers=_hdr(admin)).status_code == 404

        # Admin assigns Supervisor A -> Supervisor A receives assignment notification
        r_assign = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup_a.id}, headers=_hdr(admin))
        assert r_assign.status_code == 200
        assert r_assign.json()["supervisor_id"] == sup_a.id
        assert r_assign.json()["supervisor_name"] == sup_a.full_name

        sup_a_notifs = client.get("/notifications", headers=_hdr(sup_a)).json()
        assert any(n["project_id"] == pid for n in sup_a_notifs)
        sup_b_notifs = client.get("/notifications", headers=_hdr(sup_b)).json()
        assert not any(n["project_id"] == pid for n in sup_b_notifs)

        # Supervisor A can now see pending project and manage; Supervisor B still blocked
        assert client.get(f"/projects/{pid}", headers=_hdr(sup_a)).status_code == 200
        assert client.get(f"/projects/{pid}", headers=_hdr(sup_b)).status_code == 404
        assert client.put(f"/projects/{pid}/status", json={"status": "approved"}, headers=_hdr(sup_b)).status_code == 403

        # Reassignment: Admin reassigns to Supervisor B via PUT /projects/{id}
        r_reassign = client.put(f"/projects/{pid}", json={"supervisor_id": sup_b.id}, headers=_hdr(admin))
        assert r_reassign.status_code == 200
        assert r_reassign.json()["supervisor_id"] == sup_b.id
        # Supervisor A loses access immediately; Supervisor B gains access
        assert client.get(f"/projects/{pid}", headers=_hdr(sup_a)).status_code == 404
        assert client.put(f"/projects/{pid}/status", json={"status": "approved"}, headers=_hdr(sup_a)).status_code == 403
        # Supervisor B cannot alter supervisor_id either
        assert client.put(f"/projects/{pid}", json={"supervisor_id": sup_a.id}, headers=_hdr(sup_b)).status_code == 403

        # Admin removes assignment via {"supervisor_id": None}
        r_unassign = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": None}, headers=_hdr(admin))
        assert r_unassign.status_code == 200
        assert r_unassign.json()["supervisor_id"] is None
        assert client.put(f"/projects/{pid}/status", json={"status": "approved"}, headers=_hdr(sup_b)).status_code == 403

        # Admin approves unassigned project -> Admin MUST NEVER be written into supervisor_id
        r_adm_appr = client.put(
            f"/projects/{pid}/status",
            json={"status": "approved", "seats": 3, "feedback": "Admin approved pending assignment"},
            headers=_hdr(admin),
        )
        assert r_adm_appr.status_code == 200
        assert r_adm_appr.json()["status"] == "approved"
        assert r_adm_appr.json()["supervisor_id"] is None

        # Student applies -> Admin approves application -> Admin STILL never written into supervisor_id
        app_r = client.post("/applications/", json={"project_id": pid, "message": "Join"}, headers=_hdr(stu_a))
        assert app_r.status_code == 201
        app_id = app_r.json()["id"]
        acc_r = client.put(f"/applications/{app_id}/status", json={"status": "academically_approved"}, headers=_hdr(admin))
        assert acc_r.status_code == 200
        proj_after = client.get(f"/projects/{pid}", headers=_hdr(admin)).json()
        assert proj_after["supervisor_id"] is None

        # Admin assigns Supervisor A AFTER approving project -> Admin never overwrites on later actions
        r_assign2 = client.put(f"/projects/{pid}/supervisor", json={"supervisor_id": sup_a.id}, headers=_hdr(admin))
        assert r_assign2.status_code == 200
        assert r_assign2.json()["supervisor_id"] == sup_a.id
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_02_bcd_full_cross_supervisor_isolation_and_public_redaction(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "SUPABASE_URL", "")
    monkeypatch.setattr(storage, "SUPABASE_SERVICE_KEY", "")

    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _mk_user(db, email=f"i_adm_{tag}@u.edu", role="admin", full_name="Admin")
        sup_a = _mk_user(db, email=f"i_sa_{tag}@u.edu", role="supervisor", full_name="Sup A")
        sup_b = _mk_user(db, email=f"i_sb_{tag}@u.edu", role="supervisor", full_name="Sup B")
        comp_a = _mk_user(db, email=f"i_ca_{tag}@u.edu", role="partner", full_name="Comp A")
        comp_b = _mk_user(db, email=f"i_cb_{tag}@u.edu", role="partner", full_name="Comp B")
        stu_a = _mk_user(db, email=f"i_sta_{tag}@u.edu", role="student", full_name="Stu A")
        stu_b = _mk_user(db, email=f"i_stb_{tag}@u.edu", role="student", full_name="Stu B")
        stu_rej = _mk_user(db, email=f"i_str_{tag}@u.edu", role="student", full_name="Stu Rej")
        user_ids = [admin.id, sup_a.id, sup_b.id, comp_a.id, comp_b.id, stu_a.id, stu_b.id, stu_rej.id]

        # Give students CVs and test legacy unsafe portfolio_url sanitization (P2-15)
        for st in (stu_a, stu_b, stu_rej):
            assert client.post("/users/me/cv-upload", files={"file": ("cv.pdf", b"%PDF-1.4 cv", "application/pdf")}, headers=_hdr(st)).status_code == 200
        prof_a = db.query(models.StudentProfile).filter(models.StudentProfile.user_id == stu_a.id).first()
        prof_a.portfolio_url = "javascript:alert(1)"
        db.commit()

        p_a = models.Project(
            title=f"Proj A {tag}", description="d", required_skills="Python",
            status="approved", max_members=4, created_by=comp_a.id, supervisor_id=sup_a.id,
            supervisor_feedback="Internal academic comment A",
            ai_analysis='{"technical_summary_ar": "Secret AI summary A"}',
        )
        p_b = models.Project(
            title=f"Proj B {tag}", description="d", required_skills="React",
            status="approved", max_members=4, created_by=comp_b.id, supervisor_id=sup_b.id,
            supervisor_feedback="Internal academic comment B",
            ai_analysis='{"technical_summary_ar": "Secret AI summary B"}',
        )
        p_un = models.Project(
            title=f"Proj Un {tag}", description="d", required_skills="Docker",
            status="approved", max_members=4, created_by=comp_b.id, supervisor_id=None,
            supervisor_feedback="Unassigned feedback",
        )
        db.add_all([p_a, p_b, p_un])
        db.commit()
        for p in (p_a, p_b, p_un):
            db.refresh(p)
            project_ids.append(p.id)

        app_a = models.Application(project_id=p_a.id, student_id=stu_a.id, status="academically_approved")
        app_b = models.Application(project_id=p_b.id, student_id=stu_b.id, status="academically_approved")
        app_r = models.Application(project_id=p_a.id, student_id=stu_rej.id, status="rejected")
        app_u = models.Application(project_id=p_un.id, student_id=stu_b.id, status="applied")
        db.add_all([app_a, app_b, app_r, app_u])
        db.commit()
        db.refresh(app_b)

        # Public visibility vs Academic Data redaction
        assert client.get(f"/projects/{p_a.id}", headers=_hdr(sup_b)).status_code == 200
        p_a_for_sup_b = client.get(f"/projects/{p_a.id}", headers=_hdr(sup_b)).json()
        assert p_a_for_sup_b["supervisor_feedback"] is None
        assert p_a_for_sup_b["ai_analysis"] is None
        assert p_a_for_sup_b["submitted_applications_count"] == 0

        p_a_for_sup_a = client.get(f"/projects/{p_a.id}", headers=_hdr(sup_a)).json()
        assert p_a_for_sup_a["supervisor_feedback"] == "Internal academic comment A"
        assert p_a_for_sup_a["ai_analysis"] is not None
        assert p_a_for_sup_a["submitted_applications_count"] == 2

        p_a_for_guest = client.get(f"/projects/{p_a.id}").json()
        assert p_a_for_guest["supervisor_feedback"] is None
        assert p_a_for_guest["ai_analysis"] is None

        # P2-02-B: GET /applications/ and GET /projects/{id}/applications isolation
        sup_a_apps = client.get("/applications/", headers=_hdr(sup_a)).json()
        assert {a["project_id"] for a in sup_a_apps} == {p_a.id}
        assert all(a["student_portfolio_url"] is None for a in sup_a_apps)  # javascript: scrubbed
        assert client.get(f"/projects/{p_b.id}/applications", headers=_hdr(sup_a)).status_code == 403
        assert client.get(f"/projects/{p_un.id}/applications", headers=_hdr(sup_a)).status_code == 403
        assert client.put(f"/applications/{app_b.id}/status", json={"status": "rejected"}, headers=_hdr(sup_a)).status_code == 403

        # P2-02-B: GET /users/ isolation for supervisors
        sup_a_users = client.get("/users/", headers=_hdr(sup_a)).json()
        sup_a_user_ids = {u["id"] for u in sup_a_users}
        assert stu_a.id in sup_a_user_ids
        assert comp_a.id in sup_a_user_ids
        assert sup_a.id in sup_a_user_ids
        assert stu_b.id not in sup_a_user_ids
        assert stu_rej.id not in sup_a_user_ids  # rejected-only student excluded
        assert comp_b.id not in sup_a_user_ids
        assert sup_b.id not in sup_a_user_ids
        assert admin.id not in sup_a_user_ids

        # CV isolation
        assert client.get(f"/users/{stu_a.id}/cv", headers=_hdr(sup_a)).status_code == 200
        assert client.get(f"/users/{stu_b.id}/cv", headers=_hdr(sup_a)).status_code == 403
        assert client.get(f"/users/{stu_rej.id}/cv", headers=_hdr(sup_a)).status_code == 403
        assert client.get(f"/users/{stu_a.id}/cv", headers=_hdr(comp_a)).status_code == 403

        # P2-02-C: Reports isolation (submit, list, download, review)
        up_a = client.post("/reports/upload", files={"file": ("ra.pdf", b"%PDF-1.4 a", "application/pdf")}, headers=_hdr(stu_a))
        up_b = client.post("/reports/upload", files={"file": ("rb.pdf", b"%PDF-1.4 b", "application/pdf")}, headers=_hdr(stu_b))
        assert up_a.status_code == 200 and up_b.status_code == 200

        rep_a = client.post(
            "/reports/",
            json={"project_id": p_a.id, "title": "Rep A", "file_key": up_a.json()["file_key"], "file_url": "https://example.com/ok"},
            headers=_hdr(stu_a),
        )
        rep_b = client.post(
            "/reports/",
            json={"project_id": p_b.id, "title": "Rep B", "file_key": up_b.json()["file_key"]},
            headers=_hdr(stu_b),
        )
        assert rep_a.status_code == 201 and rep_b.status_code == 201
        ra_id = rep_a.json()["id"]
        rb_id = rep_b.json()["id"]

        # Sup A sees ONLY Rep A (even when trying ?project_id=p_b.id or ?student_id=stu_b.id)
        r_list_sa = client.get("/reports/", headers=_hdr(sup_a)).json()
        assert [r["id"] for r in r_list_sa] == [ra_id]
        assert client.get(f"/reports/?project_id={p_b.id}", headers=_hdr(sup_a)).json() == []
        assert client.get(f"/reports/?student_id={stu_b.id}", headers=_hdr(sup_a)).json() == []
        assert client.get(f"/reports/{rb_id}/file", headers=_hdr(sup_a)).status_code == 403
        assert client.put(f"/reports/{rb_id}/status", json={"status": "approved"}, headers=_hdr(sup_a)).status_code == 403

        # Company A owns p_a -> can view & review Rep A, blocked from Rep B
        assert client.get(f"/reports/{ra_id}/file", headers=_hdr(comp_a)).status_code == 200
        assert client.put(f"/reports/{ra_id}/status", json={"status": "approved"}, headers=_hdr(comp_a)).status_code == 200
        assert client.get(f"/reports/{rb_id}/file", headers=_hdr(comp_a)).status_code == 403
        assert client.put(f"/reports/{rb_id}/status", json={"status": "approved"}, headers=_hdr(comp_a)).status_code == 403

        # P2-02-D: Members & Scoped Analytics
        assert client.get(f"/projects/{p_b.id}/members", headers=_hdr(sup_a)).status_code == 403
        m_a_sup = client.get(f"/projects/{p_a.id}/members", headers=_hdr(sup_a)).json()
        assert m_a_sup[0]["email"] == stu_a.email
        m_a_comp = client.get(f"/projects/{p_a.id}/members", headers=_hdr(comp_a)).json()
        assert m_a_comp[0]["email"] is None

        an_sa = client.get("/analytics/overview", headers=_hdr(sup_a)).json()
        assert an_sa["total_projects"] == 1
        assert an_sa["total_reports"] == 1
        assert an_sa["total_applications"] == 2
        assert an_sa["total_supervisors"] == 1

        an_adm = client.get("/analytics/overview", headers=_hdr(admin)).json()
        assert an_adm["total_projects"] >= 3
        assert an_adm["total_reports"] >= 2
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_p2_03_04_07_08_11_14_15_hardening_and_pagination():
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        admin = _mk_user(db, email=f"h_adm_{tag}@u.edu", role="admin", full_name="Admin")
        sup_a = _mk_user(db, email=f"h_sa_{tag}@u.edu", role="supervisor", full_name="Sup A")
        stu_owner = _mk_user(db, email=f"h_so_{tag}@u.edu", role="student", full_name="Stu Owner")
        stu_peer = _mk_user(db, email=f"h_sp_{tag}@u.edu", role="student", full_name="Stu Peer")
        comp_a = _mk_user(db, email=f"h_ca_{tag}@u.edu", role="partner", full_name="Comp A")
        user_ids = [admin.id, sup_a.id, stu_owner.id, stu_peer.id, comp_a.id]

        # P2-04: Malformed tv / file token rejected with 401 cleanly (no 500)
        bad_tv = utils.create_access_token({"sub": str(stu_owner.id), "user_id": stu_owner.id, "tv": "invalid"})
        file_tok = utils.create_access_token({"k": "cvs/1/abc.pdf", "purpose": "file", "user_id": stu_owner.id})
        assert client.get("/me", headers={"Authorization": f"Bearer {bad_tv}"}).status_code == 401
        assert client.get("/me", headers={"Authorization": f"Bearer {file_tok}"}).status_code == 401

        # Password change bumps token_version and invalidates old tokens
        old_tok = main.issue_token(stu_peer)
        r_pw = client.put(
            "/users/me/password",
            json={"current_password": "StrongPass#2026", "new_password": "NewStrongPass#2026"},
            headers={"Authorization": f"Bearer {old_tok}"},
        )
        assert r_pw.status_code == 200
        new_tok = r_pw.json()["access_token"]
        assert client.get("/me", headers={"Authorization": f"Bearer {old_tok}"}).status_code == 401
        assert client.get("/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 200

        # P2-08: Student-created project full workflow
        r_cp = client.post(
            "/projects/",
            json={"title": f"Student Idea {tag}", "description": "Student led capstone", "required_skills": "Python", "max_members": 2},
            headers=_hdr(stu_owner),
        )
        assert r_cp.status_code == 201
        spid = r_cp.json()["id"]
        project_ids.append(spid)
        assert r_cp.json()["status"] == "pending"

        # Assign supervisor A + approve
        assert client.put(f"/projects/{spid}/supervisor", json={"supervisor_id": sup_a.id}, headers=_hdr(admin)).status_code == 200
        assert client.put(f"/projects/{spid}/status", json={"status": "approved"}, headers=_hdr(sup_a)).status_code == 200

        # Peer student applies with rotated token and is approved
        peer_hdr = {"Authorization": f"Bearer {new_tok}"}
        app_peer = client.post("/applications/", json={"project_id": spid, "message": "Count me in"}, headers=peer_hdr)
        assert app_peer.status_code == 201
        assert client.put(f"/applications/{app_peer.json()['id']}/status", json={"status": "academically_approved"}, headers=_hdr(sup_a)).status_code == 200

        # Student creator submits report, cannot review own report, Sup A can review
        r_rep = client.post("/reports/", json={"project_id": spid, "title": "Milestone 1"}, headers=_hdr(stu_owner))
        assert r_rep.status_code == 201
        assert r_rep.json()["can_review"] is False
        assert client.put(f"/reports/{r_rep.json()['id']}/status", json={"status": "approved"}, headers=_hdr(stu_owner)).status_code == 403
        assert client.put(f"/reports/{r_rep.json()['id']}/status", json={"status": "approved"}, headers=_hdr(sup_a)).status_code == 200

        # P2-07 & P2-03: Unknown channel type rejected with 400; 2 distinct messages create 2 notifications
        assert client.post(
            f"/projects/{spid}/messages",
            json={"text": "Hi", "conversation_type": "invalid_channel"},
            headers=_hdr(stu_owner),
        ).status_code == 400
        assert client.get(f"/projects/{spid}/messages?conversation_type=invalid_channel", headers=_hdr(stu_owner)).status_code == 400

        assert client.post(
            f"/projects/{spid}/messages",
            json={"text": "First distinct academic update", "conversation_type": "supervisor_student"},
            headers=_hdr(stu_owner),
        ).status_code == 201
        assert client.post(
            f"/projects/{spid}/messages",
            json={"text": "Second distinct academic update", "conversation_type": "supervisor_student"},
            headers=_hdr(stu_owner),
        ).status_code == 201
        sup_msgs_notifs = [
            n for n in client.get("/notifications", headers=_hdr(sup_a)).json()
            if n["project_id"] == spid and "إشراف" in n["title"]
        ]
        assert len(sup_msgs_notifs) >= 2

        # P2-14: Pagination checks on /users/, /applications/, /projects/{id}/messages, /reports/
        r_msg_p1 = client.get(f"/projects/{spid}/messages?conversation_type=supervisor_student&limit=1&offset=0", headers=_hdr(sup_a))
        assert r_msg_p1.status_code == 200
        assert int(r_msg_p1.headers.get("X-Total-Count", "0")) >= 2
        assert len(r_msg_p1.json()) == 1

        r_rep_p1 = client.get("/reports/?limit=1&offset=0", headers=_hdr(sup_a))
        assert r_rep_p1.status_code == 200
        assert int(r_rep_p1.headers.get("X-Total-Count", "0")) >= 1
        assert len(r_rep_p1.json()) == 1

        r_usr_p1 = client.get("/users/?limit=1&offset=0", headers=_hdr(sup_a))
        assert r_usr_p1.status_code == 200
        assert int(r_usr_p1.headers.get("X-Total-Count", "0")) >= 2
        assert len(r_usr_p1.json()) == 1

        # P2-11: AI whitespace payload rejected (422) & malformed Gemini response handled safely
        r_ws = client.post("/projects/analyze", json={"description": " " * 60, "language": "ar"}, headers=_hdr(comp_a))
        assert r_ws.status_code == 422

        analyzer = project_analyzer.ProjectAnalyzer()
        analyzer._is_fallback = False

        class BrokenGemini:
            model_id = "gemini-test"
            def generate(self, prompt):
                return {"suggested_skills": "not-a-list", "analysis_confidence": "bad", "complexity_level": "unknown", "expected_deliverables": [123, "Deliverable 1"]}

        analyzer._gemini_adapter = BrokenGemini()
        sanitized_out = analyzer.analyze("نريد بناء نظام ذكي لإدارة المشاريع الجامعية وتوزيع المهام", "ar")
        assert 0.0 <= sanitized_out["analysis_confidence"] <= 1.0
        assert sanitized_out["complexity_level"] == "medium"
        assert sanitized_out["expected_deliverables"] == ["Deliverable 1"]
    finally:
        _cleanup(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_startup_ddl_flag_behavior(monkeypatch, tmp_path):
    """ENABLE_STARTUP_DDL=false skips create_all/ALTER TABLE and fails fast on missing schema."""
    from sqlalchemy import create_engine, text

    db_path = tmp_path / "ddl_flag.db"
    test_engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        # 1. Missing tables -> fails clearly with RuntimeError mentioning migration script
        monkeypatch.setenv("ENABLE_STARTUP_DDL", "false")
        with pytest.raises(RuntimeError, match="002_phase2_ai_analysis_and_indexes.sql"):
            main.ensure_schema_on_startup(test_engine)

        # 2. Default (true) creates full schema cleanly
        monkeypatch.setenv("ENABLE_STARTUP_DDL", "true")
        main.ensure_schema_on_startup(test_engine)

        # 3. With full schema present and ENABLE_STARTUP_DDL=false -> passes read-only without calling create_all
        called = []
        monkeypatch.setattr(main.models.Base.metadata, "create_all", lambda **kw: called.append(kw))
        monkeypatch.setenv("ENABLE_STARTUP_DDL", "false")
        main.ensure_schema_on_startup(test_engine)
        assert called == []

        # 4. Missing critical column projects.ai_analysis -> fails clearly
        with test_engine.begin() as conn:
            conn.execute(text("ALTER TABLE projects DROP COLUMN ai_analysis"))
        with pytest.raises(RuntimeError, match="projects.ai_analysis"):
            main.ensure_schema_on_startup(test_engine)
    finally:
        test_engine.dispose()
