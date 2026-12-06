import { test, expect } from '@playwright/test';
import { openAs, settle, shotName, api, loginViaUI, dismissOnboarding, USERS, API } from './helpers.js';

test('admin manages accounts from the UI (I-47, I-35)', async ({ page, request }) => {
  await openAs(page, request, 'admin', '/dashboard', { lang: 'en' });
  await expect(page.getByText('Projects by Status & Assignment')).toBeVisible();

  const links = await page.locator('aside a[href]').evaluateAll((as) => as.map((a) => a.getAttribute('href')));
  expect(links).toEqual(expect.arrayContaining(['/supervisor/reviews', '/manage/projects', '/supervisor/reports', '/admin/users', '/admin/supervisors', '/manage/logs']));

  await page.getByRole('link', { name: 'Users & Accounts' }).first().click();
  await settle(page);
  const email = `qa_ui_admin_${Date.now()}@example.com`;
  await page.getByLabel('Full name').first().fill('QA UI Supervisor');
  await page.getByLabel('Email').first().fill(email);
  await page.getByLabel('Password (8+ characters)').fill('Strong#123');
  await page.getByRole('button', { name: 'Create account' }).click();
  await settle(page, 800);
  await page.getByLabel('Search by name or email').fill(email);
  await settle(page, 800);
  const row = page.locator('tr').filter({ hasText: email });
  await expect(row).toBeVisible();
  await page.screenshot({ path: shotName('admin_users_page') });

  // Open details modal and close
  await row.getByRole('button', { name: 'Details' }).click();
  const detailDlg = page.getByRole('dialog');
  await expect(detailDlg.getByText('Account Details')).toBeVisible();
  await detailDlg.getByRole('button', { name: 'Cancel' }).click();

  // Disable via in-app confirmation modal
  await row.getByRole('button', { name: 'Disable' }).click();
  const disableDlg = page.getByRole('dialog');
  await expect(disableDlg).toBeVisible();
  await disableDlg.getByRole('button', { name: 'Disable' }).click();
  await settle(page, 800);
  await expect(page.locator('tr').filter({ hasText: email }).getByText('Disabled')).toBeVisible();
  const users = (await api(request, 'admin', 'GET', `/admin/users?q=${encodeURIComponent(email)}`)).body;
  expect(users[0].is_active).toBe(false);

  // Delete via in-app confirmation modal
  await page.locator('tr').filter({ hasText: email }).getByRole('button', { name: 'Delete' }).click();
  const deleteDlg = page.getByRole('dialog');
  await expect(deleteDlg).toBeVisible();
  await deleteDlg.getByRole('button', { name: 'Delete' }).click();
  await settle(page, 800);
  expect((await api(request, 'admin', 'GET', `/admin/users?q=${encodeURIComponent(email)}`)).body).toEqual([]);
});

