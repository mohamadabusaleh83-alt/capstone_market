import json
from datetime import datetime
from typing import List, Optional, Dict
from pydantic import BaseModel, EmailStr, ConfigDict, Field, field_validator


# ==========================================
# نماذج المستخدمين (User Schemas)
# ==========================================

# الحدود القصوى تطابق أطوال أعمدة قاعدة البيانات حتى تُرفض المدخلات الطويلة بـ 422 بدلاً من خطأ 500
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128


class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr = Field(max_length=120)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    role: Optional[str] = Field(default="student", max_length=20)
    major: Optional[str] = Field(default=None, max_length=100)

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, v):
        return v.strip() if isinstance(v, str) else v


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: str
    skills: Optional[str] = ""
    phone: Optional[str] = None
    major: Optional[str] = None
    bio: Optional[str] = None
    portfolio_url: Optional[str] = None
    course: Optional[str] = None
    university: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None


class UserOut(UserResponse):
    """المخطط المعياري لبيانات المستخدم المسترجعة"""
    pass


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: str
    phone: Optional[str] = None
    website: Optional[str] = None
    industry: Optional[str] = None
    skills: Optional[str] = ""
    major: Optional[str] = None
    bio: Optional[str] = None
    portfolio_url: Optional[str] = None
    course: Optional[str] = None
    university: Optional[str] = None
    has_cv: bool = False
    created_at: Optional[datetime] = None


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=50)
    website: Optional[str] = Field(default=None, max_length=255)
    industry: Optional[str] = Field(default=None, max_length=150)
    major: Optional[str] = Field(default=None, max_length=100)
    bio: Optional[str] = Field(default=None, max_length=5000)
    portfolio_url: Optional[str] = Field(default=None, max_length=255)
    course: Optional[str] = Field(default=None, max_length=100)
    university: Optional[str] = Field(default=None, max_length=150)
    skills: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("portfolio_url")
    @classmethod
    def check_portfolio_url(cls, v):
        if v is None or not v.strip():
            return v
        return _http_url_or_none(v)

    @field_validator("website")
    @classmethod
    def check_website(cls, v):
        if v is None or not v.strip():
            return v
        v = v.strip()
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL")
        return v


class AdminUserCreate(BaseModel):
    """إنشاء حساب مشرف أكاديمي أو أدمن (للأدمن فقط)"""
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr = Field(max_length=120)
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    role: str = Field(max_length=20)

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, v):
        return v.strip() if isinstance(v, str) else v


class AdminUserUpdate(BaseModel):
    is_active: bool


class AdminPasswordReset(BaseModel):
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class UserSettings(BaseModel):
    """تفضيلات الإشعارات المحفوظة في الخادم"""
    email_alerts: bool = True
    milestone_reminders: bool = True
    partnership_offers: bool = True


class UserSkillsUpdate(BaseModel):
    skills: str = Field(max_length=1000)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


# ==========================================
# نماذج المشاريع (Project Schemas)
# ==========================================

