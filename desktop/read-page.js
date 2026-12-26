function readCreatorPage(id, manual, layouts) {
  const hosts = {xhs:'creator.xiaohongshu.com',dy:'creator.douyin.com',hey:'www.xiaoheihe.cn',mys:'www.miyoushe.com'};
  const empty = {state:'unknown'};
  if (location.protocol==='chrome-error:') return {state:'network'};
  if (location.protocol !== 'https:' || location.hostname !== hosts[id] || !document.body) return empty;
  const text = el => (el?.innerText || '').trim();
  const lines = el => text(el).split(/\n+/).map(s => s.trim()).filter(Boolean);
  const page = text(document.body);
  if (document.querySelector('#main-frame-error,.interstitial-wrapper .error-code') && /ERR_[A-Z_]+/.test(page))
    return {state:'network'};
  if (/\/(login|passport)(\/|$)/i.test(location.pathname) || /扫码登录|扫码登陆|短信登录|验证码登录|登录后查看|请先登录|登录即(代表|表示)?同意|请完成安全验证|滑块验证|请完成验证/.test(page) ||
      (/创作者的一站式创作与服务平台/.test(page) && /登\s*录/.test(page))) return {state:'login'};
  if (!page) return empty;
  const path = location.pathname + (location.hash.startsWith('#/') ? location.hash.split('?')[0] : '');
  if (id==='dy' && path==='/creator-micro/data/following/follower') {
    // Only the aggregate tab is relevant. Do not read individual follower cards.
    const tabs = text(document.querySelector('[class*="fans-tabs-"]'));
    const match = tabs.match(/(?:^|\s)(?:全部|我的)?粉丝\s*[（(]([\d,]+)[）)]/);
    if (!match) return empty;
    const fans = Number(match[1].replace(/,/g,''));
    if (!Number.isSafeInteger(fans)) return empty;
    return {state:'data',profile:{fans},hasProfile:true,works:[],layout:{},path,loadingMore:false};
  }
  const choice = manual && window.__deskPick;
  const home = (id==='xhs' && /^\/new\/home\/?$/.test(path)) ||
               (id==='dy' && /^\/creator-micro\/home\/?$/.test(path));
  const community = ['hey','mys'].includes(id);
  // A community feed or a recommendation list must never be mistaken for the user's works.
  if (community && (/^\/(app\/bbs(\/home)?|ys(\/home\/0)?)?\/?$/.test(location.pathname) && !location.hash ||
      !manual && !layouts?.[path] && !/user|center|personal|author|creator|profile|my-post|my\/|space|\/me\b/i.test(location.pathname+location.hash) &&
      !/我的作品|我的帖子|我的文章|我的动态|个人主页|作品管理|创作中心/.test(page))) return empty;
  const clean = s => s.replace(/[\s：:]/g,'').replace(/[（(](次|个|人)[）)]$/,'');
  const number = s => {
    const m = s.replace(/[,，\s]/g,'').match(/^(\d+(?:\.\d+)?)(万|亿|[wWkK])?(次|个|人)?$/);
    if (!m) return null;
    const value = Number(m[1]) * ({万:1e4,亿:1e8,w:1e4,W:1e4,k:1e3,K:1e3}[m[2]] || 1);
    return Number.isSafeInteger(Math.round(value)) && (m[2] || Number.isInteger(value)) ? Math.round(value) : null;
  };
  const aliases = {
    views: ['播放量','播放次数','播放数','播放','观看量','观看次数','观看数','阅读量','阅读数','阅读','浏览量','浏览次数','浏览数','浏览'],
    likes: ['点赞量','点赞数','点赞','获赞数','获赞','喜欢数','赞数','赞'],
    saves: ['收藏量','收藏数','收藏','被收藏数'],
    comments: ['评论量','评论数','评论','回复数','回复'],
    fans: ['粉丝总数','粉丝数量','粉丝数','粉丝量','粉丝']
  };
  function field(label) {
    const t = clean(label).replace(/^(累计|总计|全部|总)/,'');
    return Object.keys(aliases).find(key => aliases[key].includes(t));
  }
  const visible = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  function labeled(root, account = false) {
    const values = {}, labels = {};
    const keep = (label, value) => {
      const key = field(label);
      if (!key || value == null || key in values) return;
      if (account && key !== 'fans' && !/^(累计|总)|^获赞(数)?$/.test(clean(label))) return;
      values[key] = value;
      labels[key] = clean(label).slice(0,16);
    };
    for (const el of root.querySelectorAll('span,div,p,small,strong,em,b,dt,dd,li,button,i')) {
      if (el.childElementCount > 4 || el.textContent.length > 46 || !visible(el)) continue;
      if (account && el.closest('table,[role="table"],article,.note-card,.mhy-account-center-post-card,[class*="work-item"],[class*="note-item"],[class*="video-item"],[class*="post-item"]')) continue;
      const s = text(el);
      const pair = s.match(/^([一-龥]{1,10})[\s:：]*([\d,.，]+[万亿wWkK]?)$/) || s.match(/^([\d,.，]+[万亿wWkK]?)[\s:：]*([一-龥]{1,10})$/);
      if (pair) {
        const reverse = /^\d/.test(pair[1]);
        keep(pair[reverse ? 2 : 1],number(pair[reverse ? 1 : 2]));
      }
      if (!field(s)) continue;
      const group = el.parentElement;
      if (!group || group.childElementCount > 5) continue;
      const items = lines(group);
      if (items.length > 5 || items.filter(field).length !== 1) continue;
      const candidates = items.map(number).filter(v=>v != null);
      if (candidates.length === 1) keep(s,candidates[0]);
    }
    if (!account) {
      for (const icon of root.querySelectorAll('svg, use, img, i, [aria-label], [title], [class*="count"], [class*="Count"], [class*="icon"], [data-icon]')) {
        if (!visible(icon)) continue;
        const label = icon.getAttribute('aria-label') || icon.getAttribute('title') || icon.getAttribute('alt') || '';
        const kind = [icon.getAttribute('class'),icon.getAttribute('data-icon'),icon.getAttribute('href'),icon.getAttribute('xlink:href')].join(' ');
        const key = field(label) || (/collect|favorite|bookmark|star-count/i.test(kind) ? 'saves' :
          /comment|reply/i.test(kind) ? 'comments' : /digg|thumb|like-count|icon[-_](like|zan)|likeCount/i.test(kind) ? 'likes' :
          /(?:play|read|view)[-_]?count|icon[-_](?:play|eye|view|read|browse)|\beye\b/i.test(kind) ? 'views' : null);
        if (!key || key === 'fans' || key in values) continue;
        const value = number(text(icon)) ?? number(text(icon.closest('svg')?.parentElement || icon.parentElement));
        if (value != null) { values[key] = value; labels[key] = field(label) ? label : ''; }
      }
    }
    return {...values, viewLabel:labels.views || null};
  }

  const header = id==='dy' ? document.querySelector('[class*="statics-"]:has(>[class*="statics-item-"])') :
    id==='xhs' ? document.querySelector('.static.description-text') : null;
  const profile = labeled(header || document.body,true);
  if (id==='dy' && header) {
    const index = text(header).match(/粉丝指数\s*([\d,.万亿]+)/);
    if (index) profile.fanIndex = number(index[1]);
  }
  if (id==='hey') {
    const likes = number(text(document.querySelector('.user-profile-wrapper .thumbs-up-box span')));
    if (likes!=null) profile.likes = likes;
  }
  const nick = document.querySelector('[class*="user-name"],[class*="userName"],[class*="nickname"],[class*="nick-name"],[class*="account-name"],[class*="authorName"]');
  if (nick && visible(nick) && text(nick).length < 40 && !/\n|登录/.test(text(nick))) profile.name = text(nick);
  const works = [], seen = new Set();
  const datePattern = /(?:20\d\d[-/.年])?\d{1,2}[-/.月]\d{1,2}日?(?:\s+\d\d?:\d\d(?::\d\d)?)?/;
  function add(root, rawTitle, counts, date) {
    const title = rawTitle?.trim().slice(0,180);
    if (!title || !['views','likes','comments','saves'].some(k=>counts[k]!=null)) return;
    if (field(title) || number(title)!=null || /^(删除|编辑|置顶|已发布|公开|查看数据|操作|发布时间|数据分析|作品管理)$/.test(title)) return;
    const link = root.querySelector('a[href*="/article/"],a[href*="/video/"],a[href*="/post/"],a[href*="/explore/"]');
    const key = (id==='hey' && root.matches('a[href]') && root.pathname!==location.pathname ?
      root.pathname : link?.pathname) || title+'|'+(date || '');
    if (seen.has(key) || works.length>=150) return;
    seen.add(key);
    const type = /图文|图片笔记|图集/.test(text(root)) ? '图文' : /视频|播放量/.test(text(root)) ? '视频' : '';
    works.push({title,date:date || null,type,...counts});
  }
  for (const table of document.querySelectorAll('table,[role="table"],[role="grid"],.arco-table,.semi-table,.el-table')) {
    if (!visible(table)) continue;
    const headers = [...table.querySelectorAll('thead th,[role="columnheader"],.el-table__header th')].map(e=>lines(e)[0] || '');
    const col = headers.findIndex(h=>/标题|作品名称|作品信息|视频信息|笔记名称|笔记信息|作品内容|稿件|文章标题|^作品$|^笔记$/.test(h));
    if (col < 0) continue;
    for (const row of table.querySelectorAll('tbody tr,[role="row"]')) {
      if (!visible(row)) continue;
      const cells = [...row.querySelectorAll('td,[role="cell"],[role="gridcell"]')];
      const counts = {};
      headers.forEach((label,i) => {
        const k = field(label);
        if (!k || k==='fans') return;
        const v = number(lines(cells[i])[0] || '');
        if (v!=null) { counts[k]=v; if(k==='views') counts.viewLabel = clean(label); }
      });
      add(row, lines(cells[col])[0], counts, text(row).match(datePattern)?.[0]);
    }
  }
  const cardSelector = 'article,[class*="note-item"],[class*="note-card"],[class*="video-item"],[class*="video-card"],[class*="post-card"],[class*="post-item"],[class*="work-item"],[class*="content-item"],[class*="article-item"],[class*="card-wrapper"],[class*="item-card"],[class*="noteItem"],[class*="videoCard"],[class*="cardBox"],[class*="postCard"],[class*="post-list__item"],[class*="link-item"],[class*="aweme-item"]';
  let total = null, loadingMore = false;
  // Home can render placeholder zeroes while loading the actual account.
  if (id==='xhs' && home && header && profile.fans===0 && !profile.name && !manual) return empty;
  if (id==='hey' && path.includes('/user/profile/')) {
    for (const card of document.querySelectorAll('.user-profile-moment-item,.user-profile-article-item')) {
      if (!visible(card) || card.parentElement.closest('.user-profile-moment-item,.user-profile-article-item')) continue;
      const name = lines(card.querySelector('.bbs-content__title,.article-title .title'))[0] ||
        lines(card.querySelector('.bbs-content__content'))[0];
      const counts = labeled(card);
      const value = selector=>number(text(card.querySelector(selector)));
      counts.comments = value('.content-list__comment-cnt,.comment-box .comment span') ?? counts.comments;
      counts.likes = value('.content-list__like-cnt') ?? counts.likes;
      // Some profile cards bind a view count but only render likes and comments.
      // Read only counters on that rendered work, never global app or session state.
      let component = card.__vueParentComponent;
      for (let depth=0; component && depth<4; depth++,component=component.parent) {
        const props = component.props;
        const post = props?.moment?.link || props?.moment || props?.link;
        if (!post || typeof post!=='object') continue;
        const count = n=>typeof n==='string' || typeof n==='number' ? number(String(n)) : null;
        counts.views ??= count(post.view_num ?? post.viewNumber ?? post.click);
        counts.likes ??= count(post.link_award_num);
        counts.comments ??= count(post.comment_num);
        break;
      }
      if (counts.views!=null) counts.viewLabel ||= '浏览量';
      const stamp = text(card.querySelector('.content-list__bottom-line--modify,.bottom-line .time'));
      add(card,name,counts,stamp.match(datePattern)?.[0] || stamp.slice(0,24));
    }
  }
  if (id==='dy' && !home) {
    const label = page.match(/(?:^|\n)作品\s*[（(](\d+)[）)]/);
    if (label) total = Number(label[1]);
    for (const info of document.querySelectorAll('[class*="video-card-info-"]')) {
      if (!visible(info)) continue;
      const counts = labeled(info);
      if (counts.views!=null) counts.viewLabel ||= '播放量';
      add(info,text(info.querySelector('[class*="info-title-text-"]')),counts,
        text(info.querySelector('[class*="info-time-"]')).match(datePattern)?.[0]);
    }
  }
  if (id==='xhs' && !home) {
    // The five unlabeled SVGs include a share button. Match the known artwork, not its position.
    const icons = { 'M7.99902 3.83398':'views', 'M3.18233 10.985':'comments',
      'M3.25611 3.91336':'likes', 'M10.8848 14.2322':'saves' };
    for (const card of document.querySelectorAll('.note-card__body')) {
      if (!visible(card)) continue;
      const counts = labeled(card);
      for (const stat of card.querySelectorAll('.note-card__stat')) {
        const shape = stat.querySelector('svg path')?.getAttribute('d') || '';
        const key = icons[Object.keys(icons).find(prefix=>shape.startsWith(prefix))];
        if (key) counts[key] ??= number(text(stat));
      }
      if (counts.views!=null) counts.viewLabel ||= '观看数';
      add(card,text(card.querySelector('.note-card__title')),counts,text(card.querySelector('.note-card__time')));
    }
    const label = page.match(/(?:^|\n)全部\s*[（(]?(\d+)[）)]?(?=\s|$)/);
    if (label && path.includes('/note-manager')) total = Number(label[1]);
    const scroller = document.querySelector('.notes-container .content:has(.note-card__body)');
    if (!manual && scroller && works.length && works.length<Math.min(150,total)) {
      scroller.scrollTop = scroller.scrollHeight;
      loadingMore = true;
    }
  }
  if (id==='mys') {
    for (const card of document.querySelectorAll('.mhy-account-center-post-card')) {
      if (!visible(card)) continue;
      const counts = {};
      for (const stat of card.querySelectorAll('.mhy-article-card__data-item')) {
        const key = stat.querySelector('.icon-liulanshu') ? 'views' :
          stat.querySelector('.icon-liuyanshu') ? 'comments' :
          stat.querySelector('.mhy-heart-click') ? 'likes' : null;
        if (key) counts[key] = number(text(stat));
      }
      if (counts.views!=null) counts.viewLabel = '浏览量';
      add(card,text(card.querySelector('.mhy-article-card__h3')),counts,
        lines(card.querySelector('.mhy-account-center-time'))[0]);
    }
  }
  // Creator home contains period summaries and recommendations, never a list of owned cards.
  const generic = !home && !works.length;
  const cards = new Set(generic ? document.querySelectorAll(cardSelector) : []);
  for (const title of generic ? document.querySelectorAll('h3,h4,[class*="title"],[class*="Title"]') : []) {
    let parent = title.parentElement;
    for (let n=0;parent && n<5;n++,parent=parent.parentElement) {
      if (parent.textContent.length>1000) break;
      if (datePattern.test(text(parent)) && (parent.querySelectorAll('svg,img').length>=2 || /评论|收藏|播放|阅读|获赞/.test(text(parent)))) {
        cards.add(parent);
        break;
      }
    }
  }
  for (const card of cards) {
    if (!visible(card) || card.closest('table,[role="table"]') || card.querySelector(cardSelector) || text(card).length>1400) continue;
    const title = card.querySelector('[class*="title"],[class*="Title"],h3,h4,[class*="desc"],a[href*="/video/"],a[href*="/post/"]');
    const name = lines(title)[0] || lines(card).find(s=>s.length>=2 && !datePattern.test(s) && number(s)==null && !field(s));
    add(card,name,labeled(card),text(card).match(datePattern)?.[0]);
  }
  // Record structural positions only. A changed tag or class invalidates the match.
  function signature(el) {
    return [el.localName, ...[...el.classList].filter(c=>/^[A-Za-z_-]+$/.test(c) && !/active|hover|selected/.test(c)).slice(0,2)].join('.');
  }
  function steps(el,stop=document.body) {
    const route = [];
    while (el && el!==stop) {
      const parent = el.parentElement;
      if (!parent) return null;
      route.unshift([[...parent.children].indexOf(el),signature(el)]);
      el=parent;
    }
    return route;
  }
  function follow(root,route) {
    if (!Array.isArray(route)) return null;
    for (const [index,sig] of route) {
      root=root.children[index];
      if (!root || signature(root)!==sig) return null;
    }
    return root && visible(root) ? root : null;
  }
  const picked = choice?.fields || {};
  const layout = choice?.reset ? {} : layouts?.[path] || {};
  for (const key of ['fans','views','likes']) {
    if (picked[key]?.isConnected) layout[key]=steps(picked[key]);
    if (!layout[key]) continue;
    const value = number(text(follow(document.body,layout[key])));
    if (value!=null) profile[key]=value;
  }
  const metrics = {rowViews:'views',rowLikes:'likes',rowSaves:'saves',rowComments:'comments'};
  const keys = Object.keys(metrics).filter(k=>picked[k]?.isConnected);
  if (keys.length && picked.title?.isConnected) {
    let row = picked.title.parentElement;
    while (row && !keys.every(k=>row.contains(picked[k]))) row=row.parentElement;
    if (!row || row===document.body || row===document.documentElement) return empty;
    const fields = {title:steps(picked.title,row)};
    for (const k of keys) fields[metrics[k]]=steps(picked[k],row);
    layout.list = {parent:steps(row.parentElement),sig:signature(row),fields};
  } else if (keys.length || picked.title) return {state:'incomplete'};
  if (layout.list) {
    const {parent,sig,fields}=layout.list;
    const container=follow(document.body,parent);
    const marked=[];
    for (const row of container?.children || []) {
      if (!visible(row) || signature(row)!==sig) continue;
      const name = text(follow(row,fields.title));
      const counts = {};
      for (const k of Object.values(metrics)) {
        const n=number(text(follow(row,fields[k])));
        if (n!=null) counts[k]=n;
      }
      if (name && Object.keys(counts).length) marked.push({row,name,counts});
    }
    if (marked.length) {
      const existing = new Map(works.map(w=>[w.title,w]));
      works.length=0;
      seen.clear();
      for (const {row,name,counts} of marked) {
        const previous=existing.get(name);
        if (previous) for(const k of Object.values(metrics)) counts[k] ??= previous[k];
        add(row,name,counts,text(row).match(datePattern)?.[0]);
      }
    }
  }
  const hasProfile = ['fans','fanIndex','likes','views'].some(k=>profile[k]!=null);
  return hasProfile || works.length ? {state:'data',profile,works,hasProfile,layout,path,total,loadingMore} : empty;
}
