'use strict';
const $ = id => document.getElementById(id);
const sites = {
  xhs: {title:'小红书', logo:'小红书', views:'总观看量'},
  dy:  {title:'抖音', logo:'♪', views:'总播放量'},
  hey: {title:'小黑盒', logo:'⬡', views:'总浏览量'},
  mys: {title:'米游社', logo:'米', views:'总浏览量'},
};
const ids = Object.keys(sites);
const bridge = window.chrome?.webview;
const state = {};
let filter = 'all', order = '', direction = -1;
const showNumber = n => n == null ? '—' : n.toLocaleString('zh-CN');
const time = t => t ? new Date(t).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}) : '尚未更新';
const statuses = {
  idle:'未连接', loading:'更新中', complete:'已更新', login:'需重新登录',
  unknown:'未识别到数据', network:'连接失败', cached:'上次记录', partial:'部分更新'
};
function element(tag, cls, label) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (label != null) el.textContent = label;
  return el;
}
function button(label, cls, action) {
  const el = element('button',cls,label);
  el.addEventListener('click',action);
  return el;
}
function readCache(id) {
  try {
    const data = JSON.parse(localStorage.getItem('creator.v1.'+id)) || {};
    // Older versions sometimes saved the creator homepage as the works URL.
    if (isOverview(id,data.works)) {
      const path = new URL(data.works).pathname;
      delete data.works;
      if (!data.layouts?.[path]?.list) {
        data.rows = (data.rows || []).filter(row=>!/^(笔记数据总览|曝光数|曝光量|数据中心|作品数据总览|笔记数据|数据概览|笔记数据概览)$/.test(row.title));
        if (!data.rows.length) delete data.worksAt;
      }
    }
    return data;
  }
  catch { return {}; }
}
function isOverview(id,url) {
  return id==='xhs' && /\/new\/home\/?(?:[?#]|$)/.test(url) ||
         id==='dy' && /\/creator-micro\/home\/?(?:[?#]|$)/.test(url);
}
function exportSnapshot() {
  if (!bridge || !ids.some(id => state[id].data.updated)) return;
  const stamp = ms => Number.isFinite(ms) && Math.abs(ms) < 8.64e15 - 28800000
    ? new Date(ms + 28800000).toISOString().replace('Z','+08:00') : null;
  const count = n => Number.isSafeInteger(n) && n >= 0 ? n : null;
  // Only copy display fields. Free text can itself contain links or pasted credentials.
  const sensitive = /:\/\/|www\.|[?&][^\s]*=|(?:cookie|token|authorization|password|passwd|secret|api[_-]?key|session[_-]?id|密码|密钥|口令)\s*["']?\s*[:=：]|\bbearer\s+\S+|\beyJ[\w-]+\.[\w-]+\.[\w-]+/i;
  const clean = s => typeof s === 'string' && s.trim() && !sensitive.test(s) ? s : null;
  const platforms = {};
  for (const id of ids) {
    const data = state[id].data, p = data.profile || {};
    platforms[id] = {
      title: sites[id].title, views_label: sites[id].views,
      updated_at: stamp(data.updated), account_updated_at: stamp(data.accountAt),
      works_updated_at: stamp(data.worksAt),
      profile: {name:clean(p.name), fans:count(p.fans), views:count(p.views), likes:count(p.likes)},
      works: (data.rows || []).map(row => ({
        title:clean(row.title), type:clean(row.type), date:clean(row.date),
        views:count(row.views), view_label:clean(row.viewLabel), likes:count(row.likes),
        saves:count(row.saves), comments:count(row.comments)
      }))
    };
  }
  const snapshot = JSON.stringify({schema_version:1, exported_at:stamp(Date.now()), platforms});
  try { bridge.postMessage({action:'export_snapshot', snapshot}); }
  catch { /* Export is optional when the native window is closing. */ }
}
function request(id,action) {
  const item = state[id];
  if (item.status === 'loading') return;
  if (!bridge) {
    $('alert').textContent = '请从 Windows 桌面打开创作看板，以使用官方登录窗口。';
    $('alert').hidden = false;
    return;
  }
  item.read = new Set();
  if (action==='refresh') {
    item.status = 'loading';
    drawCards();
  }
  bridge.postMessage({id,action,account:item.data.account || '',works:item.data.works || '',
    layouts:JSON.stringify(item.data.layouts || {})});
}
function receive({data:msg}) {
  const {id,status,result,page} = msg;
  const item = state[id];
  if (!item) return;
  const data = item.data;
  if (result?.state === 'data') {
    const now = Date.now();
    if (page && result.path?.startsWith('/')) {
      data.layouts ||= {};
      data.layouts[result.path] = result.layout;
    }
    if (result.hasProfile) {
      data.profile ||= {};
      data.fieldAt ||= {};
      for (const key of ['name','fans','fanIndex','views','likes']) {
        if (result.profile[key]!=null && result.profile[key]!=='') {
          data.profile[key] = result.profile[key];
          data.fieldAt[key] = now;
          item.read.add(key);
        } else if (data.profile[key]!=null) data.fieldAt[key] ??= data.accountAt;
      }
      data.accountAt = now;
      item.read.add('account');
      if (page && !/\/(note-manager|content\/manage|following\/follower)\/?$/.test(page)) data.account = page;
    }
    // A lazy list can time out partway through. Keep the previous complete list in that case.
    const truncated = result.total>result.works?.length && data.total===result.total && data.rows?.length===data.total;
    if (result.works?.length && !truncated) {
      data.rows = result.works;
      data.total = result.total ?? null;
      data.worksAt = now;
      item.read.add('works');
      if (page && !isOverview(id,page)) data.works = page;
    }
    data.updated = Math.max(data.accountAt || 0,data.worksAt || 0);
    remember(data);
    try {
      localStorage.setItem('creator.v1.'+id,JSON.stringify(data));
      exportSnapshot();
    }
    catch {
      $('alert').textContent = '本次数据未能保存到本机，请检查磁盘空间。';
      $('alert').hidden = false;
    }
  }
  if (status==='saved' || status==='complete') {
    const allRead = ['fans','views','likes'].every(key=>{
      const m = metric(data,key);
      return m.value!=null && m.key!=='fanIndex' && item.read.has(m.derived?'works':m.key) && !m.partial;
    });
    item.status = allRead && item.read.has('works') ? 'complete' : 'partial';
  } else item.status = status==='part' ? 'loading' : status;
  if (status==='saved') {
    filter = id;
    $('trendSite').value = id;
    $('search').value = '';
    if (id==='xhs' || id==='dy') request(id,'refresh');
  }
  drawCards();
  drawTrend();
  drawTable();
}
function drawCards() {
  const connected = ids.filter(id=>state[id].data.updated);
  const pending = ids.filter(id=>state[id].status==='loading');
  $('summary').textContent = pending.length ? '正在更新 '+pending.map(id=>sites[id].title).join('、') :
    connected.length ? connected.length+' 个平台已保存数据 · 打开时自动尝试更新' : '首次使用，请选择平台登录';
  $('refresh').disabled = !connected.length || pending.length>0;
  $('cards').replaceChildren();
  for (const id of ids) {
    const site = sites[id], {data,status} = state[id], profile = data.profile || {};
    const card = element('article','card '+id);
    const title = element('div','platform');
    const name = element('div','name');
    name.append(element('strong','',site.title));
    if (profile.name) name.append(element('span','nickname',profile.name));
    title.append(element('span','logo',site.logo),name,element('span','status '+status,statuses[status]));
    const metrics = element('div','metrics');
    for (const [key,label] of [['fans','粉丝数'],['views',site.views],['likes','总获赞']]) {
      const cell = element('div');
      const m = metric(data,key);
      const value = element('strong','',showNumber(m.value));
      const caption = m.key==='fanIndex' ? '粉丝指数' : m.derived ? label.replace(/^总|量$/g,'')+'合计' : label;
      const origin = m.value==null ? '未读到' : m.origin;
      value.title = caption+' · '+origin+' · '+time(m.at);
      const note = element('small','',origin);
      if (status!=='loading' && m.at && !state[id].read.has(m.derived?'works':m.key) && status!=='cached') {
        note.textContent = '上次记录';
        note.className = 'stale';
      }
      note.title = value.title;
      cell.append(element('span','',caption),value,note);
      metrics.append(cell);
    }
    const bottom = element('div','bottom');
    const login = button(status==='login' ? '重新登录' : data.updated ? '打开官网' : '登录官网','connect',()=>request(id,'open'));
    login.disabled = status==='loading';
    const stamp = element('span','time',time(data.updated));
    stamp.title = '账号 '+time(data.accountAt)+' · 作品 '+time(data.worksAt);
    bottom.append(stamp,login);
    if (data.updated) {
      const update = button('↻','one',()=>request(id,'refresh'));
      update.title = '更新'+site.title;
      update.setAttribute('aria-label',update.title);
      update.disabled = status==='loading';
      bottom.append(update);
    }
    card.append(title,metrics,bottom);
    if (status==='partial' && !state[id].read.has('works') || status==='unknown' || status==='network' || status==='login') {
      card.append(element('p','problem',({partial:'未读到作品，请打开官网核对作品列表。',unknown:'打开官网，进入本人的作品或数据页。',network:'官网暂时无法连接，请稍后重试。',login:'请在官方页面重新登录或完成验证。'})[status]));
    }
    $('cards').append(card);
  }
}
function choose(id) {
  filter = id;
  if (id!=='all') { $('trendSite').value = id; drawTrend(); }
  order = '';
  $('search').value = '';
  drawTable();
}
function drawTable() {
  $('tabs').replaceChildren();
  for (const id of ['all',...ids]) {
    const tab = button(id==='all'?'全部':sites[id].title,filter===id?'active':'',()=>choose(id));
    tab.setAttribute('aria-pressed',filter===id);
    $('tabs').append(tab);
  }
  const q = $('search').value.trim().toLowerCase();
  const rows = ids.filter(id=>filter==='all'||id===filter)
    .flatMap(id=>(state[id].data.rows||[]).map(row=>({...row,id})))
    .filter(r=>r.title.toLowerCase().includes(q));
  if (order) rows.sort((a,b)=>a[order]==null ? (b[order]==null?0:1) : b[order]==null ? -1 : direction*(a[order]-b[order]));
  document.querySelectorAll('[data-sort]').forEach(btn=>{
    const active = btn.dataset.sort===order;
    btn.disabled = filter==='all';
    btn.title = filter==='all' ? '选择单个平台后可排序' : '按此列排序';
    btn.dataset.dir = active ? direction>0?' ↑':' ↓' : '';
  });
  $('works').replaceChildren();
  for (const row of rows) {
    const tr = element('tr');
    const name = element('td','work-title');
    name.append(element('strong','',row.title));
    const info = [row.type,'更新于 '+time(state[row.id].data.worksAt)].filter(Boolean);
    name.append(element('span','',info.join(' · ')));
    const source = element('td');
    source.append(element('span','tag '+row.id,sites[row.id].title));
    tr.append(name,source,element('td','date',row.date||'—'));
    for (const key of ['views','likes','saves','comments']) {
      const cell = element('td','',showNumber(row[key]));
      if (key==='views') cell.title = row.viewLabel || '以平台原始口径为准';
      tr.append(cell);
    }
    $('works').append(tr);
  }
  const missing = !rows.length;
  $('empty').hidden = !missing;
  if (missing) {
    const target = filter==='all' ? ids.find(id=>state[id].data.updated) : filter;
    $('emptyTitle').textContent = q?'没有匹配的作品':target?'还没有读取到作品':'连接你的第一个创作账号';
    $('emptyText').textContent = q?'换个关键词，或清除当前搜索。':target?
      '打开'+sites[target].title+'官网，进入本人的作品列表，点击“读取此页并返回”。':'从上方任选一个平台登录，作品和互动数据会显示在这里。';
    $('emptyAction').textContent = q?'清除搜索':target?'打开'+sites[target].title:'查看连接步骤';
    $('emptyAction').disabled = !q && target && state[target].status==='loading';
    $('emptyAction').onclick = () => {
      if (q) { $('search').value=''; drawTable(); }
      else if (target) request(target,'open');
      else $('instructions').showModal();
    };
  }
  $('range').textContent = '已显示 '+rows.length+' 条作品'+(filter!=='all' && state[filter].data.worksAt ? ' · 作品更新于 '+time(state[filter].data.worksAt) : '');
}
for (const id of ids) {
  const data = readCache(id);
  remember(data);
  state[id] = {data,read:new Set(),status:data.updated?'cached':'idle'};
  $('trendSite').add(new Option(sites[id].title,id));
}
$('trendSite').value = ids.find(id=>state[id].data.rows?.length) || ids.find(id=>state[id].data.updated) || ids[0];
for (const control of ['trendSite','trendMetric','trendPeriod']) $(control).onchange = drawTrend;
$('today').textContent = new Date().toLocaleDateString('zh-CN',{year:'numeric',month:'long',day:'numeric',weekday:'long'});
$('search').oninput = drawTable;
$('help').onclick = ()=>$('instructions').showModal();
$('got').onclick = document.querySelector('.close').onclick = ()=>$('instructions').close();
document.querySelectorAll('[data-sort]').forEach(btn=>btn.onclick = () => {
  direction = order===btn.dataset.sort ? -direction : -1;
  order = btn.dataset.sort;
  drawTable();
});
function refreshAll() { for (const id of ids) if (state[id].data.updated) request(id,'refresh'); }
$('refresh').onclick = refreshAll;
bridge?.addEventListener('message',receive);
drawCards();
drawTrend();
drawTable();
exportSnapshot();
if (bridge) refreshAll();
