/* ============================================
   Little Ummah — Content Studio
   Dashboard Logic (extended)
   ============================================ */

// --- Storage Keys ---
const STORAGE_KEYS = {
  history: 'lu_content_history',
  n8nUrl: 'lu_n8n_url',
  channelName: 'lu_channel_name',
  fbPageId: 'lu_fb_page_id',
  igAccountId: 'lu_ig_account_id',
  sharedKey: 'lu_shared_key',
  insightsCache: 'lu_insights_cache',
  scheduledQueue: 'lu_scheduled_queue',
  inboxCache: 'lu_inbox_cache',
  inboxToggles: 'lu_inbox_toggles',
  inboxPolicy: 'lu_inbox_policy',
};

// Backend API routes (n8n removed — handled directly by our FastAPI backend)
const HOOKS = {
  content: 'generate',
  publish: 'publish',
  ingest: 'ingest',
  insights: 'insights',
  schedule: 'schedule',
  inbox: 'inbox',
  inboxAction: 'inbox/action',
  inboxConfig: 'inbox/config',
  syncInbox: 'inbox/sync',
  syncInsights: 'insights/sync',
};

// --- Current State ---
let currentContent = null;
let historyFilter = 'all';
let insightsFilter = 'all';
let inboxTab = 'pending';

// ==============================
// INITIALIZATION
// ==============================
document.addEventListener('DOMContentLoaded', () => {
  initAuthGate();
});

// ==============================
// AUTH GATE (single-user login)
// ==============================
function initAuthGate() {
  if (localStorage.getItem('lu_token')) { showApp(); initApp(); }
  else { showLogin(); }
}

let _appInited = false;
function initApp() {
  if (_appInited) return;
  _appInited = true;
  loadSettings();
  renderDashboard();
  checkSetup();
  wireUploadField();
  const ti = document.getElementById('topicInput');
  if (ti) ti.addEventListener('keydown', e => { if (e.key === 'Enter') generateContent(); });
}

function showLogin() {
  const ls = document.getElementById('loginScreen');
  if (ls) ls.style.display = 'flex';
  document.querySelectorAll('.app-layout, .mobile-header').forEach(e => e.style.display = 'none');
}
function showApp() {
  const ls = document.getElementById('loginScreen');
  if (ls) ls.style.display = 'none';
  const al = document.querySelector('.app-layout'); if (al) al.style.display = '';
  const mh = document.querySelector('.mobile-header'); if (mh) mh.style.display = '';
}
async function doLogin() {
  const email = document.getElementById('loginEmail').value.trim();
  const password = document.getElementById('loginPassword').value;
  const errEl = document.getElementById('loginError');
  errEl.textContent = '';
  try {
    const res = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json();
    if (!res.ok) { errEl.textContent = data.detail || 'Login failed'; return; }
    localStorage.setItem('lu_token', data.token);
    showApp(); initApp();
  } catch (e) {
    errEl.textContent = 'Could not connect. Please try again.';
  }
}
function logout() {
  localStorage.removeItem('lu_token');
  location.reload();
}

function checkSetup() {
  // Backend is built-in now — no external setup banner needed.
  const banner = document.getElementById('setupBanner');
  if (banner) banner.classList.remove('active');
}

function loadSettings() {
  const url = localStorage.getItem(STORAGE_KEYS.n8nUrl) || '';
  const channel = localStorage.getItem(STORAGE_KEYS.channelName) || 'Little Ummah';
  const fbId = localStorage.getItem(STORAGE_KEYS.fbPageId) || '';
  const igId = localStorage.getItem(STORAGE_KEYS.igAccountId) || '';
  const sharedKey = localStorage.getItem(STORAGE_KEYS.sharedKey) || '';
  const policy = getInboxPolicy();

  const _set = (id, val) => { const el = document.getElementById(id); if (el) el.value = val; };
  _set('n8nUrl', url);
  _set('channelName', channel);
  _set('fbPageId', fbId);
  _set('igAccountId', igId);
  const sk = document.getElementById('sharedKey');
  if (sk) sk.value = sharedKey;

  const a = document.getElementById('policyMaxAge'); if (a) a.value = policy.max_age_hours;
  const c = document.getElementById('policyDailyCap'); if (c) c.value = policy.daily_cap;
  const t = document.getElementById('policyThrottle'); if (t) t.value = policy.throttle_sec;
}

// ==============================
// API HELPER (calls our backend directly)
// ==============================
function getBaseUrl() {
  // Backend lives at /api on the same origin — always available.
  return '/api';
}

function authHeaders(extra = {}) {
  return { ...extra };
}

async function apiFetch(path, opts = {}) {
  const cleanPath = path.replace(/^\/+/, '');
  const token = localStorage.getItem('lu_token') || '';

  const isForm = opts.body instanceof FormData;
  const headers = {
    ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    ...(token ? { 'Authorization': 'Bearer ' + token } : {}),
    ...(opts.headers || {}),
  };

  const res = await fetch(`/api/${cleanPath}`, { ...opts, headers });
  if (res.status === 401) { logout(); throw new Error('Session expired — please log in again'); }
  if (!res.ok) throw new Error(`Server responded with ${res.status}`);

  const text = await res.clone().text();
  if (!text.trim()) {
    return { json: async () => ({ pending: [], replied: [], blocked: [], items: [] }) };
  }
  return res;
}

