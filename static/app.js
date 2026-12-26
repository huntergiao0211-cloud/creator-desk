const $ = (id) => document.getElementById(id);
const accountQuery = new URLSearchParams(location.search).get('open_id');
const endpoint = (path) => { const q = new URLSearchParams(); if (accountQuery) q.set('open_id', accountQuery); const platform = $('platform')?.value; if (platform && path.endsWith('/videos')) q.set('platform', platform); return q.toString() ? `${path}?${q}` : path; };
const value = (v) => v === null || v === undefined ? '暂无权限' : v;
let currentUser = null;
let guideStep = 0;
let latestSources = [];

async function getJSON(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) { const error = new Error(body.detail || body.error || `请求失败（${response.status}）`); error.status = response.status; error.body = body; throw error; }
  return body;
}

const platformNames = { tiktok: 'TikTok', video_channels: '视频号', xiaohongshu: '小红书' };
function authExpired(error) { return [401, 404].includes(error?.status) || (error?.status === 502 && /token|授权|Bearer|access/i.test(error.message || '')); }
function emptyVideoMessage(platform) {
  if (platform === 'video_channels') return '尚未导入视频号数据，请从视频号助手导出 CSV 后上传';
  if (platform === 'xiaohongshu') return '尚未导入小红书数据，请从创作中心导出 CSV 后上传';
  return '暂无 TikTok 视频数据，请先完成账号授权或手动刷新';
}

function applySession(user) {
  currentUser = user;
  $('auth-user').textContent = `${user.username} · ${user.role}`;
  $('login-link').hidden = true;
  $('logout-button').hidden = false;
  $('tiktok-connect').hidden = !['operator', 'admin'].includes(user.role);
  document.querySelectorAll('.operator-only').forEach((node) => { node.hidden = !['operator', 'admin'].includes(user.role); });
  $('login-card').hidden = true;
  $('dashboard-body').hidden = false;
  maybeShowOnboarding(user);
}

function showLoggedOut() {
  currentUser = null;
  $('auth-user').textContent = '未登录';
  $('login-link').hidden = false;
  $('logout-button').hidden = true;
  $('tiktok-connect').hidden = true;
  document.querySelectorAll('.operator-only').forEach((node) => { node.hidden = true; });
  $('login-card').hidden = false;
  $('dashboard-body').hidden = true;
  $('onboarding-modal').hidden = true;
  $('data-info-modal').hidden = true;
}

const guideSteps = [
  { title: '先认识 3 个平台', body: '<p>TikTok 授权后可通过官方接口刷新；视频号和小红书通过后台 CSV 手动导入；抖音暂未接入。</p><ul><li>TikTok：点击“刷新数据”更新</li><li>视频号 / 小红书：导出 CSV 后上传</li><li>抖音：个人开发者权限受限，当前未接入</li></ul>' },
  { title: '如何导出并上传 CSV', body: '<p>在视频号助手的“数据中心 → 作品数据”或小红书创作中心的“笔记数据”导出 CSV，然后在看板下方选择文件上传。</p><p><a href="/import/templates/video_channels.csv">下载视频号模板</a> · <a href="/import/templates/xiaohongshu.csv">下载小红书模板</a></p>' },
  { title: '先看懂数据口径', body: '<p>小红书的“阅读量”是进入笔记的次数，不等于 TikTok 的“播放量”。跨平台指标只做参考，不要直接相加。</p><p>视频号和小红书是手动导入数据，需要定期重新导出上传。</p>' },
];

