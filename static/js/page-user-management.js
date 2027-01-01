/* page-user-management.js: the accounts with one role each (user_management.html), while the access
   roles are switched off. The list is loaded whole, and narrowed and sorted here. */
'use strict';

let allUsers = [];
let selectedUsername = null;
const bulkSelected = new Set();

const IS_AR = document.documentElement.lang === 'ar';

const T = {
  // ── The list ──
  loading:          IS_AR ? 'جارٍ تحميل المستخدمين…'          : 'Loading users…',
  failedLoadUsers:  IS_AR ? 'تعذّر تحميل المستخدمين'          : 'Failed to load users',
  nUsers:        (n) => IS_AR ? `المستخدمون: ${n}`            : `Users: ${n}`,
  networkError:     IS_AR ? 'خطأ في الاتصال'                  : 'Network error',
  noUsersFound:     IS_AR ? 'لم يُعثر على مستخدمين'           : 'No users found',
  nSelected:     (n) => IS_AR ? `المحدد: ${n}`                : `${n} selected`,

  // ── A row ──
  roles: {
    SUPER_ADMIN:              IS_AR ? 'مدير النظام'           : 'Super Admin',
    GENERAL_ACADEMIC_ADVISOR: IS_AR ? 'مرشد أكاديمي عام'      : 'General Advisor',
    ADVISOR:                  IS_AR ? 'مرشد أكاديمي'          : 'Advisor',
    EXAM_COMMITTEE:           IS_AR ? 'لجنة الاختبارات'       : 'Exam Committee',
    STUDENT:                  IS_AR ? 'طالب'                   : 'Student',
  },
  active:           IS_AR ? 'نشط'                              : 'Active',
  disabled:         IS_AR ? 'معطّل'                            : 'Disabled',
  clickToDisable:   IS_AR ? 'انقر للتعطيل'                    : 'Click to disable',
  clickToEnable:    IS_AR ? 'انقر للتفعيل'                    : 'Click to enable',
  never:            IS_AR ? 'أبدًا'                            : 'Never',
  justNow:          IS_AR ? 'الآن'                             : 'Just now',
  selectUser:       IS_AR ? 'تحديد المستخدم'                 : 'Select user',
  edit:             IS_AR ? 'تعديل'                            : 'Edit',
  resetPassword:    IS_AR ? 'إعادة تعيين كلمة المرور'         : 'Reset password',
  deleteUser:       IS_AR ? 'حذف المستخدم'                    : 'Delete user',

  // ── A new user ──
  usernamePasswordReq: IS_AR ? 'اسم المستخدم وكلمة المرور مطلوبان' : 'Username and password are required',
  userCreated:      IS_AR ? 'تم إنشاء المستخدم'               : 'User created',
  failedCreateUser: IS_AR ? 'تعذّر إنشاء المستخدم'            : 'Failed to create user',
  pwGenCopied:      IS_AR ? 'تم إنشاء كلمة المرور ونسخها'     : 'Password generated and copied',
  pwGenManual:      IS_AR ? 'تم إنشاء كلمة المرور. انسخها يدويًا.' : 'Password generated. Copy it by hand.',

  // ── The role of one ──
  roleUpdated:      IS_AR ? 'تم تحديث الدور'                  : 'Role updated',
  failedUpdateRole: IS_AR ? 'تعذّر تحديث الدور'               : 'Failed to update role',

  // ── A password ──
  resetPwBody:   (u) => IS_AR ? `<p>أدخل كلمة مرور جديدة للمستخدم <strong>${u}</strong>.</p>` : `<p>Enter a new password for <strong>${u}</strong>.</p>`,
  newPassword:      IS_AR ? 'كلمة المرور الجديدة'              : 'New password',
  setPassword:      IS_AR ? 'تعيين كلمة المرور'               : 'Set password',
  confirmResetTitle:IS_AR ? 'تأكيد إعادة تعيين كلمة المرور'   : 'Confirm password reset',
  confirmResetBody:(u) => IS_AR ? `<p>تعيين كلمة مرور جديدة للمستخدم <strong>${u}</strong>؟</p>` : `<p>Set a new password for <strong>${u}</strong>?</p>`,
  confirmReset:     IS_AR ? 'تأكيد إعادة التعيين'              : 'Confirm reset',
  passwordReset:    IS_AR ? 'تم إعادة تعيين كلمة المرور'      : 'Password reset',
  failedResetPw:    IS_AR ? 'تعذّر إعادة تعيين كلمة المرور'   : 'Failed to reset password',

  // ── On and off ──
  enableTitle:      IS_AR ? 'تفعيل حساب المستخدم؟'            : 'Enable user account?',
  disableTitle:     IS_AR ? 'تعطيل حساب المستخدم؟'            : 'Disable user account?',
  restoreAccess: (u) => IS_AR ? `<p>استعادة صلاحية الدخول للمستخدم <strong>${u}</strong>.</p>` : `<p>Restore login access for <strong>${u}</strong>.</p>`,
  preventLogin:  (u) => IS_AR ? `<p>سيتم منع <strong>${u}</strong> من تسجيل الدخول.</p><p>يمكنك إعادة التفعيل في أي وقت.</p>` : `<p>This will prevent <strong>${u}</strong> from logging in.</p><p>You can re-enable at any time.</p>`,
  enableAccount:    IS_AR ? 'تفعيل الحساب'                     : 'Enable account',
  disableAccount:   IS_AR ? 'تعطيل الحساب'                     : 'Disable account',
  userEnabled:      IS_AR ? 'تم تفعيل المستخدم'                : 'User enabled',
  userDisabled:     IS_AR ? 'تم تعطيل المستخدم'                : 'User disabled',
  failedEnable:     IS_AR ? 'تعذّر تفعيل المستخدم'             : 'Failed to enable user',
  failedDisable:    IS_AR ? 'تعذّر تعطيل المستخدم'             : 'Failed to disable user',

  // ── Several at once ──
  bulkDisableTitle: IS_AR ? 'تعطيل المستخدمين المحددين؟'      : 'Disable the selected users?',
  bulkDisableBody:(list)=> IS_AR ? `<p>سيتم تعطيل: <strong>${list}</strong></p>` : `<p>This will disable: <strong>${list}</strong></p>`,
  disableAll:       IS_AR ? 'تعطيل الكل'                       : 'Disable all',
  bulkEnableTitle:  IS_AR ? 'تفعيل المستخدمين المحددين؟'      : 'Enable the selected users?',
  bulkEnableBody:(list)=> IS_AR ? `<p>سيتم تفعيل: <strong>${list}</strong></p>` : `<p>This will enable: <strong>${list}</strong></p>`,
  enableAll:        IS_AR ? 'تفعيل الكل'                       : 'Enable all',
  bulkDone:    (ok, not) => IS_AR ? `تم: ${ok}${not ? `، لم يتم: ${not}` : ''}` : `Done: ${ok}${not ? `, failed: ${not}` : ''}`,

  // ── Deleting ──
  deleteAccountTitle: IS_AR ? 'حذف حساب المستخدم؟'            : 'Delete user account?',
  deleteAccountBody:(u) => IS_AR ? `<p>سيتم حذف <strong>${u}</strong> نهائيًا.</p><p>لا يمكن التراجع عن هذا الإجراء.</p>` : `<p>This will permanently delete <strong>${u}</strong>.</p><p>This cannot be undone.</p>`,
  userDeleted:      IS_AR ? 'تم حذف المستخدم'                  : 'User deleted',
  failedDeleteUser: IS_AR ? 'تعذّر حذف المستخدم'               : 'Failed to delete user',

  // ── The file ──
  noUsersExport:    IS_AR ? 'لا يوجد مستخدمون للتصدير'         : 'No users to export',
  csvExported:      IS_AR ? 'تم تصدير ملف CSV'                 : 'CSV exported',
};

