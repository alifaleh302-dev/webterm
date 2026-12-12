const TERM_THEME = {
  background: '#070b13',
  foreground: '#dbe7ff',
  cursor: '#22d3ee',
  cursorAccent: '#070b13',
  selectionBackground: 'rgba(91, 140, 255, .32)',
  black: '#1b2333',
  red: '#ff6b81',
  green: '#3ddc97',
  yellow: '#f7c948',
  blue: '#5b8cff',
  magenta: '#c084fc',
  cyan: '#22d3ee',
  white: '#dfe8f8',
  brightBlack: '#3c4a68',
  brightRed: '#ff8fa0',
  brightGreen: '#6ee7b7',
  brightYellow: '#ffd76e',
  brightBlue: '#8ab0ff',
  brightMagenta: '#d8b4fe',
  brightCyan: '#67e8f9',
  brightWhite: '#ffffff',
};

const FONT_KEY = 'webterm.fontSize';
const MIN_FONT = 10;
const MAX_FONT = 24;

class TermManager {
  constructor(stage, tabsEl) {
    this.stage = stage;
    this.tabsEl = tabsEl;
    this.instances = new Map();
    this.activeName = null;
    this.onStateChange = () => {};
    this.fontSize = clampFont(parseInt(localStorage.getItem(FONT_KEY) || '13', 10));
    this.shell = localStorage.getItem('webterm.shell') || '';
    let resizeFrame = 0;
    window.addEventListener('resize', () => {
      if (resizeFrame) return;
      resizeFrame = requestAnimationFrame(() => {
        resizeFrame = 0;
        this.fitActive();
      });
    });
  }

  setFontSize(next) {
    this.fontSize = clampFont(next);
    localStorage.setItem(FONT_KEY, String(this.fontSize));
    this.instances.forEach((instance) => {
      instance.term.options.fontSize = this.fontSize;
      this._fit(instance);
    });
    return this.fontSize;
  }

  get active() {
    return this.activeName ? this.instances.get(this.activeName) : null;
  }

  open(name, { focus = true } = {}) {
    if (!this.instances.has(name)) this._create(name);
    this.activate(name, { focus });
    return this.instances.get(name);
  }

