import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useAuth } from '../context/AuthContext';
import { useApp } from '../context/AppContext';
import MajorBadge from '../components/MajorBadge';
import DeleteProjectModal from '../components/DeleteProjectModal';
import {
  FileSpreadsheet,
  Printer,
  Download,
  Search,
  CheckCircle2,
  Clock,
  ChevronRight,
  ShieldCheck,
  Trash2,
  Eye,
  X,
  XCircle,
  Building2
} from 'lucide-react';

export default function ManageProjectsPage() {
  const { t } = useTranslation();
  const { currentUser } = useAuth();
  const { isRtl, rawProjects, showToast, approveProject, deleteProject } = useApp();

  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [assignmentFilter, setAssignmentFilter] = useState('all'); // 'all' | 'unassigned' | 'assigned'
  const [detailProject, setDetailProject] = useState(null);
  const [projectToDelete, setProjectToDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const canManageProject = (project) =>
    currentUser?.role === 'admin' ||
    (currentUser?.role === 'supervisor' && Boolean(project?.supervisor_id && project.supervisor_id === currentUser?.id));

  // المشاريع الحقيقية فقط (لا قائمة احتياطية مختلقة)، مع الحقول الفعلية القادمة من الـ API
  const toRow = (p) => ({ ...p, major: p.category || '', supervisor: p.supervisor_name || '' });
  const [projectsList, setProjectsList] = useState(() => (rawProjects || []).map(toRow));

  useEffect(() => {
    setProjectsList((rawProjects || []).map(toRow));
  }, [rawProjects]);

  const handleQuickApprove = async (id) => {
    try {
      if (approveProject) await approveProject(id, 'approved');
      setProjectsList((prev) =>
        prev.map((p) => (p.id === id ? { ...p, status: 'approved' } : p))
      );
      showToast(isRtl ? 'تم اعتماد المشروع وتحديث سجله الأكاديمي بنجاح!' : 'Project approved successfully!', 'success');
    } catch {
      // Error toast shown by AppContext
    }
  };

  const handleDeleteConfirm = async () => {
    if (!projectToDelete) return;
    setIsDeleting(true);
    try {
      await deleteProject(projectToDelete.id);
      setProjectsList((prev) => prev.filter((p) => p.id !== projectToDelete.id));
    } finally {
      setIsDeleting(false);
      setProjectToDelete(null);
    }
  };

  const handleExportCSV = () => {
    const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const header = ['id', 'title', 'category', 'supervisor', 'members', 'max_members', 'status'];
    const rows = filtered.map((p) => [p.id, p.title, p.major, p.supervisor, p.currentMembers, p.maxMembers, p.status]);
    const csv = '\uFEFF' + [header, ...rows].map((r) => r.map(cell).join(',')).join('\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'capstone-projects.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

  const filtered = projectsList.filter((p) => {
    const q = searchTerm.toLowerCase();
    const matchesSearch =
      !q ||
      p.title?.toLowerCase().includes(q) ||
      p.major?.toLowerCase().includes(q) ||
      p.company_name?.toLowerCase().includes(q) ||
      p.supervisor?.toLowerCase().includes(q);
    const matchesStatus = statusFilter === 'all' || p.status === statusFilter;
    const matchesAssignment =
      assignmentFilter === 'all' ||
      (assignmentFilter === 'unassigned' ? !p.supervisor_id : Boolean(p.supervisor_id));
    return matchesSearch && matchesStatus && matchesAssignment;
  });

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* مسار التنقل والترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-4 border-b border-slate-200 dark:border-[#2499F2]/20">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 mb-1.5">
            <Link to="/dashboard" className="hover:text-[#2499F2] transition">
              {t('sidebar.dashboard', 'الرئيسية')}
            </Link>
            <ChevronRight className={`w-3.5 h-3.5 ${isRtl ? 'rotate-180' : ''}`} />
            <span className="text-slate-800 dark:text-slate-200 font-bold">
              {isRtl ? 'إدارة وفهرسة المشاريع' : 'Manage Projects'}
            </span>
          </div>
          <h1 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white flex items-center gap-2.5">
            <FileSpreadsheet className="w-6 h-6 text-[#2499F2]" />
            <span>{isRtl ? 'إدارة وفهرسة جميع مشاريع التخرج بالكلية' : 'Faculty Capstone Projects Index & Registry'}</span>
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            {isRtl
              ? 'السجل الأكاديمي الشامل لجميع المشاريع المسجلة، حالة الاعتماد، وتوزيع الفرق الطلابية.'
              : 'Complete academic registry of all submitted capstones, approvals, and student distribution.'}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleExportCSV}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-100 dark:bg-[#101E42] hover:bg-slate-200 dark:hover:bg-[#152550] text-slate-800 dark:text-white font-bold text-xs border border-slate-200 dark:border-[#2499F2]/30 shadow-sm transition cursor-pointer active:scale-95"
          >
            <Download className="w-4 h-4 text-[#28C8C0]" />
            <span>{isRtl ? 'تصدير (CSV)' : 'Export CSV'}</span>
          </button>

          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-[#2499F2] to-[#28C8C0] text-[#101E42] font-black text-xs shadow-md shadow-[#2499F2]/20 transition cursor-pointer active:scale-95"
          >
            <Printer className="w-4 h-4" />
            <span>{isRtl ? 'طباعة الكشف' : 'Print'}</span>
          </button>
        </div>
      </div>

      {/* شريط البحث والفلترة */}
      <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 rounded-2xl p-3 shadow-sm flex flex-col sm:flex-row gap-3 items-center justify-between">
        <div className="relative w-full sm:w-80">
          <input
            type="text"
            placeholder={isRtl ? 'ابحث بعنوان المشروع أو التخصص...' : 'Search by title or major...'}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full bg-slate-50 dark:bg-[#0B152E] border border-slate-300 dark:border-white/10 rounded-xl px-3.5 py-2 text-xs text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:border-[#2499F2] ps-9"
          />
          <Search className="w-4 h-4 text-slate-400 absolute start-3 top-2.5 pointer-events-none" />
        </div>

        <div className="flex gap-1.5 w-full sm:w-auto overflow-x-auto pb-1 sm:pb-0">
          <button
            type="button"
            onClick={() => setStatusFilter('all')}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer shrink-0 ${
              statusFilter === 'all'
                ? 'bg-[#2499F2] text-white shadow-sm'
                : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
            }`}
          >
            {isRtl ? 'جميع الحالات' : 'All'} ({projectsList.length})
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('approved')}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer shrink-0 ${
              statusFilter === 'approved'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
            }`}
          >
            {isRtl ? 'معتمد أكاديمياً' : 'Approved'}
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('pending')}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer shrink-0 ${
              statusFilter === 'pending'
                ? 'bg-amber-500 text-slate-950 font-black shadow-sm'
                : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
            }`}
          >
            {isRtl ? 'بانتظار المراجعة' : 'Pending'}
          </button>

          <button
            type="button"
            onClick={() => setStatusFilter('rejected')}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer shrink-0 ${
              statusFilter === 'rejected'
                ? 'bg-rose-600 text-white shadow-sm'
                : 'bg-slate-100 dark:bg-[#0B152E] text-slate-600 dark:text-slate-300'
            }`}
          >
            {t('admin_dashboard.status_rejected')}
          </button>

          <select
            value={assignmentFilter}
            onChange={(e) => setAssignmentFilter(e.target.value)}
            aria-label={t('admin_supervisors.current_supervisor')}
            className="px-3 py-1.5 rounded-xl text-xs font-bold bg-slate-100 dark:bg-[#0B152E] text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-white/10"
          >
            <option value="all">{t('admin_supervisors.filter_all')}</option>
            <option value="unassigned">{t('admin_supervisors.filter_unassigned')}</option>
            <option value="assigned">{t('admin_supervisors.filter_assigned')}</option>
          </select>
        </div>
      </div>

      {/* جدول المشاريع الشامل */}
      <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/20 rounded-3xl overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-start text-xs min-w-[640px]">
            <thead className="bg-slate-50 dark:bg-[#0B152E] text-slate-700 dark:text-slate-300 border-b border-slate-200 dark:border-white/10 uppercase tracking-wider font-semibold">
              <tr>
                <th className="py-3.5 px-4 text-start">{isRtl ? 'عنوان المشروع' : 'Project Title'}</th>
                <th className="py-3.5 px-4 text-start">{isRtl ? 'التخصص الأكاديمي' : 'Major'}</th>
                <th className="py-3.5 px-4 text-start">{isRtl ? 'المشرف' : 'Supervisor'}</th>
                <th className="py-3.5 px-4 text-center">{isRtl ? 'الفريق' : 'Team'}</th>
                <th className="py-3.5 px-4 text-center">{isRtl ? 'حالة الاعتماد' : 'Status'}</th>
                <th className="py-3.5 px-4 text-end">{isRtl ? 'الإجراء الأكاديمي' : 'Action'}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/5">
              {filtered.map((project) => (
                <tr
                  key={project.id}
                  className="hover:bg-slate-50/80 dark:hover:bg-[#152550]/40 transition-colors"
                >
                  <td className="py-3.5 px-4 max-w-xs">
                    <div className="font-bold text-slate-900 dark:text-white truncate">{project.title}</div>
                    {project.company_name && (
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1 mt-0.5 truncate">
                        <Building2 className="w-3 h-3 shrink-0" />
                        <span className="truncate">{project.company_name}</span>
                      </div>
                    )}
                  </td>
                  <td className="py-3.5 px-4 text-slate-600 dark:text-slate-300">
                    {project.major ? <MajorBadge major={project.major} /> : '—'}
                  </td>
                  <td className="py-3.5 px-4 text-slate-700 dark:text-slate-200 font-semibold flex items-center gap-1.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-amber-500" />
                    <span>{project.supervisor || (isRtl ? 'لم يُسند بعد' : 'Not assigned yet')}</span>
                  </td>
                  <td className="py-3.5 px-4 text-center font-mono text-slate-500">
                    {project.currentMembers ?? 0} / {project.maxMembers || 4}
                  </td>
                  <td className="py-3.5 px-4 text-center">
                    <span
                      className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                        project.status === 'approved'
                          ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/25'
                          : project.status === 'rejected'
                            ? 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/25'
                            : 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/25'
                      }`}
                    >
                      {project.status === 'approved' ? (
                        <>
                          <CheckCircle2 className="w-3 h-3" />
                          <span>{t('admin_dashboard.status_approved')}</span>
                        </>
                      ) : project.status === 'rejected' ? (
                        <>
                          <XCircle className="w-3 h-3" />
                          <span>{t('admin_dashboard.status_rejected')}</span>
                        </>
                      ) : (
                        <>
                          <Clock className="w-3 h-3" />
                          <span>{t('admin_dashboard.status_pending')}</span>
                        </>
                      )}
                    </span>
                  </td>
                  <td className="py-3.5 px-4 text-end">
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setDetailProject(project)}
                        className="p-1.5 rounded-lg text-[#2499F2] hover:bg-[#2499F2]/10 transition-colors cursor-pointer"
                        title={t('admin_users.view_details')}
                        aria-label={t('admin_users.view_details')}
                      >
                        <Eye className="w-4 h-4" />
                      </button>
                      {project.status === 'pending' && canManageProject(project) ? (
                        <button
                          type="button"
                          onClick={() => handleQuickApprove(project.id)}
                          className="px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-[11px] shadow-sm transition cursor-pointer active:scale-95"
                        >
                          {isRtl ? 'اعتماد فوري' : 'Approve'}
                        </button>
                      ) : (
                        <Link
                          to="/reports"
                          className="text-xs text-[#2499F2] hover:underline font-semibold"
                        >
                          {isRtl ? 'عرض التقارير' : 'Reports'}
                        </Link>
                      )}
                      {canManageProject(project) && (
                        <button
                          type="button"
                          onClick={() => setProjectToDelete(project)}
                          className="p-1.5 rounded-lg text-rose-500 hover:text-white hover:bg-rose-600 dark:hover:bg-rose-600/80 transition-colors cursor-pointer"
                          title={t('delete_project.button', isRtl ? 'حذف المشروع' : 'Delete Project')}
                          aria-label={t('delete_project.button', isRtl ? 'حذف المشروع' : 'Delete Project')}
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* مودال تفاصيل المشروع */}
      {detailProject && (
        <div className="fixed inset-0 bg-black/70 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
          <div className="bg-white dark:bg-[#101E42] border border-slate-200 dark:border-[#2499F2]/30 rounded-2xl w-full max-w-lg p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 dark:border-white/10 pb-2.5">
              <h3 className="text-sm font-black text-slate-900 dark:text-white">{detailProject.title}</h3>
              <button type="button" onClick={() => setDetailProject(null)} aria-label={t('common.cancel')} className="p-1 text-slate-400 hover:text-slate-700 dark:hover:text-white cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed whitespace-pre-line">
              {detailProject.description || '—'}
            </p>
            <div className="grid grid-cols-2 gap-3 text-xs bg-slate-50 dark:bg-[#0B152E] p-3 rounded-xl">
              <div>
                <span className="text-[10px] text-slate-400 block">{t('reports.project_label')}</span>
                <span className="font-bold text-slate-900 dark:text-white">
                  {detailProject.status === 'approved'
                    ? t('admin_dashboard.status_approved')
                    : detailProject.status === 'rejected'
                      ? t('admin_dashboard.status_rejected')
                      : t('admin_dashboard.status_pending')}
                </span>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 block">{t('admin_supervisors.current_supervisor')}</span>
                <span className="font-bold text-slate-900 dark:text-white">{detailProject.supervisor || t('admin_supervisors.unassigned_badge')}</span>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 block">{t('company.capacity')}</span>
                <span className="font-mono font-bold text-slate-900 dark:text-white">{detailProject.currentMembers ?? 0} / {detailProject.maxMembers || 4}</span>
              </div>
              <div>
                <span className="text-[10px] text-slate-400 block">{t('admin_dashboard.kpi_companies')}</span>
                <span className="font-semibold text-slate-900 dark:text-white">{detailProject.company_name || t('admin_dashboard.no_company')}</span>
              </div>
            </div>
            {currentUser?.role === 'admin' && (
              <div className="flex justify-end">
                <Link
                  to="/admin/supervisors"
                  onClick={() => setDetailProject(null)}
                  className="px-3.5 py-1.5 rounded-xl bg-[#2499F2] text-white text-xs font-bold"
                >
                  {t('admin_dashboard.manage_supervisors')}
                </Link>
              </div>
            )}
          </div>
        </div>
      )}

      {/* مودال تأكيد الحذف النهائي */}
      <DeleteProjectModal
        isOpen={Boolean(projectToDelete)}
        project={projectToDelete}
        onClose={() => setProjectToDelete(null)}
        onConfirm={handleDeleteConfirm}
        isDeleting={isDeleting}
      />
    </div>
  );
}
