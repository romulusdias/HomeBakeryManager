const statuses = ['Planned', 'Baking', 'Ready', 'Completed', 'Cancelled'];
const categories = ['Raw materials', 'Salaries', 'Delivery', 'Advertising', 'Miscellaneous'];
const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
const byId = (id) => document.getElementById(id);

let currentUser = null;
let orders = [];
let currentModule = 'regular';
let toastTimer;
let pendingUndo = null;
let currentImportPreview = null;

function money(value) {
  return currency.format(Number(value || 0));
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]);
}

function displayDate(value) {
  if (!value) return '—';
  const parsed = new Date(`${value}T00:00:00`);
  return Number.isNaN(parsed.getTime()) ? '—' : new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }).format(parsed);
}

function today() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

function populateMonthOptions(select, selected = today().slice(5, 7)) {
  select.innerHTML = '<option value="all">All months</option>' + Array.from({ length: 12 }, (_, index) => {
    const value = String(index + 1).padStart(2, '0');
    return `<option value="${value}">${new Intl.DateTimeFormat('en-IN', { month: 'long' }).format(new Date(2020, index, 1))}</option>`;
  }).join('');
  select.value = selected;
}

function populateRegularYears(allOrders) {
  const select = byId('report-year');
  const currentYear = Number(today().slice(0, 4));
  const previous = Number(select.value) || currentYear;
  const years = new Set([currentYear]);
  allOrders.forEach((order) => {
    const year = Number(order.due_date.slice(0, 4));
    if (year >= 2026) years.add(year);
  });
  const sorted = [...years].filter((year) => year >= 2026).sort((a, b) => a - b);
  select.innerHTML = sorted.map((year) => `<option value="${year}">${year}</option>`).join('');
  select.value = sorted.includes(previous) ? String(previous) : String(currentYear);
}

function setMessage(form, message = '') {
  const node = form.querySelector('.form-message');
  if (node) node.textContent = message;
}

async function api(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  const response = await fetch(url, { credentials: 'same-origin', ...options, headers });
  if (response.status === 204) return null;
  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(payload?.error || `Request failed (${response.status}).`);
  return payload;
}

function showToast(message, undoToken = null) {
  const toast = byId('toast');
  toast.replaceChildren();
  const text = document.createElement('span');
  text.textContent = message;
  toast.append(text);
  if (undoToken) {
    const undo = document.createElement('button');
    undo.type = 'button';
    undo.textContent = 'Undo';
    undo.addEventListener('click', () => undoDelete(undoToken));
    toast.append(undo);
  }
  toast.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('show'), undoToken ? 60000 : 4000);
}

async function undoDelete(token) {
  try {
    await api('/api/undo', { method: 'POST', body: JSON.stringify({ undo_token: token }) });
    showToast('Record restored.');
    await refreshAll();
  } catch (error) {
    showToast(error.message);
  }
}

function fillCategorySelects() {
  document.querySelectorAll('select[name="category"]').forEach((select) => {
    select.innerHTML = categories.map((category) => `<option>${escapeHtml(category)}</option>`).join('');
  });
}

async function initialize() {
  try {
    const status = await api('/api/setup-status');
    let me = null;
    try {
      me = await api('/api/me');
    } catch (error) {
      if (!(error instanceof Error) || !error.message.includes('sign')) throw error;
    }
    if (me) {
      currentUser = me;
      showApp();
      await refreshAll();
    } else {
      showAuth(status.configured);
    }
  } catch (error) {
    showAuth(false, `Cannot connect to the local service. ${error.message}`);
  }
}

function showAuth(configured, errorMessage = '') {
  byId('auth-view').hidden = false;
  byId('app-view').hidden = true;
  byId('setup-panel').hidden = configured;
  byId('login-panel').hidden = !configured;
  if (errorMessage) {
    const message = byId(configured ? 'login-form' : 'setup-form').querySelector('.form-message');
    message.textContent = errorMessage;
  }
}