// ==============================
// NAVIGATION
// ==============================
function switchPage(pageName, el) {
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  if (el) el.classList.add('active');

  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.getElementById(`page-${pageName}`).classList.add('active');

  if (pageName === 'dashboard') renderDashboard();
  if (pageName === 'history') renderHistory();
  if (pageName === 'insights') { renderInsights(); refreshInsights(); }
  if (pageName === 'scheduled') renderScheduled();
  if (pageName === 'inbox') { renderInbox(); refreshInbox(); }

  closeSidebar();
}

function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
  document.getElementById('sidebarBackdrop').classList.toggle('open');
}
function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('sidebarBackdrop').classList.remove('open');
}

// ==============================
// UPLOAD FIELD WIRING
// ==============================
function wireUploadField() {
  const input = document.getElementById('videoFileInput');
  if (!input) return;
  input.addEventListener('change', () => {
    const label = document.getElementById('videoFileLabel');
    const file = input.files && input.files[0];
    if (file) {
      label.textContent = `🎬 ${file.name} · ${(file.size / (1024 * 1024)).toFixed(1)} MB`;
      label.classList.add('has-file');
    } else {
      label.textContent = 'Drop MP4 here or click to select';
      label.classList.remove('has-file');
    }
  });
}

// ==============================
// CONTENT GENERATION
// ==============================
async function generateContent() {
  const topic = document.getElementById('topicInput').value.trim();
  if (!topic) {
    showToast('Please enter a content topic', 'error');
    return;
  }
  if (!getBaseUrl()) {
    showToast('Please configure your n8n URL in Settings first', 'error');
    switchPage('settings', document.querySelector('[data-page=settings]'));
    return;
  }

  const videoUrl = document.getElementById('videoUrlInput').value.trim();
  const fileInput = document.getElementById('videoFileInput');
  const file = fileInput && fileInput.files && fileInput.files[0];
  const btn = document.getElementById('generateBtn');

  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Generating…';
  showLoading(true);

  try {
    let data;
    if (file) {
      // Multipart MP4 upload → /webhook/ziyma-ingest
      const fd = new FormData();
      fd.append('file', file);
      fd.append('topic', topic);
      const res = await apiFetch(HOOKS.ingest, { method: 'POST', body: fd });
      data = await res.json();
    } else {
      // Plain JSON → existing /webhook/ziyma-content
      const res = await apiFetch(HOOKS.content, {
        method: 'POST',
        body: JSON.stringify({ topic, video_url: videoUrl }),
      });
      data = await res.json();
    }

    currentContent = {
      id: cryptoId(),
      ...data,
      topic,
      video_url: data.video_url || videoUrl,
      generated_at: data.generated_at || new Date().toISOString(),
    };

    displayResults(currentContent);
    showToast('Alhamdulillah! Content generated successfully ✨', 'success');
  } catch (err) {
    console.error('Generation error:', err);
    showToast(`Error: ${err.message}. Check your n8n connection.`, 'error');
  } finally {
    btn.disabled = false;
    btn.innerHTML = generateBtnHTML();
    showLoading(false);
  }
}

function generateBtnHTML() {
  return `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 3v4M3 5h4M19 17v4M17 19h4M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/></svg> Generate Content Package`;
}