/* ── What the server is asked ─────────────────────────────── */
function apiError(res, data, fallback) {
  const msg = data?.error || data?.message || data?.detail || '';
  const status = res?.status || 0;
  return msg ? `${msg} [HTTP ${status}]` : `${fallback} [HTTP ${status}]`;
}

async function apiPost(url, payload) {
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: csrfHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    return { res, data };
  } catch (err) {
    notify.error(T.networkError, err.message || String(err));
    /* A failed answer of our own, so that whoever asked can still read res.ok. */
    return { res: { ok: false, status: 0 }, data: { error: err.message || String(err) } };
  }
}

/* ── The list ─────────────────────────────────────────────── */
const table = q('umTable');
const rowsNow = () => [...table.querySelectorAll('tbody tr[data-username]')];

/* In place of the rows: why there are none. Without words the rows are back. */
function sayInstead(words) {
  q('umEmpty').hidden = !words;
  q('umEmpty').querySelector('.empty-title').textContent = words;
  table.closest('.table-wrap').hidden = Boolean(words);
}

async function loadUsers() {
  if (!allUsers.length) sayInstead(T.loading);
  try {
    const res = await fetch('/ops/users/list/');
    const data = await res.json();
    if (!res.ok) throw new Error(apiError(res, data, T.failedLoadUsers));
    allUsers = Array.isArray(data.items) ? data.items : [];
    updateStats();
    filterTable();
    return true;
  } catch (err) {
    notify.error(T.failedLoadUsers, err.message);
    if (!allUsers.length) sayInstead(T.failedLoadUsers);
    return false;
  }
}