test('admin supervisor assignment, reassignment, removal, and role isolation workflow', async ({ page, request }) => {
  await loginViaUI(page, 'admin', { lang: 'en' });
  await dismissOnboarding(page);
  await settle(page, 600);
  expect(new URL(page.url()).pathname).toBe('/dashboard');

  await page.getByRole('link', { name: 'Supervisors & Assignment' }).first().click();
  await settle(page, 800);
  expect(new URL(page.url()).pathname).toBe('/admin/supervisors');

  const ts = Date.now();
  const supEmail = `qa_e2e_sup_${ts}@example.com`;
  await page.getByLabel('Full name').fill(`E2E Supervisor ${ts}`);
  await page.getByLabel('Email', { exact: true }).fill(supEmail);
  await page.getByLabel('Password (8+ characters)').fill('Strong#1234');
  await page.getByRole('button', { name: 'Create Supervisor' }).click();
  await settle(page, 800);

  await page.getByLabel('Search supervisors by name or email...').fill(supEmail);
  await settle(page, 600);
  const supRow = page.locator('tr').filter({ hasText: supEmail });
  await expect(supRow).toBeVisible();

  // Create an unassigned project via company API and test assign -> reassign -> remove in UI
  const projTitle = `E2E Assign Project ${ts}`;
  const createdProj = await api(request, 'company', 'POST', '/projects/', {
    title: projTitle,
    description: 'Admin UI supervisor assignment workflow',
    required_skills: 'React, FastAPI',
    max_members: 3,
  });
  expect(createdProj.status).toBe(201);
  const pid = createdProj.body.id;

  const supCreated = (await api(request, 'admin', 'GET', `/admin/supervisors?q=${encodeURIComponent(supEmail)}`)).body[0];
  const officialSup = (await api(request, 'admin', 'GET', `/admin/supervisors?q=${encodeURIComponent(USERS.supervisor)}`)).body[0];

  await page.reload();
  await settle(page, 800);
  await page.getByLabel('Search projects by title, company, or supervisor...').fill(projTitle);
  await settle(page, 500);

  const projRow = page.locator('tr').filter({ hasText: projTitle });
  await expect(projRow.locator('td').nth(2)).toContainText('Unassigned (Admin Managed)');

  // 1) Assign unassigned project to newly created supervisor
  await projRow.locator('select').selectOption(String(supCreated.id));
  await projRow.getByRole('button', { name: 'Save Assignment' }).click();
  await settle(page, 800);
  await expect(projRow.locator('td').nth(2)).toContainText(`E2E Supervisor ${ts}`);

  // 2) Reassign to existing official supervisor (triggers confirmation modal)
  await projRow.locator('select').selectOption(String(officialSup.id));
  await projRow.getByRole('button', { name: 'Save Assignment' }).click();
  const reassignModal = page.getByRole('dialog');
  await expect(reassignModal.getByText('Confirm Supervisor Change')).toBeVisible();
  await reassignModal.getByRole('button', { name: 'Confirm Change' }).click();
  await settle(page, 800);
  await expect(projRow.locator('td').nth(2)).toContainText(officialSup.full_name);

  // 3) Remove supervisor assignment via confirmation modal
  await projRow.locator('select').selectOption('');
  await projRow.getByRole('button', { name: 'Save Assignment' }).click();
  const removeModal = page.getByRole('dialog');
  await expect(removeModal.getByText('Confirm Supervisor Change')).toBeVisible();
  await removeModal.getByRole('button', { name: 'Confirm Change' }).click();
  await settle(page, 800);
  await expect(projRow.locator('td').nth(2)).toContainText('Unassigned (Admin Managed)');
  await page.screenshot({ path: shotName('admin_supervisors_page') });

  // Audit logs page records these real actions
  await page.getByRole('link', { name: 'Activity Audit Log' }).first().click();
  await settle(page, 800);
  await expect(page.getByText('supervisor_assigned').first()).toBeVisible();

  // Cleanup test project and supervisor
  await api(request, 'admin', 'DELETE', `/projects/${pid}`);
  await api(request, 'admin', 'DELETE', `/admin/users/${supCreated.id}`);
});

test('non-admins and localStorage role tampering cannot open admin pages', async ({ page, request }) => {
  await openAs(page, request, 'supervisor', '/admin/users', { lang: 'en' });
  expect(new URL(page.url()).pathname).not.toBe('/admin/users');

  await openAs(page, request, 'supervisor', '/admin/supervisors', { lang: 'en' });
  expect(new URL(page.url()).pathname).not.toBe('/admin/supervisors');

  // Tamper client localStorage app_user_role while authenticated as student -> ProtectedRoute verifies /me on server and blocks
  await openAs(page, request, 'student', '/dashboard', { lang: 'en' });
  await page.evaluate(() => {
    const raw = JSON.parse(localStorage.getItem('app_user_role') || '{}');
    raw.role = 'admin';
    raw.rawRole = 'admin';
    localStorage.setItem('app_user_role', JSON.stringify(raw));
  });
  await page.goto('/admin/supervisors');
  await settle(page, 900);
  expect(new URL(page.url()).pathname).not.toBe('/admin/supervisors');
});