function showApp() {
  byId('auth-view').hidden = true;
  byId('app-view').hidden = false;
  byId('account-label').textContent = currentUser.role === 'manager' ? 'Manager' : 'Home Baker';
  byId('database-location').textContent = `Local database: ${currentUser.database_path}`;
  document.body.classList.toggle('is-manager', currentUser.role === 'manager');
  byId('expense-permission').textContent = currentUser.role === 'manager'
    ? 'Manager: expenses can be edited and removed.'
    : 'Home Baker: choose today or a past date; saved expenses cannot be edited or removed.';
  document.querySelectorAll('.expense-date-field input').forEach((input) => {
    input.required = true;
    input.disabled = false;
  });
  const selectedMonth = byId('report-month');
  populateMonthOptions(selectedMonth);
  populateMonthOptions(byId('christmas-expense-month'), 'all');
  const yearSelect = byId('christmas-year');
  const year = new Date().getFullYear();
  yearSelect.innerHTML = Array.from({ length: 8 }, (_, index) => year + 2 - index)
    .map((item) => `<option value="${item}"${item === year ? ' selected' : ''}>${item}</option>`).join('');
  fillCategorySelects();
  byId('payment-form').elements.received_date.value = today();
  byId('regular-expense-form').elements.expense_date.value = today();
  byId('christmas-expense-form').elements.expense_date.value = today();
  document.querySelectorAll('.expense-date-field input').forEach((input) => { input.max = today(); });
}

async function submitJsonForm(form, path, onSuccess) {
  setMessage(form, '');
  if (!form.reportValidity()) return;
  const formData = new FormData(form);
  const body = Object.fromEntries(formData.entries());
  for (const key of ['quantity']) {
    if (body[key]) body[key] = Number(body[key]);
  }
  for (const key of ['amount', 'order_total']) {
    if (body[key] === '') body[key] = null;
    else if (body[key] != null) body[key] = Number(body[key]);
  }
  try {
    await api(path, { method: 'POST', body: JSON.stringify(body) });
    form.reset();
    onSuccess?.();
    showToast('Saved to your local ledger.');
    await refreshAll();
  } catch (error) {
    setMessage(form, error.message);
  }
}

async function loadOrders() {
  const status = byId('status-filter').value;
  const result = await api(`/api/orders?status=${encodeURIComponent(status)}`);
  const allOrders = (await api('/api/orders')).orders;
  populateRegularYears(allOrders);
  const year = byId('report-year').value;
  const month = byId('report-month').value;
  orders = result.orders.filter((order) => order.due_date.startsWith(`${year}-`) && (month === 'all' || order.due_date.startsWith(`${year}-${month}`)));
  renderOrders();
  renderPaymentOrderSelect(allOrders);
  byId('metric-open').textContent = allOrders.filter((order) => !['Completed', 'Cancelled'].includes(order.status)).length;
}

function renderOrders() {
  const body = byId('orders-body');
  body.innerHTML = orders.map((order) => {
    const received = order.payments.reduce((sum, payment) => sum + Number(payment.amount), 0);
    const balance = order.order_total == null ? null : Number(order.order_total) - received;
    const options = statuses.map((status) => `<option${status === order.status ? ' selected' : ''}>${status}</option>`).join('');
    return `<tr>
      <td><span class="order-name">${escapeHtml(order.item)}</span><span class="order-customer">${escapeHtml(order.customer)} · ${order.quantity} ${order.quantity === 1 ? 'item' : 'items'}</span></td>
      <td class="date-cell">${displayDate(order.due_date)}</td>
      <td><label class="sr-only" for="status-${escapeHtml(order.id)}">Status for ${escapeHtml(order.item)}</label><select id="status-${escapeHtml(order.id)}" class="status-select status-${order.status.toLowerCase()}" data-order-status="${escapeHtml(order.id)}">${options}</select></td>
      <td class="number-cell">${order.order_total == null ? '—' : money(order.order_total)}</td>
      <td class="number-cell">${money(received)}</td>
      <td class="number-cell">${balance == null ? '—' : money(balance)}</td>
      <td class="actions-cell"><button type="button" class="text-action" data-payments="${escapeHtml(order.id)}">Payments (${order.payments.length})</button><button type="button" class="text-action" data-edit-order="${escapeHtml(order.id)}">Edit</button><button type="button" class="delete-button" data-delete-type="orders" data-delete-id="${escapeHtml(order.id)}" aria-label="Delete ${escapeHtml(order.item)}">×</button></td>
    </tr>`;
  }).join('');
  byId('order-count').textContent = orders.length;
  byId('orders-empty').hidden = orders.length > 0;
  if (orders.length === 0) byId('orders-empty').querySelector('h3').textContent = 'No orders match this filter';
}