function updateStats() {
  const having = role => allUsers.filter(u => u.role === role).length;
  q('statTotal').textContent = allUsers.length;
  q('statSuper').textContent = having('SUPER_ADMIN');
  q('statGen').textContent = having('GENERAL_ACADEMIC_ADVISOR');
  q('statAdv').textContent = having('ADVISOR');
  q('statExamCommittee').textContent = having('EXAM_COMMITTEE');
  q('statDisabled').textContent = allUsers.filter(u => !u.is_active).length;
}

function filterTable() {
  const search = q('umSearch').value.trim().toLowerCase();
  const role = q('umRoleFilter').value;
  const status = q('umStatusFilter').value;
  renderTable(allUsers.filter(u => {
    if (search && !u.username.toLowerCase().includes(search) &&
        !(u.advisor_id || '').toLowerCase().includes(search) &&
        !(u.departments || []).join(',').toLowerCase().includes(search)) return false;
    if (role && u.role !== role) return false;
    if (status === 'active' && !u.is_active) return false;
    if (status === 'disabled' && u.is_active) return false;
    return true;
  }));
}

function rowOf(u) {
  const committee = u.role === 'EXAM_COMMITTEE';
  const departments = committee ? [] : (u.departments || []);
  const act = (action, sign, name) => safeHtml`<button type="button" class="btn-circle" data-user-action="${action}" title="${name}" aria-label="${name}">${uiIcon(sign, 16)}</button>`;
  return safeHtml`<tr role="row" data-username="${u.username}">
    <td role="cell" class="pick" data-user-action="bulk"><label><input type="checkbox" class="um-check" autocomplete="off" aria-label="${T.selectUser} ${u.username}"></label></td>
    <th role="rowheader" scope="row" class="um-name"><bdi>${u.username}</bdi></th>
    <td role="cell" class="um-role">${T.roles[u.role] || '—'}</td>
    <td role="cell"><bdi>${(!committee && u.advisor_id) || '—'}</bdi></td>
    <td role="cell"><bdi dir="ltr">${departments.join(', ') || '—'}</bdi></td>
    <td role="cell" class="um-state"><button type="button" class="btn btn-sm btn-ghost" data-user-action="toggle-active" data-enable="${!u.is_active}" title="${u.is_active ? T.clickToDisable : T.clickToEnable}"><span class="pill-status${u.is_active ? ' pill-g' : ''}">${u.is_active ? T.active : T.disabled}</span></button></td>
    <td role="cell" class="um-when">${u.last_login ? saidWhen(u.last_login) : T.never}</td>
    <td role="cell" class="um-when">${u.date_joined ? saidWhen(u.date_joined) : '—'}</td>
    <td role="cell" class="um-acts">${act('edit', 'edit', T.edit)}${act('reset-password', 'key', T.resetPassword)}${act('delete', 'trash', T.deleteUser)}</td>
  </tr>`;
}

