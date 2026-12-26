"""离线模拟页面回归。仅测试读取、字段标记和看板缓存，不加载真实账号。"""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).parent
READER = (ROOT / "read-page.js").read_text(encoding="utf-8")
PICKER = (ROOT / "pick.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as runtime:
        edge = runtime.chromium.launch(channel="msedge", headless=True)
        yield edge
        edge.close()


def source(browser, url, body):
    page = browser.new_page()
    page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=UTF-8", body=body))
    page.goto(url)
    return page


def read(page, site, manual=False, rules=None):
    return page.evaluate("args => (" + READER + ")(...args)", [site, manual, rules])


def test_table_and_login(browser):
    page = source(browser, "https://creator.xiaohongshu.com/new/home", """
        <div><span>粉丝数</span><b>1.2万</b></div><div>获赞与收藏 888</div><div>近7天播放量 200</div>
        <table><thead><tr><th>笔记标题</th><th>点赞率</th><th>阅读量</th><th>收藏数</th><th>点赞</th></tr></thead>
        <tbody><tr><td>模拟图文</td><td>1%</td><td>330</td><td>0</td><td>9</td></tr></tbody></table>""")
    data = read(page, "xhs")
    assert data["profile"]["fans"] == 12000
    assert not {"views", "likes"}.intersection(data["profile"])
    row = data["works"][0]
    assert (row["views"], row["likes"], row["saves"], row.get("comments")) == (330, 9, 0, None)
    assert read(page, "dy")["state"] == "unknown"
    page.set_content("<p>扫码登录</p><div>粉丝数 333</div>")
    assert read(page, "xhs")["state"] == "login"
    page.close()


def test_cards_and_owned_pages(browser):
    body = """<article><h3>模拟视频</h3><span>播放量 898</span><div>点赞 8</div>
              <b>收藏 0</b><span>评论 5</span></article>"""
    for site, url in [
        ("dy","https://creator.douyin.com/creator-micro/content/manage"),
        ("hey","https://www.xiaoheihe.cn/app/bbs/user/123"),
        ("mys","https://www.miyoushe.com/ys/accountCenter/postList"),
    ]:
        page = source(browser, url, body)
        row = read(page, site)["works"][0]
        assert (row["views"],row["likes"],row["saves"],row["comments"]) == (898,8,0,5)
        page.close()
    feed = source(browser, "https://www.xiaoheihe.cn/app/bbs", body)
    assert read(feed, "hey", True)["state"] == "unknown"
    feed.close()


def test_home_summaries_are_not_posts(browser):
    page = source(browser, "https://creator.xiaohongshu.com/new/home", """
        <div>粉丝数 1</div><div>获赞与收藏 105</div>
        <section><h3>笔记数据总览</h3><div>12-14</div><span>阅读量 144</span><div>点赞 8</div></section>
        <article><h3>模拟其他作者的推荐笔记</h3><span>点赞 100</span></article>""")
    result = read(page, "xhs")
    assert result["works"] == [] and result["profile"]["fans"] == 1
    assert "likes" not in result["profile"]
    page.close()


def test_note_icons_and_lazy_list(browser):
    page = source(browser, "https://creator.xiaohongshu.com/new/note-manager", """
        <div class="notes-container"><div>全部 2</div><div class="content">
        <div class="note-card__body"><span class="note-card__title">模拟图文</span>
        <span class="note-card__time">2026-12-13 12:00</span>
        <div class="note-card__stat"><svg><path d="M3.25611 3.91336"/></svg>6</div>
        <div class="note-card__stat"><svg><path d="M3.18233 10.985"/></svg>0</div>
        <div class="note-card__stat"><svg><path d="M8.28672 5.15797"/></svg>51</div>
        <div class="note-card__stat"><svg><path d="M7.99902 3.83398"/></svg>235</div>
        <div class="note-card__stat"><svg><path d="M10.8848 14.2322"/></svg>2</div></div></div></div>""")
    result = read(page, "xhs")
    assert result["total"] == 2 and result["loadingMore"]
    row, = result["works"]
    assert (row["views"], row["likes"], row["saves"], row["comments"]) == (235, 6, 2, 0)
    assert not read(page, "xhs", manual=True)["loadingMore"]
    page.close()


def test_douyin_index_is_not_fan_count(browser):
    page = source(browser, "https://creator.douyin.com/creator-micro/home", """
        <div class="statics-sample"><div class="statics-item-sample">粉丝指数 2</div>
        <div class="statics-item-sample">获赞 47</div></div><div>新增粉丝 1</div>""")
    data = read(page, "dy")
    assert data["profile"]["likes"] == 47 and data["profile"]["fanIndex"] == 2
    assert data["profile"].get("fans") is None
    page.goto("https://creator.douyin.com/creator-micro/data/following/follower")
    page.set_content("""<div class="fans-tabs-test"><div>粉丝（16）</div><div>互关粉丝（2）</div></div>
        <div class="user-name">模拟粉丝昵称</div><article><h3>模拟个人信息</h3><div>点赞 5</div></article>""")
    data = read(page, "dy")
    assert data["profile"] == {"fans":16} and not data["works"]
    page.set_content('<div class="fans-tabs-test">互关粉丝（2）</div>')
    assert read(page,"dy")["state"] == "unknown"
    page.close()


def test_hey_profile_visible_and_bound_metrics(browser):
    page = source(browser, "https://www.xiaoheihe.cn/app/user/profile/123", """
        <div class="user-profile-wrapper"><div>粉丝 1</div>
        <div class="thumbs-up-box"><span>18</span></div>
        <a class="user-profile-moment-item" href="/app/bbs/link/101">
        <div class="bbs-content__title">模拟动态</div><div class="content-list__bottom-line--modify">12-14</div>
        <span class="content-list__comment-cnt">0</span><span class="content-list__like-cnt">6</span></a>
        <a class="user-profile-article-item" href="/app/bbs/link/102">
        <div class="article-title"><div class="title">模拟文章</div></div>
        <div class="comment-box"><div class="comment"><span>3</span></div></div></a></div>""")
    assert read(page, "hey")["works"][0].get("views") is None
    page.evaluate("""document.querySelector('.user-profile-moment-item').__vueParentComponent=
      {props:{moment:{link:{view_num:130,comment_num:5,token:'private'}}}}""")
    data = read(page, "hey")
    assert data["profile"]["likes"] == 18
    first, second = data["works"]
    assert (first["views"], first["likes"], first["comments"]) == (130, 6, 0)
    assert (second.get("views"),second.get("likes"),second["comments"]) == (None,None,3)
    assert "private" not in json.dumps(data)
    page.close()


def test_mys_icons_and_account(browser):
    page = source(browser, "https://www.miyoushe.com/ys/accountCenter/postList", """
        <div>粉丝 0</div><div>获赞 130</div>
        <div class="mhy-account-center-post-card">
        <h3 class="mhy-article-card__h3">模拟帖子</h3>
        <div class="mhy-article-card__data-item"><i class="icon-liulanshu"></i><span>20</span></div>
        <div class="mhy-article-card__data-item"><i class="icon-liuyanshu"></i><span>0</span></div>
        <div class="mhy-article-card__data-item"><div class="mhy-heart-click">3</div></div></div>""")
    data = read(page, "mys")
    assert data["profile"]["fans"] == 0 and data["profile"]["likes"] == 130
    row, = data["works"]
    assert (row["views"], row["likes"], row["comments"]) == (20, 3, 0)
    page.close()


def test_marked_layout_across_visits(browser):
    page = source(browser, "https://creator.douyin.com/works", """
        <section><b>1530</b></section>
        <main><div><p>模拟甲</p><b>24</b><small>1</small></div>
        <div><p>模拟乙</p><b>31</b><small>2</small></div></main>""")
    for key, selector in [("fans","section b"), ("title","main p"), ("rowViews","main b"), ("rowLikes","main small")]:
        page.evaluate("(" + PICKER + ")", key)
        page.locator(selector).first.click()
    first = read(page, "dy", True)
    assert [r["views"] for r in first["works"]] == [24,31]
    assert first["profile"]["fans"] == 1530
    rules = {first["path"]: first["layout"]}
    page.reload()
    page.locator("main b").last.evaluate("e=>e.textContent='42'")
    data = read(page, "dy", rules=rules)
    assert data["works"][1]["views"] == 42
    assert data["works"][0]["likes"] == 1
    page.set_content("<main>模拟改版</main>")
    assert read(page, "dy", rules=rules)["state"] == "unknown"
    page.close()


def dashboard(browser):
    page = browser.new_page(viewport={"width": 1050, "height": 760})
    page.add_init_script("""window.sent=[]; window.chrome.webview={
        postMessage: msg=>sent.push(msg), addEventListener:(k,fn)=>window.deliver=data=>fn({data})
    }""")
    page.goto((ROOT / "ui" / "index.html").resolve().as_uri())
    return page


def test_desktop_reopen_and_failure(browser):
    page = dashboard(browser)
    assert page.locator(".card").count() == 4
    page.locator(".hey .connect").click()
    assert page.evaluate("sent[0].action") == "open"
    page.evaluate("""deliver({id:'hey',status:'saved',page:'https://www.xiaoheihe.cn/app/bbs/user/123',
        result:{state:'data',works:[{title:'模拟作品',views:418,comments:0}]}})""")
    page.reload()
    assert page.evaluate("sent.map(r=>r.action)") == ["export_snapshot", "refresh"]
    assert page.evaluate("sent[1].id") == "hey"
    page.evaluate("deliver({id:'hey',status:'network'})")
    assert "418" in page.locator("#works").inner_text()
    assert "连接失败" in page.locator(".hey .status").inner_text()
    assert page.locator(".dy .connect").is_enabled()
    page.locator("#search").fill("missing")
    assert page.locator("#empty").is_visible()
    page.locator("#emptyAction").click()
    assert page.locator("#works tr").count() == 1
    page.close()


def test_repair_home_cache_and_partial_profile(browser):
    page = dashboard(browser)
    page.evaluate("""localStorage.setItem('creator.v1.xhs', JSON.stringify({
        updated:Date.now(), accountAt:Date.now(), worksAt:Date.now(), profile:{fans:1},
        account:'https://creator.xiaohongshu.com/new/home',works:'https://creator.xiaohongshu.com/new/home',
        rows:[{title:'笔记数据总览',views:144},{title:'曝光数',views:144}]}))""")
    page.reload()
    assert not page.evaluate("sent.find(m=>m.action==='refresh').works")
    assert page.locator("#works tr").count() == 0
    page.evaluate("""deliver({id:'xhs', status:'part',result:{state:'data',hasProfile:true,
      profile:{likes:58},works:[{title:'模拟甲',views:100,likes:6},{title:'模拟乙',views:20,likes:2}]}})""")
    assert page.locator(".card.xhs .metrics strong").all_text_contents() == ["1", "120", "58"]
    page.close()


def test_partial_refresh_keeps_complete_list_and_time(browser):
    page = dashboard(browser)
    page.evaluate("""deliver({id:'xhs',status:'part',result:{state:'data',total:2,
        works:[{title:'模拟甲',views:110,likes:4},{title:'模拟乙',views:20,likes:0}]}})""")
    first = page.evaluate("state.xhs.data.worksAt")
    page.reload()
    page.evaluate("""deliver({id:'xhs',status:'part',result:{state:'data',total:2,
        works:[{title:'模拟甲',views:111,likes:5}]}});
        deliver({id:'xhs',status:'complete'})""")
    assert page.locator("#works tr").count() == 2
    assert page.evaluate("state.xhs.data.worksAt") == first
    assert page.locator(".card.xhs .metrics strong").all_text_contents() == ["—","130","4"]
    assert "上次记录" in page.locator(".card.xhs .metrics").inner_text()
    assert page.evaluate("state.xhs.data.history.views.length") == 1
    page.close()


def test_local_trend_and_scope(browser):
    page = dashboard(browser)
    page.evaluate("""() => {
      let now=Date.now()-3600000;
      Date.now=()=>now;
      window.updateSample=(value,title='模拟甲')=>{
        now+=60000;
        deliver({id:'hey',status:'saved',result:{state:'data',hasProfile:true,profile:{fans:0},
          works:[{title,views:value,likes:0},{title:'模拟乙',views:20,comments:1}]}});
      };
      updateSample(40)
    }""")
    assert page.locator(".card.hey .metrics strong").all_text_contents() == ["0","60","0"]
    assert "起点" in page.locator("#line").inner_text()
    page.evaluate("updateSample(57)")
    assert "+17" in page.locator("#change").inner_text()
    assert page.locator("#line polyline").count() == 1
    assert page.locator("#rank .bar b").all_text_contents() == ["57","20"]
    page.evaluate("deliver({id:'hey',status:'network'})")
    page.reload()
    assert "+17" in page.locator("#change").inner_text()
    assert page.evaluate("state.hey.data.history.views.length") == 2
    page.evaluate("""deliver({id:'hey',status:'saved',result:{state:'data',
      works:[{title:'模拟丙',views:5,likes:2},{title:'模拟乙',views:20}]}})""")
    assert page.locator("#change").inner_text() == ""
    page.evaluate("""deliver({id:'dy',status:'part',result:{state:'data',hasProfile:true,
      profile:{fanIndex:2,likes:47},works:[{title:'模拟丁',views:888,likes:5}]}})""")
    assert page.locator(".card.dy .metrics strong").all_text_contents() == ["2","888","47"]
    assert "粉丝指数" in page.locator(".card.dy").inner_text()
    assert page.locator("#latest").inner_text() == "25"
    assert page.evaluate("JSON.parse(sent.at(-1).snapshot).platforms.dy.profile.fans") is None
    page.evaluate("deliver({id:'dy',status:'complete'})")
    assert "部分更新" in page.locator(".card.dy .status").inner_text()
    page.evaluate("""deliver({id:'dy',status:'part',result:{state:'data',hasProfile:true,profile:{fans:3}}});
        deliver({id:'dy',status:'complete'})""")
    assert page.locator(".card.dy .metrics strong").all_text_contents() == ["3","888","47"]
    assert "已更新" in page.locator(".card.dy .status").inner_text()
    assert page.evaluate("state.dy.data.history.fans.length") == 1
    page.close()


def test_snapshot_redaction_and_cache(browser):
    page = dashboard(browser)
    assert page.evaluate("sent") == []
    page.evaluate("""deliver({id:'hey',status:'saved',page:'https://example.org/?key=private',
        result:{state:'data',path:'/private',layout:{selector:'private'},hasProfile:true,
        profile:{name:'模拟账号',fans:0,views:81,cookie:'private',token:'private'},
        works:[{title:'模拟作品',views:12,viewLabel:'阅读量',comments:0,url:'?private',password:'private'},
               {title:'分享 https://example.org/p?code=private',type:'',date:null,likes:'private',
                viewLabel:'Bearer private',saves:{secret:'private'}}]}})""")
    message = page.evaluate("sent[0]")
    assert set(message) == {"action", "snapshot"} and message["action"] == "export_snapshot"
    assert "private" not in message["snapshot"]
    snapshot = json.loads(message["snapshot"])
    assert set(snapshot) == {"schema_version", "exported_at", "platforms"}
    assert snapshot["schema_version"] == 1
    assert datetime.fromisoformat(snapshot["exported_at"]).utcoffset() == timedelta(hours=8)
    platforms = snapshot["platforms"]
    assert set(platforms) == {"xhs", "dy", "hey", "mys"}
    hey = platforms["hey"]
    assert set(hey) == {"title", "views_label", "updated_at", "account_updated_at",
                        "works_updated_at", "profile", "works"}
    assert hey["title"] == "小黑盒" and hey["views_label"] == "总浏览量"
    assert hey["updated_at"] == hey["account_updated_at"] == hey["works_updated_at"]
    assert datetime.fromisoformat(hey["updated_at"]).utcoffset() == timedelta(hours=8)
    assert hey["profile"] == {"name":"模拟账号", "fans":0, "views":81, "likes":None}
    assert hey["works"][0] == {"title":"模拟作品", "type":None, "date":None, "views":12,
                              "view_label":"阅读量", "likes":None, "saves":None, "comments":0}
    assert all(v is None for v in hey["works"][1].values())
    assert platforms["xhs"]["updated_at"] is None and platforms["xhs"]["works"] == []
    page.evaluate("""deliver({id:'xhs',status:'part',result:{state:'data',hasProfile:true,
                     profile:{views:99,name:'Cookie: private'}}})""")
    page.reload()
    restored = json.loads(page.evaluate("sent[0].snapshot"))
    assert restored["platforms"]["hey"] == hey
    assert restored["platforms"]["xhs"]["profile"] == {"name":None,"fans":None,"views":99,"likes":None}
    assert restored["platforms"]["xhs"]["works_updated_at"] is None
    page.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows 桌面端原子替换测试")
def test_snapshot_atomic_replace(tmp_path):
    # Keep an old reader open: overwriting in place would either fail or change its contents.
    harness = tmp_path / "Probe.cs"
    harness.write_text(r"""
using System.IO;
class Probe {
    static void Main(string[] args) {
        string path = args[0];
        CreatorDesk.WriteSnapshot(path, "{\"模拟\":1}");
        using (var old = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete))
        using (var reader = new StreamReader(old)) {
            CreatorDesk.WriteSnapshot(path, "{\"模拟\":2}");
            if (reader.ReadToEnd() != "{\"模拟\":1}") throw new IOException();
        }
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            CreatorDesk.WriteSnapshot(path, "{\"模拟\":3}");
        CreatorDesk.WriteSnapshot(Path.Combine(path, "unwritable.json"), "{}");
    }
}""", encoding="utf-8")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target = tmp_path / "模拟" / "latest_metrics.json"
    probe = tmp_path / "Probe.exe"
    subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001", "/main:Probe",
                    f"/out:{probe}", "/reference:System.Web.Extensions.dll",
                    "/reference:Microsoft.Web.WebView2.Core.dll", "/reference:Microsoft.Web.WebView2.WinForms.dll",
                    ROOT / "CreatorDesk.cs", harness], cwd=ROOT / "bin", check=True)
    subprocess.run([probe, target], check=True)
    assert target.read_bytes() == '{"模拟":2}'.encode("utf-8")
    assert list(target.parent.iterdir()) == [target]