function onboardingKey(user) { return `content_data_desk_onboarding_seen:${user.username}`; }
function renderGuide() {
  const step = guideSteps[guideStep];
  $('onboarding-step').innerHTML = `<h3>${step.title}</h3>${step.body}`;
  document.querySelectorAll('.guide-progress i').forEach((node, index) => node.classList.toggle('active', index === guideStep));
  $('onboarding-next').textContent = guideStep === guideSteps.length - 1 ? '开始使用' : '下一步';
}
function closeOnboarding(user = currentUser) {
  $('onboarding-modal').hidden = true;
  if (user) { try { localStorage.setItem(onboardingKey(user), '1'); } catch (_) {} }
}
function maybeShowOnboarding(user) {
  let seen = false;
  try { seen = localStorage.getItem(onboardingKey(user)) === '1'; } catch (_) {}
  if (!seen) { guideStep = 0; renderGuide(); $('onboarding-modal').hidden = false; }
}
function renderDataInfo(items) {
  latestSources = items?.length ? items : [
    { label: 'TikTok', source_label: '接口同步', last_success_at: null, coverage_start: null, coverage_end: null },
    { label: '视频号', source_label: '手动导入', last_success_at: null, coverage_start: null, coverage_end: null },
    { label: '小红书', source_label: '手动导入', last_success_at: null, coverage_start: null, coverage_end: null },
  ];
  $('data-info-list').innerHTML = latestSources.map((item) => `<div class="data-info-row"><strong>${item.label}</strong><span>${item.source_label} · 最后更新：${relative(item.last_success_at)} · 覆盖：${item.coverage_start || '—'} 至 ${item.coverage_end || '—'}</span></div>`).join('');
}

function renderProfile(profile) {
  $('display-name').textContent = profile.display_name || '暂无权限';
  $('followers').textContent = value(profile.follower_count);
  if (profile.avatar_url) $('avatar').src = profile.avatar_url;
  $('notice').textContent = profile.notice || '';
}

function renderVideos(videos) {
  const body = $('video-rows');
  body.replaceChildren();
  for (const video of videos) {
    const row = document.createElement('tr');
    row.className = `sync-${video.sync_status || 'ok'}`;
    const cell = (text, tooltip = '') => {
      const td = document.createElement('td');
      td.textContent = text;
      if (tooltip) { td.title = tooltip; td.tabIndex = 0; td.setAttribute('aria-label', `${text}。${tooltip}`); }
      row.append(td); return td;
    };
    const cover = cell('—');
    if (video.cover && /^https?:\/\//i.test(video.cover)) {
      const img = document.createElement('img'); img.className = 'cover'; img.alt = '封面'; img.src = video.cover; cover.replaceChildren(img);
    }
    cell(video.title || '—');
    cell(video.published_at || video.create_time || '—');
    const xhs = video.platform === 'xiaohongshu';
    const note = video.source_note || '';
    cell(value(video.view_count), xhs ? `小红书为阅读量，与 TikTok 播放量语义不同。${note}` : '');
    for (const key of ['like_count', 'comment_count', 'share_count']) {
      const aggregate = xhs && video[key] == null && note.includes('合计值');
      cell(aggregate ? '—' : value(video[key]), aggregate ? '后台仅提供互动量合计' : '');
    }
    cell(relative(video.last_synced_at || video.fetched_at));
    cell(video.source_type === 'import' ? '手动导入' : '接口同步');
    body.append(row);
  }
  if (!videos.length) { const row = document.createElement('tr'); const td = document.createElement('td'); td.colSpan = 9; td.className = 'empty-state'; td.textContent = emptyVideoMessage($('platform')?.value); row.append(td); body.append(row); }
}