function cryptoId() {
  // Tiny unique id (no crypto.randomUUID dependency for older browsers)
  return 'lu_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

function displayResults(data) {
  document.getElementById('hookText').textContent = data.hook || '';
  document.getElementById('conceptText').textContent = data.video_concept || '';
  document.getElementById('scriptText').textContent = data.script || '';
  document.getElementById('thumbnailText').textContent = data.thumbnail_idea || '';
  document.getElementById('postTimeText').textContent = data.best_time_to_post || '';

  const shots = (data.shot_list || '').split('|').filter(s => s.trim());
  const container = document.getElementById('shotListContainer');
  container.innerHTML = shots.map((s, i) => `
    <div class="shot-item">
      <div class="shot-number">${i + 1}</div>
      <div class="shot-text">${escapeHtml(s.trim())}</div>
    </div>
  `).join('');

  document.getElementById('ytTitle').value = data.youtube_title || '';
  document.getElementById('ytDesc').value = data.youtube_description || '';
  document.getElementById('ytTags').value = data.youtube_tags || '';
  document.getElementById('igCaption').value = data.instagram_caption || '';
  const _fb = document.getElementById('fbCaption'); if (_fb) _fb.value = data.facebook_caption || '';

  // Reset schedule picker
  const sched = document.getElementById('scheduleAt');
  if (sched) sched.value = '';

  document.getElementById('resultsSection').classList.add('active');
  setTimeout(() => {
    document.getElementById('resultsSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, 100);
}

// ==============================
// APPROVAL / REJECTION / SCHEDULE
// ==============================
async function submitDecision(decision) {
  if (!currentContent) {
    showToast('No content to submit', 'error');
    return;
  }

  const approveBtn = document.getElementById('approveBtn');
  const rejectBtn  = document.getElementById('rejectBtn');
  approveBtn.disabled = true;
  rejectBtn.disabled = true;

  const scheduleAt = (document.getElementById('scheduleAt') || {}).value || '';

  const editedContent = {
    ...currentContent,
    decision,
    youtube_title: document.getElementById('ytTitle').value,
    youtube_description: document.getElementById('ytDesc').value,
    youtube_tags: document.getElementById('ytTags').value,
    instagram_caption: document.getElementById('igCaption').value,
    facebook_caption: (document.getElementById('fbCaption') || {}).value || '',
    decided_at: new Date().toISOString(),
    publish_at: scheduleAt || null,
  };

  if (decision === 'approved') {
    try {
      if (scheduleAt) {
        // ====== SCHEDULE ======
        approveBtn.innerHTML = '<span class="spinner"></span> Scheduling…';
        const res = await apiFetch(HOOKS.schedule, {
          method: 'POST',
          body: JSON.stringify(editedContent),
        });
        const result = await res.json().catch(() => ({}));
        editedContent.scheduled = true;
        editedContent.scheduled_id = result.scheduled_id || editedContent.id;
        addToScheduledQueue(editedContent);
        showToast(`Scheduled for ${formatDateTime(scheduleAt)} 🗓️`, 'success');
      } else {
        // ====== IMMEDIATE PUBLISH ======
        approveBtn.innerHTML = '<span class="spinner"></span> Publishing…';
        const res = await apiFetch(HOOKS.publish, {
          method: 'POST',
          body: JSON.stringify(editedContent),
        });
        const result = await res.json().catch(() => ({}));
        editedContent.published = true;
        // Capture platform IDs returned by n8n (used for Insights later)
        editedContent.platform_ids = result.platform_ids || result.ids || {};
        showToast('Alhamdulillah! Content approved and published! 🚀', 'success');
      }
    } catch (err) {
      console.error('Publish/schedule error:', err);
      editedContent.published = false;
      showToast(`Saved locally — n8n call failed (${err.message}).`, 'info');
    }
  } else {
    showToast('Content rejected. You can generate a new version.', 'info');
  }

  saveToHistory(editedContent);

  approveBtn.disabled = false;
  rejectBtn.disabled = false;
  approveBtn.innerHTML = '✓ Approve &amp; Publish';
  document.getElementById('resultsSection').classList.remove('active');
  document.getElementById('topicInput').value = '';
  document.getElementById('videoUrlInput').value = '';
  const fileInput = document.getElementById('videoFileInput');
  if (fileInput) fileInput.value = '';
  const fileLabel = document.getElementById('videoFileLabel');
  if (fileLabel) {
    fileLabel.textContent = 'Drop MP4 here or click to select';
    fileLabel.classList.remove('has-file');
  }
  const sched = document.getElementById('scheduleAt');
  if (sched) sched.value = '';
  currentContent = null;
}

// ==============================
// HISTORY MANAGEMENT
// ==============================
function getHistory() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEYS.history)) || []; }
  catch { return []; }
}

function saveToHistory(item) {
  const history = getHistory();
  history.unshift(item);
  if (history.length > 200) history.length = 200;
  localStorage.setItem(STORAGE_KEYS.history, JSON.stringify(history));
}

