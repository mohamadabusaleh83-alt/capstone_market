import { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { updateDocumentDirection } from '../i18n';
import { useAuth } from './AuthContext';
import { useTheme } from './ThemeContext';
import { API_URL, INITIAL_FALLBACK_PROJECTS } from '../api/client';

const CANONICAL_SKILL_MAP = {
  spl: 'SQL', sql: 'SQL', python: 'Python', react: 'React', fastapi: 'FastAPI',
  docker: 'Docker', postgresql: 'PostgreSQL', postgres: 'PostgreSQL',
  node: 'Node.js', nodejs: 'Node.js', 'node.js': 'Node.js',
  tailwind: 'TailwindCSS', tailwindcss: 'TailwindCSS',
  javascript: 'JavaScript', typescript: 'TypeScript',
  'machine learning': 'Machine Learning', 'power bi': 'Power BI', powerbi: 'Power BI',
  cybersecurity: 'Cybersecurity'
};

function normalizeSkill(s) {
  if (!s || typeof s !== 'string') return '';
  const clean = s.trim().replace(/^['"<]+|['">]+$/g, '');
  const lower = clean.toLowerCase();
  if (!lower) return '';
  return CANONICAL_SKILL_MAP[lower] || (clean.charAt(0).toUpperCase() + clean.slice(1));
}

// قائمة المشاريع تختلف حسب دور المستخدم، لذا يُفصل الكاش لكل مستخدم
let projectsMemoryCache = null; // { key, list }

function projectsCacheKey() {
  try {
    const user = JSON.parse(localStorage.getItem('app_user_role') || 'null');
    return `capstone_projects_cache_${user?.id ?? 'guest'}`;
  } catch {
    return 'capstone_projects_cache_guest';
  }
}

const AppContext = createContext(null);

export function AppProvider({ children }) {
  const { t, i18n } = useTranslation();
  const { currentUser, apiFetch } = useAuth();
  const { theme, isDark, toggleTheme, setTheme } = useTheme();

  // ==========================================
  // حالات اللغة والاتجاه (Language & Direction)
  // ==========================================
  const [currentLang, setCurrentLang] = useState(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('app_language') || i18n.language || 'ar';
    }
    return i18n.language || 'ar';
  });

  const isRtl = currentLang === 'ar';

  const toggleLanguage = useCallback(() => {
    const nextLang = currentLang === 'ar' ? 'en' : 'ar';
    setCurrentLang(nextLang);
    i18n.changeLanguage(nextLang);
    if (typeof window !== 'undefined') {
      localStorage.setItem('app_language', nextLang);
      document.documentElement.dir = nextLang === 'ar' ? 'rtl' : 'ltr';
      document.documentElement.lang = nextLang;
      if (nextLang === 'ar') {
        document.documentElement.classList.add('font-arabic');
        document.documentElement.classList.remove('font-english');
      } else {
        document.documentElement.classList.add('font-english');
        document.documentElement.classList.remove('font-arabic');
      }
    }
  }, [currentLang, i18n]);

  useEffect(() => {
    const handleLangChange = (lng) => {
      setCurrentLang(lng);
      if (typeof document !== 'undefined') {
        updateDocumentDirection(lng);
      }

    };
    i18n.on('languageChanged', handleLangChange);
    return () => {
      i18n.off('languageChanged', handleLangChange);
    };
  }, [i18n]);

  // ==========================================
  // نظام التنبيهات المنبثقة (Toasts System)
  // ==========================================
  const [toasts, setToasts] = useState([]);

  const removeToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const showToast = useCallback((message, type = 'info') => {
    const id = Date.now() + Math.random().toString(36).substring(2, 6);
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  }, []);

  // ==========================================
  // حالات المشاريع والبيانات الحية (Projects & Applications)
  // مع طبقة التخزين المؤقت الذكي (Zero-Latency Instant UI Caching)
  // ==========================================
  const [rawProjects, setRawProjects] = useState(() => {
    if (typeof window === 'undefined') return INITIAL_FALLBACK_PROJECTS;
    const cacheKey = projectsCacheKey();
    if (projectsMemoryCache?.key === cacheKey && projectsMemoryCache.list.length > 0) return projectsMemoryCache.list;
    {
      try {
        const cached = sessionStorage.getItem(cacheKey);
        if (cached) {
          const parsed = JSON.parse(cached);
          if (Array.isArray(parsed) && parsed.length > 0) {
            projectsMemoryCache = { key: cacheKey, list: parsed };
            return parsed;
          }
        }
      } catch {
        // Ignore cache parsing error
      }
    }
    return INITIAL_FALLBACK_PROJECTS;
  });
  const [isLoadingProjects, setIsLoadingProjects] = useState(false);

  const [applications, setApplications] = useState([]);
  const [isLoadingApplications, setIsLoadingApplications] = useState(false);

  const currentUserId = currentUser?.id;

  // المفضلة محفوظة في الخادم لكل مستخدم (I-30) - تظهر على كل الأجهزة
  const [favorites, setFavorites] = useState([]);

  const fetchFavorites = useCallback(async () => {
    if (!currentUserId) {
      setFavorites([]);
      return;
    }
    try {
      const res = await apiFetch('/users/me/favorites');
      if (!res.ok) return;
      let ids = await res.json();
      // ترحيل لمرة واحدة للمفضلة التي حُفظت سابقاً في هذا المتصفح فقط
      const key = `favorites_${currentUserId}`;
      let local = [];
      try {
        local = JSON.parse(localStorage.getItem(key) || '[]');
      } catch {
        local = [];
      }
      for (const id of local.filter((x) => !ids.includes(x))) {
        const put = await apiFetch(`/users/me/favorites/${id}`, { method: 'PUT' });
        if (put.ok) ids = [...ids, id];
      }
      localStorage.removeItem(key);
      setFavorites(ids);
    } catch {
      // keep the current list on network errors
    }
  }, [apiFetch, currentUserId]);

  useEffect(() => {
    fetchFavorites();
  }, [fetchFavorites]);

  const toggleFavorite = useCallback(async (id) => {
    const isFavorite = favorites.includes(id);
    setFavorites((prev) => (isFavorite ? prev.filter((x) => x !== id) : [...prev, id]));
    try {
      const res = await apiFetch(`/users/me/favorites/${id}`, { method: isFavorite ? 'DELETE' : 'PUT' });
      if (!res.ok) throw new Error('favorite');
    } catch {
      setFavorites((prev) => (isFavorite ? [...prev, id] : prev.filter((x) => x !== id)));
      showToast(isRtl ? 'تعذر تحديث المفضلة' : 'Could not update favorites', 'error');
    }
  }, [favorites, apiFetch, showToast, isRtl]);

  // مهارات الطالب - معزولة بنسبة 100% (الحساب الجديد يبدأ بـ 0 مهارات ونظيفة تماماً)
  const [userSkills, setUserSkills] = useState(() => {
    if (typeof window === 'undefined') return [];
    try {
      const user = localStorage.getItem('app_user_role');
      if (!user) return [];
      const userObj = JSON.parse(user);
      const saved = localStorage.getItem(`user_skills_${userObj.id}`);
      if (saved) return JSON.parse(saved);
      return [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    if (!currentUser?.id) {
      setUserSkills([]);
      return;
    }
    try {
      const saved = localStorage.getItem(`user_skills_${currentUser.id}`);
      if (saved) {
        setUserSkills(JSON.parse(saved));
      } else {
        setUserSkills([]);
      }
    } catch {
      setUserSkills([]);
    }
  }, [currentUser?.id]);

  const addSkill = useCallback((skill) => {
    const s = skill.trim();
    if (s && !userSkills.includes(s)) {
      const nextSkills = [...userSkills, s];
      setUserSkills(nextSkills);
      if (typeof window !== 'undefined' && currentUserId) {
        localStorage.setItem(`user_skills_${currentUserId}`, JSON.stringify(nextSkills));
      }
      if (apiFetch) {
        apiFetch('/users/me/skills', {
          method: 'PUT',
          body: JSON.stringify({ skills: nextSkills.join(', ') })
        }).catch(() => {});
      }
    }
  }, [userSkills, currentUserId, apiFetch]);

  const removeSkill = useCallback((skillToRemove) => {
    setUserSkills((prev) => {
      const next = prev.filter((s) => s !== skillToRemove);
      if (typeof window !== 'undefined' && currentUserId) {
        localStorage.setItem(`user_skills_${currentUserId}`, JSON.stringify(next));
      }
      if (apiFetch) {
        apiFetch('/users/me/skills', {
          method: 'PUT',
          body: JSON.stringify({ skills: next.join(', ') })
        }).catch(() => {});
      }
      return next;
    });
  }, [currentUserId, apiFetch]);

  // السيرة الذاتية للطالب - معزولة بنسبة 100%
  const [studentCv, setStudentCv] = useState(() => {
    if (typeof window === 'undefined') return { major: '', course: '', portfolioUrl: '', bio: '' };
    try {
      const user = localStorage.getItem('app_user_role');
      const userId = user ? JSON.parse(user).id : 'guest';
      const saved = localStorage.getItem(`student_academic_cv_${userId}`);
      if (saved) return JSON.parse(saved);
      return {
        major: '',
        course: '',
        portfolioUrl: '',
        bio: ''
      };
    } catch {
      return { major: '', course: '', portfolioUrl: '', bio: '' };
    }
  });

  useEffect(() => {
    if (!currentUser?.id) return;
    try {
      const saved = localStorage.getItem(`student_academic_cv_${currentUser.id}`);
      if (saved) {
        setStudentCv(JSON.parse(saved));
      } else {
        setStudentCv({
          major: '',
          course: '',
          portfolioUrl: '',
          bio: ''
        });
      }
    } catch {
      // Ignore student CV reload error
    }
  }, [currentUser?.id]);

  // ==========================================
  // النوافذ المنبثقة (Modals State)
  // ==========================================
  const [activeChatProject, setActiveChatProject] = useState(null);
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [isApplyModalOpen, setIsApplyModalOpen] = useState(false);
  const [selectedProject, setSelectedProject] = useState(null);
  const [showApplicationsModal, setShowApplicationsModal] = useState(false);
  // المشروع الذي فُتحت نافذة الطلبات من أجله (null = كل الطلبات)
  const [applicationsModalProjectId, setApplicationsModalProjectId] = useState(null);
  const openApplicationsModal = useCallback((projectId = null) => {
    setApplicationsModalProjectId(projectId);
    setShowApplicationsModal(true);
  }, []);
  const closeApplicationsModal = useCallback(() => {
    setShowApplicationsModal(false);
    setApplicationsModalProjectId(null);
  }, []);
  const [showSkillsModal, setShowSkillsModal] = useState(false);
  const [isOnboardingModalOpen, setIsOnboardingModalOpen] = useState(false);
  const [isInteractiveGuideOpen, setIsInteractiveGuideOpen] = useState(false);
  const openInteractiveGuide = useCallback(() => setIsInteractiveGuideOpen(true), []);
  const closeInteractiveGuide = useCallback(() => setIsInteractiveGuideOpen(false), []);

  // السايد بار في الموبايل
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);

  // فحص استكمال ملف الطالب تلقائياً عند تسجيل الدخول أو تحميل الصفحة
  useEffect(() => {
    if (!currentUser || currentUser.role !== 'student') {
      setIsOnboardingModalOpen(false);
      return;
    }

    if (isInteractiveGuideOpen) return;

    const isGuidePending = typeof window !== 'undefined' && !localStorage.getItem(`has_seen_onboarding_guide_${currentUser.id || currentUser.email || 'user'}`);
    if (isGuidePending) return;

    const isSkipped = typeof window !== 'undefined' && sessionStorage.getItem('skip_student_onboarding') === 'true';
    if (isSkipped) return;

    const hasBio = Boolean(studentCv?.bio && studentCv.bio.trim().length > 0);
    const hasSkills = Boolean(Array.isArray(userSkills) && userSkills.length > 0);

    if (!hasBio || !hasSkills) {
      // إعطاء مهلة قصيرة (400ms) للسماح بتسوية تحميل الصفحة والمكونات بسلاسة
      const timer = setTimeout(() => {
        setIsOnboardingModalOpen(true);
      }, 400);
      return () => clearTimeout(timer);
    }
  }, [currentUser, studentCv?.bio, userSkills, isInteractiveGuideOpen]);

  // ==========================================
  // الإشعارات الحية (Live Notifications)
  // ==========================================
  const [notifications, setNotifications] = useState([]);
  const [notificationsLimit, setNotificationsLimit] = useState(50);
  const [notificationsTotal, setNotificationsTotal] = useState(0);
  const [isLoadingNotifications, setIsLoadingNotifications] = useState(false);
  const [isNotificationsOpen, setIsNotificationsOpen] = useState(false);

  // التقارير والمتابعة الأكاديمية (بيانات حية من قاعدة البيانات 100%)
  const [reportsTimeline, setReportsTimeline] = useState([]);

  // دليل الطلاب المتاحين (بيانات حية من قاعدة البيانات 100%)
  const [studentsList, setStudentsList] = useState([]);

  // مشروع المستخدم الحالي (للطالب أو الشركة أو المشرف من /api/projects/my)
  const [myProject, setMyProject] = useState(null);

  // ترشيحات المشاريع بالذكاء الاصطناعي للطالب (AI Smart Match Recommendations)
  const [recommendedProjects, setRecommendedProjects] = useState([]);
  const [isLoadingRecommendations, setIsLoadingRecommendations] = useState(false);

  // مؤقت أمان يمنع بقاء حالة تحميل المشاريع معلقة لأكثر من 1.5 ثانية
  useEffect(() => {
    let timer;
    if (isLoadingProjects) {
      timer = setTimeout(() => {
        setIsLoadingProjects(false);
      }, 1500);
    }
    return () => clearTimeout(timer);
  }, [isLoadingProjects]);

  // ==========================================
  // دوال الاتصال بالباك إند وجلب البيانات (Ultra-Fast Parallel & SWR Fetching)
  // ==========================================
  const fetchProjects = useCallback(async () => {
    setIsLoadingProjects(true);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 10000);

    try {
      // التوكن يحدد المشاريع المرئية (الزائر/الطالب: المعتمدة فقط، الشركة: + مشاريعها، المشرف: الكل)
      const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
      // تحميل المشاريع على صفحات (limit/offset) حتى اكتمال العدد في X-Total-Count
      const PAGE = 200;
      let data = [];
      let res = null;
      for (let page = 0; page < 25; page += 1) {
        res = await fetch(`${API_URL}/projects/?limit=${PAGE}&offset=${page * PAGE}`, {
          signal: controller.signal,
          headers: token ? { Authorization: `Bearer ${token}` } : {}
        });
        if (!res.ok) break;
        const chunk = await res.json();
        if (!Array.isArray(chunk)) break;
        data = data.concat(chunk);
        const total = Number(res.headers.get('X-Total-Count'));
        if (chunk.length < PAGE || (total && data.length >= total)) break;
      }
      clearTimeout(timeoutId);
      if (res && res.ok) {
        if (Array.isArray(data)) {
          const formatted = data.map((p) => {
            const rawSkillList = p.required_skills
              ? p.required_skills.split(/[,<]/).map((s) => normalizeSkill(s)).filter(Boolean)
              : [];
            const projectSkills = Array.from(new Set(rawSkillList));

            const totalSeats = p.total_seats ?? p.seats ?? p.max_members ?? 4;
            const acceptedStudents = p.accepted_students_count ?? p.current_members ?? 0;
            const remainingSeats = p.remaining_seats ?? p.available_seats ?? Math.max(0, totalSeats - acceptedStudents);

            return {
              id: p.id,
              title: p.title || (isRtl ? 'مشروع تخرج' : 'Capstone Project'),
              description: p.description || '',
              required_skills: projectSkills.join(', '),
              skills: projectSkills,
              created_by: p.created_by,
              created_at: p.created_at,
              status: p.status || 'pending',
              category: p.category || null,
              stipend: p.stipend || null,
              company_name: p.company_name || null,
              supervisor_id: p.supervisor_id || null,
              supervisor_name: p.supervisor_name || null,
              supervisor_feedback: p.supervisor_feedback || null,
              ai_analysis: p.ai_analysis || null,
              seats: totalSeats,
              total_seats: totalSeats,
              maxMembers: totalSeats,
              max_members: totalSeats,
              currentMembers: acceptedStudents,
              current_members: acceptedStudents,
              accepted_students_count: acceptedStudents,
              availableSeats: remainingSeats,
              available_seats: remainingSeats,
              remaining_seats: remainingSeats,
              submitted_applications_count: p.submitted_applications_count ?? 0,
              decided_at: p.decided_at || null,
              rejected_at: p.rejected_at || null
            };
          });

          const cacheKey = projectsCacheKey();
          projectsMemoryCache = { key: cacheKey, list: formatted };
          if (typeof window !== 'undefined') {
            try {
              sessionStorage.setItem(cacheKey, JSON.stringify(formatted));
            } catch {
              // Ignore session storage error
            }
          }
          setRawProjects(formatted);
          return;
        }
      }
      setRawProjects([]);
    } catch {
      setRawProjects((prev) => prev);
    } finally {
      clearTimeout(timeoutId);
      setIsLoadingProjects(false);
    }
  }, [isRtl]);

  const fetchMyProject = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) {
      setMyProject(null);
      return;
    }
    try {
      const res = await apiFetch('/projects/my');
      if (res && res.ok) {
        const data = await res.json();
        setMyProject(data || null);
      } else {
        setMyProject(null);
      }
    } catch {
      setMyProject(null);
    }
  }, [apiFetch]);

  const fetchRecommendedProjects = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token || !currentUser || currentUser.role !== 'student') {
      setRecommendedProjects([]);
      return;
    }
    setIsLoadingRecommendations(true);
    try {
      const res = await apiFetch('/projects/recommended');
      if (res && res.ok) {
        const data = await res.json();
        setRecommendedProjects(Array.isArray(data) ? data : []);
      } else {
        setRecommendedProjects([]);
      }
    } catch {
      setRecommendedProjects([]);
    } finally {
      setIsLoadingRecommendations(false);
    }
  }, [apiFetch, currentUser]);

  useEffect(() => {
    if (currentUser?.role === 'student') {
      fetchRecommendedProjects();
    }
  }, [currentUser?.role, currentUser?.id, userSkills, studentCv?.major, studentCv?.bio, fetchRecommendedProjects]);

  const fetchReports = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) return;
    try {
      const res = await apiFetch('/reports/');
      if (res && res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          setReportsTimeline(data.map((r) => ({
            id: r.id,
            project_id: r.project_id,
            student_id: r.student_id,
            student_name: r.student_name,
            project_title: r.project_title,
            title: r.title,
            description: r.description || '',
            deadlineDate: r.deadline_date || '',
            deadlineDay: r.deadline_date ? new Date(r.deadline_date).toLocaleDateString(isRtl ? 'ar-EG' : 'en-US', { weekday: 'long' }) : '',
            status: r.status,
            submissionLink: r.file_url || '',
            hasFile: Boolean(r.has_file),
            canReview: Boolean(r.can_review),
            submittedAt: r.created_at ? new Date(r.created_at).toLocaleDateString(isRtl ? 'ar-EG' : 'en-US') : '',
            supervisorFeedback: r.supervisor_feedback || '',
            grade: r.grade || ''
          })));
        }
      }
    } catch {
      // Ignored
    }
  }, [apiFetch, isRtl]);

  const fetchStudents = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) return;
    // دليل الطلاب متاح للمشرف والأدمن فقط (GET /users/)
    if (!['supervisor', 'admin'].includes(currentUser?.role)) {
      setStudentsList([]);
      return;
    }
    try {
      const res = await apiFetch('/users/?role=student');
      if (res && res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          setStudentsList(data.map((u) => ({
            id: u.id,
            academicId: String(u.id),
            name: u.full_name,
            email: u.email,
            major: u.major || '',
            course: u.course || '',
            role: t('roles.student'),
            skills: u.skills ? u.skills.split(',').map((s) => s.trim()).filter(Boolean) : [],
            bio: u.bio || '',
            portfolioUrl: u.portfolio_url || '',
            projectTitle: '',
            supervisorNote: '',
            avatar: '👨‍🎓'
          })));
        }
      }
    } catch {
      // Ignored
    }
  }, [apiFetch, currentUser?.role, t]);

  const fetchApplications = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) return;

    setIsLoadingApplications(true);
    try {
      const res = await apiFetch('/applications/');
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          setApplications(data);
        }
      }
    } catch {
      // Ignored
    } finally {
      setIsLoadingApplications(false);
    }
  }, [apiFetch]);

  const fetchNotifications = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) return;

    setIsLoadingNotifications(true);
    try {
      const res = await apiFetch(`/notifications?limit=${notificationsLimit}&offset=0`);
      if (res.ok) {
        const data = await res.json();
        setNotifications(Array.isArray(data) ? data : []);
        setNotificationsTotal(Number(res.headers.get('X-Total-Count')) || (Array.isArray(data) ? data.length : 0));
      }
    } catch {
      // Ignored
    } finally {
      setIsLoadingNotifications(false);
    }
  }, [apiFetch, notificationsLimit]);

  // الإشعارات تُعاد من الخادم بلغة الطلب، فنعيد جلبها عند تغيير اللغة (I-28)
  useEffect(() => {
    const onLanguageChanged = () => fetchNotifications();
    i18n.on('languageChanged', onLanguageChanged);
    return () => i18n.off('languageChanged', onLanguageChanged);
  }, [i18n, fetchNotifications]);

  const loadMoreNotifications = useCallback(() => {
    setNotificationsLimit((n) => Math.min(n + 50, 200));
  }, []);

  const fetchUserProfile = useCallback(async () => {
    const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
    if (!token) return;

    try {
      const res = await apiFetch('/users/me/profile');
      if (res && res.ok) {
        const data = await res.json();
        setStudentCv((prev) => ({ ...prev, hasCv: Boolean(data.has_cv) }));
        // الخادم هو المرجع دائماً، حتى عندما تكون القائمة فارغة (حذف المهارات من جهاز آخر)
        const sList = (data.skills || '').split(',').map((s) => s.trim()).filter(Boolean);
        setUserSkills(sList);
        if (typeof window !== 'undefined' && currentUserId) {
          localStorage.setItem(`user_skills_${currentUserId}`, JSON.stringify(sList));
        }
        if (data.major || data.bio || data.portfolio_url || data.course) {
          const cvObj = {
            major: data.major || '',
            course: data.course || '',
            portfolioUrl: data.portfolio_url || '',
            bio: data.bio || '',
            hasCv: Boolean(data.has_cv)
          };
          setStudentCv(cvObj);
          if (typeof window !== 'undefined' && currentUserId) {
            localStorage.setItem(`student_academic_cv_${currentUserId}`, JSON.stringify(cvObj));
          }
        }
      }
    } catch {
      // Ignored
    }
  }, [apiFetch, currentUserId]);

  // استدعاء متوازٍ سريع لجميع الـ Endpoints بدون أي بطء أو انتظار تعاقبي
  const refreshAllData = useCallback(async () => {
    const promises = [fetchProjects()];
    if (currentUser) {
      promises.push(
        fetchApplications(),
        fetchNotifications(),
        fetchUserProfile(),
        fetchReports(),
        fetchStudents(),
        fetchMyProject()
      );
      if (currentUser.role === 'student') {
        promises.push(fetchRecommendedProjects());
      }
    }
    await Promise.allSettled(promises);
  }, [currentUser, fetchProjects, fetchApplications, fetchNotifications, fetchUserProfile, fetchReports, fetchStudents, fetchMyProject, fetchRecommendedProjects]);

  const handleMarkNotificationRead = useCallback(async (notificationId) => {
    try {
      await apiFetch(`/notifications/${notificationId}/read`, { method: 'PUT' });
      setNotifications((prev) =>
        prev.map((n) => n.id === notificationId ? { ...n, is_read: true } : n)
      );
    } catch {
      // Ignored
    }
  }, [apiFetch]);

  const handleMarkAllNotificationsRead = useCallback(async () => {
    try {
      await apiFetch('/notifications/read-all', { method: 'PUT' });
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      showToast(isRtl ? 'تم تحديد كافة الإشعارات كمقروءة بنجاح!' : 'All notifications marked as read!', 'success');
    } catch {
      showToast(isRtl ? 'تعذر تحديث الإشعارات، يرجى المحاولة لاحقاً' : 'Failed to update notifications', 'error');
    }
  }, [apiFetch, showToast, isRtl]);

  const handleDeleteNotification = useCallback(async (notificationId) => {
    try {
      const res = await apiFetch(`/notifications/${notificationId}`, { method: 'DELETE' });
      if (res.ok) {
        setNotifications((prev) => prev.filter((n) => n.id !== notificationId));
        setNotificationsTotal((t) => Math.max(0, t - 1));
        showToast(isRtl ? 'تم حذف الإشعار' : 'Notification deleted', 'success');
        return true;
      }
      return false;
    } catch {
      showToast(isRtl ? 'تعذر حذف الإشعار' : 'Failed to delete notification', 'error');
      return false;
    }
  }, [apiFetch, showToast, isRtl]);

  const unreadNotificationsCount = notifications.filter((n) => !n.is_read).length;

  // تحديث البيانات المتوازي عند بدء التشغيل وتغيير الحساب
  useEffect(() => {
    refreshAllData();
  }, [refreshAllData]);

  // استطلاع الإشعارات كل 30 ثانية فقط عندما يكون التبويب ظاهراً، مع تحديث فوري عند العودة إليه (I-59)
  useEffect(() => {
    if (!currentUser) return undefined;
    const interval = setInterval(() => {
      if (!document.hidden) fetchNotifications();
    }, 30000);
    const onVisible = () => {
      if (!document.hidden) fetchNotifications();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [currentUser, fetchNotifications]);

  // الطالب "حر" إذا لم يكن عضواً معتمداً في أي مشروع (من بيانات الطلبات أو المشاريع المعتمدة الحقيقية)
  const studentsWithStatus = useMemo(() => studentsList.map((st) => {
    const acceptedApp = applications.find((a) => {
      if (a.student_id !== st.id) return false;
      const appStatus = (a.status || '').toLowerCase();
      if (!['academically_approved', 'accepted'].includes(appStatus)) return false;
      const linkedProj = rawProjects.find((p) => p.id === a.project_id);
      return !linkedProj || ['approved', 'academically_approved'].includes((linkedProj.status || '').toLowerCase());
    });
    const createdApprovedProj = !acceptedApp
      ? rawProjects.find(
          (p) =>
            p.created_by === st.id &&
            ['approved', 'academically_approved'].includes((p.status || '').toLowerCase())
        )
      : null;
    const assignedProjFromApp = acceptedApp
      ? rawProjects.find((p) => p.id === acceptedApp.project_id)
      : null;
    const realProjectTitle =
      assignedProjFromApp?.title ||
      acceptedApp?.project_title ||
      createdApprovedProj?.title ||
      '';

    return {
      ...st,
      projectTitle: realProjectTitle,
      isFree: !acceptedApp && !createdApprovedProj
    };
  }), [studentsList, applications, rawProjects]);

  // حساب نسبة التطابق الذكية ودمج تقييمات الذكاء الاصطناعي الصادرة من الباك إند
  const matchedProjects = useMemo(() => {
    const list = rawProjects.length > 0 ? rawProjects : INITIAL_FALLBACK_PROJECTS;
    const aiRecsMap = new Map();
    if (Array.isArray(recommendedProjects) && recommendedProjects.length > 0) {
      recommendedProjects.forEach((rec) => {
        if (rec && rec.id) {
          aiRecsMap.set(rec.id, rec);
        }
      });
    }

    return list.map((p) => {
      const aiRec = aiRecsMap.get(p.id);

      const projectSkills = Array.isArray(p.skills) && p.skills.length > 0
        ? p.skills
        : (typeof p.required_skills === 'string' && p.required_skills
            ? p.required_skills.split(',').map((s) => s.trim()).filter(Boolean)
            : []);

      if (aiRec) {
        const aiScore = Math.round(aiRec.match_score || 0);
        return {
          ...p,
          ...aiRec,
          skills: projectSkills,
          matchRate: aiScore,
          match: `${aiScore}% ${isRtl ? 'تطابق ذكي (AI)' : 'AI Match'}`,
          matchedSkills: aiRec.matched_skills || [],
          missingSkills: aiRec.missing_skills || [],
          isAiScored: true,
          scoreBreakdown: aiRec.score_breakdown,
          aiExplanation: aiRec.ai_explanation,
          majorCompatible: aiRec.major_compatible
        };
      }

      // في حال عدم توفر التوصية من الخادم، استخدام الحساب الأولي كاحتياط
      const matchedSkills = projectSkills.filter((s) =>
        userSkills.map((u) => u.toLowerCase()).includes(s.toLowerCase())
      );

      const missingSkills = projectSkills.filter((s) =>
        !userSkills.map((u) => u.toLowerCase()).includes(s.toLowerCase())
      );

      const matchPercent = projectSkills.length > 0
        ? Math.round((matchedSkills.length / projectSkills.length) * 100)
        : 0;

      return {
        ...p,
        skills: projectSkills,
        matchRate: matchPercent,
        match: `${matchPercent}% ${isRtl ? 'تطابق' : 'Match'}`,
        matchedSkills,
        missingSkills,
        isAiScored: false
      };
    });
  }, [rawProjects, recommendedProjects, userSkills, isRtl]);

  // مساعد لترجمة مسميات التخصصات
  const translateMajor = useCallback((major) => {
    if (!major) return '';
    const m = String(major).trim().toLowerCase();
    if (m.includes('system') || m.includes('أنظمة الحاسوب')) return t('majors.cse');
    if (m.includes('software') || m.includes('برمجيات')) return t('majors.se');
    if (m.includes('artificial') || m.includes('ai') || m.includes('بيانات') || m.includes('ذكاء')) return t('majors.ai_ds');
    if (m.includes('network') || m.includes('telecom') || m.includes('شبكات') || m.includes('اتصالات')) return t('majors.networks_telecom');
    if (m.includes('cyber') || m.includes('سيبران') || m.includes('أمن المعلومات')) return t('majors.cybersecurity');
    if (m.includes('cis') || m.includes('mis') || m.includes('نظم المعلومات') || m.includes('أنظمة المعلومات')) return t('majors.cis_mis');
    if (m.includes('computer science') || m.includes('علم الحاسوب') || m.includes('علوم الحاسوب')) return t('majors.cs');
    if (m.includes('وسائط') || m.includes('media')) return t('majors.web');
    if (m.includes('it') || m.includes('تقنية المعلومات')) return t('majors.it');
    return major;
  }, [t]);

  // مساعد لترجمة مستوى الصعوبة
  const translateDifficulty = useCallback((diff) => {
    if (!diff) return '';
    if (diff === 'متوسط' || diff === 'Intermediate') return isRtl ? 'متوسط' : 'Intermediate';
    if (diff === 'متقدم' || diff === 'Advanced') return isRtl ? 'متقدم' : 'Advanced';
    if (diff === 'مبتدئ' || diff === 'Beginner') return isRtl ? 'مبتدئ' : 'Beginner';
    return diff;
  }, [isRtl]);

  // مساعد لترجمة مسمى الدور
  const getRoleLabel = useCallback((role) => {
    if (role === 'supervisor') return t('roles.supervisor');
    if (role === 'company' || role === 'partner') return t('roles.company');
    if (role === 'admin') return t('roles.admin');
    return t('roles.student');
  }, [t]);

  // مساعد لترجمة رسائل الأخطاء
  const translateErrorMessage = useCallback((detail) => {
    if (!detail) return t('common.error');
    if (typeof detail !== 'string') return String(detail);
    if (detail.includes('البريد الإلكتروني أو كلمة المرور')) {
      return isRtl ? detail : 'Invalid email or password.';
    }
    if (detail.includes('الصلاحية') || detail.includes('permission')) {
      return isRtl ? 'ليس لديك الصلاحية لتنفيذ هذا الإجراء.' : 'You do not have permission to perform this action.';
    }
    if (detail.includes('غير موجود') || detail.includes('not found')) {
      return isRtl ? 'العنصر المطلوب غير موجود.' : 'Requested item not found.';
    }
    if (detail.includes('المقاعد') || detail.includes('مكتملة') || detail.includes('seats')) {
      return isRtl ? 'المقاعد مكتملة لهذا المشروع.' : 'Seats are already full for this project.';
    }
    if (detail.includes('مسبقاً') || detail.includes('مسجل') || detail.includes('already')) {
      return isRtl ? 'تم تقديم طلب مسبقاً لهذا المشروع.' : 'You have already applied for this project.';
    }
    return detail;
  }, [t, isRtl]);

  // ==========================================
  // إدارة الشات المباشر للمشروع
  // ==========================================
  const [chatMessages, setChatMessages] = useState([]);
  const [isFetchingChat, setIsFetchingChat] = useState(false);
  const [isSendingChat, setIsSendingChat] = useState(false);

  // مسح كافة البيانات الخاصة المخزنة في الذاكرة عند تسجيل الخروج أو فقدان الجلسة (P2-12)
  useEffect(() => {
    if (!currentUser) {
      projectsMemoryCache = null;
      setApplications([]);
      setReportsTimeline([]);
      setStudentsList([]);
      setNotifications([]);
      setNotificationsTotal(0);
      setMyProject(null);
      setRecommendedProjects([]);
      setFavorites([]);
      setChatMessages([]);
      setActiveChatProject(null);
      setSelectedProject(null);
      setShowApplicationsModal(false);
      setApplicationsModalProjectId(null);
      setIsCreateModalOpen(false);
      setIsApplyModalOpen(false);
    }
  }, [currentUser]);

  const fetchProjectMessages = useCallback(async (projectId, conversationType = 'company_student', studentId = null) => {
    if (!projectId) return;
    setIsFetchingChat(true);
    try {
      const convParam = encodeURIComponent(conversationType || 'company_student');
      let url = `/projects/${projectId}/messages?conversation_type=${convParam}`;
      if (studentId) {
        url += `&student_id=${encodeURIComponent(studentId)}`;
      }
      const res = await apiFetch(url);
      if (res.ok) {
        const data = await res.json();
        setChatMessages(Array.isArray(data) ? data : []);
      }
    } catch {
      // Ignored
    } finally {
      setIsFetchingChat(false);
    }
  }, [apiFetch]);

  useEffect(() => {
    if (activeChatProject) {
      fetchProjectMessages(activeChatProject.id);
    } else {
      setChatMessages([]);
    }
  }, [activeChatProject, fetchProjectMessages]);

  const sendProjectMessage = useCallback(async (projectId, text, conversationType = 'company_student', recipientId = null) => {
    if (!text?.trim() || !projectId) return;
    setIsSendingChat(true);
    try {
      const payload = {
        text: text.trim(),
        conversation_type: conversationType || 'company_student'
      };
      if (recipientId) {
        payload.recipient_id = Number(recipientId);
      }
      const res = await apiFetch(`/projects/${projectId}/messages`, {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر إرسال الرسالة.' : 'Could not send message.')));
      }
      const newMsg = await res.json();
      setChatMessages((prev) => [...prev, newMsg]);
      fetchNotifications();
      return newMsg;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ في إرسال الرسالة' : 'Error sending message'}: ${err.message}`, 'error');
      throw err;
    } finally {
      setIsSendingChat(false);
    }
  }, [apiFetch, translateErrorMessage, isRtl, fetchNotifications, showToast]);

  const deleteProjectMessage = useCallback(async (projectId, messageId) => {
    if (!projectId || !messageId) return false;
    try {
      const res = await apiFetch(`/projects/${projectId}/messages/${messageId}`, {
        method: 'DELETE'
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر حذف الرسالة.' : 'Could not delete message.')));
      }
      setChatMessages((prev) => prev.filter((m) => m.id !== messageId));
      showToast(isRtl ? 'تم حذف الرسالة بنجاح' : 'Message deleted successfully', 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ في حذف الرسالة' : 'Error deleting message'}: ${err.message}`, 'error');
      return false;
    }
  }, [apiFetch, translateErrorMessage, isRtl, showToast]);

  // ==========================================
  // إضافة مشروع جديد
  // ==========================================
  const [isSubmittingProject, setIsSubmittingProject] = useState(false);

  const createProject = useCallback(async ({ title, description, required_skills, max_members, category, stipend, ai_analysis }) => {
    if (!title?.trim()) return false;
    setIsSubmittingProject(true);
    try {
      const payload = {
        title: title.trim(),
        description: description?.trim() || '',
        required_skills: required_skills?.trim() || '',
        max_members: Number(max_members) || 4
      };
      if (category) {
        payload.category = String(category).trim();
      }
      if (stipend) {
        payload.stipend = String(stipend).trim();
      }
      if (ai_analysis) {
        payload.ai_analysis = ai_analysis;
      }
      const res = await apiFetch('/projects/', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر إضافة المشروع.' : 'Could not create project.')));
      }
      await fetchProjects();
      fetchNotifications();
      setIsCreateModalOpen(false);
      showToast(t('toasts.project_created'), 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    } finally {
      setIsSubmittingProject(false);
    }
  }, [apiFetch, fetchProjects, fetchNotifications, translateErrorMessage, isRtl, showToast, t]);

  // ==========================================
  // اعتماد أو رفض مشروع من المشرف (مع التحديث الفوري المباشر Optimistic Update)
  // ==========================================
  const approveProject = useCallback(async (projectId, targetStatus, feedback = null, seats = null) => {
    // تحديث فوري مباشر للواجهة قبل انتظار الشبكة
    setRawProjects((prev) =>
      prev.map((p) => {
        if (p.id !== projectId) return p;
        const updatedSeats = seats ? Number(seats) : (p.total_seats || p.maxMembers || 4);
        return {
          ...p,
          status: targetStatus,
          supervisor_feedback: feedback,
          total_seats: updatedSeats,
          seats: updatedSeats,
          maxMembers: updatedSeats,
          max_members: updatedSeats,
          remaining_seats: Math.max(0, updatedSeats - (p.accepted_students_count ?? p.currentMembers ?? 0)),
          availableSeats: Math.max(0, updatedSeats - (p.accepted_students_count ?? p.currentMembers ?? 0))
        };
      })
    );
    try {
      const payload = { status: targetStatus, feedback };
      if (seats !== null && seats !== undefined && Number(seats) > 0) {
        payload.seats = Number(seats);
      }
      const res = await apiFetch(`/projects/${projectId}/status`, {
        method: 'PUT',
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        // تراجع فوري في حال حدوث خطأ
        await fetchProjects();
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر تحديث حالة المشروع.' : 'Could not update project status.')));
      }
      await fetchProjects();
      fetchNotifications();
      showToast(t('toasts.project_status_updated', {
        status: targetStatus === 'approved' ? (isRtl ? 'معتمد' : 'Approved') : targetStatus === 'rejected' ? (isRtl ? 'مرفوض' : 'Rejected') : (isRtl ? 'قيد المراجعة' : 'Pending')
      }), 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchProjects, fetchNotifications, translateErrorMessage, isRtl, showToast, t]);

  // ==========================================
  // تعيين أو تغيير المشرف الأكاديمي للمشروع (للأدمن فقط - P2-02-E)
  // ==========================================
  const assignProjectSupervisor = useCallback(async (projectId, supervisorId) => {
    try {
      const res = await apiFetch(`/projects/${projectId}/supervisor`, {
        method: 'PUT',
        body: JSON.stringify({ supervisor_id: supervisorId ?? null })
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر تحديث المشرف الأكاديمي.' : 'Could not update supervisor assignment.')));
      }
      await fetchProjects();
      fetchNotifications();
      showToast(
        supervisorId
          ? (isRtl ? 'تم تعيين المشرف الأكاديمي للمشروع بنجاح' : 'Academic supervisor assigned successfully')
          : (isRtl ? 'تمت إزالة تعيين المشرف الأكاديمي' : 'Supervisor assignment cleared'),
        'success'
      );
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchProjects, fetchNotifications, translateErrorMessage, isRtl, showToast]);

  // ==========================================
  // تحديد وتعديل عدد مقاعد المشروع من المشرف
  // ==========================================
  const updateProjectSeats = useCallback(async (projectId, seats) => {
    const seatsNum = parseInt(seats, 10);
    if (!seatsNum || seatsNum < 1) {
      showToast(isRtl ? 'عدد المقاعد يجب أن يكون رقماً صحيحاً موجباً' : 'Seats must be a positive integer', 'error');
      return false;
    }
    setRawProjects((prev) =>
      prev.map((p) => {
        if (p.id !== projectId) return p;
        const curAccepted = p.accepted_students_count ?? p.currentMembers ?? 0;
        return {
          ...p,
          seats: seatsNum,
          total_seats: seatsNum,
          maxMembers: seatsNum,
          max_members: seatsNum,
          remaining_seats: Math.max(0, seatsNum - curAccepted),
          availableSeats: Math.max(0, seatsNum - curAccepted)
        };
      })
    );
    try {
      const res = await apiFetch(`/projects/${projectId}/seats`, {
        method: 'PUT',
        body: JSON.stringify({ seats: seatsNum })
      });
      if (!res.ok) {
        await fetchProjects();
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر تحديث عدد المقاعد.' : 'Could not update seats.')));
      }
      await fetchProjects();
      showToast(isRtl ? 'تم تحديث عدد المقاعد بنجاح' : 'Seats updated successfully', 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchProjects, translateErrorMessage, isRtl, showToast]);

  // ==========================================
  // حذف مشروع نهائياً (متاح للمشرف والأدمن والمالك)
  // ==========================================
  const deleteProject = useCallback(async (projectId) => {
    try {
      const res = await apiFetch(`/projects/${projectId}`, {
        method: 'DELETE'
      });
      if (res && (res.status === 204 || res.status === 200 || res.ok)) {
        setRawProjects((prev) => prev.filter((p) => p.id !== projectId));
        setApplications((prev) => prev.filter((a) => a.project_id !== projectId));
        showToast(t('delete_project.success', 'تم حذف المشروع وجميع سجلاته المرتبطة بنجاح.'), 'success');
        if (fetchProjects) fetchProjects();
        if (fetchApplications) fetchApplications();
        return true;
      }
      const errData = await res.json().catch(() => ({}));
      showToast(errData.detail || t('delete_project.failed', 'فشل حذف المشروع، يرجى المحاولة لاحقاً.'), 'error');
      return false;
    } catch (err) {
      showToast(err.message || t('delete_project.failed', 'فشل حذف المشروع، يرجى المحاولة لاحقاً.'), 'error');
      return false;
    }
  }, [apiFetch, fetchProjects, fetchApplications, showToast, t]);

  // ==========================================
  // تقديم طلب انضمام لمشروع
  // ==========================================
  const [isSubmittingApply, setIsSubmittingApply] = useState(false);

  const applyToProject = useCallback(async ({ projectId, role, message }) => {
    if (!projectId) return;
    setIsSubmittingApply(true);
    try {
      const defaultRole = role || (isRtl ? 'مطور برمجيات' : 'Software Developer');
      const defaultMsg = message || (isRtl ? 'أرغب بالانضمام لتنفيذ هذا المشروع ومتحمس لتقديم أفضل نتائج.' : 'Interested in joining this project team.');
      const fullMsg = `[Role: ${defaultRole}] [Major: ${studentCv.major}] - ${defaultMsg}`;

      const res = await apiFetch('/applications/', {
        method: 'POST',
        body: JSON.stringify({
          project_id: projectId,
          message: fullMsg
        })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر تقديم الطلب.' : 'Could not submit application.')));
      }

      await fetchApplications();
      await fetchProjects();
      fetchNotifications();
      setIsApplyModalOpen(false);
      showToast(t('toasts.apply_success'), 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'تنبيه' : 'Notice'}: ${err.message}`, 'error');
      throw err;
    } finally {
      setIsSubmittingApply(false);
    }
  }, [apiFetch, studentCv.major, translateErrorMessage, isRtl, fetchApplications, fetchProjects, fetchNotifications, showToast, t]);

  // ==========================================
  // تحديث حالة طلب الانضمام مع دعم الملاحظات
  // ==========================================
  const updateApplicationStatus = useCallback(async (applicationId, targetStatus, feedback = null) => {
    try {
      const payload = { status: targetStatus };
      if (feedback) payload.feedback = feedback;

      const res = await apiFetch(`/applications/${applicationId}/status`, {
        method: 'PUT',
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(translateErrorMessage(errData.detail || (isRtl ? 'تعذر تحديث حالة الطلب.' : 'Could not update application status.')));
      }

      setApplications((prev) =>
        prev.map((app) => app.id === applicationId ? { ...app, status: targetStatus, feedback } : app)
      );
      await fetchProjects();
      await fetchApplications();
      fetchNotifications();
      showToast(t('toasts.status_updated', {
        status: (targetStatus === 'academically_approved' || targetStatus === 'accepted') 
          ? (isRtl ? 'معتمد أكاديمياً' : 'Academically Approved') 
          : (targetStatus === 'company_accepted' ? (isRtl ? 'مرشح من الشركة' : 'Company Nominated') : (isRtl ? 'مرفوض' : 'Rejected'))
      }), 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchProjects, fetchApplications, fetchNotifications, translateErrorMessage, isRtl, showToast, t]);

  // ==========================================
  // تسليم تقرير الطالب وحفظه بقاعدة البيانات (مشروع صريح فقط - لا قيمة افتراضية)
  // ==========================================
  const uploadReportFile = useCallback(async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await apiFetch('/reports/upload', { method: 'POST', body: formData });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.file_key) throw new Error(data.detail || t('reports.upload_failed'));
      return data.file_key;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      return null;
    }
  }, [apiFetch, isRtl, showToast, t]);

  const submitReport = useCallback(async (body) => {
    try {
      if (!body?.project_id) throw new Error(isRtl ? 'لا يوجد مشروع معتمد لتسليم التقرير' : 'No approved project to submit to');
      const res = await apiFetch('/reports/', {
        method: 'POST',
        body: JSON.stringify(body)
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        const detail = Array.isArray(errData.detail) ? errData.detail.map((d) => d.msg).join(', ') : errData.detail;
        throw new Error(detail || (isRtl ? 'تعذر تسليم التقرير' : 'Failed to submit report'));
      }

      await fetchReports();
      showToast(t('toasts.report_submitted') || (isRtl ? 'تم تسليم التقرير بنجاح!' : 'Report submitted successfully!'), 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchReports, isRtl, showToast, t]);

  // ==========================================
  // تحديث حالة تقرير الطالب من قبل المشرف
  // ==========================================
  const updateReportStatus = useCallback(async (reportId, targetStatus, feedback = null, grade = null) => {
    try {
      const res = await apiFetch(`/reports/${reportId}/status`, {
        method: 'PUT',
        body: JSON.stringify({
          status: targetStatus,
          supervisor_feedback: feedback,
          grade: grade
        })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || (isRtl ? 'تعذر تحديث حالة التقرير' : 'Failed to update report status'));
      }

      await fetchReports();
      showToast(isRtl ? 'تم تحديث تقييم التقرير بنجاح' : 'Report evaluation updated successfully', 'success');
      return true;
    } catch (err) {
      showToast(`${isRtl ? 'خطأ' : 'Error'}: ${err.message}`, 'error');
      throw err;
    }
  }, [apiFetch, fetchReports, isRtl, showToast]);

  // ==========================================
  // الملفات الخاصة (السيرة الذاتية وملفات التقارير): تُفتح عبر رابط موقّع قصير الأجل
  // ==========================================
  const openSignedFile = useCallback(async (endpoint) => {
    try {
      const res = await apiFetch(endpoint);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.url) {
        throw new Error(data.detail || (isRtl ? 'تعذر فتح الملف' : 'Could not open the file'));
      }
      const rawUrl = String(data.url).trim();
      const url = rawUrl.startsWith('/') ? `${API_URL}${rawUrl}` : rawUrl;
      if (!/^https?:\/\//i.test(url)) {
        throw new Error(isRtl ? 'رابط الملف غير آمن' : 'Unsafe file URL');
      }
      window.open(url, '_blank', 'noopener,noreferrer');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }, [apiFetch, isRtl, showToast]);

  const openUserCv = useCallback((userId) => openSignedFile(`/users/${userId}/cv`), [openSignedFile]);

  const uploadMyCv = useCallback(async (file) => {
    if (!file) return false;
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      showToast(isRtl ? 'يرجى اختيار ملف بصيغة PDF فقط' : 'Please choose a PDF file', 'error');
      return false;
    }
    if (file.size > 5 * 1024 * 1024) {
      showToast(isRtl ? 'حجم الملف يجب ألا يتجاوز 5 ميغابايت' : 'File size cannot exceed 5 MB', 'error');
      return false;
    }
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await apiFetch('/users/me/cv-upload', { method: 'POST', body: formData });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || (isRtl ? 'تعذر رفع الملف' : 'Upload failed'));
      setStudentCv((prev) => ({ ...prev, hasCv: true }));
      showToast(isRtl ? 'تم رفع السيرة الذاتية بنجاح' : 'CV uploaded successfully', 'success');
      return true;
    } catch (err) {
      showToast(err.message, 'error');
      return false;
    }
  }, [apiFetch, isRtl, showToast]);

  // ==========================================
  // حفظ السيرة الذاتية للطالب
  // ==========================================
  const saveStudentCv = useCallback((newCv) => {
    setStudentCv(newCv);
    if (typeof window !== 'undefined' && currentUserId) {
      localStorage.setItem(`student_academic_cv_${currentUserId}`, JSON.stringify(newCv));
    }
    if (apiFetch) {
      apiFetch('/users/me/profile', {
        method: 'PUT',
        body: JSON.stringify({
          major: newCv.major,
          course: newCv.course,
          portfolio_url: newCv.portfolioUrl,
          bio: newCv.bio
        })
      }).catch(() => {});
    }
    showToast(t('toasts.cv_saved'), 'success');
  }, [currentUserId, apiFetch, showToast, t]);

  return (
    <AppContext.Provider
      value={{
        currentLang,
        isRtl,
        toggleLanguage,
        toasts,
        showToast,
        removeToast,
        rawProjects,
        isLoadingProjects,
        fetchProjects,
        applications,
        isLoadingApplications,
        fetchApplications,
        favorites,
        savedProjects: favorites,
        toggleFavorite,
        userSkills,
        setUserSkills,
        addSkill,
        removeSkill,
        studentCv,
        setStudentCv,
        saveStudentCv,
        openSignedFile,
        openUserCv,
        uploadMyCv,
        activeChatProject,
        setActiveChatProject,
        chatMessages,
        isFetchingChat,
        isSendingChat,
        fetchProjectMessages,
        sendProjectMessage,
        deleteProjectMessage,
        isCreateModalOpen,
        setIsCreateModalOpen,
        isSubmittingProject,
        createProject,
        approveProject,
        updateProjectStatus: approveProject,
        assignProjectSupervisor,
        updateProjectSeats,
        deleteProject,
        refreshAllData,
        isApplyModalOpen,
        setIsApplyModalOpen,
        isSubmittingApply,
        applyToProject,
        updateApplicationStatus,
        selectedProject,
        setSelectedProject,
        showApplicationsModal,
        setShowApplicationsModal,
        applicationsModalProjectId,
        openApplicationsModal,
        closeApplicationsModal,
        showSkillsModal,
        setShowSkillsModal,
        isOnboardingModalOpen,
        setIsOnboardingModalOpen,
        openStudentOnboarding: () => setIsOnboardingModalOpen(true),
        isInteractiveGuideOpen,
        setIsInteractiveGuideOpen,
        openInteractiveGuide,
        closeInteractiveGuide,
        isSidebarOpen,
        setIsSidebarOpen,
        notifications,
        isLoadingNotifications,
        isNotificationsOpen,
        setIsNotificationsOpen,
        fetchNotifications,
        notificationsTotal,
        loadMoreNotifications,
        handleMarkNotificationRead,
        handleMarkAllNotificationsRead,
        handleDeleteNotification,
        unreadNotificationsCount,
        reportsTimeline,
        setReportsTimeline,
        fetchReports,
        updateReportStatus,
        myProject,
        fetchMyProject,
        submitReport,
        uploadReportFile,
        studentsList: studentsWithStatus,
        setStudentsList,
        fetchStudents,
        matchedProjects,
        recommendedProjects,
        isLoadingRecommendations,
        fetchRecommendedProjects,
        translateMajor,
        translateDifficulty,
        getRoleLabel,
        translateErrorMessage,
        theme,
        isDark,
        toggleTheme,
        setTheme
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useApp() {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error('useApp must be used within an AppProvider');
  }
  return context;
}