function renderPaymentOrderSelect(allOrders) {
  const select = byId('payment-form').elements.order_id;
  const previous = select.value;
  const available = allOrders;
  select.innerHTML = '<option value="">Choose an order</option>' + available
    .map((order) => `<option value="${escapeHtml(order.id)}">${escapeHtml(order.customer)} — ${escapeHtml(order.item)}</option>`).join('');
  if (available.some((order) => order.id === previous)) select.value = previous;
}

async function loadReport() {
  const year = byId('report-year').value || today().slice(0, 4);
  const month = byId('report-month').value || today().slice(5, 7);
  const report = await api(`/api/regular-report?year=${encodeURIComponent(year)}&month=${encodeURIComponent(month)}`);
  byId('metric-income').textContent = money(report.income_received);
  byId('metric-expenses').textContent = money(report.expenses_total);
  byId('metric-result').textContent = money(report.profitability);
  byId('metric-result').classList.toggle('negative-value', report.profitability < 0);
  byId('report-period').textContent = `${report.period_label} · INR. Income uses actual payment receipt dates; expenses use dates incurred.`;
  byId('export-month').disabled = month === 'all';
  byId('export-month').title = month === 'all' ? 'Choose a month to download the monthly export.' : '';
  byId('metric-income').closest('.metric-card').querySelector('p').textContent = report.period_label;
  byId('metric-result').closest('.metric-card').querySelector('.metric-label span').textContent = report.period_kind === 'month' ? 'Monthly result' : 'Year result';
  byId('report-categories').innerHTML = report.expenses_by_category.length
    ? report.expenses_by_category.map((row) => `<span class="category-chip">${escapeHtml(row.category)} <b>${money(row.amount)}</b></span>`).join('')
    : '<span class="muted-copy">No expenses recorded in this period.</span>';
  byId('annual-breakdown').hidden = month !== 'all';
  byId('annual-breakdown-body').innerHTML = report.monthly_breakdown.map((row) => `<tr><td>${new Intl.DateTimeFormat('en-IN', { month: 'long' }).format(new Date(Number(row.month.slice(0, 4)), Number(row.month.slice(5, 7)) - 1, 1))}</td><td class="number-cell">${money(row.income_received)}</td><td class="number-cell">${money(row.expenses_total)}</td><td class="number-cell${row.net < 0 ? ' negative-value' : ''}">${money(row.net)}</td></tr>`).join('');
  byId('ytd-title').textContent = report.ytd.period_kind === 'year' ? 'Selected year income' : 'Year to date income';
  byId('ytd-income').textContent = money(report.ytd.income_received);
  byId('ytd-expenses').textContent = money(report.ytd.expenses_total);
  byId('ytd-net').textContent = money(report.ytd.net);
  byId('ytd-net').classList.toggle('negative-value', report.ytd.net < 0);
  byId('ytd-period').textContent = report.ytd.period_label;
  byId('ytd-expense-period').textContent = report.ytd.period_label;
  byId('ytd-categories').innerHTML = report.ytd.expenses_by_category.length
    ? report.ytd.expenses_by_category.map((row) => `<span class="category-chip">${escapeHtml(row.category)} <b>${money(row.amount)}</b></span>`).join('')
    : '<span class="muted-copy">No expenses in the year-to-date period.</span>';
  byId('report-payments').innerHTML = report.payments.length
    ? report.payments.map((payment) => `<div class="compact-row"><span><b>${escapeHtml(payment.customer)}</b><small>${escapeHtml(payment.item)} · ${displayDate(payment.received_date)} · ${escapeHtml(payment.payment_mode || 'Mode not recorded')}</small></span><strong>${money(payment.amount)}</strong><span class="row-actions"><button type="button" data-edit-payment="${escapeHtml(payment.id)}" aria-label="Edit payment">Edit</button><button type="button" data-delete-type="payments" data-delete-id="${escapeHtml(payment.id)}" aria-label="Delete payment">×</button></span></div>`).join('')
    : '<p class="empty-inline">No regular payments received in this period.</p>';
  byId('report-expenses').innerHTML = report.expenses.length
    ? report.expenses.map((expense) => `<div class="compact-row"><span><b>${escapeHtml(expense.category)}</b><small>${escapeHtml(expense.description)} · ${displayDate(expense.expense_date)} · ${escapeHtml(expense.payment_mode || 'Mode not recorded')}</small></span><strong>${money(expense.amount)}</strong></div>`).join('')
    : '<p class="empty-inline">No regular expenses recorded in this period.</p>';
  return report;
}