function relative(iso) { if (!iso) return '—'; const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 60000)); return minutes < 1 ? '刚刚' : `${minutes} 分钟前`; }
function renderSourceStatus(items) { renderDataInfo(items); $('source-status').innerHTML = items.map(x => `<div class="source-item"><strong>${x.label}</strong>：${x.source_label}；${x.schedule}；最后成功：${relative(x.last_success_at)}；覆盖：${x.coverage_start || '—'} 至 ${x.coverage_end || '—'}</div>`).join(''); }
function renderHistory(items) {
  const host = $('import-history'); host.replaceChildren();
  if (!items.length) { host.textContent = '暂无导入记录'; return; }
  const table = document.createElement('table');
  const head = table.createTHead().insertRow();
  for (const label of ['文件名', '平台', '成功 / 跳过 / 错误行', '导入人', '时间', '状态', '提示', '操作']) {
    const th = document.createElement('th'); th.textContent = label; head.append(th);
  }
  const body = table.createTBody();
  for (const item of items) {
    const row = body.insertRow();
    const labels = {video_channels: '视频号', xiaohongshu: '小红书'};
    for (const value of [item.file_name, labels[item.platform] || item.platform,
      `${item.imported_count} / ${item.skipped_count} / ${item.error_count || 0}`,
      item.imported_by || '历史记录', item.created_at,
      item.status === 'rolled_back' ? '已撤销' : item.status === 'committed' ? '已导入' : '旧版记录',
      (item.warnings || []).join('；') || '—']) {
      row.insertCell().textContent = value;
    }
    const action = row.insertCell();
    if (item.can_rollback) {
      const button = document.createElement('button'); button.className = 'button secondary'; button.textContent = '撤销';
      button.addEventListener('click', async () => {
        if (!window.confirm('撤销这次导入？新增记录会删除，被更新的记录会恢复。')) return;
        button.disabled = true;
        try { await getJSON(`/import/batches/${encodeURIComponent(item.import_batch_id)}/rollback`, {method: 'POST'}); await load(); }
        catch (error) { button.disabled = false; const message = document.createElement('span'); message.className = 'error'; message.textContent = error.message; action.append(message); }
      });
      action.append(button);
    }
  }
  host.append(table);
}

async function load() {
  $('status').textContent = '正在加载…'; $('account-error').textContent = ''; $('videos-error').textContent = ''; $('sync-alert').textContent = '';
  const profile = ($('platform')?.value && $('platform').value !== 'tiktok') || !accountQuery ? Promise.resolve() : getJSON(endpoint('/tiktok/profile')).then((p) => { renderProfile(p); if (p.sync_status === 'sync_error') $('sync-alert').textContent = `账号 ${p.display_name || ''} 的数据同步异常，最后成功时间为 ${p.last_synced_at || '未知'}。可能原因：授权失效或限流，请检查或稍后重试。`; }).catch((e) => { $('account-error').textContent = authExpired(e) ? '账号授权已失效，请联系管理员重新授权' : `账号信息加载失败：${e.message}`; });
  const videos = getJSON(endpoint('/tiktok/videos')).then(renderVideos).catch((e) => { $('videos-error').textContent = authExpired(e) && $('platform')?.value === 'tiktok' ? '账号授权已失效，请联系管理员重新授权' : `视频加载失败：${e.message}`; });
  const sources = getJSON('/data-sources/status').then(renderSourceStatus).catch((e) => { $('source-status').textContent = `状态加载失败：${e.message}`; });
  const history = getJSON('/import/history').then(renderHistory).catch((e) => { $('import-history').textContent = `历史加载失败：${e.message}`; });
  await Promise.all([profile, videos, sources, history]); $('status').textContent = '已更新';
}

async function loadSession() {
  try { applySession(await getJSON('/auth/me')); await load(); }
  catch (_) { showLoggedOut(); }
}

async function sync() {
  $('refresh').disabled = true; $('status').textContent = '正在刷新…';
  try { const result = await getJSON(endpoint('/tiktok/videos/sync'), { method: 'POST' }); if (result.error) throw new Error(result.error); await load(); }
  catch (e) { $('videos-error').textContent = authExpired(e) ? '账号授权已失效，请联系管理员重新授权' : `刷新失败：${e.message}`; $('status').textContent = '刷新失败'; }
  finally { $('refresh').disabled = false; }
}

