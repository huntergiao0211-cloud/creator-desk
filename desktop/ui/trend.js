'use strict';

const metrics = ['views','likes','fans','saves','comments'];
const validCount = value => Number.isSafeInteger(value) && value>=0;
function metric(data,key) {
  const profile = data.profile || {};
  if (key==='fans' && !validCount(profile.fans) && validCount(profile.fanIndex)) key='fanIndex';
  if (validCount(profile[key])) {
    return {key,value:profile[key],at:data.fieldAt?.[key] || data.accountAt,
      origin:key==='fanIndex'?'官网指数':'官网账号',basis:key};
  }
  const rows = (data.rows || []).filter(row=>validCount(row[key]));
  if (key==='fans' || !rows.length) return {key,value:null};
  const n = rows.length, total = data.total;
  const full = n===total && n===data.rows.length;
  const origin = full ? '全部 '+n+' 条' : '已读 '+n+(total>=n ? '/'+total : '')+' 条';
  return {key,value:rows.reduce((sum,r)=>sum+r[key],0),at:data.worksAt,origin,derived:true,
    partial:n<data.rows.length || total>n, basis:full?'all':'sample:'+sampleKey(rows)};
}

// Keep only a short set identifier in history. Reordering the same works is harmless.
function sampleKey(rows) {
  const keys = rows.map(r=>JSON.stringify([r.title,r.date])).sort();
  let hash = 2166136261;
  for (const key of keys) for (let i=0;i<key.length;i++) hash = Math.imul(hash^key.charCodeAt(i),16777619);
  return hash>>>0;
}
function remember(data) {
  data.history ||= {};
  for (const key of metrics) {
    const m = metric(data,key);
    if (m.value==null || !m.at) continue;
    let history = data.history[key] || [];
    const last = history.at(-1);
    if (last && last.at>=m.at) continue;
    // A platform total, an index and an observed subset are different time series.
    if (last && last.basis!==m.basis) history = [];
    history.push({at:m.at,value:m.value,basis:m.basis});
    data.history[key] = history.filter(p=>p.at>=m.at-30*86400000).slice(-720);
  }
}
function drawTrend() {
  $('trends').hidden = !ids.some(id=>state[id].data.updated);
  const id = $('trendSite').value, data = state[id].data;
  const key = $('trendMetric').value, m = metric(data,key);
  const labels = {views:sites[id].views.slice(1), likes:'获赞', fans:'粉丝数', fanIndex:'粉丝指数', saves:'收藏', comments:'评论'};
  for (const option of $('trendMetric').options) option.textContent = labels[option.value==='fans' && data.profile?.fans==null && data.profile?.fanIndex!=null?'fanIndex':option.value];
  const cutoff = Date.now() - Number($('trendPeriod').value)*86400000;
  const series = (data.history[key] || []).filter(p=>p.at>=cutoff && p.basis===m.basis);
  const diff = series.length>1 ? series.at(-1).value-series[0].value : null;
  $('latest').textContent = showNumber(m.value);
  $('change').textContent = diff==null ? '' : '较期内首条 '+(diff>0?'+':'')+showNumber(diff);
  $('change').className = diff<0 ? 'decrease' : '';
  $('basis').textContent = m.value==null ? '暂无记录' : m.origin+(m.derived?'合计':'')+' · '+time(m.at);
  plot(series);
  const rankKey = key==='fans'?'views':key;
  const top = (data.rows || []).filter(row=>validCount(row[rankKey]))
    .sort((a,b)=>b[rankKey]-a[rankKey]).slice(0,3);
  $('rankLabel').textContent = sites[id].title+' · 作品'+labels[rankKey]+'排行';
  $('rank').replaceChildren();
  if (!top.length) $('rank').append(element('p','muted','尚未读到作品'+labels[rankKey]));
  for (const row of top) {
    const bar = element('div','bar');
    const title = element('span','',row.title);
    title.title = row.title;
    const fill = element('i');
    fill.style.width = (100*row[rankKey]/(top[0][rankKey]||1))+'%';
    bar.append(title,element('b','',showNumber(row[rankKey])),fill);
    $('rank').append(bar);
  }
}
function plot(points) {
  const box = $('line');
  box.replaceChildren();
  if (points.length<2) {
    box.append(element('p','placeholder',points.length ?
      '已记录起点，下次更新后显示变化' : '这段时间还没有可对比的数据'));
    return;
  }
  const start=points[0].at, end=points.at(-1).at;
  const values=points.map(p=>p.value), low=Math.min(...values), high=Math.max(...values);
  const x = p=>100*(p.at-start)/(end-start);
  const y = p=>high===low?50:90-80*(p.value-low)/(high-low);
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 100 100');
  svg.setAttribute('preserveAspectRatio','none');
  svg.setAttribute('role','img');
  svg.setAttribute('aria-label',points.length+' 次记录，最低 '+low+'，最高 '+high);
  const line = document.createElementNS(svg.namespaceURI,'polyline');
  line.setAttribute('points',points.map(p=>x(p)+','+y(p)).join(' '));
  line.setAttribute('vector-effect','non-scaling-stroke');
  svg.append(line);
  const chart=element('div','chart');
  const dot=element('span','point'), tip=element('span','tip');
  function highlight(p, hover) {
    dot.style.left=x(p)+'%';
    dot.style.top=y(p)+'%';
    tip.hidden=!hover;
    tip.style.left=Math.min(78,Math.max(22,x(p)))+'%';
    tip.textContent=time(p.at)+'  ·  '+showNumber(p.value);
  }
  chart.onpointermove=e=>{
    const rect=chart.getBoundingClientRect(), cursor=100*(e.clientX-rect.left)/rect.width;
    highlight(points.reduce((a,b)=>Math.abs(x(a)-cursor)<Math.abs(x(b)-cursor)?a:b),true);
  };
  chart.onpointerleave=()=>highlight(points.at(-1),false);
  highlight(points.at(-1),false);
  chart.append(svg,dot,tip);
  const axis = element('div','axis');
  axis.append(element('span','',time(start)),element('span','',points.length+' 次记录'),element('span','',time(end)));
  const scale = element('div','scale');
  scale.append(element('span','',showNumber(high)));
  if (low!==high) scale.append(element('span','',showNumber(low)));
  box.append(scale,chart,axis);
}