async function loadInsights() {
  const insights = await api('/api/insights');
  byId('insight-repeat').textContent = insights.repeat_customers;
  byId('insight-popular').textContent = insights.popular_item?.item || '—';
  byId('insight-popular-count').textContent = insights.popular_item ? `${insights.popular_item.order_count} active orders` : 'No order data yet';
  byId('insight-average').textContent = money(insights.average_order_value);
  byId('insight-expense-change').textContent = `${insights.expense_change > 0 ? '+' : ''}${money(insights.expense_change)}`;
  byId('insight-expense-change').classList.toggle('negative-value', insights.expense_change > 0);
  byId('insight-expense-period').textContent = `${insights.month} compared with previous month`;
}

async function loadExpenses(module) {
  const result = await api(`/api/expenses?module=${module}`);
  const body = byId(module === 'regular' ? 'regular-expenses-body' : 'christmas-expenses-body');
  const empty = byId(module === 'regular' ? 'regular-expenses-empty' : 'christmas-expenses-empty');
  const year = byId('christmas-year').value;
  const month = byId(module === 'christmas' ? 'christmas-expense-month' : 'report-month').value;
  const selectedYear = byId('report-year').value;
  const rows = module === 'christmas'
    ? result.expenses.filter((expense) => expense.expense_date.startsWith(`${year}-`) && (month === 'all' || expense.expense_date.startsWith(`${year}-${month}`)))
    : result.expenses.filter((expense) => expense.expense_date.startsWith(`${selectedYear}-`) && (month === 'all' || expense.expense_date.startsWith(`${selectedYear}-${month}`)));
  body.innerHTML = rows.map((expense) => {
    const canEdit = currentUser.role === 'manager';
    return `<tr>
      ${module === 'christmas' ? `<td>${escapeHtml(expense.source_sheet || 'Unassigned')}</td>` : ''}
      <td>${displayDate(expense.expense_date)}</td><td>${escapeHtml(expense.category)}</td>
      <td>${escapeHtml(expense.description)}</td><td>${escapeHtml(expense.payment_mode || '—')}</td><td class="number-cell">${money(expense.amount)}</td>
      <td>${escapeHtml(expense.created_by_name)}</td><td class="actions-cell">${canEdit ? `<button type="button" class="text-action" data-edit-expense="${escapeHtml(expense.id)}">Edit</button><button type="button" class="delete-button" data-delete-type="expenses" data-delete-id="${escapeHtml(expense.id)}" aria-label="Delete expense">×</button>` : '<span class="muted-copy">Manager edits</span>'}</td>
    </tr>`;
  }).join('');
  empty.hidden = rows.length > 0;
  return rows;
}