  _create(name) {
    const holder = document.createElement('div');
    holder.className = 'term-instance';
    holder.dataset.name = name;
    this.stage.appendChild(holder);

    const term = new Terminal({
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, "webterm-sym", monospace',
      fontSize: this.fontSize,
      lineHeight: 1.22,
      letterSpacing: 0,
      cursorBlink: true,
      cursorStyle: 'bar',
      scrollback: 5000,
      smoothScrollDuration: 0,
      drawBoldTextInBrightColors: true,
      theme: TERM_THEME,
      allowProposedApi: true,
      macOptionIsMeta: true,
      rightClickSelectsWord: true,
      fontFeatureSettings: '"liga" 0',
    });

    const fit = new FitAddon.FitAddon();
    term.loadAddon(fit);
    try {
      term.loadAddon(new WebLinksAddon.WebLinksAddon());
    } catch (_) { /* optional */ }

    term.open(holder);

    const instance = {
      name,
      term,
      fit,
      holder,
      ws: null,
      retries: 0,
      closing: false,
      dead: false,
      connected: false,
    };
    this.instances.set(name, instance);

    term.onData((data) => this._queueInput(instance, data));
    term.onResize(({ cols, rows }) => this._send(instance, { t: 'r', c: cols, r: rows }));
    term.attachCustomKeyEventHandler((event) => {
      if (event.type !== 'keydown') return true;
      if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'c') {
        const selection = term.getSelection();
        if (selection) navigator.clipboard.writeText(selection);
        return false;
      }
      if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'v') return false;
      return true;
    });

    this._connect(instance);
    return instance;
  }

  _connect(instance) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const params = new URLSearchParams({
      session: instance.name,
      cols: instance.term.cols || 80,
      rows: instance.term.rows || 24,
    });
    if (this.shell) params.set('shell', this.shell);
    const ws = new WebSocket(`${proto}//${location.host}/ws/term?${params}`);
    ws.binaryType = 'arraybuffer';
    instance.ws = ws;

    ws.onopen = () => {
      instance.connected = true;
      instance.retries = 0;
      instance.dead = false;
      this._renderTabs();
      this.onStateChange();
    };

    ws.onmessage = (event) => {
      if (typeof event.data === 'string') {
        try {
          const msg = JSON.parse(event.data);
          if (msg.t === 'exit') this._markDead(instance);
        } catch (_) { /* ignore */ }
        return;
      }
      instance.term.write(new Uint8Array(event.data));
    };

    ws.onclose = () => {
      instance.connected = false;
      this._renderTabs();
      this.onStateChange();
      if (instance.closing || instance.dead) return;
      const delay = Math.min(8000, 400 * 2 ** instance.retries);
      instance.retries += 1;
      instance.term.write(`\r\n\x1b[38;5;244m[انقطع الاتصال، إعادة المحاولة…]\x1b[0m\r\n`);
      setTimeout(() => {
        if (!instance.closing && this.instances.has(instance.name)) this._connect(instance);
      }, delay);
    };

    ws.onerror = () => { /* handled by onclose */ };
  }

  _markDead(instance) {
    instance.dead = true;
    instance.connected = false;
    instance.term.write('\r\n\x1b[38;5;203m[انتهت الجلسة]\x1b[0m\r\n');
    this._renderTabs();
    this.onStateChange();
  }

  _queueInput(instance, data) {
    instance.pending = (instance.pending || '') + data;
    if (instance.pending.length > 512) {
      this._flushInput(instance);
      return;
    }
    if (instance.inputFrame) return;
    instance.inputFrame = requestAnimationFrame(() => {
      instance.inputFrame = 0;
      this._flushInput(instance);
    });
  }

  _flushInput(instance) {
    if (instance.inputFrame) {
      cancelAnimationFrame(instance.inputFrame);
      instance.inputFrame = 0;
    }
    const data = instance.pending || '';
    instance.pending = '';
    if (data) this._send(instance, { t: 'i', d: data });
  }

  _send(instance, payload) {
    if (instance.ws && instance.ws.readyState === WebSocket.OPEN) {
      instance.ws.send(JSON.stringify(payload));
    }
  }

  reconnect(name) {
    const instance = this.instances.get(name);
    if (!instance) return;
    instance.dead = false;
    instance.retries = 0;
    if (instance.ws) {
      instance.closing = true;
      instance.ws.close();
      instance.closing = false;
    }
    instance.term.reset();
    this._connect(instance);
  }

  activate(name, { focus = true } = {}) {
    this.activeName = name;
    this.instances.forEach((instance, key) => {
      instance.holder.classList.toggle('active', key === name);
    });
    const instance = this.instances.get(name);
    if (instance) {
      requestAnimationFrame(() => {
        this._fit(instance);
        if (focus) instance.term.focus();
      });
    }
    this._renderTabs();
    this.onStateChange();
  }

  _fit(instance) {
    if (!instance.holder.classList.contains('active')) return;
    try {
      instance.fit.fit();
    } catch (_) { /* hidden */ }
  }

  fitActive() {
    if (this.active) this._fit(this.active);
  }

  close(name) {
    const instance = this.instances.get(name);
    if (!instance) return;
    instance.closing = true;
    if (instance.ws) instance.ws.close();
    instance.term.dispose();
    instance.holder.remove();
    this.instances.delete(name);
    if (this.activeName === name) {
      const next = this.instances.keys().next();
      this.activeName = next.done ? null : next.value;
      if (this.activeName) this.activate(this.activeName);
    }
    this._renderTabs();
    this.onStateChange();
  }

  write(text) {
    const instance = this.active;
    if (!instance) return;
    this._queueInput(instance, text);
    instance.term.focus();
  }

  clear() {
    if (this.active) this.active.term.clear();
  }

  _renderTabs() {
    this.tabsEl.innerHTML = '';
    this.instances.forEach((instance, name) => {
      const tab = document.createElement('div');
      tab.className = 'tab';
      if (name === this.activeName) tab.classList.add('active');
      if (instance.dead || !instance.connected) tab.classList.add('dead');
      tab.innerHTML = `<i class="dot"></i><span>${esc(name)}</span>`;
      const close = document.createElement('button');
      close.className = 'x';
      close.title = 'إغلاق التبويب';
      close.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
      close.onclick = (event) => {
        event.stopPropagation();
        this.close(name);
      };
      tab.appendChild(close);
      tab.onclick = () => this.activate(name);
      this.tabsEl.appendChild(tab);
    });
    const empty = $('#termEmpty');
    if (empty) empty.style.display = this.instances.size ? 'none' : 'grid';
  }
}

function clampFont(value) {
  if (!Number.isFinite(value)) return 13;
  return Math.min(MAX_FONT, Math.max(MIN_FONT, value));
}
