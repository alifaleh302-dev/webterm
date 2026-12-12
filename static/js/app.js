const VIEWS = {
  terminal: ['الطرفية', 'جلسة طرفية دائمة داخل الحاوية'],
  files: ['الملفات', 'تصفّح الملفات وحرّرها'],
  processes: ['العمليات', 'راقب العمليات وأنهِ ما لا تحتاجه'],
  system: ['النظام', 'موارد الحاوية واستهلاكها'],
  docker: ['Docker', 'حالة حاويات Docker داخل البيئة'],
  desktop: ['Adaptix', 'عميل AdaptixClient يعمل داخل الحاوية'],
};

const VNC_URL = '/static/novnc/vnc.html?autoconnect=1&resize=scale&reconnect=1&path=../../ws/vnc';

const KEY_SEQUENCES = {
  esc: '\x1b',
  tab: '\t',
  ctrlc: '\x03',
  ctrld: '\x04',
  ctrlz: '\x1a',
  up: '\x1b[A',
  down: '\x1b[B',
  right: '\x1b[C',
  left: '\x1b[D',
  home: '\x1b[H',
  end: '\x1b[F',
  pipe: '|',
  tilde: '~',
  dash: '-',
  slash: '/',
};

const App = {
  view: 'terminal',
  terms: null,
  sessions: [],
  info: {},
  pollTimer: null,

  async init() {
    this.terms = new TermManager($('#termStage'), $('#termTabs'));
    this.terms.onStateChange = () => this.syncConn();

    Files.init();
    Processes.init();
    Docker.init();
    Desktop.bind();
    System.init();

    this.bindChrome();
    this.bindTerminalTools();

    try {
      this.info = await api('/api/info');
      const host = $('#hostname');
      host.textContent = 'rashed@kali';
      host.title = this.info.hostname || '';
      document.title = 'rashed@kali — webterm';
      this.applyShells();
    } catch (_) { /* ignore */ }

    await this.refreshSessions();
    if (this.sessions.length) {
      this.terms.open(this.sessions[0].name);
    } else {
      await this.newSession();
    }

    this.heartbeat();
    this.pollTimer = setInterval(() => this.heartbeat(), 4000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        this.heartbeat();
        this.refreshSessions(true);
      }
    });
    window.addEventListener('focus', () => this.refreshSessions(true));
  },

  heartbeat() {
    if (document.hidden) return;
    if (this.view === 'system') System.load();
    else Metrics.load();
  },

  applyShells() {
    const pick = $('#shellPick');
    if (!pick) return;
    const shells = this.info.shells || [];
    if (shells.length) {
      pick.innerHTML = shells.map((s) => `<option value="${s}">${s}</option>`).join('');
    }
    const saved = localStorage.getItem('webterm.shell');
    const preferred = shells.includes(saved) ? saved : this.info.shell;
    if (preferred && shells.includes(preferred)) pick.value = preferred;
    this.terms.shell = pick.value;
    pick.onchange = () => {
      this.terms.shell = pick.value;
      localStorage.setItem('webterm.shell', pick.value);
    };
  },

  bindChrome() {
    $$('.nav-item').forEach((item) => {
      item.onclick = () => this.showView(item.dataset.view);
    });
    $('#collapseBtn').onclick = () => $('.app').classList.toggle('collapsed');
    $('#menuBtn').onclick = () => $('.app').classList.toggle('drawer');
    $('#newSessionBtn').onclick = () => this.newSession();
    $('#emptyNewBtn').onclick = () => this.newSession();
    $('#refreshBtn').onclick = () => this.refreshView();
    $('#termReconnect').onclick = () => {
      if (this.terms.activeName) this.terms.reconnect(this.terms.activeName);
    };
    $('#focusBtn').onclick = () => this.toggleFocus();
    $('#fontMinus').onclick = () => this.bumpFont(-1);
    $('#fontPlus').onclick = () => this.bumpFont(1);
    $$('#keybar button').forEach((btn) => {
      btn.onmousedown = (event) => event.preventDefault();
      btn.onclick = () => this.terms.write(KEY_SEQUENCES[btn.dataset.seq] || '');
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        $('.app').classList.remove('drawer');
        if ($('.app').classList.contains('focus')) this.toggleFocus();
      }
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === 't') {
        event.preventDefault();
        this.newSession();
      }
    });
  },

  toggleFocus() {
    const app = $('.app');
    app.classList.toggle('focus');
    requestAnimationFrame(() => this.terms.fitActive());
  },

  bumpFont(delta) {
    const size = this.terms.setFontSize(this.terms.fontSize + delta);
    toast(`حجم الخط: ${size}`);
  },

  bindTerminalTools() {
    $$('.term-tools .tool[data-cmd]').forEach((btn) => {
      btn.onclick = () => {
        const cmd = btn.dataset.cmd;
        if (cmd === 'clear') this.terms.clear();
        else this.terms.write(`${cmd}\n`);
      };
    });
  },

  showView(name) {
    if (!VIEWS[name]) return;
    this.view = name;
    $$('.nav-item').forEach((item) => item.classList.toggle('active', item.dataset.view === name));
    $$('.view').forEach((view) => view.classList.toggle('active', view.id === `view-${name}`));
    $('#viewTitle').textContent = VIEWS[name][0];
    $('#viewSub').textContent = VIEWS[name][1];
    $('.app').classList.remove('drawer');

    if (name === 'terminal') {
      this.terms.fitActive();
      System.stop();
    }
    if (name === 'files') {
      Files.load(Files.cwd);
      System.stop();
    }
    if (name === 'processes') {
      Processes.load();
      System.stop();
    }
    if (name === 'system') System.start();
    if (name === 'docker') {
      Docker.load();
      System.stop();
    }
    if (name === 'desktop') {
      Desktop.open();
      System.stop();
    }
  },

  refreshView() {
    if (this.view === 'files') Files.load(Files.cwd);
    else if (this.view === 'processes') Processes.load();
    else if (this.view === 'system') System.load();
    else if (this.view === 'docker') Docker.load();
    else if (this.view === 'desktop') Desktop.reload();
    else this.refreshSessions();
    toast('تم التحديث');
  },

  async refreshSessions(silent = false) {
    try {
      const data = await api('/api/sessions');
      this.sessions = data.sessions;
      this.renderSessions();
    } catch (err) {
      if (!silent) toast(err.message, true);
    }
  },

  renderSessions() {
    const list = $('#sessionList');
    list.innerHTML = '';
    if (!this.sessions.length) {
      list.innerHTML = '<div class="hint" style="padding:6px 10px">لا جلسات</div>';
      return;
    }
    this.sessions.forEach((session) => {
      const item = document.createElement('div');
      item.className = 'session-item';
      if (this.terms.activeName === session.name) item.classList.add('active');
      item.innerHTML = `<i class="session-dot"></i><span class="session-name">${esc(session.name)}</span>`;
      const kill = document.createElement('button');
      kill.className = 'session-kill';
      kill.title = 'إنهاء الجلسة';
      kill.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
      kill.onclick = (event) => {
        event.stopPropagation();
        this.killSession(session.name);
      };
      item.appendChild(kill);
      item.onclick = () => {
        this.showView('terminal');
        this.terms.open(session.name);
        this.renderSessions();
      };
      list.appendChild(item);
    });
  },

  async newSession() {
    const used = new Set(this.sessions.map((s) => s.name));
    let index = this.sessions.length + 1;
    let name = `sess-${index}`;
    while (used.has(name)) {
      index += 1;
      name = `sess-${index}`;
    }
    const shell = this.terms.shell || ($('#shellPick') && $('#shellPick').value) || '';
    try {
      await api('/api/sessions', { json: { name, shell } });
      await this.refreshSessions(true);
      this.showView('terminal');
      this.terms.open(name);
      this.renderSessions();
    } catch (err) {
      toast(err.message, true);
    }
  },

  async killSession(name) {
    if (!confirm(`إنهاء الجلسة «${name}» وكل ما يعمل داخلها؟`)) return;
    try {
      await api(`/api/sessions/${encodeURIComponent(name)}`, { method: 'DELETE' });
      this.terms.close(name);
      await this.refreshSessions(true);
      toast('تم إنهاء الجلسة');
    } catch (err) {
      toast(err.message, true);
    }
  },

  syncConn() {
    const active = this.terms.active;
    const state = $('#connState');
    const online = active ? active.connected : false;
    state.classList.toggle('off', !online);
    state.querySelector('span').textContent = online ? 'متصل' : 'غير متصل';
    this.renderSessions();
  },
};

window.addEventListener('DOMContentLoaded', () => App.init());

const Desktop = {
  ready: false,

  async open() {
    const frame = $('#desktopFrame');
    if (!this.ready) {
      await this.start();
      frame.src = VNC_URL;
      this.ready = true;
    }
  },

  async start() {
    const status = $('#desktopStatus');
    status.textContent = 'جارٍ التشغيل…';
    try {
      const data = await api('/api/desktop/start', { method: 'POST' });
      const s = data.status;
      status.textContent = s.client ? 'العميل يعمل' : 'تعذّر تشغيل العميل';
      status.classList.toggle('bad', !s.client);
      if (!data.client_started && data.started.length === 0) {
        status.textContent = 'العميل يعمل';
      }
    } catch (err) {
      status.textContent = err.message;
      status.classList.add('bad');
    }
  },

  reload() {
    $('#desktopFrame').src = VNC_URL;
  },

  openTab() {
    window.open(VNC_URL, '_blank');
  },

  bind() {
    $('#desktopStart').onclick = () => this.start();
    $('#desktopReload').onclick = () => this.reload();
    $('#desktopTab').onclick = () => this.openTab();
  },
};
