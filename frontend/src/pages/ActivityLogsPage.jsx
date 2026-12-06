import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useAuth } from '../context/AuthContext';
import { useApp } from '../context/AppContext';
import {
  Activity,
  Search,
  ChevronRight,
  RefreshCw,
  ShieldCheck,
  Building2,
  GraduationCap,
} from 'lucide-react';

const PAGE = 25;

export default function ActivityLogsPage() {
  const { t } = useTranslation();
  const { currentUser, apiFetch } = useAuth();
  const { isRtl, notifications, applications, rawProjects, showToast, refreshAllData } = useApp();

  const isAdmin = currentUser?.role === 'admin';

  // Admin real DB audit logs state
  const [auditLogs, setAuditLogs] = useState([]);
  const [auditTotal, setAuditTotal] = useState(0);
  const [auditOffset, setAuditOffset] = useState(0);
  const [targetFilter, setTargetFilter] = useState('all');
  const [searchTerm, setSearchTerm] = useState('');
  const [isRefreshing, setIsRefreshing] = useState(false);

  // Supervisor fallback filter
  const [filterType, setFilterType] = useState('all');

  const loadAdminAuditLogs = useCallback(async (nextOffset = 0) => {
    if (!isAdmin || !apiFetch) return;
    setIsRefreshing(true);
    try {
      const params = new URLSearchParams({ limit: String(PAGE), offset: String(nextOffset) });
      if (targetFilter !== 'all') params.set('target_type', targetFilter);
      if (searchTerm.trim()) params.set('q', searchTerm.trim());
      const res = await apiFetch(`/admin/audit-logs?${params}`);
      const data = await res.json().catch(() => []);
      if (res.ok && Array.isArray(data)) {
        setAuditLogs(data);
        setAuditTotal(Number(res.headers.get('X-Total-Count')) || data.length);
        setAuditOffset(nextOffset);
      }
    } catch {
      // ignore transient error
    } finally {
      setIsRefreshing(false);
    }
  }, [isAdmin, apiFetch, targetFilter, searchTerm]);

  useEffect(() => {
    if (isAdmin) {
      loadAdminAuditLogs(0);
    }
  }, [isAdmin, loadAdminAuditLogs]);

  // Scoped activity synthesis for Supervisor view
  const supervisorLogsList = useMemo(() => {
    if (isAdmin) return [];
    const list = [];

    (notifications || []).forEach((n, idx) => {
      list.push({
        id: `notif-${n.id || idx}`,
        action: n.title,
        user: isRtl ? 'النظام الأكاديمي' : 'System',
        role: 'supervisor',
        details: n.message,
        timestamp: n.created_at ? new Date(n.created_at).toLocaleDateString(isRtl ? 'ar-EG' : 'en-US') : (isRtl ? 'اليوم' : 'Today'),
      });
    });

    (applications || []).forEach((a, idx) => {
      list.push({
        id: `app-${a.id || idx}`,
        action:
          a.status === 'accepted' || a.status === 'academically_approved'
            ? (isRtl ? 'قبول طلب انضمام رسمي' : 'Application Accepted')
            : (isRtl ? 'تقديم طلب انضمام لمشروع' : 'Application Submitted'),
        user: a.student_name || (isRtl ? `طالب #${a.student_id}` : `Student #${a.student_id}`),
        role: 'student',
        details: isRtl ? `طلب انضمام لمشروع: ${a.project_title || `#${a.project_id}`}` : `Applied to project #${a.project_id}`,
        timestamp: a.created_at ? new Date(a.created_at).toLocaleDateString(isRtl ? 'ar-EG' : 'en-US') : (isRtl ? 'مؤخراً' : 'Recently'),
      });
    });

    (rawProjects || []).forEach((p, idx) => {
      list.push({
        id: `proj-${p.id || idx}`,
        action: p.status === 'approved' ? (isRtl ? 'اعتماد مشروع تخرج رسمي' : 'Project Approved') : (isRtl ? 'طرح فكرة مشروع تخرج' : 'Project Proposed'),
        user: p.supervisor_name || p.company_name || (isRtl ? 'منسق المشاريع' : 'Coordinator'),
        role: p.company_name ? 'company' : 'supervisor',
        details: p.title,
        timestamp: p.created_at ? new Date(p.created_at).toLocaleDateString(isRtl ? 'ar-EG' : 'en-US') : (isRtl ? 'مؤخراً' : 'Recently'),
      });
    });

    return list;
  }, [isAdmin, notifications, applications, rawProjects, isRtl]);

  const handleRefresh = async () => {
    setIsRefreshing(true);
    if (isAdmin) {
      await loadAdminAuditLogs(auditOffset);
    } else {
      await refreshAllData();
      setIsRefreshing(false);
    }
    showToast(isRtl ? 'تم تحديث سجل النشاطات الأخير' : 'Audit logs refreshed', 'success');
  };

  const filteredSupervisor = supervisorLogsList.filter((log) => {
    const matchesSearch =
      log.action.toLowerCase().includes(searchTerm.toLowerCase()) ||
      log.user.toLowerCase().includes(searchTerm.toLowerCase()) ||
      log.details.toLowerCase().includes(searchTerm.toLowerCase());
    if (filterType === 'all') return matchesSearch;
    return matchesSearch && log.role === filterType;
  });

  return (
    <div className="space-y-6 animate-in fade-in duration-200 max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-4 border-b border-slate-200 dark:border-[#2499F2]/20">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 mb-1.5">
            <Link to="/dashboard" className="hover:text-[#2499F2] transition">
              {t('sidebar.dashboard', 'الرئيسية')}
            </Link>
            <ChevronRight className={`w-3.5 h-3.5 ${isRtl ? 'rotate-180' : ''}`} />
            <span className="text-slate-800 dark:text-slate-200 font-bold">
              {t('admin_sidebar.logs')}
            </span>
          </div>
          <h1 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white flex items-center gap-2.5">
            <Activity className="w-6 h-6 text-[#2499F2]" />
            <span>{isRtl ? 'سجل العمليات والنشاطات الأخيرة في المنصة' : 'Platform Activity & Audit Logs'}</span>
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            {isRtl
              ? 'مراقبة حية لكافة عمليات الاعتماد الأكاديمي، تعيين المشرفين، وحوكمة الحسابات.'
              : 'Real-time audit trail of approvals, supervisor assignments, and governance actions.'}
          </p>
        </div>

        <button
          type="button"
          onClick={handleRefresh}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-100 dark:bg-[#101E42] hover:bg-slate-200 dark:hover:bg-[#152550] text-slate-800 dark:text-white font-bold text-xs border border-slate-200 dark:border-[#2499F2]/30 shadow-sm transition cursor-pointer active:scale-95 shrink-0"
        >
          <RefreshCw className={`w-4 h-4 text-[#28C8C0] ${isRefreshing ? 'animate-spin' : ''}`} />
          <span>{isRtl ? 'تحديث السجل' : 'Refresh Logs'}</span>
        </button>
      </div>

      {/* Search & Filters */}
      <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 rounded-2xl p-3 shadow-sm flex flex-col sm:flex-row gap-3 items-center justify-between">
        <div className="relative w-full sm:w-80">
          <input
            type="text"
            placeholder={isRtl ? 'ابحث بنوع العملية أو المستخدم...' : 'Search action or actor...'}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full bg-slate-50 dark:bg-[#0B152E] border border-slate-300 dark:border-white/10 rounded-xl px-3.5 py-2 text-xs text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:border-[#2499F2] ps-9"
          />
          <Search className="w-4 h-4 text-slate-400 absolute start-3 top-2.5 pointer-events-none" />
        </div>

        {isAdmin ? (
          <div className="flex gap-1.5 flex-wrap w-full sm:w-auto">
            {[
              { id: 'all', label: t('admin_logs.filter_target') },
              { id: 'project', label: t('admin_logs.target_project') },
              { id: 'user', label: t('admin_logs.target_user') },
              { id: 'application', label: t('admin_logs.target_application') },
              { id: 'report', label: t('admin_logs.target_report') },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setTargetFilter(tab.id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                  targetFilter === tab.id
                    ? 'bg-[#2499F2] text-white shadow-sm'
                    : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        ) : (
          <div className="flex gap-1.5 w-full sm:w-auto">
            {[
              { id: 'all', label: isRtl ? 'الكل' : 'All' },
              { id: 'supervisor', label: isRtl ? 'المشرف الأكاديمي' : 'Supervisor' },
              { id: 'company', label: isRtl ? 'الشركات' : 'Companies' },
              { id: 'student', label: isRtl ? 'الطلاب' : 'Students' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setFilterType(tab.id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                  filterType === tab.id
                    ? 'bg-[#2499F2] text-white shadow-sm'
                    : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Table */}
      <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 rounded-3xl overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          {isAdmin ? (
            <table className="w-full text-start text-xs min-w-[700px]">
              <thead className="bg-slate-50 dark:bg-[#0B152E] text-slate-700 dark:text-slate-300 border-b border-slate-200 dark:border-white/10 uppercase tracking-wider font-semibold">
                <tr>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'نوع العملية' : 'Action'}</th>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'المنفذ' : 'Actor'}</th>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'الهدف' : 'Target'}</th>
                  <th className="py-3.5 px-4 text-start">{t('admin_logs.before')} / {t('admin_logs.after')}</th>
                  <th className="py-3.5 px-4 text-end">{isRtl ? 'التوقيت' : 'Time'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                {auditLogs.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/80 dark:hover:bg-[#152550]/40 transition-colors">
                    <td className="py-3 px-4">
                      <span className="font-mono text-[11px] font-bold px-2 py-0.5 rounded-md bg-[#2499F2]/10 text-[#1875bb] dark:text-[#77DCC1]">
                        {log.action}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <div className="font-semibold text-slate-900 dark:text-white">
                        {log.actor_name || t('admin_logs.system_actor')}
                      </div>
                      {log.actor_role && (
                        <span className="text-[10px] text-slate-500 font-mono">{log.actor_role}</span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-slate-700 dark:text-slate-200">
                      <div className="font-semibold">{log.target_label || `${log.target_type} #${log.target_id || ''}`}</div>
                      <div className="text-[10px] text-slate-400 font-mono">{log.target_type}</div>
                    </td>
                    <td className="py-3 px-4 text-[11px] font-mono text-slate-600 dark:text-slate-300 max-w-xs break-all">
                      {log.details_before && (
                        <div className="text-rose-600 dark:text-rose-400">{t('admin_logs.before')}: {log.details_before}</div>
                      )}
                      {log.details_after && (
                        <div className="text-emerald-600 dark:text-emerald-400">{t('admin_logs.after')}: {log.details_after}</div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-end font-mono text-slate-500 text-[11px]">
                      {log.created_at ? new Date(log.created_at).toLocaleString(isRtl ? 'ar-EG' : 'en-US') : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="w-full text-start text-xs min-w-[640px]">
              <thead className="bg-slate-50 dark:bg-[#0B152E] text-slate-700 dark:text-slate-300 border-b border-slate-200 dark:border-white/10 uppercase tracking-wider font-semibold">
                <tr>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'نوع العملية' : 'Action Type'}</th>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'المستخدم المنفذ' : 'Actor'}</th>
                  <th className="py-3.5 px-4 text-start">{isRtl ? 'التفاصيل' : 'Details'}</th>
                  <th className="py-3.5 px-4 text-end">{isRtl ? 'التوقيت' : 'Time'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                {filteredSupervisor.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/80 dark:hover:bg-[#152550]/40 transition-colors">
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-[#28C8C0]" />
                      <span>{log.action}</span>
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-1.5">
                        {log.role === 'supervisor' ? (
                          <ShieldCheck className="w-3.5 h-3.5 text-amber-500" />
                        ) : log.role === 'company' ? (
                          <Building2 className="w-3.5 h-3.5 text-[#2499F2]" />
                        ) : (
                          <GraduationCap className="w-3.5 h-3.5 text-emerald-500" />
                        )}
                        <span>{log.user}</span>
                      </div>
                    </td>
                    <td className="py-3.5 px-4 text-slate-600 dark:text-slate-300 max-w-sm truncate">{log.details}</td>
                    <td className="py-3.5 px-4 text-end font-mono text-slate-500 text-[11px]">{log.timestamp}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {isAdmin && !isRefreshing && auditLogs.length === 0 && (
            <p className="text-center text-xs text-slate-500 py-8">{t('admin_logs.empty')}</p>
          )}
        </div>

        {isAdmin && (
          <div className="px-4 py-3 border-t border-slate-200 dark:border-white/10 flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
            <span>
              {t('admin_users.range', { from: auditTotal ? auditOffset + 1 : 0, to: Math.min(auditOffset + PAGE, auditTotal), total: auditTotal })}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={auditOffset === 0}
                onClick={() => loadAdminAuditLogs(Math.max(0, auditOffset - PAGE))}
                className="px-3 py-1 rounded-lg border border-slate-300 dark:border-white/10 disabled:opacity-40 cursor-pointer"
              >
                {t('admin_users.prev')}
              </button>
              <button
                type="button"
                disabled={auditOffset + PAGE >= auditTotal}
                onClick={() => loadAdminAuditLogs(auditOffset + PAGE)}
                className="px-3 py-1 rounded-lg border border-slate-300 dark:border-white/10 disabled:opacity-40 cursor-pointer"
              >
                {t('admin_users.next')}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