async function loadChristmas() {
  const year = byId('christmas-year').value;
  const result = await api(`/api/christmas-orders?year=${encodeURIComponent(year)}`);
  byId('christmas-paid').textContent = money(result.paid_total);
  byId('christmas-expected').textContent = money(result.expected_total);
  byId('christmas-balance').textContent = money(result.balance_total);
  byId('christmas-expenses-total').textContent = money(result.expenses_total);
  byId('christmas-order-count').textContent = result.orders.length;
  byId('christmas-order-count-pill').textContent = result.orders.length;
  byId('christmas-sheet-summary').innerHTML = `<div class="table-wrap"><table><thead><tr><th>SHEET</th><th class="number-cell">EXPECTED</th><th class="number-cell">RECEIVED</th><th class="number-cell">BALANCE DUE</th><th class="number-cell">EXPENSES</th></tr></thead><tbody>${Object.entries(result.sheet_summary).map(([sheet, totals]) => `<tr><td>${escapeHtml(sheet)}</td><td class="number-cell">${money(totals.expected_total)}</td><td class="number-cell">${money(totals.paid_total)}</td><td class="number-cell">${money(totals.balance_total)}</td><td class="number-cell">${money(totals.expenses_total)}</td></tr>`).join('')}<tr class="summary-total-row"><th>Overall total</th><th class="number-cell">${money(result.expected_total)}</th><th class="number-cell">${money(result.paid_total)}</th><th class="number-cell">${money(result.balance_total)}</th><th class="number-cell">${money(result.expenses_total)}</th></tr></tbody></table></div>`;
  const selectedSheet = byId('christmas-sheet-filter').value;
  const visibleOrders = selectedSheet === 'All' ? result.orders : result.orders.filter((order) => order.source_sheet === selectedSheet);
  byId('christmas-orders-body').innerHTML = visibleOrders.map((order) => `<tr>
    <td><b>${escapeHtml(order.customer)}</b>${order.mobile ? `<small class="block-muted">${escapeHtml(order.mobile)}</small>` : ''}</td>
    <td>${order.items.map((item) => `${escapeHtml(item.product)} × ${escapeHtml(item.quantity)}`).join('<br>')}</td>
    <td>${displayDate(order.delivery_date)}</td><td class="number-cell">${order.order_total == null ? '—' : money(order.order_total)}</td>
    <td class="number-cell">${money(order.paid)}</td><td class="number-cell">${order.balance == null ? '—' : money(order.balance)}</td>
    <td><span class="source-label">${escapeHtml(order.source_file)}<small>${escapeHtml(order.source_sheet)} · row ${order.source_row}</small></span></td>
    <td><button type="button" class="delete-button" data-delete-type="christmas_orders" data-delete-id="${escapeHtml(order.id)}" aria-label="Remove imported Christmas order">×</button></td>
  </tr>`).join('');
  byId('christmas-orders-empty').hidden = visibleOrders.length > 0;
  await loadExpenses('christmas');
  const history = await api('/api/import-history');
  byId('import-history').innerHTML = history.imports.length
    ? `<p>Recent imports: ${history.imports.map((entry) => `${escapeHtml(entry.source_file)} — ${entry.imported_count} added, ${entry.duplicate_count} skipped (duplicates), 0 updated, ${entry.invalid_count} invalid`).join(' · ')}</p>`
    : '<p>No workbook imports yet.</p>';
}

async function refreshAll() {
  if (!currentUser) return;
  try {
    // Load the order years first so report and expense filters see the populated year selector.
    await loadOrders();
    await Promise.all([loadReport(), loadInsights(), loadExpenses('regular'), loadChristmas()]);
  } catch (error) {
    showToast(error.message);
  }
}

function switchModule(module) {
  currentModule = module;
  document.querySelectorAll('[data-module-tab]').forEach((button) => {
    button.classList.toggle('active', button.dataset.moduleTab === module);
  });
  byId('regular-module').hidden = module !== 'regular';
  byId('christmas-module').hidden = module !== 'christmas';
}

function csvEscape(value) {
  const text = String(value ?? '');
  return `"${text.replaceAll('"', '""')}"`;
}