$('login-form').addEventListener('submit', async (event) => {
  event.preventDefault(); $('login-error').textContent = '';
  try { await getJSON('/auth/login', { method: 'POST', body: new FormData(event.currentTarget) }); event.currentTarget.reset(); await loadSession(); }
  catch (e) { $('login-error').textContent = e.message; }
});
$('logout-button').addEventListener('click', async () => { await fetch('/auth/logout', { method: 'POST' }); showLoggedOut(); });
$('data-info-button').addEventListener('click', () => { renderDataInfo(latestSources); $('data-info-modal').hidden = false; });
$('data-info-close').addEventListener('click', () => { $('data-info-modal').hidden = true; });
$('data-info-modal').addEventListener('click', (event) => { if (event.target === $('data-info-modal')) $('data-info-modal').hidden = true; });
$('onboarding-next').addEventListener('click', () => { if (guideStep === guideSteps.length - 1) closeOnboarding(); else { guideStep += 1; renderGuide(); } });
$('onboarding-skip').addEventListener('click', () => closeOnboarding());
$('onboarding-close').addEventListener('click', () => closeOnboarding());
$('onboarding-modal').addEventListener('click', (event) => { if (event.target === $('onboarding-modal')) closeOnboarding(); });
$('refresh').addEventListener('click', sync);
$('platform')?.addEventListener('change', load);
function bindImport(prefix, platform, filter) {
  let reportFile = null;
  const fileInput = $(`${prefix}-file`), button = $(`${prefix}-import`), skip = $(`${prefix}-skip`);
  const message = $(`${prefix}-result`), errors = $(`${prefix}-errors`), report = $(`${prefix}-report`);
  const formFor = (file) => { const form = new FormData(); form.append('file', file); return form; };
  fileInput.addEventListener('change', () => {
    skip.checked = false; report.hidden = true; reportFile = null; errors.textContent = ''; message.textContent = '';
  });
  const showValidation = (result) => {
    message.textContent = `共 ${result.total} 行，有效 ${result.valid} 行，${result.errors.length} 个校验问题。`;
    errors.textContent = result.errors.slice(0, 100).map(e => `第 ${e.row} 行 · ${e.column}：${e.reason}`).join('\n');
    if (result.errors.length > 100) errors.textContent += '\n更多错误请下载报告。';
    report.hidden = !result.errors.length;
  };
  button.addEventListener('click', async () => {
    const file = fileInput.files[0];
    if (!file) { message.textContent = '请选择 CSV 文件'; return; }
    if (!/\.csv$/i.test(file.name) || file.size > 10 * 1024 * 1024) { message.textContent = '仅接受不超过 10MB 的 .csv 文件'; return; }
    button.disabled = true; reportFile = file;
    const skipSelected = skip.checked;
    try {
      const validation = await getJSON(`/import/${platform}/validate`, {method: 'POST', body: formFor(file)});
      showValidation(validation);
      if ((!skipSelected && validation.errors.length) || validation.valid === 0) {
        message.textContent += ' 未写入数据库，请修正后重传，或显式勾选跳过错误行。'; return;
      }
      const form = formFor(file); form.append('skip_errors', String(skipSelected));
      const response = await fetch(`/import/${platform}`, {method: 'POST', body: form});
      const result = await response.json();
      if (!response.ok) {
        if (result.errors) showValidation(result);
        throw new Error(result.detail || '校验未通过，未写入数据');
      }
      message.textContent = `已导入 ${result.imported} 条，跳过 ${result.skipped} 条。批次：${result.import_batch_id}。${result.warnings.join('；')}`;
      skip.checked = false; $('platform').value = filter; await load();
    } catch (error) { message.textContent = `导入失败：${error.message}`; }
    finally { button.disabled = false; }
  });
  report.addEventListener('click', async () => {
    if (!reportFile) return;
    report.disabled = true;
    try {
      const response = await fetch(`/import/${platform}/errors.csv`, {method: 'POST', body: formFor(reportFile)});
      if (!response.ok) throw new Error('报告下载失败，请重新校验文件');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a'); link.href = url; link.download = `${filter}-errors.csv`; document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { message.textContent = error.message; }
    finally { report.disabled = false; }
  });
}
bindImport('channels', 'video-channels', 'video_channels');
bindImport('xhs', 'xiaohongshu', 'xiaohongshu');
loadSession();