function renderTable(users) {
  table.tBodies[0].innerHTML = String(safeHtml`${users.map(rowOf)}`);
  clearTableSort(table); // they stand in the order of the server again
  rowsNow().forEach(row => { row.querySelector('.um-check').checked = bulkSelected.has(row.dataset.username); });
  markSelected();
  sayInstead(users.length ? '' : T.noUsersFound);
  updateBulkBar();
}

/* Within a day how long ago, within a week how many days, then the day itself. */
function saidWhen(iso) {
  const then = new Date(iso);
  const now = new Date();
  const hours = Math.floor((now - then) / 3600000);
  const ago = new Intl.RelativeTimeFormat(IS_AR ? 'ar-u-nu-latn' : 'en', { style: IS_AR ? 'long' : 'short' });
  if (hours < 1) return T.justNow;
  if (hours < 24) return ago.format(-hours, 'hour');
  if (hours < 168) return ago.format(-Math.floor(hours / 24), 'day');
  const year = then.getFullYear() === now.getFullYear() ? undefined : 'numeric';
  return then.toLocaleDateString(IS_AR ? 'ar-u-ca-gregory-nu-latn' : 'en-GB', { day: 'numeric', month: 'short', year });
}

/* Usernames are data, never JavaScript source: one listener for all rows, which also holds after the
   table is narrowed, sorted or loaded again. */
table.addEventListener('click', event => {
  const row = event.target.closest('tbody tr[data-username]');
  if (!row) return;
  const { username } = row.dataset;
  const action = event.target.closest('[data-user-action]');
  if (!action) {
    if (selectedUsername === username) deselectUser(); else selectUser(username);
  } else if (action.dataset.userAction === 'edit') selectUser(username);
  else if (action.dataset.userAction === 'reset-password') resetPasswordFor(username);
  else if (action.dataset.userAction === 'delete') deleteUserFor(username);
  else if (action.dataset.userAction === 'toggle-active') toggleActive(username, action.dataset.enable === 'true');
});
table.addEventListener('change', event => {
  if (event.target === q('umCheckAll')) { toggleAllChecks(event.target.checked); return; }
  if (!event.target.matches('tbody .um-check')) return;
  const { username } = event.target.closest('tr').dataset;
  if (event.target.checked) bulkSelected.add(username); else bulkSelected.delete(username);
  updateBulkBar();
});

/* ── One user, beside the list ────────────────────────────── */
function markSelected() {
  rowsNow().forEach(row => row.classList.toggle('selected', row.dataset.username === selectedUsername));
}