async function exportMonth() {
  try {
    const year = byId('report-year').value;
    const month = byId('report-month').value;
    if (month === 'all') return showToast('Choose a month to download the monthly export.');
    const report = await api(`/api/regular-report?year=${encodeURIComponent(year)}&month=${encodeURIComponent(month)}`);
    const ordersInReport = report.orders.map((order) => ({
      id: order.id, customer: order.customer, item: order.item, due_date: order.due_date,
      quantity: order.quantity, order_total: order.order_total_cents == null ? null : order.order_total_cents / 100,
      status: order.status,
    }));
    const payload = {
      module: 'regular',
      period: report.period_label,
      currency: 'INR',
      generated_at: new Date().toISOString(),
      income_basis: 'Payment receipt date; actual payments received only.',
      summary: {
        income_received: report.income_received,
        expenses_total: report.expenses_total,
        profitability: report.profitability,
        expenses_by_category: report.expenses_by_category,
      },
      orders: ordersInReport,
      payments: report.payments.map(({ id, order_id, received_date, amount, payment_mode, customer, item }) => ({ id, order_id, received_date, amount, payment_mode, customer, item })),
      expenses: report.expenses.map(({ id, expense_date, category, description, amount, payment_mode, created_by_name }) => ({ id, expense_date, category, description, amount, payment_mode, created_by: created_by_name })),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `home-bakery-regular-${report.year}-${month}.json`;
    link.click();
    URL.revokeObjectURL(url);
    showToast('Monthly report and data export downloaded.');
  } catch (error) {
    showToast(error.message);
  }
}

function askDelete(button) {
  const { deleteType, deleteId } = button.dataset;
  const recordType = deleteType === 'expenses' ? 'expense' : deleteType === 'payments' ? 'payment' : 'order';
  if (!window.confirm(`Delete this ${recordType}? You can undo this for 60 seconds.`)) return;
  api(`/api/${deleteType}/${encodeURIComponent(deleteId)}`, { method: 'DELETE' })
    .then(async (result) => {
      pendingUndo = result.undo_token;
      showToast(`${recordType[0].toUpperCase()}${recordType.slice(1)} deleted.`, result.undo_token);
      await refreshAll();
    })
    .catch((error) => showToast(error.message));
}

function openDialog(title, fields, onSave) {
  const dialog = byId('edit-dialog');
  const holder = byId('dialog-fields');
  const form = byId('edit-dialog-form');
  form.dataset.recordType = fields.recordType;
  form.dataset.recordId = fields.recordId;
  byId('dialog-title').textContent = title;
  holder.innerHTML = fields.inputs;
  dialog.showModal();
  byId('dialog-save').onclick = async () => {
    const values = {};
    for (const input of holder.querySelectorAll('[name]')) {
      if (input.required && !input.reportValidity()) return;
      values[input.name] = input.type === 'number' ? (input.value === '' ? null : Number(input.value)) : input.value;
    }
    try {
      await onSave(fields.recordId, values);
      dialog.close();
      await refreshAll();
      showToast('Changes saved.');
    } catch (error) {
      form.querySelector('.form-message').textContent = error.message;
    }
  };
}

function editOrder(id) {
  const order = orders.find((entry) => entry.id === id);
  if (!order) return;
  openDialog('Edit regular order', {
    recordType: 'orders', recordId: id,
    inputs: `
      <label class="field"><span>Customer *</span><input name="customer" maxlength="80" required value="${escapeHtml(order.customer)}"></label>
      <label class="field"><span>Order description *</span><input name="item" maxlength="100" required value="${escapeHtml(order.item)}"></label>
      <label class="field"><span>Due date *</span><input name="due_date" type="date" required value="${escapeHtml(order.due_date)}"></label>
      <label class="field"><span>Quantity *</span><input name="quantity" type="number" min="0.01" step="any" required value="${order.quantity}"></label>
      <label class="field"><span>Order total *</span><input name="order_total" type="number" min="0" step="0.01" required value="${order.order_total ?? ''}"></label>
      <label class="field"><span>Status</span><select name="status">${statuses.map((status) => `<option${status === order.status ? ' selected' : ''}>${status}</option>`).join('')}</select></label>`,
  }, (recordId, values) => api(`/api/orders/${recordId}`, { method: 'PATCH', body: JSON.stringify(values) }));
}

function editPayment(id) {
  api('/api/orders').then((result) => {
    const payment = result.orders.flatMap((order) => order.payments.map((entry) => ({ ...entry, customer: order.customer, item: order.item }))).find((entry) => entry.id === id);
    if (!payment) return showToast('Payment not found.');
    openDialog('Edit payment received', {
      recordType: 'payments', recordId: id,
      inputs: `<p class="muted-copy">${escapeHtml(payment.customer)} — ${escapeHtml(payment.item)}</p><label class="field"><span>Amount received *</span><input name="amount" type="number" min="0" step="0.01" required value="${payment.amount}"></label><label class="field"><span>Payment mode *</span><select name="payment_mode" required><option value="">Choose a payment mode</option>${['Cash', 'UPI', 'Bank Transfer'].map((mode) => `<option${mode === payment.payment_mode ? ' selected' : ''}>${mode}</option>`).join('')}</select></label><label class="field"><span>Date received *</span><input name="received_date" type="date" required value="${escapeHtml(payment.received_date)}"></label>`,
    }, (recordId, values) => api(`/api/payments/${recordId}`, { method: 'PATCH', body: JSON.stringify(values) }));
  }).catch((error) => showToast(error.message));
}

async function editExpense(id) {
  if (currentUser.role !== 'manager') return showToast('Only the Manager can edit expenses.');
  try {
    const module = currentModule;
    const result = await api(`/api/expenses?module=${module}`);
    const expense = result.expenses.find((entry) => entry.id === id);
    if (!expense) return showToast('Expense not found.');
    openDialog('Edit expense', {
      recordType: 'expenses', recordId: id,
      inputs: `${module === 'christmas' ? `<label class="field"><span>Sheet *</span><select name="source_sheet">${['Lynn', 'Mom', 'Outsourced'].map((sheet) => `<option${sheet === expense.source_sheet ? ' selected' : ''}>${sheet}</option>`).join('')}</select></label>` : ''}<label class="field"><span>Date incurred *</span><input name="expense_date" type="date" max="${today()}" required value="${escapeHtml(expense.expense_date)}"></label><label class="field"><span>Category *</span><select name="category">${categories.map((category) => `<option${category === expense.category ? ' selected' : ''}>${category}</option>`).join('')}</select></label><label class="field"><span>Description *</span><input name="description" maxlength="200" required value="${escapeHtml(expense.description)}"></label><label class="field"><span>Payment mode *</span><select name="payment_mode" required><option value="">Choose a payment mode</option>${['Cash', 'UPI', 'Bank Transfer'].map((mode) => `<option${mode === expense.payment_mode ? ' selected' : ''}>${mode}</option>`).join('')}</select></label><label class="field"><span>Amount *</span><input name="amount" type="number" min="0" step="0.01" required value="${expense.amount}"></label>`,
    }, (recordId, values) => api(`/api/expenses/${recordId}`, { method: 'PATCH', body: JSON.stringify(values) }));
  } catch (error) {
    showToast(error.message);
  }
}

function bindEvents() {
  byId('setup-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    setMessage(form);
    const values = Object.fromEntries(new FormData(form));
    try {
      await api('/api/setup', { method: 'POST', body: JSON.stringify(values) });
      form.reset();
      showAuth(true);
      setMessage(byId('login-form'), 'Accounts created. Sign in with the Home Baker or Manager account.');
    } catch (error) {
      setMessage(form, error.message);
    }
  });
  byId('login-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    setMessage(form);
    try {
      await api('/api/login', { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(form))) });
      currentUser = await api('/api/me');
      showApp();
      await refreshAll();
    } catch (error) {
      setMessage(form, error.message);
    }
  });
  byId('logout-button').addEventListener('click', async () => {
    try {
      await api('/api/logout', { method: 'POST', body: '{}' });
      currentUser = null;
      showAuth(true);
    } catch (error) {
      showToast(error.message);
    }
  });
  document.querySelectorAll('[data-module-tab]').forEach((button) => button.addEventListener('click', () => switchModule(button.dataset.moduleTab)));
  byId('status-filter').addEventListener('change', () => loadOrders().catch((error) => showToast(error.message)));
  const refreshRegularPeriod = () => Promise.all([loadOrders(), loadReport(), loadExpenses('regular')]).catch((error) => showToast(error.message));
  byId('report-month').addEventListener('change', refreshRegularPeriod);
  byId('report-year').addEventListener('change', refreshRegularPeriod);
  byId('christmas-year').addEventListener('change', () => loadChristmas().catch((error) => showToast(error.message)));
  byId('christmas-expense-month').addEventListener('change', () => loadExpenses('christmas').catch((error) => showToast(error.message)));
  byId('christmas-sheet-filter').addEventListener('change', () => loadChristmas().catch((error) => showToast(error.message)));
  byId('export-month').addEventListener('click', exportMonth);

  byId('order-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const isEdit = Boolean(form.elements.id.value);
    const path = isEdit ? `/api/orders/${form.elements.id.value}` : '/api/orders';
    const payload = Object.fromEntries(new FormData(form));
    payload.quantity = Number(payload.quantity);
    payload.order_total = payload.order_total === '' ? null : Number(payload.order_total);
    const button = form.querySelector('[type=submit]');
    api(path, { method: isEdit ? 'PATCH' : 'POST', body: JSON.stringify(payload) })
      .then(async () => { form.reset(); form.elements.quantity.value = '1'; form.elements.id.value = ''; byId('order-form-title').textContent = 'Add a regular order'; form.querySelector('.cancel-edit').hidden = true; showToast('Order saved.'); await refreshAll(); })
      .catch((error) => setMessage(form, error.message));
    void button;
  });
  byId('order-form').querySelector('.cancel-edit').addEventListener('click', () => {
    byId('order-form').reset();
    byId('order-form').elements.id.value = '';
    byId('order-form-title').textContent = 'Add a regular order';
    byId('order-form').querySelector('.cancel-edit').hidden = true;
  });

  byId('payment-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    submitJsonForm(form, '/api/payments', () => { form.elements.received_date.value = today(); });
  });
  for (const id of ['regular-expense-form', 'christmas-expense-form']) {
    byId(id).addEventListener('submit', (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      submitJsonForm(form, '/api/expenses', () => {
        form.elements.expense_date.value = today();
      });
    });
  }
  // Expense forms have separate module routes; add the module marker to their submitted data.
  for (const id of ['regular-expense-form', 'christmas-expense-form']) {
    const form = byId(id);
    form.addEventListener('formdata', (event) => {
      event.formData.set('module', id.startsWith('regular') ? 'regular' : 'christmas');
    });
  }
  document.body.addEventListener('click', (event) => {
    const target = event.target.closest('button');
    if (!target) return;
    if (target.matches('[data-delete-id]')) askDelete(target);
    if (target.matches('[data-edit-order]')) editOrder(target.dataset.editOrder);
    if (target.matches('[data-edit-expense]')) editExpense(target.dataset.editExpense);
    if (target.matches('[data-edit-payment]')) editPayment(target.dataset.editPayment);
    if (target.matches('[data-payments]')) {
      const orderId = target.dataset.payments;
      byId('payment-form').elements.order_id.value = orderId;
      byId('payment-form').scrollIntoView({ behavior: 'smooth', block: 'center' });
      byId('payment-form').elements.amount.focus();
    }
  });
  byId('orders-body').addEventListener('change', async (event) => {
    const select = event.target.closest('[data-order-status]');
    if (!select) return;
    const order = orders.find((entry) => entry.id === select.dataset.orderStatus);
    if (!order) return;
    try {
      await api(`/api/orders/${order.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ customer: order.customer, item: order.item, due_date: order.due_date, quantity: order.quantity, order_total: order.order_total, status: select.value }),
      });
      await refreshAll();
    } catch (error) {
      showToast(error.message);
      await loadOrders();
    }
  });
  byId('import-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    setMessage(form);
    if (!form.reportValidity()) return;
    const submit = form.querySelector('[type=submit]');
    submit.disabled = true;
    try {
      const result = await api('/api/christmas-import-preview', { method: 'PUT', body: new FormData(form) });
      currentImportPreview = result.preview_id;
      renderImportPreview(result);
    } catch (error) {
      setMessage(form, error.message);
    } finally {
      submit.disabled = false;
    }
  });
  byId('edit-dialog-form').addEventListener('submit', (event) => {
    if (event.submitter?.value === 'cancel') byId('edit-dialog').close();
  });
}

function renderImportPreview(result) {
  const preview = byId('import-preview');
  preview.hidden = false;
  preview.innerHTML = `<h3>Import preview: ${escapeHtml(result.source_file)}</h3>
    <p>${result.detected_orders} order rows detected · ${result.invalid} invalid rows · Sheets: ${result.sheets.map(escapeHtml).join(', ')}</p>
    <div class="table-wrap"><table><thead><tr><th>CUSTOMER</th><th>PRODUCTS &amp; QUANTITIES</th><th>DELIVERY DATE</th><th>PAID</th><th>SOURCE</th></tr></thead><tbody>${result.sample.map((row) => `<tr><td>${escapeHtml(row.customer)}</td><td>${row.items.map((item) => `${escapeHtml(item.product)} × ${escapeHtml(item.quantity)}`).join('<br>')}</td><td>${displayDate(row.delivery_date)}</td><td>${money(row.paid)}</td><td>${escapeHtml(row.source_sheet)} · row ${row.source_row}</td></tr>`).join('')}</tbody></table></div>
    <div class="form-actions"><button id="confirm-import" class="button button-dark" type="button">Import ${result.detected_orders} rows</button><button id="cancel-import" class="button button-outline" type="button">Cancel</button></div>`;
  byId('confirm-import').addEventListener('click', async () => {
    const button = byId('confirm-import');
    button.disabled = true;
    try {
      const summary = await api('/api/christmas-import', { method: 'POST', body: JSON.stringify({ preview_id: currentImportPreview }) });
      currentImportPreview = null;
      preview.hidden = true;
      byId('import-form').reset();
      showToast(`Import complete: ${summary.imported} added, ${summary.updated} updated, ${summary.skipped} skipped (duplicates), ${summary.invalid} invalid.`);
      await loadChristmas();
    } catch (error) {
      byId('import-form').querySelector('.form-message').textContent = error.message;
      button.disabled = false;
    }
  });
  byId('cancel-import').addEventListener('click', () => { currentImportPreview = null; preview.hidden = true; });
}

bindEvents();
initialize();
