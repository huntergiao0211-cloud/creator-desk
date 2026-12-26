function markField(key) {
  // Only the chosen on-screen element is retained, for the lifetime of this document.
  const pick = window.__deskPick ||= {fields:{}};
  pick.cancel?.();
  const tip = document.createElement('div');
  Object.assign(tip.style,{position:'fixed',top:'16px',left:'50%',transform:'translateX(-50%)',
    padding:'12px 20px',borderRadius:'10px',color:'white',background:'#096753',zIndex:2147483647,
    font:'14px Microsoft YaHei UI',pointerEvents:'none'});
  document.body.append(tip);
  const notify = message => { tip.textContent = message; setTimeout(()=>tip.remove(),2800); };
  if (key==='clear') {
    pick.fields={};
    pick.reset=true;
    notify('已清除标记，读取此页后生效');
    return;
  }
  if (document.querySelector('input[type="password"]:not([hidden])')?.getClientRects().length ||
      /扫码登录|登录即同意|短信登录|请完成验证/.test(document.body.innerText)) {
    notify('请在完成登录后进入本人的数据页');
    return;
  }
  const label = {fans:'粉丝数',views:'账号累计观看',likes:'账号累计获赞',title:'第一条作品的标题',
    rowViews:'第一条作品的播放或阅读',rowLikes:'第一条作品的点赞',rowComments:'第一条作品的评论',rowSaves:'第一条作品的收藏'}[key];
  tip.textContent = '点击'+label+'，按 Esc 取消';
  function cancel() {
    window.removeEventListener('click',select,true);
    window.removeEventListener('keydown',onKey,true);
    tip.remove();
  }
  function onKey(e) { if (e.key==='Escape') cancel(); }
  function select(e) {
    e.preventDefault();
    e.stopImmediatePropagation();
    const node = e.target;
    const text = node.innerText?.trim() || '';
    if (node.closest('input,textarea,form,[contenteditable=true]') || !text || text.length>180 ||
        (key!=='title' && !/^[\d,.，\s]+[万亿wWkK]?(次|人|个)?$/.test(text))) {
      tip.textContent='请点选'+(key==='title'?'标题文字':'单独的数字')+'，按 Esc 取消';
      return;
    }
    cancel();
    pick.fields[key] = node;
    document.body.append(tip);
    notify('已标记'+label+'。可继续标记或读取此页');
  }
  pick.cancel = cancel;
  window.addEventListener('click',select,true);
  window.addEventListener('keydown',onKey,true);
}
