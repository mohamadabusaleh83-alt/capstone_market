import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useAuth } from '../context/AuthContext';
import { useApp } from '../context/AppContext';
import {
  ShieldCheck,
  UserPlus,
  Search,
  FolderKanban,
  Users,
  FileText,
  Ban,
  CheckCircle2,
  Eye,
  X,
  RefreshCw,
  AlertTriangle,
  ChevronRight,
  Building2,
} from 'lucide-react';

const PAGE = 20;
const inputClass =
  'w-full bg-slate-50 dark:bg-[#0B152E] border border-slate-300 dark:border-white/15 rounded-xl px-3 py-2 text-xs text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:border-[#2499F2]';

function extractErr(data, fallback) {
  if (Array.isArray(data?.detail)) return data.detail.map((d) => d.msg).join(', ');
  return data?.detail || fallback;
}

export default function AdminSupervisorsPage() {
  const { t } = useTranslation();
  const { apiFetch } = useAuth();
  const { isRtl, rawProjects = [], fetchProjects, assignProjectSupervisor, showToast } = useApp();

  const [supervisors, setSupervisors] = useState([]);
  const [activeSupervisors, setActiveSupervisors] = useState([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all'); // 'all' | 'active' | 'disabled'
  const [isLoading, setIsLoading] = useState(false);

  const [form, setForm] = useState({ full_name: '', email: '', password: '' });
  const [isCreating, setIsCreating] = useState(false);

  // Project assignment desk filters & pending selections
  const [deskFilter, setDeskFilter] = useState('all'); // 'all' | 'unassigned' | 'assigned'
  const [deskSearch, setDeskSearch] = useState('');
  const [selectedMap, setSelectedMap] = useState({});
  const [assigningId, setAssigningId] = useState(null);

  // Drawer / Modal for viewing a supervisor's assigned projects
  const [viewedSupervisor, setViewedSupervisor] = useState(null);
  const [viewedProjects, setViewedProjects] = useState([]);
  const [isLoadingViewed, setIsLoadingViewed] = useState(false);

  // Confirmation modal state (for reassignment / removal or supervisor enable/disable)
  const [confirmState, setConfirmState] = useState(null);
  const [isConfirming, setIsConfirming] = useState(false);

  const loadSupervisors = useCallback(async (nextOffset = 0) => {
    setIsLoading(true);
    try {
      const params = new URLSearchParams({ limit: String(PAGE), offset: String(nextOffset) });
      if (query.trim()) params.set('q', query.trim());
      if (statusFilter === 'active') params.set('is_active', 'true');
      if (statusFilter === 'disabled') params.set('is_active', 'false');

      const [listRes, activeRes] = await Promise.all([
        apiFetch(`/admin/supervisors?${params}`),
        apiFetch('/admin/supervisors?is_active=true&limit=200'),
      ]);
      const listData = await listRes.json().catch(() => []);
      if (!listRes.ok) throw new Error(extractErr(listData, t('admin_supervisors.load_failed')));

      setSupervisors(Array.isArray(listData) ? listData : []);
      setTotal(Number(listRes.headers.get('X-Total-Count')) || (Array.isArray(listData) ? listData.length : 0));
      setOffset(nextOffset);

      if (activeRes && activeRes.ok) {
        const activeData = await activeRes.json().catch(() => []);
        if (Array.isArray(activeData)) setActiveSupervisors(activeData);
      }
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setIsLoading(false);
    }
  }, [apiFetch, query, statusFilter, showToast, t]);

  useEffect(() => {
    loadSupervisors(0);
  }, [loadSupervisors]);

  const handleCreateSupervisor = async (e) => {
    e.preventDefault();
    setIsCreating(true);
    try {
      const res = await apiFetch('/admin/users', {
        method: 'POST',
        body: JSON.stringify({ ...form, role: 'supervisor' }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErr(data, t('admin_users.action_failed')));
      showToast(t('admin_users.created'), 'success');
      setForm({ full_name: '', email: '', password: '' });
      await loadSupervisors(0);
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setIsCreating(false);
    }
  };

  const openSupervisorProjects = async (sup) => {
    setViewedSupervisor(sup);
    setViewedProjects([]);
    setIsLoadingViewed(true);
    try {
      const res = await apiFetch(`/admin/supervisors/${sup.id}/projects`);
      const data = await res.json().catch(() => []);
      if (!res.ok) throw new Error(extractErr(data, t('admin_supervisors.load_failed')));
      setViewedProjects(Array.isArray(data) ? data : []);
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setIsLoadingViewed(false);
    }
  };

  const requestToggleStatus = (sup) => {
    setConfirmState({
      type: 'toggle_supervisor',
      sup,
      title: t('admin_users.confirm_title'),
      message: sup.is_active
        ? t('admin_users.confirm_disable', { name: sup.full_name })
        : t('admin_users.confirm_enable', { name: sup.full_name }),
    });
  };

  const executeSupervisorAssignment = async (projectId, targetSupId) => {
    setAssigningId(projectId);
    try {
      await assignProjectSupervisor(projectId, targetSupId);
      setSelectedMap((prev) => {
        const next = { ...prev };
        delete next[projectId];
        return next;
      });
      await Promise.all([loadSupervisors(offset), fetchProjects ? fetchProjects() : Promise.resolve()]);
      if (viewedSupervisor) {
        await openSupervisorProjects(viewedSupervisor);
      }
    } finally {
      setAssigningId(null);
    }
  };

  const handleSaveAssignmentClick = (project) => {
    const rawVal = selectedMap[project.id] !== undefined
      ? selectedMap[project.id]
      : (project.supervisor_id ? String(project.supervisor_id) : '');
    const nextSupId = rawVal === '' ? null : Number(rawVal);
    const currentSupId = project.supervisor_id || null;

    if (nextSupId === currentSupId) {
      showToast(t('admin_supervisors.no_changes'), 'info');
      return;
    }

    if (currentSupId) {
      const targetSup = activeSupervisors.find((s) => s.id === nextSupId);
      const fromName = project.supervisor_name || `#${currentSupId}`;
      setConfirmState({
        type: 'assign_project',
        project,
        nextSupId,
        title: t('admin_supervisors.confirm_title'),
        message: nextSupId === null
          ? t('admin_supervisors.confirm_remove_msg', { project: project.title, from: fromName })
          : t('admin_supervisors.confirm_reassign_msg', {
              project: project.title,
              from: fromName,
              to: targetSup?.full_name || `#${nextSupId}`,
            }),
      });
      return;
    }

    executeSupervisorAssignment(project.id, nextSupId);
  };

  const handleConfirmProceed = async () => {
    if (!confirmState) return;
    setIsConfirming(true);
    try {
      if (confirmState.type === 'toggle_supervisor') {
        const { sup } = confirmState;
        const res = await apiFetch(`/admin/users/${sup.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ is_active: !sup.is_active }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(extractErr(data, t('admin_users.action_failed')));
        showToast(sup.is_active ? t('admin_users.disabled_ok') : t('admin_users.enabled_ok'), 'success');
        await loadSupervisors(offset);
      } else if (confirmState.type === 'assign_project') {
        await executeSupervisorAssignment(confirmState.project.id, confirmState.nextSupId);
      }
      setConfirmState(null);
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setIsConfirming(false);
    }
  };

  const filteredDeskProjects = useMemo(() => {
    const qLower = deskSearch.trim().toLowerCase();
    return (rawProjects || []).filter((p) => {
      if (deskFilter === 'unassigned' && p.supervisor_id) return false;
      if (deskFilter === 'assigned' && !p.supervisor_id) return false;
      if (!qLower) return true;
      return (
        (p.title || '').toLowerCase().includes(qLower) ||
        (p.company_name || '').toLowerCase().includes(qLower) ||
        (p.supervisor_name || '').toLowerCase().includes(qLower)
      );
    });
  }, [rawProjects, deskFilter, deskSearch]);

  const unassignedCount = useMemo(
    () => (rawProjects || []).filter((p) => !p.supervisor_id).length,
    [rawProjects]
  );

  return (
    <div className="space-y-6 max-w-6xl mx-auto animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-4 border-b border-slate-200 dark:border-[#2499F2]/20">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 mb-1.5">
            <Link to="/dashboard" className="hover:text-[#2499F2] transition">
              {t('admin_sidebar.overview')}
            </Link>
            <ChevronRight className={`w-3.5 h-3.5 ${isRtl ? 'rotate-180' : ''}`} />
            <span className="text-slate-800 dark:text-slate-200 font-bold">
              {t('admin_sidebar.supervisors')}
            </span>
          </div>
          <h1 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white flex items-center gap-2.5">
            <ShieldCheck className="w-6 h-6 text-[#2499F2]" />
            <span>{t('admin_supervisors.title')}</span>
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            {t('admin_supervisors.desc')}
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            loadSupervisors(offset);
            if (fetchProjects) fetchProjects();
          }}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white dark:bg-[#101E42] border border-slate-300 dark:border-[#2499F2]/25 text-xs font-bold text-slate-800 dark:text-white cursor-pointer shrink-0"
        >
          <RefreshCw className={`w-3.5 h-3.5 text-[#2499F2] ${isLoading ? 'animate-spin' : ''}`} />
          <span>{t('admin_dashboard.refresh')}</span>
        </button>
      </div>

      {/* Create Supervisor Form */}
      <form
        onSubmit={handleCreateSupervisor}
        className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 p-5 rounded-2xl space-y-3 shadow-sm"
      >
        <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
          <UserPlus className="w-4 h-4 text-emerald-500" />
          <span>{t('admin_supervisors.create_title')}</span>
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <input
            className={inputClass}
            required
            minLength={2}
            maxLength={100}
            placeholder={t('admin_users.full_name')}
            aria-label={t('admin_users.full_name')}
            value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })}
          />
          <input
            className={inputClass}
            required
            type="email"
            dir="ltr"
            placeholder={t('admin_users.email')}
            aria-label={t('admin_users.email')}
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
          />
          <input
            className={inputClass}
            required
            type="password"
            dir="ltr"
            minLength={8}
            maxLength={128}
            placeholder={t('admin_users.password')}
            aria-label={t('admin_users.password')}
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
          />
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={isCreating}
            className="px-4 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white cursor-pointer disabled:opacity-50"
          >
            {t('admin_supervisors.create_btn')}
          </button>
        </div>
      </form>

      {/* Supervisors Directory & Workload */}
      <section className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 p-5 rounded-2xl space-y-4 shadow-sm">
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute top-2.5 start-3 pointer-events-none" />
            <input
              className={`${inputClass} ps-9`}
              placeholder={t('admin_supervisors.search_placeholder')}
              aria-label={t('admin_supervisors.search_placeholder')}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <select
            className={`${inputClass} sm:w-48`}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label={t('admin_users.status_filter')}
          >
            <option value="all">{t('admin_supervisors.status_all')}</option>
            <option value="active">{t('admin_supervisors.status_active')}</option>
            <option value="disabled">{t('admin_supervisors.status_disabled')}</option>
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs min-w-[680px]">
            <thead>
              <tr className="text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-white/10">
                <th className="py-2.5 px-2 text-start">{t('admin_users.full_name')}</th>
                <th className="py-2.5 px-2 text-start">{t('admin_users.email')}</th>
                <th className="py-2.5 px-2 text-center">{t('admin_users.status')}</th>
                <th className="py-2.5 px-2 text-center">{t('admin_supervisors.assigned_projects')}</th>
                <th className="py-2.5 px-2 text-center">{t('admin_supervisors.active_students')}</th>
                <th className="py-2.5 px-2 text-center">{t('admin_supervisors.pending_reports')}</th>
                <th className="py-2.5 px-2 text-end">{t('admin_users.actions')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/5">
              {supervisors.map((sup) => (
                <tr key={sup.id} className="hover:bg-slate-50/70 dark:hover:bg-[#152550]/40">
                  <td className="py-2.5 px-2 font-bold text-slate-900 dark:text-white">
                    {sup.full_name}
                  </td>
                  <td className="py-2.5 px-2 font-mono text-slate-600 dark:text-slate-300" dir="ltr">
                    {sup.email}
                  </td>
                  <td className="py-2.5 px-2 text-center">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        sup.is_active
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300'
                          : 'bg-rose-100 text-rose-800 dark:bg-rose-500/10 dark:text-rose-300'
                      }`}
                    >
                      {sup.is_active ? t('admin_users.active') : t('admin_users.disabled')}
                    </span>
                  </td>
                  <td className="py-2.5 px-2 text-center">
                    <div className="inline-flex items-center gap-1.5 font-mono">
                      <span className="font-bold text-slate-900 dark:text-white">{sup.assigned_projects_count}</span>
                      <span className="text-[10px] text-slate-500">
                        ({sup.approved_projects_count} {t('admin_supervisors.approved_projects')} / {sup.pending_projects_count} {t('admin_supervisors.pending_projects')})
                      </span>
                    </div>
                  </td>
                  <td className="py-2.5 px-2 text-center font-mono font-bold text-[#2499F2]">
                    {sup.active_students_count}
                  </td>
                  <td className="py-2.5 px-2 text-center font-mono font-bold text-amber-600 dark:text-amber-400">
                    {sup.pending_reports_count}
                  </td>
                  <td className="py-2.5 px-2">
                    <div className="flex justify-end gap-1.5 flex-wrap">
                      <button
                        type="button"
                        onClick={() => openSupervisorProjects(sup)}
                        className="px-2.5 py-1 rounded-lg bg-[#2499F2]/10 text-[#1875bb] dark:text-[#28C8C0] font-bold cursor-pointer inline-flex items-center gap-1"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>{t('admin_supervisors.view_projects')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => requestToggleStatus(sup)}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-[#152550] text-slate-700 dark:text-slate-200 font-bold cursor-pointer inline-flex items-center gap-1"
                      >
                        {sup.is_active ? <Ban className="w-3.5 h-3.5" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                        <span>{sup.is_active ? t('admin_supervisors.deactivate') : t('admin_supervisors.activate')}</span>
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {!isLoading && supervisors.length === 0 && (
            <p className="text-center text-xs text-slate-500 py-6">{t('admin_supervisors.empty')}</p>
          )}
        </div>

        <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
          <span>
            {t('admin_users.range', { from: total ? offset + 1 : 0, to: Math.min(offset + PAGE, total), total })}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => loadSupervisors(Math.max(0, offset - PAGE))}
              className="px-3 py-1 rounded-lg border border-slate-300 dark:border-white/10 disabled:opacity-40 cursor-pointer"
            >
              {t('admin_users.prev')}
            </button>
            <button
              type="button"
              disabled={offset + PAGE >= total}
              onClick={() => loadSupervisors(offset + PAGE)}
              className="px-3 py-1 rounded-lg border border-slate-300 dark:border-white/10 disabled:opacity-40 cursor-pointer"
            >
              {t('admin_users.next')}
            </button>
          </div>
        </div>
      </section>

      {/* Project Supervisor Assignment & Reassignment Desk */}
      <section className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 p-5 rounded-2xl space-y-4 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-slate-200 dark:border-white/10">
          <div>
            <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <FolderKanban className="w-4 h-4 text-[#28C8C0]" />
              <span>{t('admin_supervisors.desk_title')}</span>
              {unassignedCount > 0 && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-500 text-slate-950 font-mono">
                  {unassignedCount}
                </span>
              )}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              {t('admin_supervisors.desk_desc')}
            </p>
          </div>
        </div>

        <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
          <div className="relative flex-1 sm:max-w-sm">
            <Search className="w-4 h-4 text-slate-400 absolute top-2.5 start-3 pointer-events-none" />
            <input
              className={`${inputClass} ps-9`}
              placeholder={t('admin_supervisors.project_search')}
              aria-label={t('admin_supervisors.project_search')}
              value={deskSearch}
              onChange={(e) => setDeskSearch(e.target.value)}
            />
          </div>

          <div className="flex gap-1.5 flex-wrap">
            {[
              { id: 'all', label: t('admin_supervisors.filter_all') },
              { id: 'unassigned', label: t('admin_supervisors.filter_unassigned') },
              { id: 'assigned', label: t('admin_supervisors.filter_assigned') },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setDeskFilter(tab.id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                  deskFilter === tab.id
                    ? 'bg-[#2499F2] text-white shadow-sm'
                    : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs min-w-[700px]">
            <thead>
              <tr className="text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-white/10">
                <th className="py-2.5 px-2 text-start">{t('reports.project_label')}</th>
                <th className="py-2.5 px-2 text-start">{t('admin_users.status')}</th>
                <th className="py-2.5 px-2 text-start">{t('admin_supervisors.current_supervisor')}</th>
                <th className="py-2.5 px-2 text-end">{t('admin_users.actions')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/5">
              {filteredDeskProjects.map((proj) => {
                const selectVal =
                  selectedMap[proj.id] !== undefined
                    ? selectedMap[proj.id]
                    : (proj.supervisor_id ? String(proj.supervisor_id) : '');
                return (
                  <tr key={proj.id} className="hover:bg-slate-50/70 dark:hover:bg-[#152550]/40">
                    <td className="py-2.5 px-2">
                      <p className="font-bold text-slate-900 dark:text-white">{proj.title}</p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1 mt-0.5">
                        <Building2 className="w-3 h-3" />
                        <span>{proj.company_name || t('admin_dashboard.no_company')}</span>
                      </p>
                    </td>
                    <td className="py-2.5 px-2">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          proj.status === 'approved'
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300'
                            : proj.status === 'rejected'
                              ? 'bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300'
                              : 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                        }`}
                      >
                        {proj.status === 'approved'
                          ? t('admin_dashboard.status_approved')
                          : proj.status === 'rejected'
                            ? t('admin_dashboard.status_rejected')
                            : t('admin_dashboard.status_pending')}
                      </span>
                    </td>
                    <td className="py-2.5 px-2">
                      {proj.supervisor_id ? (
                        <span className="font-semibold text-slate-800 dark:text-slate-200">
                          {proj.supervisor_name || `#${proj.supervisor_id}`}
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
                          {t('admin_supervisors.unassigned_badge')}
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-2">
                      <div className="flex items-center justify-end gap-2">
                        <select
                          aria-label={`${t('admin_supervisors.current_supervisor')} ${proj.title}`}
                          value={selectVal}
                          onChange={(e) => setSelectedMap((prev) => ({ ...prev, [proj.id]: e.target.value }))}
                          className="bg-slate-50 dark:bg-[#0B152E] border border-slate-300 dark:border-white/15 rounded-lg px-2 py-1 text-xs text-slate-900 dark:text-white"
                        >
                          <option value="">{t('admin_supervisors.select_supervisor')}</option>
                          {activeSupervisors.map((sup) => (
                            <option key={sup.id} value={String(sup.id)}>
                              {sup.full_name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          disabled={assigningId === proj.id}
                          onClick={() => handleSaveAssignmentClick(proj)}
                          className="px-3 py-1 rounded-lg bg-[#101E42] dark:bg-[#2499F2] text-white font-bold text-xs cursor-pointer disabled:opacity-50 shrink-0"
                        >
                          {t('admin_supervisors.apply_assign')}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          {filteredDeskProjects.length === 0 && (
            <p className="text-center text-xs text-slate-500 py-6">{t('projects.no_results_title')}</p>
          )}
        </div>
      </section>

      {/* Supervisor Assigned Projects Drawer / Modal */}
      {viewedSupervisor && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/30 rounded-2xl w-full max-w-2xl p-5 space-y-4 shadow-2xl max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between gap-2 border-b border-slate-200 dark:border-white/10 pb-3">
              <div>
                <h3 className="text-sm font-black text-slate-900 dark:text-white">
                  {t('admin_supervisors.drawer_title', { name: viewedSupervisor.full_name })}
                </h3>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 font-mono" dir="ltr">
                  {viewedSupervisor.email}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setViewedSupervisor(null)}
                aria-label={t('common.cancel')}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-800 dark:hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {isLoadingViewed ? (
              <div className="py-8 flex justify-center">
                <RefreshCw className="w-5 h-5 animate-spin text-[#2499F2]" />
              </div>
            ) : viewedProjects.length === 0 ? (
              <p className="text-center text-xs text-slate-500 py-6">{t('admin_supervisors.drawer_empty')}</p>
            ) : (
              <div className="space-y-2.5">
                {viewedProjects.map((p) => (
                  <div
                    key={p.id}
                    className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0B152E] border border-slate-200 dark:border-white/10 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <p className="font-bold text-slate-900 dark:text-white">{p.title}</p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 flex items-center gap-3">
                        <span className="inline-flex items-center gap-1">
                          <Building2 className="w-3 h-3" />
                          {p.company_name || t('admin_dashboard.no_company')}
                        </span>
                        <span className="inline-flex items-center gap-1 font-mono">
                          <Users className="w-3 h-3" />
                          {p.accepted_students_count ?? 0}/{p.max_members ?? 4}
                        </span>
                        <span className="inline-flex items-center gap-1 font-mono">
                          <FileText className="w-3 h-3" />
                          {p.status}
                        </span>
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Safe Confirmation Dialog */}
      {confirmState && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-xs z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
          <div className="bg-white dark:bg-[#101E42] border border-amber-300 dark:border-amber-500/30 rounded-2xl w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-500/15 text-amber-500 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-sm font-black text-slate-900 dark:text-white">{confirmState.title}</h3>
                <p className="text-xs text-slate-600 dark:text-slate-300 mt-1 leading-relaxed">{confirmState.message}</p>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={isConfirming}
                onClick={() => setConfirmState(null)}
                className="px-3.5 py-1.5 rounded-xl text-xs font-bold border border-slate-300 dark:border-white/15 text-slate-700 dark:text-slate-200 cursor-pointer"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                disabled={isConfirming}
                onClick={handleConfirmProceed}
                className="px-4 py-1.5 rounded-xl text-xs font-bold bg-[#2499F2] hover:bg-[#1D7BC3] text-white cursor-pointer disabled:opacity-50"
              >
                {t('admin_supervisors.confirm_btn')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