function renderHistory() {
  const history = getHistory();
  const container = document.getElementById('historyList');

  let filtered = history;
  if (historyFilter === 'approved') filtered = history.filter(h => h.decision === 'approved');
  if (historyFilter === 'rejected') filtered = history.filter(h => h.decision === 'rejected');

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">📁</div>
        <div class="empty-title">No content found</div>
        <div class="empty-text">${historyFilter === 'all' ? 'Generate your first content package to see it here' : `No ${historyFilter} content yet`}</div>
      </div>`;
    return;
  }

  container.innerHTML = `
    <div class="history-header">
      <div>Topic</div><div>Platforms</div><div>Status</div><div>Date</div>
    </div>
    ${filtered.map((item, idx) => {
      const date = new Date(item.decided_at || item.generated_at);
      const dateStr = date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
      const badgeClass = item.decision === 'approved' ? 'badge-approved' : 'badge-rejected';
      const badgeText  = item.scheduled ? '🗓️ Scheduled' :
                         item.decision === 'approved' ? (item.published ? '✅ Published' : '✓ Approved') :
                         '❌ Rejected';
      return `
        <div class="history-item" onclick='viewHistoryItem(${idx})'>
          <div>
            <div class="history-topic">${escapeHtml(item.topic || 'Untitled')}</div>
            <div class="history-date">${item.scheduled && item.publish_at ? '🗓️ ' + formatDateTime(item.publish_at) : ''}</div>
          </div>
          <div class="history-platforms">
            <div class="platform-dot yt ${item.published ? 'posted' : ''}"></div>
            <div class="platform-dot ig ${item.published ? 'posted' : ''}"></div>
            <div class="platform-dot fb ${item.published ? 'posted' : ''}"></div>
          </div>
          <span class="badge ${badgeClass}">${badgeText}</span>
          <div class="history-date">${dateStr}</div>
        </div>`;
    }).join('')}
  `;
}

function filterHistory(filter, el) {
  historyFilter = filter;
  document.querySelectorAll('#page-history .filter-pill').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  renderHistory();
}

function viewHistoryItem(index) {
  const history = getHistory();
  let filtered = history;
  if (historyFilter === 'approved') filtered = history.filter(h => h.decision === 'approved');
  if (historyFilter === 'rejected') filtered = history.filter(h => h.decision === 'rejected');

  const item = filtered[index];
  if (!item) return;

  document.getElementById('modalTitle').textContent = item.topic || 'Content Details';
  document.getElementById('modalDate').textContent = new Date(item.generated_at).toLocaleString('en-IN');

  const badgeClass = item.decision === 'approved' ? 'badge-approved' : 'badge-rejected';
  const badgeText = item.scheduled ? '🗓️ Scheduled' :
                    item.decision === 'approved' ? (item.published ? '✅ Published' : '✓ Approved') :
                    '❌ Rejected';

  document.getElementById('modalBody').innerHTML = `
    <span class="badge ${badgeClass}" style="margin-bottom:20px; display:inline-flex;">${badgeText}</span>
    ${item.publish_at ? `<p class="text-sm text-muted mb-md">🗓️ Publish at: <strong>${formatDateTime(item.publish_at)}</strong></p>` : ''}

    <div class="result-card">
      <div class="result-label">Hook</div>
      <div class="result-text large">${escapeHtml(item.hook || '')}</div>
    </div>
    <div class="result-card">
      <div class="result-label">Video Concept</div>
      <div class="result-text">${escapeHtml(item.video_concept || '')}</div>
    </div>
    <div class="result-card">
      <div class="result-label">Script</div>
      <div class="result-text">${escapeHtml(item.script || '')}</div>
    </div>
    <div class="two-col" style="margin-top:14px;">
      <div class="result-card">
        <div class="result-label">YouTube Title</div>
        <div class="result-text">${escapeHtml(item.youtube_title || '')}</div>
      </div>
      <div class="result-card">
        <div class="result-label">Best Time</div>
        <div class="result-text">${escapeHtml(item.best_time_to_post || '')}</div>
      </div>
    </div>
    <div class="result-card" style="margin-top:14px;">
      <div class="result-label">Instagram Caption</div>
      <div class="result-text">${escapeHtml(item.instagram_caption || '')}</div>
    </div>
    <div class="result-card">
      <div class="result-label">Facebook Caption</div>
      <div class="result-text">${escapeHtml(item.facebook_caption || '')}</div>
    </div>
    <div class="btn-row mt-md">
      <button class="btn btn-ghost btn-sm" onclick="copyAllContent(${index})">📋 Copy All</button>
    </div>
  `;
  document.getElementById('detailModal').classList.add('active');
}

function closeModal() { document.getElementById('detailModal').classList.remove('active'); }
document.addEventListener('click', e => { if (e.target.id === 'detailModal') closeModal(); });

// ==============================
// DASHBOARD RENDERING
// ==============================
function renderDashboard() {
  const history = getHistory();
  const approved  = history.filter(h => h.decision === 'approved');
  const rejected  = history.filter(h => h.decision === 'rejected');
  const published = history.filter(h => h.published);

  document.getElementById('statTotal').textContent = history.length;
  document.getElementById('statApproved').textContent = approved.length;
  document.getElementById('statRejected').textContent = rejected.length;
  document.getElementById('statPublished').textContent = published.length;

  const maxPosts = Math.max(approved.length, 1);
  const pct = `${(approved.length / maxPosts) * 100}%`;
  const _bar = (id) => { const el = document.getElementById(id); if (el) el.style.width = pct; };
  _bar('chartYt');
  _bar('chartIg');
  _bar('chartFb');

  renderActivity(history.slice(0, 5));
}

function renderActivity(items) {
  const container = document.getElementById('activityList');
  if (items.length === 0) {
    container.innerHTML = `
      <div class="empty-state" style="padding:30px 0;">
        <div class="empty-icon">🌙</div>
        <div class="empty-text">No activity yet. Create your first content!</div>
      </div>`;
    return;
  }
  container.innerHTML = items.map(item => {
    const isApproved = item.decision === 'approved';
    const action = item.scheduled ? 'scheduled' : (isApproved ? 'approved & published' : 'rejected');
    const time = timeAgo(new Date(item.decided_at || item.generated_at));
    return `
      <div class="activity-item">
        <div class="activity-text">
          <strong>${escapeHtml(truncate(item.topic || 'Untitled', 40))}</strong> · ${action}
        </div>
        <div class="activity-time">${time}</div>
      </div>`;
  }).join('');
}

// ==============================
// INSIGHTS
// ==============================
function getInsightsCache() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEYS.insightsCache)) || { items: [], fetched_at: null }; }
  catch { return { items: [], fetched_at: null }; }
}

function setInsightsCache(items) {
  const payload = { items, fetched_at: new Date().toISOString() };
  localStorage.setItem(STORAGE_KEYS.insightsCache, JSON.stringify(payload));
}

async function refreshInsights() {
  if (!getBaseUrl()) {
    showToast('Please configure your n8n URL in Settings first', 'error');
    return;
  }
  const btn = document.getElementById('refreshInsightsBtn');
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Fetching…'; }

  try {
    // 1. Trigger live fetch from platforms (fails silently if webhook not yet created)
    try { await apiFetch(HOOKS.syncInsights, { method: 'POST' }); } catch (e) { console.warn('Sync webhook not ready:', e); }

    const history = getHistory().filter(h => h.published || h.scheduled);
    const ids = history.map(h => h.id).filter(Boolean).join(',');
    const res = await apiFetch(`${HOOKS.insights}?ids=${encodeURIComponent(ids)}`, { method: 'GET' });
    const data = await res.json();
    const items = Array.isArray(data) ? data : (data.items || []);
    setInsightsCache(items);
    showToast('Insights updated ✨', 'success');
    renderInsights();
  } catch (err) {
    console.error('Insights error:', err);
    showToast(`Could not fetch insights: ${err.message}`, 'error');
    renderInsights();
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = '↻ Refresh insights'; }
  }
}

function renderInsights() {
  const cache = getInsightsCache();
  const items = cache.items || [];

  // Aggregate totals
  const totals = items.reduce((acc, it) => {
    acc.views += Number(it.views || 0);
    acc.likes += Number(it.likes || 0);
    acc.comments += Number(it.comments || 0);
    return acc;
  }, { views: 0, likes: 0, comments: 0 });

  document.getElementById('insightTotalViews').textContent = formatNum(totals.views);
  document.getElementById('insightTotalLikes').textContent = formatNum(totals.likes);
  document.getElementById('insightTotalComments').textContent = formatNum(totals.comments);

  const stamp = document.getElementById('insightsStamp');
  stamp.textContent = cache.fetched_at
    ? `Last refreshed ${timeAgo(new Date(cache.fetched_at))}`
    : 'Not fetched yet — click refresh to pull live data from your platforms.';

  // Top performers
  const top = [...items].sort((a, b) => Number(b.views || 0) - Number(a.views || 0)).slice(0, 3);
  const topEl = document.getElementById('insightsTop');
  if (top.length === 0) {
    topEl.innerHTML = `<div class="empty-state"><div class="empty-icon">🌙</div><div class="empty-text">No insights yet. Publish some content, then click refresh.</div></div>`;
  } else {
    topEl.innerHTML = top.map((it, i) => `
      <div class="top-perf">
        <div class="top-rank">${i + 1}</div>
        <div class="top-body">
          <div class="top-title">${escapeHtml(it.title || it.topic || 'Untitled')}</div>
          <div class="top-meta">
            <span class="platform-pip ${it.platform || ''}"></span>
            <span>${formatNum(it.views || 0)} views</span>
            <span>· ${formatNum(it.likes || 0)} likes</span>
            <span>· ${formatNum(it.comments || 0)} comments</span>
          </div>
        </div>
      </div>
    `).join('');
  }

  // Table
  let rows = items;
  if (insightsFilter !== 'all') rows = items.filter(r => (r.platform || '').toLowerCase() === insightsFilter);
  const tableEl = document.getElementById('insightsTable');
  if (rows.length === 0) {
    tableEl.innerHTML = `<div class="empty-state" style="padding:32px;"><div class="empty-text">No data for this filter.</div></div>`;
  } else {
    tableEl.innerHTML = `
      <div class="insights-row insights-row-head">
        <div>Title</div><div>Platform</div><div>Views</div><div>Likes</div><div>Comments</div><div>Published</div>
      </div>
      ${rows.map(r => `
        <div class="insights-row">
          <div class="cell-title">${escapeHtml(truncate(r.title || r.topic || 'Untitled', 60))}</div>
          <div><span class="platform-pip ${(r.platform || '').toLowerCase()}"></span> ${platformName(r.platform)}</div>
          <div>${formatNum(r.views || 0)}</div>
          <div>${formatNum(r.likes || 0)}</div>
          <div>${formatNum(r.comments || 0)}</div>
          <div class="text-muted">${r.published_at ? formatDateTime(r.published_at) : '—'}</div>
        </div>
      `).join('')}
    `;
  }
}

function filterInsights(platform, el) {
  insightsFilter = platform;
  document.querySelectorAll('#page-insights .filter-pill').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  renderInsights();
}

function platformName(p) {
  const map = { yt: 'YouTube', ig: 'Instagram', fb: 'Facebook' };
  return map[(p || '').toLowerCase()] || (p || '—');
}

// ==============================
// SCHEDULED QUEUE
// ==============================
function getScheduledQueue() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEYS.scheduledQueue)) || []; }
  catch { return []; }
}
function setScheduledQueue(list) {
  localStorage.setItem(STORAGE_KEYS.scheduledQueue, JSON.stringify(list));
}
function addToScheduledQueue(item) {
  const list = getScheduledQueue();
  list.unshift(item);
  setScheduledQueue(list);
}

function renderScheduled() {
  const list = getScheduledQueue();
  const upcoming = list.filter(i => new Date(i.publish_at) > new Date());
  const container = document.getElementById('scheduledList');
  if (!container) return;
  if (upcoming.length === 0) {
    container.innerHTML = `<div class="empty-state"><div class="empty-icon">🗓️</div><div class="empty-title">Nothing scheduled</div><div class="empty-text">Approve a content package with a date to schedule it.</div></div>`;
    return;
  }
  // Sort by publish date ascending
  upcoming.sort((a, b) => new Date(a.publish_at) - new Date(b.publish_at));
  container.innerHTML = `
    <div class="history-header">
      <div>Topic</div><div>Platforms</div><div>Status</div><div>Publish at</div>
    </div>
    ${upcoming.map(item => `
      <div class="history-item">
        <div>
          <div class="history-topic">${escapeHtml(item.topic || 'Untitled')}</div>
          <div class="history-date">Created ${new Date(item.decided_at).toLocaleDateString('en-IN')}</div>
        </div>
        <div class="history-platforms">
          <div class="platform-dot yt posted"></div>
          <div class="platform-dot ig posted"></div>
          <div class="platform-dot fb posted"></div>
        </div>
        <span class="badge badge-approved">🗓️ Scheduled</span>
        <div class="history-date"><strong>${formatDateTime(item.publish_at)}</strong></div>
      </div>
    `).join('')}
  `;
}

// ==============================
// SETTINGS
// ==============================
async function saveSettings() {
  const url = document.getElementById('n8nUrl').value.trim().replace(/\/$/, '');
  if (!url) { showToast('Please enter your n8n webhook URL', 'error'); return; }

  localStorage.setItem(STORAGE_KEYS.n8nUrl, url);
  const statusEl = document.getElementById('connectionStatus');
  statusEl.innerHTML = `<span class="status-dot"></span> URL saved! Try generating content to test the connection.`;
  showToast('n8n URL saved ✅', 'success');
  checkSetup();
}

function saveSharedKey() {
  const v = document.getElementById('sharedKey').value.trim();
  localStorage.setItem(STORAGE_KEYS.sharedKey, v);
  showToast(v ? 'Shared key saved 🔒' : 'Shared key cleared', 'success');
}

function saveChannelSettings() {
  const _v = (id) => { const el = document.getElementById(id); return el ? el.value : ''; };
  localStorage.setItem(STORAGE_KEYS.channelName, _v('channelName'));
  localStorage.setItem(STORAGE_KEYS.fbPageId, _v('fbPageId'));
  localStorage.setItem(STORAGE_KEYS.igAccountId, _v('igAccountId'));
  showToast('Channel info saved ✅', 'success');
}

// ==============================
// DATA EXPORT / CLEAR
// ==============================
function exportHistory() {
  const history = getHistory();
  if (history.length === 0) { showToast('No history to export', 'error'); return; }
  const blob = new Blob([JSON.stringify(history, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `little-ummah-history-${new Date().toISOString().split('T')[0]}.json`;
  a.click();
  URL.revokeObjectURL(url);
  showToast('History exported 📥', 'success');
}

function clearHistory() {
  if (!confirm('Are you sure? This will delete ALL content history from this browser.')) return;
  localStorage.removeItem(STORAGE_KEYS.history);
  renderHistory();
  renderDashboard();
  showToast('History cleared', 'info');
}

// ==============================
// PLATFORM TABS
// ==============================
function switchPlatformTab(platform, el) {
  document.querySelectorAll('.platform-tab').forEach(t => t.classList.remove('active'));
  el.classList.add('active');
  document.querySelectorAll('.platform-panel').forEach(p => p.classList.remove('active'));
  document.getElementById(`panel-${platform}`).classList.add('active');
}

// ==============================
// COPY TO CLIPBOARD
// ==============================
function copyField(elementId) {
  const el = document.getElementById(elementId);
  const text = el.value || el.textContent;
  navigator.clipboard.writeText(text).then(() => {
    const card = el.closest('.result-card') || el.closest('.form-group');
    const btn = card?.querySelector('.copy-btn');
    if (btn) {
      const original = btn.textContent;
      btn.textContent = 'Copied!';
      btn.classList.add('copied');
      setTimeout(() => { btn.textContent = original; btn.classList.remove('copied'); }, 1500);
    }
    showToast('Copied to clipboard 📋', 'success');
  });
}

function copyAllContent(index) {
  const history = getHistory();
  let filtered = history;
  if (historyFilter === 'approved') filtered = history.filter(h => h.decision === 'approved');
  if (historyFilter === 'rejected') filtered = history.filter(h => h.decision === 'rejected');

  const item = filtered[index];
  if (!item) return;

  const text = `
TOPIC: ${item.topic}
HOOK: ${item.hook}

VIDEO CONCEPT:
${item.video_concept}

SCRIPT:
${item.script}

YOUTUBE TITLE: ${item.youtube_title}
YOUTUBE DESCRIPTION:
${item.youtube_description}

YOUTUBE TAGS: ${item.youtube_tags}

INSTAGRAM CAPTION:
${item.instagram_caption}

FACEBOOK CAPTION:
${item.facebook_caption}

THUMBNAIL IDEA:
${item.thumbnail_idea}

BEST TIME TO POST: ${item.best_time_to_post}
  `.trim();

  navigator.clipboard.writeText(text).then(() => showToast('All content copied 📋', 'success'));
}

// ==============================
// UI HELPERS
// ==============================
function showLoading(show) { document.getElementById('loadingOverlay').classList.toggle('active', show); }

function showToast(message, type = 'info') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 4000);
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str == null ? '' : String(str);
  return div.innerHTML;
}

function truncate(str, maxLen) {
  if (!str) return '';
  return str.length > maxLen ? str.substring(0, maxLen) + '…' : str;
}

function formatNum(n) {
  n = Number(n) || 0;
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1).replace(/\.0$/, '') + 'M';
  if (n >= 1_000)     return (n / 1_000).toFixed(1).replace(/\.0$/, '') + 'K';
  return String(n);
}

function formatDateTime(iso) {
  try {
    const d = new Date(iso);
    return d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  } catch { return iso; }
}

function timeAgo(date) {
  const now = new Date();
  const diff = Math.floor((now - date) / 1000);
  if (diff < 60) return 'just now';
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 604800) return `${Math.floor(diff / 86400)}d ago`;
  return date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}


// ==============================
// INBOX — comment auto-reply
// ==============================
const DEFAULT_TOGGLES = { yt: 'review', ig: 'review' };
const DEFAULT_POLICY  = { max_age_hours: 48, daily_cap: 80, throttle_sec: 45 };

function getInboxToggles() {
  try {
    const t = JSON.parse(localStorage.getItem(STORAGE_KEYS.inboxToggles));
    return { ...DEFAULT_TOGGLES, ...(t || {}) };
  } catch { return { ...DEFAULT_TOGGLES }; }
}
function setInboxToggles(t) { localStorage.setItem(STORAGE_KEYS.inboxToggles, JSON.stringify(t)); }

function getInboxPolicy() {
  try {
    const p = JSON.parse(localStorage.getItem(STORAGE_KEYS.inboxPolicy));
    return { ...DEFAULT_POLICY, ...(p || {}) };
  } catch { return { ...DEFAULT_POLICY }; }
}
function setInboxPolicy(p) { localStorage.setItem(STORAGE_KEYS.inboxPolicy, JSON.stringify(p)); }

function getInboxCache() {
  try {
    const c = JSON.parse(localStorage.getItem(STORAGE_KEYS.inboxCache));
    return c || { pending: [], replied: [], blocked: [], fetched_at: null };
  } catch { return { pending: [], replied: [], blocked: [], fetched_at: null }; }
}
function setInboxCache(c) { localStorage.setItem(STORAGE_KEYS.inboxCache, JSON.stringify(c)); }

async function pushConfigToN8n() {
  if (!getBaseUrl()) return;
  try {
    await apiFetch(HOOKS.inboxConfig, {
      method: 'POST',
      body: JSON.stringify({ toggles: getInboxToggles(), policy: getInboxPolicy() }),
    });
  } catch (err) {
    console.warn('Could not push config to n8n:', err.message);
  }
}

function setToggle(platform, mode, el) {
  const toggles = getInboxToggles();
  toggles[platform] = mode;
  setInboxToggles(toggles);
  el.parentElement.querySelectorAll('.toggle-btn').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  showToast(`${platform.toUpperCase()} → ${mode === 'on' ? 'Auto-reply ON' : mode === 'review' ? 'Review only' : 'Off'}`, 'success');
  pushConfigToN8n();
}

function savePolicy() {
  const policy = {
    max_age_hours: Math.max(1, Math.min(168, +document.getElementById('policyMaxAge').value || 48)),
    daily_cap:     Math.max(10, Math.min(500, +document.getElementById('policyDailyCap').value || 80)),
    throttle_sec:  Math.max(10, Math.min(300, +document.getElementById('policyThrottle').value || 45)),
  };
  setInboxPolicy(policy);
  showToast('Auto-reply policy saved 🌙', 'success');
  pushConfigToN8n();
}

async function refreshInbox() {
  if (!getBaseUrl()) {
    showToast('Please configure your n8n URL in Settings first', 'error');
    return;
  }
  const btn = document.getElementById('refreshInboxBtn');
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Syncing…'; }

  try {
    // 1. Trigger live fetch from platforms (fails silently if webhook not yet created)
    try { await apiFetch(HOOKS.syncInbox, { method: 'POST' }); } catch (e) { console.warn('Sync webhook not ready:', e); }

    const res = await apiFetch(HOOKS.inbox, { method: 'GET' });
    const data = await res.json();
    const cache = {
      pending: data.pending || [],
      replied: data.replied || [],
      blocked: data.blocked || [],
      fetched_at: new Date().toISOString(),
    };
    setInboxCache(cache);
    showToast('Inbox synced ✨', 'success');
    renderInbox();
  } catch (err) {
    console.error('Inbox sync error:', err);
    showToast(`Could not sync inbox: ${err.message}`, 'error');
    renderInbox();
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = '↻ Refresh inbox'; }
  }
}

function applyTogglesToUI() {
  const toggles = getInboxToggles();
  document.querySelectorAll('.toggle-btns').forEach(group => {
    const p = group.dataset.platform;
    group.querySelectorAll('.toggle-btn').forEach(b => {
      b.classList.toggle('active', b.dataset.mode === toggles[p]);
    });
  });
}

function renderInbox() {
  applyTogglesToUI();
  const cache = getInboxCache();

  const stamp = document.getElementById('inboxStamp');
  stamp.textContent = cache.fetched_at
    ? `Last synced ${timeAgo(new Date(cache.fetched_at))}`
    : 'Not synced yet — click refresh.';

  // Mini-stats
  const today = new Date().toDateString();
  const repliedToday = cache.replied.filter(r => new Date(r.replied_at).toDateString() === today).length;
  const blockedToday = cache.blocked.filter(b => new Date(b.created_at || b.blocked_at).toDateString() === today).length;

  document.getElementById('miniPending').textContent = cache.pending.length;
  document.getElementById('miniReplied').textContent = repliedToday;
  document.getElementById('miniBlocked').textContent = blockedToday;

  // Sidebar badge
  const badge = document.getElementById('inboxBadge');
  if (badge) {
    if (cache.pending.length > 0) {
      badge.style.display = 'inline-flex';
      badge.textContent = cache.pending.length;
    } else {
      badge.style.display = 'none';
    }
  }

  renderInboxPanel('pending', cache.pending);
  renderInboxPanel('replied', cache.replied);
  renderInboxPanel('blocked', cache.blocked);
}

function switchInboxTab(tab, el) {
  inboxTab = tab;
  document.querySelectorAll('.inbox-tabs .platform-tab').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  document.querySelectorAll('#page-inbox .platform-panel').forEach(p => p.classList.remove('active'));
  document.getElementById(`inbox-${tab}`).classList.add('active');
}

function renderInboxPanel(kind, items) {
  const el = document.getElementById(`inbox-${kind}`);
  if (!el) return;

  if (!items || items.length === 0) {
    const msg = kind === 'pending' ? 'Inbox zero — all caught up 🌙' :
                kind === 'replied' ? 'No auto-replies yet today.' :
                                     'Nothing blocked. Alhamdulillah.';
    el.innerHTML = `<div class="empty-state"><div class="empty-icon">${kind === 'blocked' ? '🚫' : kind === 'replied' ? '✅' : '🌙'}</div><div class="empty-text">${msg}</div></div>`;
    return;
  }

  el.innerHTML = items.map(c => commentCardHTML(c, kind)).join('');
}

function commentCardHTML(c, kind) {
  const platformName = c.platform === 'yt' ? 'YouTube' : c.platform === 'ig' ? 'Instagram' : 'Facebook';
  const author = escapeHtml(c.author_name || c.author || 'Anonymous');
  const text = escapeHtml(c.text || c.comment || '');
  const when = timeAgo(new Date(c.created_at || c.timestamp || Date.now()));
  const onPost = escapeHtml(truncate(c.post_title || c.post_id || '', 50));

  if (kind === 'pending') {
    return `
      <div class="comment-card" data-id="${escapeHtml(c.id)}">
        <div class="comment-head">
          <div class="comment-meta">
            <span class="platform-pip ${c.platform}"></span>
            <strong>${author}</strong>
            <span class="comment-dim">on “${onPost}”</span>
            <span class="comment-dim">· ${when}</span>
          </div>
          ${c.reason ? `<span class="badge badge-rejected" title="${escapeHtml(c.reason)}">${escapeHtml(c.reason)}</span>` : ''}
        </div>
        <blockquote class="comment-text">${text}</blockquote>
        <label class="form-label" style="margin-top:8px;">Suggested reply <span class="opt">(edit before sending)</span></label>
        <textarea class="form-textarea reply-textarea" rows="3" id="reply-${escapeHtml(c.id)}">${escapeHtml(c.suggested_reply || '')}</textarea>
        <div class="btn-row btn-row-end mt-md">
          <button class="btn btn-ghost btn-sm" onclick="inboxAction('discard','${escapeHtml(c.id)}', '${c.platform}')">🗑️ Discard</button>
          <button class="btn btn-danger btn-sm" onclick="inboxAction('block','${escapeHtml(c.id)}', '${c.platform}')">🚫 Block user</button>
          <button class="btn btn-primary btn-sm" onclick="inboxAction('send','${escapeHtml(c.id)}', '${c.platform}')">✓ Send reply</button>
        </div>
      </div>`;
  }

  if (kind === 'replied') {
    return `
      <div class="comment-card comment-card-mini">
        <div class="comment-head">
          <div class="comment-meta">
            <span class="platform-pip ${c.platform}"></span>
            <strong>${author}</strong>
            <span class="comment-dim">· ${when}</span>
            <span class="badge badge-approved" style="margin-left:6px;">${c.auto ? 'Auto-replied' : 'Manually sent'}</span>
          </div>
        </div>
        <blockquote class="comment-text">${text}</blockquote>
        <div class="reply-shown">↳ ${escapeHtml(c.reply_text || '')}</div>
      </div>`;
  }

  if (kind === 'blocked') {
    return `
      <div class="comment-card comment-card-mini">
        <div class="comment-head">
          <div class="comment-meta">
            <span class="platform-pip ${c.platform}"></span>
            <strong>${author}</strong>
            <span class="comment-dim">· ${when}</span>
            ${c.reason ? `<span class="badge badge-rejected">${escapeHtml(c.reason)}</span>` : ''}
          </div>
          <button class="btn btn-ghost btn-sm" onclick="inboxAction('unblock','${escapeHtml(c.id)}', '${c.platform}')">↺ Approve anyway</button>
        </div>
        <blockquote class="comment-text">${text}</blockquote>
      </div>`;
  }
  return '';
}

async function inboxAction(action, id, platform) {
  if (!getBaseUrl()) {
    showToast('Please configure your n8n URL in Settings first', 'error');
    return;
  }

  let reply_text;
  if (action === 'send') {
    const txt = document.getElementById(`reply-${id}`);
    reply_text = txt ? txt.value.trim() : '';
    if (!reply_text) { showToast('Reply is empty', 'error'); return; }
  }

  try {
    const res = await apiFetch(HOOKS.inboxAction, {
      method: 'POST',
      body: JSON.stringify({ action, id, platform, reply_text }),
    });
    const result = await res.json().catch(() => ({}));

    // Optimistic UI update
    const cache = getInboxCache();
    const idx = cache.pending.findIndex(p => p.id === id);
    if (idx > -1) {
      const item = cache.pending.splice(idx, 1)[0];
      if (action === 'send') {
        cache.replied.unshift({ ...item, reply_text, replied_at: new Date().toISOString(), auto: false });
      } else if (action === 'block') {
        cache.blocked.unshift({ ...item, reason: 'manual block', blocked_at: new Date().toISOString() });
      }
    } else if (action === 'unblock') {
      const bidx = cache.blocked.findIndex(b => b.id === id);
      if (bidx > -1) cache.blocked.splice(bidx, 1);
    }
    setInboxCache(cache);
    renderInbox();

    const msg = action === 'send'    ? 'Reply sent 🤍' :
                action === 'discard' ? 'Comment discarded' :
                action === 'block'   ? 'User blocked' :
                                       'User unblocked';
    showToast(result.message || msg, action === 'block' ? 'info' : 'success');
  } catch (err) {
    console.error('Inbox action error:', err);
    showToast(`Action failed: ${err.message}`, 'error');
  }
}
