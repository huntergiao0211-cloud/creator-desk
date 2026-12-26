using System;
using System.Collections.Generic;
using System.Drawing;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class CreatorDesk : Form
{
    // Release packages keep the UI beside the exe. Source builds put the exe in desktop/bin.
    static readonly string Here = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Root = Directory.Exists(Path.Combine(Here, "ui")) ? Here : Path.GetFullPath(Path.Combine(Here, ".."));
    static readonly string Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CreatorDesk", "Browser");
    const string Start = "https://dashboard.local/index.html";
    const string DouyinFans = "https://creator.douyin.com/creator-micro/data/following/follower";
    // Optional export for other local tools. Nothing is written unless this variable is set.
    static readonly string SnapshotPath = Environment.GetEnvironmentVariable("CREATORDESK_SNAPSHOT_PATH");
    Task snapshotWrite = Task.CompletedTask;
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly WebView2 desk = new WebView2 { Dock = DockStyle.Fill };
    readonly Dictionary<string, WebView2> sessions = new Dictionary<string, WebView2>();
    readonly HashSet<string> busy = new HashSet<string>();
    readonly SemaphoreSlim slots = new SemaphoreSlim(2);
    readonly Panel remote = new Panel { Dock = DockStyle.Fill, Enabled = false };
    readonly ToolStrip bar = new ToolStrip { GripStyle = ToolStripGripStyle.Hidden, Padding = new Padding(8, 6, 8, 6) };
    readonly ToolStripLabel hint = new ToolStripLabel();
    readonly ToolStripButton save = new ToolStripButton("读取此页并返回");
    readonly ToolStripButton back = new ToolStripButton("‹  返回看板");
    readonly string reader = File.ReadAllText(Path.Combine(Root, "read-page.js"));
    readonly string picker = File.ReadAllText(Path.Combine(Root, "pick.js"));
    readonly Dictionary<string, object> layouts = new Dictionary<string, object>();
    string current;
    bool closing;
    // Only dashboard commands can start a scan. Official pages never receive a native bridge.
    static readonly Dictionary<string, string[]> Sites = new Dictionary<string, string[]> {
        {"xhs", new []{"https://creator.xiaohongshu.com/new/home", "https://creator.xiaohongshu.com/new/note-manager"}},
        {"dy", new []{"https://creator.douyin.com/creator-micro/home", "https://creator.douyin.com/creator-micro/content/manage"}},
        {"hey", new []{"https://www.xiaoheihe.cn/app/bbs"}},
        {"mys", new []{"https://www.miyoushe.com/ys/"}}
    };
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int command);

    [STAThread]
    static void Main()
    {
        bool first;
        using (var instance = new Mutex(true, @"Local\CreatorDesk.Single", out first)) {
            if (!first) {
                var self = Process.GetCurrentProcess();
                foreach (var other in Process.GetProcessesByName(self.ProcessName)) {
                    if (other.Id == self.Id || other.SessionId != self.SessionId) continue;
                    var window = other.MainWindowHandle;
                    if (window == IntPtr.Zero) continue;
                    if (IsIconic(window)) ShowWindow(window, 9);
                    SetForegroundWindow(window);
                    break;
                }
                return;
            }
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try { Application.Run(new CreatorDesk()); }
            catch (Exception) { MessageBox.Show("无法启动创作看板。请检查程序目录及 WebView2 运行时。", "创作看板"); }
        }
    }

    CreatorDesk()
    {
        Text = "创作看板";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        var area = Screen.PrimaryScreen.WorkingArea;
        Size = new Size(Math.Min(1400, area.Width - 40), Math.Min(920, area.Height - 40));
        MinimumSize = new Size(720, 520);
        BackColor = Color.FromArgb(245, 247, 247);
        Controls.Add(desk);
        Controls.Add(remote);
        desk.BringToFront();
        remote.Controls.Add(bar);
        bar.Font = new Font("Microsoft YaHei UI", 10);
        bar.RenderMode = ToolStripRenderMode.System;
        bar.Items.Add(back);
        back.Click += delegate { HidePage(); };
        bar.Items.Add("后退", null, delegate { var w = sessions[current]; if (w.CanGoBack) w.GoBack(); });
        bar.Items.Add("重新加载", null, delegate { sessions[current].Reload(); });
        bar.Items.Add("官网首页", null, delegate { sessions[current].CoreWebView2.Navigate(Sites[current][0]); });
        var worksPage = bar.Items.Add("作品管理", null, delegate {
            if (Sites[current].Length > 1) sessions[current].CoreWebView2.Navigate(Sites[current][1]);
        });
        worksPage.Name = "works";
        var fields = new ToolStripDropDownButton("标记字段");
        foreach (string spec in new []{"fans|账号 · 粉丝数","views|账号 · 累计观看","likes|账号 · 累计获赞",
            "title|首条作品 · 标题","rowViews|首条作品 · 播放或阅读","rowLikes|首条作品 · 点赞",
            "rowSaves|首条作品 · 收藏","rowComments|首条作品 · 评论","clear|重置本页标记"}) {
            var parts = spec.Split('|');
            fields.DropDownItems.Add(parts[1],null,async delegate {
                var view = sessions[current];
                if (!Allowed(current,view.Source.AbsoluteUri)) { hint.Text="请先进入本人数据页"; return; }
                try {
                    await view.ExecuteScriptAsync("(" + picker + ")(" + json.Serialize(parts[0]) + ")");
                } catch { hint.Text = "网页正在跳转，请重试"; }
            });
        }
        bar.Items.Add(fields);
        bar.Items.Add(new ToolStripSeparator());
        hint.AutoSize = false;
        hint.Width = 280;
        hint.TextAlign = ContentAlignment.MiddleLeft;
        bar.Items.Add(hint);
        save.Alignment = ToolStripItemAlignment.Right;
        save.Overflow = ToolStripItemOverflow.Never;
        save.ForeColor = Color.FromArgb(0, 108, 85);
        save.Click += async delegate { await ReadVisible(); };
        bar.Items.Add(save);
        Shown += async delegate {
            try {
                await Init(desk, "dashboard");
                var core = desk.CoreWebView2;
                core.SetVirtualHostNameToFolderMapping("dashboard.local", Path.Combine(Root,"ui"), CoreWebView2HostResourceAccessKind.Deny);
                core.NavigationStarting += (s,e) => e.Cancel = e.Uri != Start;
                core.NewWindowRequested += (s,e) => e.Handled = true;
                core.WebMessageReceived += OnMessage;
                core.Navigate(Start);
            } catch (Exception) {
                MessageBox.Show("看板加载失败。请检查 Edge WebView2 运行时及本机数据目录权限。", Text);
                Close();
            }
        };
        FormClosing += delegate { closing = true; };
    }

    async Task Init(WebView2 view, string name)
    {
        view.CreationProperties = new CoreWebView2CreationProperties { UserDataFolder = Data, ProfileName = name };
        await view.EnsureCoreWebView2Async(null);
        var settings = view.CoreWebView2.Settings;
        settings.AreDevToolsEnabled = false;
        settings.AreHostObjectsAllowed = false;
        settings.IsPasswordAutosaveEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsWebMessageEnabled = name == "dashboard";
        if (name == "dashboard") settings.AreBrowserAcceleratorKeysEnabled = false;
    }

    async Task<WebView2> Session(string id)
    {
        WebView2 view;
        if (sessions.TryGetValue(id, out view)) return view;
        view = new WebView2 { Dock = DockStyle.Fill };
        remote.Controls.Add(view);
        view.SendToBack();
        // Keep the renderer sized behind the dashboard for lazy-loaded work lists.
        var handle = view.Handle;
        try {
            await Init(view,id);
            var core = view.CoreWebView2;
            core.NewWindowRequested += (s,e) => {
                e.Handled = true;
                if (current == id && Allowed(id,e.Uri)) core.Navigate(e.Uri);
            };
            core.NavigationStarting += (s,e) => {
                Uri uri;
                e.Cancel = !Uri.TryCreate(e.Uri,UriKind.Absolute,out uri) || uri.Scheme != "https";
                if (current == id && !e.Cancel) hint.Text = uri.Host;
            };
            core.NavigationCompleted += (s,e) => {
                if (current == id && !e.IsSuccess && e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                    hint.Text = "官网连接失败，请检查网络后重新加载";
            };
            core.DownloadStarting += (s,e) => e.Cancel = true;
            sessions[id] = view;
            return view;
        } catch { view.Dispose(); throw; }
    }

    static bool Allowed(string id, string url)
    {
        Uri uri;
        if (!Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != "https" || !uri.IsDefaultPort || uri.UserInfo.Length != 0) return false;
        return uri.Host == new Uri(Sites[id][0]).Host;
    }

    void Send(string id, string status, object result = null, string page = null)
    {
        if (!closing) desk.CoreWebView2.PostWebMessageAsJson(json.Serialize(new { id, status, result, page }));
    }

    internal static void WriteSnapshot(string path, string snapshot)
    {
        string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(temp, snapshot, new System.Text.UTF8Encoding(false));
            if (File.Exists(path)) File.Replace(temp, path, null);
            else File.Move(temp, path);
        } catch (Exception) {
            // An offline drive or a locked file must not interrupt dashboard refresh.
            try { File.Delete(temp); } catch (Exception) { }
        }
    }

    async void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (e.Source != Start || closing) return;
        var cmd = json.Deserialize<Dictionary<string,string>>(e.WebMessageAsJson);
        string id, action, account, works;
        if (!cmd.TryGetValue("action",out action)) return;
        if (action == "export_snapshot") {
            string snapshot;
            if (!String.IsNullOrWhiteSpace(SnapshotPath) && cmd.TryGetValue("snapshot",out snapshot) && !String.IsNullOrWhiteSpace(snapshot)) {
                // Serialize writes in arrival order without waiting for the drive on the UI thread.
                snapshotWrite = snapshotWrite.ContinueWith(_ => WriteSnapshot(SnapshotPath,snapshot), TaskScheduler.Default);
            }
            return;
        }
        if (!cmd.TryGetValue("id",out id) || !Sites.ContainsKey(id) || !busy.Add(id)) return;
        cmd.TryGetValue("account",out account);
        cmd.TryGetValue("works",out works);
        var pages = Sites[id];
        if (id == "dy" || id == "xhs") {
            pages = new [] { Allowed(id, account) ? account : pages[0], Allowed(id, works) ? works : pages[1] };
        } else {
            pages = new [] { account, works }.Where(url => Allowed(id,url)).DefaultIfEmpty(pages[0]).ToArray();
        }
        try {
            string rules;
            layouts[id] = cmd.TryGetValue("layouts",out rules) ? json.DeserializeObject(rules) : null;
            if (action == "open") {
                var view = await Session(id);
                if (closing || current != null) return;
                current = id;
                remote.Enabled = true;
                remote.BringToFront();
                view.BringToFront();
                bar.SendToBack();
                bar.Items["works"].Visible = Sites[id].Length > 1;
                hint.Text = "在官网登录后，进入账号概览或本人的作品列表";
                view.CoreWebView2.Navigate(Allowed(id,works) ? works : pages[0]);
                view.Focus();
                return;
            }
            if (action != "refresh") return;
            Send(id, "loading");
            await slots.WaitAsync();
            try {
                if (!closing) await Refresh(id, await Session(id), pages.Distinct());
            } finally { slots.Release(); }
        } catch (Exception) { Send(id, "network"); }
        finally { busy.Remove(id); }
    }

    void HidePage()
    {
        remote.Enabled = false;
        desk.BringToFront();
        desk.Focus();
        current = null;
    }

    async Task ReadVisible()
    {
        var id = current;
        var view = sessions[id];
        save.Enabled = back.Enabled = false;
        try {
            var url = view.Source.AbsoluteUri;
            if (!Allowed(id,url)) { hint.Text = "请回到平台官方数据页"; return; }
            var data = await Extract(id,view,true);
            if (data == null || view.Source.AbsoluteUri != url) { hint.Text = "页面正在跳转，请稍后重试"; return; }
            if ((string)data["state"] != "data") {
                if ((string)data["state"] == "incomplete") { hint.Text = "请标记首条作品的标题和至少一个数字"; return; }
                hint.Text = (string)data["state"] == "login" ? "请先在官网完成登录或验证" : "未识别，请进入数据页或标记字段";
                return;
            }
            var uri = new Uri(url);
            var safe = uri.GetLeftPart(UriPartial.Path);
            if (uri.Fragment.StartsWith("#/")) safe += uri.Fragment.Split('?')[0];
            Send(id,"saved",data,safe);
            HidePage();
        } catch { hint.Text = "读取失败，请重新加载官网后再试"; }
        finally { save.Enabled = back.Enabled = true; }
    }

    async Task<Dictionary<string,object>> Extract(string id, WebView2 view, bool manual)
    {
        if (!Allowed(id,view.Source.AbsoluteUri)) return null;
        object rules;
        layouts.TryGetValue(id,out rules);
        string script = "(" + reader + ")(" + json.Serialize(id) + "," + (manual ? "true" : "false") + "," + json.Serialize(rules) + ")";
        string raw = await view.ExecuteScriptAsync(script);
        if (closing || !Allowed(id,view.Source.AbsoluteUri)) return null;
        return json.Deserialize<Dictionary<string,object>>(raw);
    }

    async Task Refresh(string id, WebView2 view, IEnumerable<string> pages)
    {
        bool received = false;
        string status = "unknown";
        var queue = new Queue<string>(pages);
        // The creator homepage only shows an index. Get the count from the followers tab.
        if (id == "dy" && !queue.Contains(DouyinFans)) queue.Enqueue(DouyinFans);
        var retried = new HashSet<string>();
        while (queue.Count > 0) {
            var url = queue.Dequeue();
            if (closing) return;
            var ready = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            ulong navigation = 0;
            EventHandler<CoreWebView2NavigationStartingEventArgs> starting = (s,e) => navigation = e.NavigationId;
            EventHandler<CoreWebView2DOMContentLoadedEventArgs> loaded = (s,e) => {
                if (e.NavigationId == navigation) ready.TrySetResult(true);
            };
            EventHandler<CoreWebView2NavigationCompletedEventArgs> done = (s,e) => {
                if (e.NavigationId == navigation) ready.TrySetResult(e.IsSuccess);
            };
            view.CoreWebView2.NavigationStarting += starting;
            view.CoreWebView2.DOMContentLoaded += loaded;
            view.CoreWebView2.NavigationCompleted += done;
            try {
                view.CoreWebView2.Navigate(url);
                if (await Task.WhenAny(ready.Task,Task.Delay(40000)) != ready.Task || !ready.Task.Result) {
                    if (closing) return;
                    view.CoreWebView2.Stop();
                    status = "network";
                    if (id != "hey" && retried.Add(url)) queue.Enqueue(url);
                    continue;
                }
            } finally {
                if (!closing) {
                    view.CoreWebView2.NavigationStarting -= starting;
                    view.CoreWebView2.DOMContentLoaded -= loaded;
                    view.CoreWebView2.NavigationCompleted -= done;
                }
            }
            status = "unknown";
            for (int n=0; n<32 && !closing; n++) {
                await Task.Delay(1100);
                if (closing) return;
                var data = await Extract(id,view,false);
                if (data == null) continue;
                status = (string)data["state"];
                if (status == "network") break;
                if (status == "login" && n >= 2) { Send(id,"login"); return; }
                // A cold community session may land on the feed before login state is restored.
                if (n >= 10 && id == "mys" && url.Contains("/accountCenter/") &&
                    view.Source.AbsolutePath == "/ys/" && retried.Add(url)) {
                    queue.Enqueue(url);
                    break;
                }
                if (status == "data" && n >= 3) {
                    // A navigation bar can show fans before the actual list has loaded.
                    if (n < 31 && (Boolean)data["loadingMore"]) continue;
                    if (n < 12 && url == pages.Last() && ((System.Collections.ICollection)data["works"]).Count == 0) continue;
                    received = true;
                    Send(id,"part",data);
                    break;
                }
            }
        }
        Send(id,received ? "complete" : status);
    }
}