MAX_MEMBERS_LIMIT = 10
MAX_AI_ANALYSIS_BYTES = 32 * 1024


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    description: Optional[str] = Field(default="", max_length=10000)
    required_skills: Optional[str] = Field(default="", max_length=1000)
    max_members: Optional[int] = Field(default=4, ge=1, le=MAX_MEMBERS_LIMIT)
    category: Optional[str] = Field(default=None, max_length=100)
    stipend: Optional[str] = Field(default=None, max_length=100)
    # مقبول للتوافق مع الواجهة لكنه يُتجاهل: اسم الشركة يُشتق دائماً من حساب منشئ المشروع
    company_name: Optional[str] = Field(default=None, max_length=150)
    ai_analysis: Optional[dict] = None

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("ai_analysis")
    @classmethod
    def validate_ai_analysis_size(cls, v):
        if v is None:
            return None
        try:
            encoded = json.dumps(v, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("ai_analysis must be JSON-serializable") from exc
        if len(encoded) > MAX_AI_ANALYSIS_BYTES:
            raise ValueError(f"ai_analysis payload exceeds {MAX_AI_ANALYSIS_BYTES} bytes limit")
        return v


class ProjectOwnerUpdate(BaseModel):
    """ما يمكن لمالك المشروع تعديله. لا يمكن للمالك تعديل المقاعد أو المشرف أو الحالة"""
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = Field(default=None, max_length=10000)
    required_skills: Optional[str] = Field(default=None, max_length=1000)
    category: Optional[str] = Field(default=None, max_length=100)
    stipend: Optional[str] = Field(default=None, max_length=100)


class ProjectSupervisorUpdate(ProjectOwnerUpdate):
    """المشرف والأدمن: حقول المالك + تحديد المقاعد وإسناد المشرف والملاحظات الأكاديمية"""
    max_members: Optional[int] = Field(default=None, ge=1, le=MAX_MEMBERS_LIMIT)
    seats: Optional[int] = Field(default=None, ge=1, le=MAX_MEMBERS_LIMIT)
    supervisor_id: Optional[int] = None
    supervisor_feedback: Optional[str] = Field(default=None, max_length=5000)


class ProjectSupervisorAssign(BaseModel):
    """تعيين أو تغيير أو إزالة المشرف الأكاديمي للمشروع (للأدمن فقط)"""
    model_config = ConfigDict(extra="forbid")

    supervisor_id: Optional[int] = None


class ProjectSeatsUpdate(BaseModel):
    """تحديد عدد مقاعد المشروع بواسطة المشرف الأكاديمي أو الأدمن فقط"""
    seats: int = Field(ge=1, le=MAX_MEMBERS_LIMIT)


class ProjectStatusUpdate(BaseModel):
    status: str = Field(max_length=30)  # approved, rejected
    feedback: Optional[str] = Field(default=None, max_length=5000)
    seats: Optional[int] = Field(default=None, ge=1, le=MAX_MEMBERS_LIMIT)


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: Optional[str] = None
    required_skills: Optional[str] = None
    status: Optional[str] = "pending"
    max_members: Optional[int] = 4
    seats: Optional[int] = 4
    total_seats: Optional[int] = 4
    remaining_seats: Optional[int] = 4
    current_members: Optional[int] = 0
    available_seats: Optional[int] = 4
    accepted_students_count: Optional[int] = 0
    submitted_applications_count: Optional[int] = 0
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    rejected_at: Optional[datetime] = None
    category: Optional[str] = None
    stipend: Optional[str] = None
    company_name: Optional[str] = None
    supervisor_id: Optional[int] = None
    supervisor_name: Optional[str] = None
    supervisor_feedback: Optional[str] = None
    ai_analysis: Optional[str] = None


class ScoreWeights(BaseModel):
    explicit_skills: int = 50
    semantic_similarity: int = 30
    major_compatibility: int = 10
    profile_completeness: int = 10


class ScoreBreakdown(BaseModel):
    explicit_skill_score: float
    semantic_similarity_score: float
    major_compatibility_score: float
    profile_completeness_score: float
    weights: ScoreWeights = Field(default_factory=ScoreWeights)


class ProjectRecommendationResponse(ProjectResponse):
    match_score: float
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    major_compatible: bool = True
    score_breakdown: ScoreBreakdown
    ai_explanation: str


# ==========================================
# نماذج تحليل المشروع بالذكاء الاصطناعي (Phase 2)
# ==========================================

class ProjectAnalysisRequest(BaseModel):
    description: str = Field(min_length=50, max_length=5000)
    language: Optional[str] = Field(default="ar", pattern="^(ar|en)$")

    @field_validator("description", mode="before")
    @classmethod
    def strip_description(cls, v):
        return v.strip() if isinstance(v, str) else v


class SkillExplanationItem(BaseModel):
    skill: str
    reason_ar: str
    reason_en: str


class ProjectAnalysisResponse(BaseModel):
    # النتائج الأساسية
    suggested_skills: List[str]
    suggested_category: Optional[str] = None
    complexity_level: str  # simple | medium | complex | advanced
    complexity_explanation_ar: str
    complexity_explanation_en: str
    expected_deliverables: List[str]
    technical_summary_ar: str
    technical_summary_en: str
    skill_explanations: List[SkillExplanationItem]

    # البيانات الوصفية
    suggested_seat_range: str
    analysis_confidence: float
    provider_used: str
    model_id: str
    analyzed_at: str
    is_fallback: bool = False

    # تحذير واضح وثابت
    disclaimer_ar: str = (
        "هذا تحليل اقتراحي للمساعدة فقط. "
        "المشرف الأكاديمي هو المسؤول الوحيد عن تحديد المتطلبات النهائية وعدد المقاعد."
    )
    disclaimer_en: str = (
        "This is a suggestive analysis only. "
        "The academic supervisor has sole authority over final requirements and seat allocation."
    )


# ==========================================
# نماذج طلبات الانضمام (Application Schemas)
# ==========================================

class ApplicationCreate(BaseModel):
    project_id: int
    message: Optional[str] = Field(default=None, max_length=2000)


class ApplicationStatusUpdate(BaseModel):
    status: str = Field(max_length=30)
    feedback: Optional[str] = Field(default=None, max_length=2000)


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    student_id: int
    status: str
    message: Optional[str] = None
    feedback: Optional[str] = None
    created_at: Optional[datetime] = None
    student_name: Optional[str] = None
    student_email: Optional[str] = None
    student_major: Optional[str] = None
    major: Optional[str] = None
    student_skills: Optional[str] = None
    student_bio: Optional[str] = None
    student_portfolio_url: Optional[str] = None
    student_has_cv: bool = False
    project_title: Optional[str] = None
    company_name: Optional[str] = None


class StudentApplicationOut(ApplicationResponse):
    """المخطط المعياري لطلبات الطلاب المتقدمين للمشاريع"""
    pass


class ProjectMemberOut(BaseModel):
    """المخطط المعياري لبيانات أعضاء الفريق بالمشروع"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    full_name: str
    email: Optional[str] = None
    role: str = "student"
    major: Optional[str] = None
    skills: Optional[str] = None


# ==========================================
# نماذج مراحل التسليم والتقارير الأكاديمية (Report / Deliverable Schemas)
# ==========================================

def _http_url_or_none(v):
    """روابط خارجية بصيغة http/https فقط (تُعرض كروابط قابلة للنقر في الواجهة)"""
    if v is None:
        return None
    v = v.strip()
    if not v:
        return None
    if not (v.lower().startswith("http://") or v.lower().startswith("https://")):
        raise ValueError("must be an http(s) URL")
    return v


class ReportCreate(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=10000)
    file_url: Optional[str] = Field(default=None, max_length=255)
    file_key: Optional[str] = Field(default=None, max_length=255)
    deadline_date: Optional[str] = Field(default=None, max_length=50)

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("file_url")
    @classmethod
    def check_file_url(cls, v):
        return _http_url_or_none(v)


class ReportStatusUpdate(BaseModel):
    status: str = Field(max_length=30)  # pending, approved, needs_changes
    supervisor_feedback: Optional[str] = Field(default=None, max_length=5000)
    grade: Optional[str] = Field(default=None, max_length=50)


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    student_id: int
    student_name: Optional[str] = None
    project_title: Optional[str] = None
    title: str
    description: Optional[str] = None
    file_url: Optional[str] = None
    has_file: bool = False
    can_review: bool = False
    status: str
    supervisor_feedback: Optional[str] = None
    grade: Optional[str] = None
    deadline_date: Optional[str] = None
    created_at: Optional[datetime] = None


# ==========================================
# نماذج إحصائيات المنصة الحية (Analytics Schemas)
# ==========================================

class TopSkillItem(BaseModel):
    name: str
    count: int
    percent: int


class AnalyticsOverviewResponse(BaseModel):
    total_projects: int
    approved_projects: int
    pending_projects: int
    rejected_projects: int = 0
    unassigned_projects: int = 0
    total_students: int
    total_companies: int
    total_supervisors: int
    total_admins: int = 0
    inactive_users: int = 0
    total_applications: int
    pending_applications: int = 0
    academically_approved_applications: int = 0
    rejected_applications: int = 0
    total_reports: int
    pending_reports: int
    approved_reports: int
    needs_changes_reports: int = 0
    rejected_reports: int = 0
    top_skills: List[TopSkillItem]
    recent_audit_logs: List["AuditLogResponse"] = Field(default_factory=list)


class AdminSupervisorProjectBrief(BaseModel):
    id: int
    title: str
    status: str
    company_name: Optional[str] = None
    max_members: int = 4
    accepted_students_count: int = 0
    created_at: Optional[datetime] = None


class AdminSupervisorSummary(BaseModel):
    id: int
    full_name: str
    email: str
    phone: Optional[str] = None
    skills: Optional[str] = ""
    is_active: bool = True
    created_at: Optional[datetime] = None
    assigned_projects_count: int = 0
    pending_projects_count: int = 0
    approved_projects_count: int = 0
    rejected_projects_count: int = 0
    active_students_count: int = 0
    pending_reports_count: int = 0
    assigned_projects: List[AdminSupervisorProjectBrief] = Field(default_factory=list)


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: Optional[int] = None
    actor_name: Optional[str] = None
    actor_email: Optional[str] = None
    actor_role: Optional[str] = None
    action: str
    target_type: str
    target_id: Optional[int] = None
    target_label: Optional[str] = None
    details_before: Optional[str] = None
    details_after: Optional[str] = None
    created_at: Optional[datetime] = None


# ==========================================
# نماذج الرسائل والشات (Message Schemas)
# ==========================================

class MessageCreate(BaseModel):
    text: str = Field(max_length=5000)
    conversation_type: Optional[str] = Field(default="company_student", max_length=50)
    recipient_id: Optional[int] = None


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    sender_id: int
    recipient_id: Optional[int] = None
    conversation_type: Optional[str] = "company_student"
    sender_name: Optional[str] = None
    sender_role: Optional[str] = None
    text: str
    created_at: Optional[datetime] = None


# ==========================================
# نماذج التوثيق والتوكن (Auth & Token Schemas)
# ==========================================

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    user_id: Optional[int] = None
    email: Optional[str] = None
    role: Optional[str] = None


# ==========================================
# نماذج الإشعارات والتنبيهات (Notification Schemas)
# ==========================================

class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    message: str
    link: Optional[str] = None
    project_id: Optional[int] = None
    related_project_id: Optional[int] = None
    related_application_id: Optional[int] = None
    notification_type: Optional[str] = "general"
    is_read: bool = False
    created_at: Optional[datetime] = None


class UnreadCountResponse(BaseModel):
    unread_count: int