function selectUser(username) {
  const user = allUsers.find(u => u.username === username);
  if (!user) return;
  selectedUsername = username;
  q('editingLabel').textContent = username;
  q('eRole').value = user.role;
  q('eAdvisorId').value = user.advisor_id || '';
  q('eAdvisorId').disabled = Boolean(user.advisor_id); // the portal's to say: the server keeps it
  q('eDepartments').value = (user.departments || []).join(', ');
  updateScopeFields('e');
  q('editPanel').hidden = false;
  markSelected();
  q('editPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function deselectUser() {
  const row = rowsNow().find(one => one.dataset.username === selectedUsername);
  const inside = q('editPanel').contains(document.activeElement);
  selectedUsername = null;
  q('editPanel').hidden = true;
  markSelected();
  if (inside) row?.querySelector('[data-user-action="edit"]').focus();
}

/* An advisor has a number, a general advisor has departments, the others neither. */
function updateScopeFields(side) {
  const role = q(`${side}Role`).value;
  q(`${side}AdvisorWrap`).hidden = role !== 'ADVISOR';
  q(`${side}DeptWrap`).hidden = role !== 'GENERAL_ACADEMIC_ADVISOR';
}

/* The role as the form has it: the exam committee has neither number nor departments. */
function roleOf(side) {
  const role = q(`${side}Role`).value;
  const field = id => (role === 'EXAM_COMMITTEE' ? '' : q(`${side}${id}`).value.trim());
  return { role, advisor_id: field('AdvisorId'), departments: field('Departments') };
}

async function updateRole() {
  const username = selectedUsername;
  const { res, data } = await apiPost('/ops/users/update-role/', { username, ...roleOf('e') });
  if (res.ok) {
    notify.success(T.roleUpdated, username);
    loadUsers();
  } else {
    notify.error(apiError(res, data, T.failedUpdateRole));
  }
}

/* ── A new user ───────────────────────────────────────────── */
function toggleCreatePanel() {
  const open = q('createPanel').hidden;
  q('createPanel').hidden = !open;
  q('umNew').setAttribute('aria-expanded', String(open));
  if (open) q('cUsername').focus();
}

async function createUser() {
  const username = q('cUsername').value.trim();
  const password = q('cPassword').value.trim();
  if (!username || !password) { notify.warning(T.usernamePasswordReq); return; }

  const { res, data } = await apiPost('/ops/users/create/', { username, password, ...roleOf('c') });
  if (res.ok) {
    notify.success(T.userCreated, username);
    ['cUsername', 'cPassword', 'cAdvisorId', 'cDepartments'].forEach(id => { q(id).value = ''; });
    loadUsers();
  } else {
    notify.error(apiError(res, data, T.failedCreateUser));
  }
}

function generatePassword() {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789!@#$%&*';
  const arr = new Uint8Array(16);
  crypto.getRandomValues(arr);
  const pw = Array.from(arr).map(b => chars[b % chars.length]).join('');
  q('cPassword').value = pw;
  navigator.clipboard.writeText(pw).then(() => {
    notify.info(T.pwGenCopied);
  }).catch(() => {
    notify.info(T.pwGenManual);
  });
}

/* ── A password, on and off, deleting: each is asked first ── */
async function resetPasswordFor(username) {
  const newPassword = await dlg.prompt({
    title: T.resetPassword,
    body: T.resetPwBody(esc(username)),
    label: T.newPassword,
    kind: 'warning',
    confirmText: T.setPassword,
  });
  if (!newPassword) return;

  const ok = await dlg.confirm({
    title: T.confirmResetTitle,
    body: T.confirmResetBody(esc(username)),
    typed: 'RESET',
    confirmText: T.confirmReset,
    kind: 'warning',
  });
  if (!ok) return;

  const { res, data } = await apiPost('/ops/users/set-password/', { username, new_password: newPassword });
  if (res.ok) notify.success(T.passwordReset, username);
  else notify.error(apiError(res, data, T.failedResetPw));
}

async function toggleActive(username, enable) {
  const ok = await dlg.confirm({
    title: enable ? T.enableTitle : T.disableTitle,
    body: enable ? T.restoreAccess(esc(username)) : T.preventLogin(esc(username)),
    typed: enable ? undefined : 'DISABLE',
    confirmText: enable ? T.enableAccount : T.disableAccount,
    kind: enable ? 'info' : 'warning',
  });
  if (!ok) return;

  const { res, data } = await apiPost('/ops/users/set-active/', { username, is_active: enable });
  if (res.ok) {
    notify.success(enable ? T.userEnabled : T.userDisabled, username);
    loadUsers();
  } else {
    notify.error(apiError(res, data, enable ? T.failedEnable : T.failedDisable));
  }
}

async function deleteUserFor(username) {
  const ok = await dlg.confirm({
    title: T.deleteAccountTitle,
    body: T.deleteAccountBody(esc(username)),
    typed: username,
    confirmText: T.deleteUser,
    kind: 'danger',
  });
  if (!ok) return;

  const { res, data } = await apiPost('/ops/users/delete/', { username });
  if (res.ok) {
    notify.success(T.userDeleted, username);
    if (selectedUsername === username) deselectUser();
    loadUsers();
  } else {
    notify.error(apiError(res, data, T.failedDeleteUser));
  }
}

/* ── Several at once: who is ticked stays ticked while the list is narrowed ── */
function toggleAllChecks(checked) {
  rowsNow().forEach(row => {
    row.querySelector('.um-check').checked = checked;
    if (checked) bulkSelected.add(row.dataset.username); else bulkSelected.delete(row.dataset.username);
  });
  updateBulkBar();
}

function clearBulk() {
  bulkSelected.clear();
  rowsNow().forEach(row => { row.querySelector('.um-check').checked = false; });
  updateBulkBar();
}

function updateBulkBar() {
  const n = bulkSelected.size;
  const ticks = rowsNow().map(row => row.querySelector('.um-check').checked);
  const all = ticks.length > 0 && ticks.every(Boolean);
  q('bulkCount').textContent = T.nSelected(n);
  q('bulkBar').hidden = n === 0;
  q('umCheckAll').checked = all;
  q('umCheckAll').indeterminate = !all && n > 0;
}

async function setBulkActive(enable) {
  if (!bulkSelected.size) return;
  const names = Array.from(bulkSelected);
  const list = esc(names.join(', '));
  const ok = await dlg.confirm({
    title: enable ? T.bulkEnableTitle : T.bulkDisableTitle,
    body: enable ? T.bulkEnableBody(list) : T.bulkDisableBody(list),
    typed: enable ? undefined : 'DISABLE',
    confirmText: enable ? T.enableAll : T.disableAll,
    kind: enable ? 'info' : 'warning',
  });
  if (!ok) return;

  let done = 0;
  for (const username of names) {
    const { res } = await apiPost('/ops/users/set-active/', { username, is_active: enable });
    if (res.ok) done++;
  }
  const failed = names.length - done;
  (failed ? notify.warning : notify.success)(T.bulkDone(done, failed));
  clearBulk();
  loadUsers();
}

/* ── The file ─────────────────────────────────────────────── */
function exportCSV() {
  if (!allUsers.length) { notify.warning(T.noUsersExport); return; }
  const header = 'username,role,advisor_id,departments,is_active,last_login,date_joined';
  const rows = allUsers.map(u =>
    [u.username, u.role, u.advisor_id || '', (u.departments || []).join(';'), u.is_active, u.last_login || '', u.date_joined || ''].join(',')
  );
  const csv = '\ufeff' + header + '\n' + rows.join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `users_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  notify.success(T.csvExported, T.nUsers(allUsers.length));
}

/* ── What is pressed ──────────────────────────────────────── */
const onPress = (id, act) => q(id).addEventListener('click', () => act());
const onSend = (id, act) => q(id).addEventListener('submit', event => { event.preventDefault(); act(); });
onPress('umNew', toggleCreatePanel);
onPress('umExport', exportCSV);
onPress('umRefresh', async () => { if (await loadUsers()) notify.success(T.nUsers(allUsers.length)); });
onPress('cGenerate', generatePassword);
onPress('eClose', deselectUser);
onPress('eReset', () => resetPasswordFor(selectedUsername));
onPress('eDelete', () => deleteUserFor(selectedUsername));
onPress('bulkDisable', () => setBulkActive(false));
onPress('bulkEnable', () => setBulkActive(true));
onPress('bulkCancel', clearBulk);
onSend('createPanel', createUser);
onSend('editForm', updateRole);
q('cRole').addEventListener('change', () => updateScopeFields('c'));
q('eRole').addEventListener('change', () => updateScopeFields('e'));
q('umSearch').addEventListener('input', debounce(filterTable, 250));
q('umRoleFilter').addEventListener('change', filterTable);
q('umStatusFilter').addEventListener('change', filterTable);

updateScopeFields('c');
wireSortableTable('umTable');
loadUsers();