test('admin manage pages reflect real rejected projects, disabled companies, and assigned vs available students', async ({ page, request }) => {
  const ts = Date.now();
  const disCompEmail = `qa_dis_comp_${ts}@example.com`;
  const assignedStuEmail = `qa_stu_assigned_${ts}@example.com`;
  const freeStuEmail = `qa_stu_free_${ts}@example.com`;
  const rejTitle = `QA Rejected Proj ${ts}`;
  const appProjTitle = `QA Assigned Proj ${ts}`;

  const createdProjIds = [];
  const createdUserIds = [];

  try {
    // Register a disabled company and two students (one assigned, one available)
    const disCompRes = await api(request, null, 'POST', '/users/', {
      full_name: `Disabled Corp ${ts}`,
      email: disCompEmail,
      password: 'Strong#1234',
      role: 'partner',
    });
    expect(disCompRes.status).toBe(201);
    createdUserIds.push(disCompRes.body.id);

    const disableRes = await api(request, 'admin', 'PATCH', `/admin/users/${disCompRes.body.id}`, { is_active: false });
    expect(disableRes.status).toBe(200);

    const stuAssignedRes = await api(request, null, 'POST', '/users/', {
      full_name: `Assigned Student ${ts}`,
      email: assignedStuEmail,
      password: 'Strong#1234',
      role: 'student',
    });
    expect(stuAssignedRes.status).toBe(201);
    createdUserIds.push(stuAssignedRes.body.id);

    const stuFreeRes = await api(request, null, 'POST', '/users/', {
      full_name: `Free Student ${ts}`,
      email: freeStuEmail,
      password: 'Strong#1234',
      role: 'student',
    });
    expect(stuFreeRes.status).toBe(201);
    createdUserIds.push(stuFreeRes.body.id);

    // Create and reject a project
    const rejCreate = await api(request, 'company', 'POST', '/projects/', {
      title: rejTitle,
      description: 'Project to verify rejected badge in ManageProjectsPage',
      required_skills: 'Python',
      max_members: 2,
    });
    expect(rejCreate.status).toBe(201);
    createdProjIds.push(rejCreate.body.id);
    const rejStatus = await api(request, 'admin', 'PUT', `/projects/${rejCreate.body.id}/status`, {
      status: 'rejected',
      feedback: 'Does not meet scope',
    });
    expect(rejStatus.status).toBe(200);

    // Create and approve an active project, then have assignedStu join & be academically approved
    const appProjCreate = await api(request, 'company', 'POST', '/projects/', {
      title: appProjTitle,
      description: 'Project to verify ManageStudentsPage real projectTitle and isFree',
      required_skills: 'React, FastAPI',
      max_members: 3,
    });
    expect(appProjCreate.status).toBe(201);
    createdProjIds.push(appProjCreate.body.id);
    const approveRes = await api(request, 'admin', 'PUT', `/projects/${appProjCreate.body.id}/status`, {
      status: 'approved',
      seats: 3,
    });
    expect(approveRes.status).toBe(200);

    const loginStuRes = await request.post(`${API}/login`, {
      form: { username: assignedStuEmail, password: 'Strong#1234' },
    });
    expect(loginStuRes.ok()).toBe(true);
    const stuToken = (await loginStuRes.json()).access_token;

    const applyRes = await request.post(`${API}/applications/`, {
      headers: { Authorization: `Bearer ${stuToken}` },
      data: { project_id: appProjCreate.body.id, message: 'Joining for QA' },
    });
    expect(applyRes.status()).toBe(201);
    const appId = (await applyRes.json()).id;

    const acceptApp = await api(request, 'admin', 'PUT', `/applications/${appId}/status`, {
      status: 'academically_approved',
    });
    expect(acceptApp.status).toBe(200);

    await openAs(page, request, 'admin', '/manage/projects', { lang: 'en' });
    await page.getByRole('button', { name: 'Rejected' }).click();
    const rejRow = page.locator('tr').filter({ hasText: rejTitle });
    await expect(rejRow).toBeVisible();
    await expect(rejRow.locator('td').nth(4)).toHaveText('Rejected');

    await page.goto('/manage/companies');
    await settle(page, 800);
    const disRow = page.locator('tr').filter({ hasText: `Disabled Corp ${ts}` });
    await expect(disRow).toBeVisible();
    await expect(disRow.locator('td').nth(5)).toHaveText('Disabled');
    await expect(page.getByText(/\d+\s+Disabled/)).toBeVisible();

    await page.goto('/manage/students');
    await settle(page, 900);
    const assignedRow = page.locator('tr').filter({ hasText: `Assigned Student ${ts}` });
    await expect(assignedRow).toBeVisible();
    await expect(assignedRow.locator('td').nth(3)).toContainText(appProjTitle);
    await expect(assignedRow.locator('td').nth(4)).toHaveText('Assigned');

    await page.getByRole('button', { name: 'Looking for Team' }).click();
    await expect(page.locator('tr').filter({ hasText: `Free Student ${ts}` })).toBeVisible();
    await expect(page.locator('tr').filter({ hasText: `Assigned Student ${ts}` })).toHaveCount(0);
    await expect(page.locator('tr').filter({ hasText: `Free Student ${ts}` }).locator('td').nth(4)).toHaveText('Available');
  } finally {
    for (const pid of createdProjIds) {
      await api(request, 'admin', 'DELETE', `/projects/${pid}`).catch(() => {});
    }
    for (const uid of createdUserIds) {
      await api(request, 'admin', 'DELETE', `/admin/users/${uid}`).catch(() => {});
    }
  }
});
