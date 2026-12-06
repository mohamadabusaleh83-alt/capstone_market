import importlib
import os
import sys
import tempfile
import uuid
import pytest

_TEMP_INTEGRATION_DB = os.path.join(tempfile.gettempdir(), f"capstone_integration_{os.getpid()}.db").replace("\\", "/")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEMP_INTEGRATION_DB}")
os.environ.setdefault("DEV_INSECURE_KEY", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient

from main import app
from database import SessionLocal
import models
import ratelimit
import utils

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_rate_limiters():
    """Clear in-memory rate limiters between isolated integration tests."""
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


def _db_create_user(db, *, full_name: str, email: str, password: str, role: str, skills: str = "") -> models.User:
    user = models.User(
        full_name=full_name,
        email=email.strip().lower(),
        password_hash=utils.hash_password(password),
        role=role,
        skills=skills,
        is_active=True,
    )
    db.add(user)
    db.flush()
    if role == "student":
        db.add(models.StudentProfile(user_id=user.id, skills=skills, interests=""))
    db.commit()
    db.refresh(user)
    return user


def _login(email: str, password: str) -> str:
    res = client.post(
        "/login",
        data={"username": email, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert res.status_code == 200, f"Login failed for {email}: {res.text}"
    return res.json()["access_token"]


def _cleanup_records(db, *, user_ids=None, project_ids=None):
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


def test_1_user_registration_and_auth_flow():
    """اختبار مسارات تسجيل الحسابات، التحقق من منع التصعيد الأمني للصلاحيات، تسجيل الدخول وتوليد الـ JWT"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    created_ids = []
    try:
        # 1. فحص الحماية الأمنية لمنع التصعيد الذاتي للصلاحيات (Privilege Escalation Prevention)
        admin_escalation = client.post("/users/", json={
            "full_name": f"محاولة أدمن {tag}",
            "email": f"hacker_admin_{tag}@capstone.ps",
            "password": "pass1234Password!",
            "role": "admin",
        })
        assert admin_escalation.status_code == 403, f"Expected 403 for admin escalation, got {admin_escalation.status_code}"

        supervisor_escalation = client.post("/users/", json={
            "full_name": f"محاولة مشرف {tag}",
            "email": f"hacker_sup_{tag}@capstone.ps",
            "password": "pass1234Password!",
            "role": "supervisor",
        })
        assert supervisor_escalation.status_code == 403, f"Expected 403 for supervisor escalation, got {supervisor_escalation.status_code}"

        # 2. تسجيل الأدوار المسموح بها ذاتياً (طالب وشريك تجاري)
        users_to_test = [
            {"full_name": f"طالب اختباري {tag}", "email": f"student_{tag}@capstone.ps", "password": "pass1234Password!", "role": "student"},
            {"full_name": f"شركة النور التجريبية {tag}", "email": f"company_{tag}@capstone.ps", "password": "pass1234Password!", "role": "partner"},
        ]

        for u in users_to_test:
            reg_res = client.post("/users/", json=u)
            assert reg_res.status_code in [200, 201], f"Failed to register user: {reg_res.text}"
            data = reg_res.json()
            assert data["email"] == u["email"]
            assert "id" in data
            created_ids.append(data["id"])

            token = _login(u["email"], u["password"])
            me_res = client.get("/me", headers={"Authorization": f"Bearer {token}"})
            assert me_res.status_code == 200, f"Failed GET /me: {me_res.text}"
            me_data = me_res.json()
            assert me_data["email"] == u["email"]
            assert me_data["role"] == u["role"]
    finally:
        _cleanup_records(db, user_ids=created_ids)
        db.close()


def test_2_projects_creation_and_approval_flow():
    """اختبار إنشاء مشروع جديد، التحقق من خصوصية المشاريع المعلقة، ثم اعتماده من المشرف فقط"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        comp = _db_create_user(db, full_name=f"شركة {tag}", email=f"co2_{tag}@capstone.ps", password="pass1234Password!", role="partner")
        adm = _db_create_user(db, full_name=f"أدمن {tag}", email=f"adm2_{tag}@capstone.ps", password="pass1234Password!", role="admin")
        sup = _db_create_user(db, full_name=f"مشرف {tag}", email=f"sup2_{tag}@capstone.ps", password="pass1234Password!", role="supervisor")
        stu = _db_create_user(db, full_name=f"طالب {tag}", email=f"stu2_{tag}@capstone.ps", password="pass1234Password!", role="student")
        user_ids = [comp.id, adm.id, sup.id, stu.id]

        company_token = _login(comp.email, "pass1234Password!")
        admin_token = _login(adm.email, "pass1234Password!")
        supervisor_token = _login(sup.email, "pass1234Password!")
        student_token = _login(stu.email, "pass1234Password!")

        # 1. إنشاء مشروع جديد POST /projects/
        proj_payload = {
            "title": f"مشروع تجريبي متكامل {tag}",
            "description": "نظام أتمتة مستودعات متطور مبني باستخدام FastAPI و React",
            "required_skills": "Python, React, Docker, FastAPI",
            "max_members": 4,
        }
        create_res = client.post(
            "/projects/",
            json=proj_payload,
            headers={"Authorization": f"Bearer {company_token}"},
        )
        assert create_res.status_code in [200, 201], f"Project creation failed: {create_res.text}"
        project = create_res.json()
        project_id = project["id"]
        project_ids.append(project_id)
        assert project["title"] == proj_payload["title"]
        assert project["status"] == "pending"

        # 2. المشاريع قيد الانتظار (pending) مخفية عن الزوار المجهولين والمشرف غير المعين، ومرئية لمالكها والأدمن
        anon_list_res = client.get("/projects/")
        assert anon_list_res.status_code == 200
        assert not any(p["id"] == project_id for p in anon_list_res.json())

        owner_list_res = client.get("/projects/", headers={"Authorization": f"Bearer {company_token}"})
        assert owner_list_res.status_code == 200
        assert any(p["id"] == project_id for p in owner_list_res.json())

        # المشرف غير المعين لا يستطيع اعتماد المشروع (403)
        unassigned_approve = client.put(
            f"/projects/{project_id}/status",
            json={"status": "approved"},
            headers={"Authorization": f"Bearer {supervisor_token}"},
        )
        assert unassigned_approve.status_code == 403

        # الأدمن يعين المشرف الأكاديمي على المشروع
        assign_res = client.put(
            f"/projects/{project_id}/supervisor",
            json={"supervisor_id": sup.id},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert assign_res.status_code == 200, f"Assignment failed: {assign_res.text}"
        assert assign_res.json()["supervisor_id"] == sup.id

        # 3. اعتماد المشروع من المشرف الأكاديمي المعين PUT /projects/{id}/status
        approve_res = client.put(
            f"/projects/{project_id}/status",
            json={"status": "approved"},
            headers={"Authorization": f"Bearer {supervisor_token}"},
        )
        assert approve_res.status_code == 200, f"Approval failed: {approve_res.text}"
        assert approve_res.json()["status"] == "approved"

        # بعد الاعتماد يصبح المشروع مرئياً في القائمة العامة
        public_after_approval = client.get("/projects/")
        assert public_after_approval.status_code == 200
        assert any(p["id"] == project_id for p in public_after_approval.json())

        # الطالب لا يمكنه اعتماد أو رفض المشاريع
        unauth_res = client.put(
            f"/projects/{project_id}/status",
            json={"status": "rejected"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert unauth_res.status_code == 403, "Student should not be able to approve/reject projects"
    finally:
        _cleanup_records(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_3_applications_workflow_and_seat_deduction():
    """اختبار تقديم الطلب (applied)، منع التكرار، حصر الاعتماد بالمشرف دون الشركة، واحتساب المقاعد"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        comp = _db_create_user(db, full_name=f"شركة {tag}", email=f"co3_{tag}@capstone.ps", password="pass1234Password!", role="partner")
        sup = _db_create_user(db, full_name=f"مشرف {tag}", email=f"sup3_{tag}@capstone.ps", password="pass1234Password!", role="supervisor")
        stu = _db_create_user(db, full_name=f"طالب {tag}", email=f"stu3_{tag}@capstone.ps", password="pass1234Password!", role="student")
        user_ids = [comp.id, sup.id, stu.id]

        proj = models.Project(
            title=f"مشروع مقاعد {tag}",
            description="مشروع اختبار سعة المقاعد",
            required_skills="Python, FastAPI",
            status="approved",
            max_members=3,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_id = proj.id
        project_ids.append(project_id)

        student_token = _login(stu.email, "pass1234Password!")
        company_token = _login(comp.email, "pass1234Password!")
        supervisor_token = _login(sup.email, "pass1234Password!")

        # 1. تقديم طلب أول بنجاح -> الحالة الأولية هي applied
        app_res = client.post(
            "/applications/",
            json={"project_id": project_id, "message": "أرغب بالانضمام كمطور واجهات وأنظمة خلفية"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert app_res.status_code in [200, 201], f"Application submission failed: {app_res.text}"
        app_data = app_res.json()
        app_id = app_data["id"]
        assert app_data["status"] == "applied"

        # 2. منع التقديم المتكرر على نفس المشروع لنفس الطالب
        duplicate_res = client.post(
            "/applications/",
            json={"project_id": project_id, "message": "محاولة تقديم ثانية"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert duplicate_res.status_code == 400, "Duplicate application should return 400"
        assert "مسبقاً" in duplicate_res.text or "already" in duplicate_res.text.lower()

        # 3. الشركة لا تملك صلاحية اعتماد أو قبول طلبات الطلاب -> 403
        comp_attempt = client.put(
            f"/applications/{app_id}/status",
            json={"status": "accepted"},
            headers={"Authorization": f"Bearer {company_token}"},
        )
        assert comp_attempt.status_code == 403, f"Company should not be able to approve applications, got {comp_attempt.status_code}"

        # 4. الاعتماد الأكاديمي يتم حصرياً عبر المشرف الأكاديمي -> 200
        accept_res = client.put(
            f"/applications/{app_id}/status",
            json={"status": "academically_approved"},
            headers={"Authorization": f"Bearer {supervisor_token}"},
        )
        assert accept_res.status_code == 200, f"Supervisor failed to approve application: {accept_res.text}"
        assert accept_res.json()["status"] == "academically_approved"

        # 5. التحقق من تحديث عداد المقاعد
        proj_check_res = client.get(f"/projects/{project_id}")
        assert proj_check_res.status_code == 200
        updated_p = proj_check_res.json()
        assert updated_p.get("current_members", 0) == 1
        assert updated_p.get("available_seats", 0) == updated_p["max_members"] - 1
    finally:
        _cleanup_records(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_4_project_chat_and_messages_persistence():
    """اختبار شات المشروع الحقيقي، عزل القناة الأكاديمية عن الشركة، ومنع غير الأعضاء"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        comp = _db_create_user(db, full_name=f"شركة {tag}", email=f"co4_{tag}@capstone.ps", password="pass1234Password!", role="partner")
        sup = _db_create_user(db, full_name=f"مشرف {tag}", email=f"sup4_{tag}@capstone.ps", password="pass1234Password!", role="supervisor")
        stu = _db_create_user(db, full_name=f"طالب عضو {tag}", email=f"stu4_{tag}@capstone.ps", password="pass1234Password!", role="student")
        unrelated = _db_create_user(db, full_name=f"طالب خارجي {tag}", email=f"out4_{tag}@capstone.ps", password="pass1234Password!", role="student")
        user_ids = [comp.id, sup.id, stu.id, unrelated.id]

        proj = models.Project(
            title=f"مشروع شات {tag}",
            description="اختبار محادثات المشروع",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_id = proj.id
        project_ids.append(project_id)

        db.add(models.Application(project_id=project_id, student_id=stu.id, status="academically_approved"))
        db.commit()

        student_token = _login(stu.email, "pass1234Password!")
        supervisor_token = _login(sup.email, "pass1234Password!")
        company_token = _login(comp.email, "pass1234Password!")
        unrelated_token = _login(unrelated.email, "pass1234Password!")

        msg_res = client.post(
            f"/projects/{project_id}/messages",
            json={"text": f"مرحباً بالجميع، تم الانتهاء من إعداد بيئة التطوير المحلية {tag}"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert msg_res.status_code in [200, 201], f"Send message failed: {msg_res.text}"
        msg_data = msg_res.json()
        assert "id" in msg_data

        reply_res = client.post(
            f"/projects/{project_id}/messages",
            json={"text": "ممتاز جداً! بالتوفيق في تسليم التقرير الأول."},
            headers={"Authorization": f"Bearer {supervisor_token}"},
        )
        assert reply_res.status_code in [200, 201]

        get_msgs_res = client.get(
            f"/projects/{project_id}/messages",
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert get_msgs_res.status_code == 200
        messages = get_msgs_res.json()
        assert len(messages) >= 2
        assert any(m["id"] == msg_data["id"] for m in messages)

        # الشركة ممنوعة من القناة الإشرافية الأكاديمية
        comp_acad = client.post(
            f"/projects/{project_id}/messages",
            json={"text": "محاولة دخول القناة الأكاديمية", "conversation_type": "supervisor_student"},
            headers={"Authorization": f"Bearer {company_token}"},
        )
        assert comp_acad.status_code == 403

        # فحص الحماية من التجسس لغير الأعضاء (BOLA / IDOR)
        assert client.get(f"/projects/{project_id}/messages", headers={"Authorization": f"Bearer {unrelated_token}"}).status_code == 403
        assert client.post(
            f"/projects/{project_id}/messages",
            json={"text": "محاولة اختراق شات غير مصرح"},
            headers={"Authorization": f"Bearer {unrelated_token}"},
        ).status_code == 403
    finally:
        _cleanup_records(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_5_notifications_generation_and_mark_as_read():
    """اختبار توليد الإشعارات عند الأحداث وقراءتها وتحديث حالتها"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    user_ids = []
    project_ids = []
    try:
        comp = _db_create_user(db, full_name=f"شركة {tag}", email=f"co5_{tag}@capstone.ps", password="pass1234Password!", role="partner")
        sup = _db_create_user(db, full_name=f"مشرف {tag}", email=f"sup5_{tag}@capstone.ps", password="pass1234Password!", role="supervisor")
        stu = _db_create_user(db, full_name=f"طالب {tag}", email=f"stu5_{tag}@capstone.ps", password="pass1234Password!", role="student")
        user_ids = [comp.id, sup.id, stu.id]

        proj = models.Project(
            title=f"مشروع إشعارات {tag}",
            description="اختبار الإشعارات",
            required_skills="Python",
            status="approved",
            max_members=4,
            created_by=comp.id,
            supervisor_id=sup.id,
        )
        db.add(proj)
        db.commit()
        db.refresh(proj)
        project_ids.append(proj.id)

        student_token = _login(stu.email, "pass1234Password!")
        supervisor_token = _login(sup.email, "pass1234Password!")

        app_res = client.post(
            "/applications/",
            json={"project_id": proj.id, "message": "تقديم لاختبار الإشعارات"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]

        assert client.put(
            f"/applications/{app_id}/status",
            json={"status": "academically_approved"},
            headers={"Authorization": f"Bearer {supervisor_token}"},
        ).status_code == 200

        notifs_res = client.get("/notifications", headers={"Authorization": f"Bearer {student_token}"})
        assert notifs_res.status_code == 200
        notifs = notifs_res.json()
        assert len(notifs) >= 1

        first_notif_id = notifs[0]["id"]
        assert client.put(f"/notifications/{first_notif_id}/read", headers={"Authorization": f"Bearer {student_token}"}).status_code == 200
        assert client.put("/notifications/read-all", headers={"Authorization": f"Bearer {student_token}"}).status_code == 200

        check_notifs = client.get("/notifications", headers={"Authorization": f"Bearer {student_token}"}).json()
        assert all(n["is_read"] is True for n in check_notifs)
    finally:
        _cleanup_records(db, project_ids=project_ids, user_ids=user_ids)
        db.close()


def test_6_supervisor_account_login_and_no_default_seed():
    """التحقق من عدم زرع حسابات افتراضية بكلمات مرور مكشوفة، ومن سلامة دخول المشرف المصرَّح به"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    created_ids = []
    try:
        # قاعدة البيانات النظيفة لا تحتوي على حساب مشرف مزروع تلقائياً (I-01)
        unseeded = client.post(
            "/login",
            data={"username": "omarie@qou.edu", "password": "Doctor@2025"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert unseeded.status_code == 401

        sup_email = f"supervisor_{tag}@capstone.ps"
        sup_pwd = f"SupSecure#{tag}!"
        sup = _db_create_user(
            db,
            full_name=f"د. مشرف {tag}",
            email=sup_email,
            password=sup_pwd,
            role="supervisor",
            skills="نظم معلومات حاسوبية, هندسة برمجيات",
        )
        created_ids.append(sup.id)

        token = _login(sup_email, sup_pwd)
        me_res = client.get("/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.status_code == 200
        me_data = me_res.json()
        assert me_data["email"] == sup_email
        assert me_data["role"] == "supervisor"
        assert "نظم معلومات حاسوبية" in me_data["skills"]
    finally:
        _cleanup_records(db, user_ids=created_ids)
        db.close()


def test_7_profile_cv_and_skills_persistence():
    """اختبار استرجاع وتحديث الملف الشخصي والمهارات في قاعدة البيانات"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    created_ids = []
    try:
        stu = _db_create_user(db, full_name=f"طالب ملف {tag}", email=f"stu7_{tag}@capstone.ps", password="pass1234Password!", role="student")
        created_ids.append(stu.id)
        student_token = _login(stu.email, "pass1234Password!")

        prof_res = client.get("/users/me/profile", headers={"Authorization": f"Bearer {student_token}"})
        assert prof_res.status_code == 200
        assert prof_res.json()["email"] == stu.email

        update_res = client.put(
            "/users/me/profile",
            json={
                "phone": "+970599123456",
                "major": "علم الحاسوب (Computer Science)",
                "bio": "طالب متخصص في الأنظمة الموزعة والذكاء الاصطناعي",
                "portfolio_url": "https://github.com/my-portfolio",
                "course": "مشروع تخرج 2",
                "skills": "Python, FastAPI, Docker, PostgreSQL",
            },
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert update_res.status_code == 200, f"Update profile failed: {update_res.text}"
        updated_prof = update_res.json()
        assert updated_prof["phone"] == "+970599123456"
        assert updated_prof["major"] == "علم الحاسوب (Computer Science)"
        assert updated_prof["portfolio_url"] == "https://github.com/my-portfolio"
        assert "FastAPI" in updated_prof["skills"]

        skills_res = client.put(
            "/users/me/skills",
            json={"skills": "Python, React, TypeScript, TailwindCSS"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert skills_res.status_code == 200
        assert "TypeScript" in skills_res.json()["skills"]
    finally:
        _cleanup_records(db, user_ids=created_ids)
        db.close()


def test_8_password_change_flow():
    """اختبار مسار تغيير كلمة المرور للمستخدم والتحقق من كلمة المرور القديمة ومنع التغيير غير المصرح به"""
    tag = uuid.uuid4().hex[:8]
    db = SessionLocal()
    created_ids = []
    try:
        stu = _db_create_user(db, full_name=f"طالب كلمة مرور {tag}", email=f"stu8_{tag}@capstone.ps", password="pass1234Password!", role="student")
        created_ids.append(stu.id)
        student_token = _login(stu.email, "pass1234Password!")

        # 1. محاولة التغيير بكلمة مرور سابقة خاطئة -> 400 Bad Request
        wrong_pwd_res = client.put(
            "/users/me/password",
            json={"current_password": "WrongPassword123!", "new_password": "NewSecretPassword2026!"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert wrong_pwd_res.status_code == 400
        assert "غير صحيحة" in wrong_pwd_res.text

        # 2. التغيير بكلمة المرور الصحيحة
        success_pwd_res = client.put(
            "/users/me/password",
            json={"current_password": "pass1234Password!", "new_password": "NewSecretPassword2026!"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert success_pwd_res.status_code == 200

        # 3. محاولة تسجيل الدخول بكلمة المرور القديمة -> 401 Unauthorized
        old_login = client.post(
            "/login",
            data={"username": stu.email, "password": "pass1234Password!"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert old_login.status_code == 401

        # 4. تسجيل الدخول بكلمة المرور الجديدة بنجاح -> 200 OK
        new_token = _login(stu.email, "NewSecretPassword2026!")
        assert new_token
    finally:
        _cleanup_records(db, user_ids=created_ids)
        db.close()


def test_9_production_secret_key_enforcement():
    """اختبار فرض الأمان الصارم في وضع الإنتاج: رفض التشغيل في حال غياب أو ضعف SECRET_KEY مع التحقق من دقة الرسائل التشخيصية"""
    prev_env = os.environ.get("ENVIRONMENT")
    prev_render = os.environ.get("RENDER")
    prev_secret = os.environ.get("SECRET_KEY")

    try:
        # 1. اختبار رفض التشغيل بمفتاح فارغ في وضع الإنتاج
        os.environ["ENVIRONMENT"] = "production"
        os.environ["SECRET_KEY"] = ""
        with pytest.raises(RuntimeError) as exc_empty:
            importlib.reload(utils)
        assert "missing or empty" in str(exc_empty.value)

        # 2. اختبار رفض المفتاح الافتراضي في وضع الإنتاج
        os.environ["SECRET_KEY"] = "your-super-secret-key-change-this-in-production"
        with pytest.raises(RuntimeError) as exc_default:
            importlib.reload(utils)
        assert "insecure/example" in str(exc_default.value)

        # 3. اختبار رفض مفتاح النموذج التوضيحي (.env.example) في وضع الإنتاج
        os.environ["SECRET_KEY"] = "capstone_secret_key_change_in_production"
        with pytest.raises(RuntimeError) as exc_example:
            importlib.reload(utils)
        assert "insecure/example" in str(exc_example.value)

        # 4. اختبار رفض المفاتيح القصيرة (< 32 خانة) في وضع الإنتاج والتأكد من إظهار الطول
        os.environ["SECRET_KEY"] = "weak_key_12345"
        with pytest.raises(RuntimeError) as exc_short:
            importlib.reload(utils)
        assert "length is 14 characters" in str(exc_short.value)

        # 5. اختبار تفعيل وضع الإنتاج عبر متغير RENDER=true
        os.environ.pop("ENVIRONMENT", None)
        os.environ["RENDER"] = "true"
        os.environ["SECRET_KEY"] = "short"
        with pytest.raises(RuntimeError):
            importlib.reload(utils)

        # 6. اختبار قبول مفتاح سري قوي (64 خانة) مع علامات اقتباس محيطة
        valid_strong_key = "a" * 64
        os.environ["SECRET_KEY"] = f'"{valid_strong_key}"'
        importlib.reload(utils)
        assert utils.SECRET_KEY == valid_strong_key

    finally:
        if prev_env is None:
            os.environ.pop("ENVIRONMENT", None)
        else:
            os.environ["ENVIRONMENT"] = prev_env
        if prev_render is None:
            os.environ.pop("RENDER", None)
        else:
            os.environ["RENDER"] = prev_render
        if prev_secret is None:
            os.environ.pop("SECRET_KEY", None)
        else:
            os.environ["SECRET_KEY"] = prev_secret
        importlib.reload(utils)
