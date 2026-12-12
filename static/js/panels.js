/* ------------------------------------------------------------------ files */
const Files = {
  cwd: '/workspace',
  selected: null,
  dirty: false,

  init() {
    $('#fsGo').onclick = () => this.load($('#fsPath').value.trim());
    $('#fsPath').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') this.load($('#fsPath').value.trim());
    });
    $('#fsUp').onclick = async () => {
      const data = await api(`/api/fs/list?path=${encodeURIComponent(this.cwd)}`);
      if (data.parent) this.load(data.parent);
    };
    $$('#quickPaths button').forEach((btn) => {
      btn.onclick = () => this.load(btn.dataset.path);
    });
    $('#fsMkdir').onclick = async () => {
      const name = prompt('اسم المجلد الجديد:');
      if (!name) return;
      try {
        await api('/api/fs/mkdir', { json: { path: `${this.cwd}/${name}` } });
        toast('تم إنشاء المجلد');
        this.load(this.cwd);
      } catch (err) { toast(err.message, true); }
    };
    $('#fsUpload').onclick = () => $('#fsFileInput').click();
    $('#fsFileInput').onchange = async (event) => {
      const files = event.target.files;
      if (!files.length) return;
      const form = new FormData();
      Array.from(files).forEach((f) => form.append('files', f));
      try {
        await api(`/api/fs/upload?path=${encodeURIComponent(this.cwd)}`, { method: 'POST', body: form });
        toast('تم رفع الملفات');
        this.load(this.cwd);
      } catch (err) { toast(err.message, true); }
      event.target.value = '';
    };
    $('#previewSave').onclick = async () => {
      if (!this.selected) return;
      try {
        await api('/api/fs/write', { json: { path: this.selected.path, content: $('#previewBody').value } });
        this.dirty = false;
        toast('تم الحفظ');
      } catch (err) { toast(err.message, true); }
    };
    $('#previewDownload').onclick = () => {
      if (!this.selected) return;
      window.location.href = `/api/fs/download?path=${encodeURIComponent(this.selected.path)}`;
    };
    $('#previewTerm').onclick = () => {
      if (!this.selected) return;
      const target = this.selected.dir ? this.selected.path : this.selected.path;
      const cmd = this.selected.dir ? `cd '${target}'\n` : `cat '${target}'\n`;
      App.showView('terminal');
      App.terms.write(cmd);
    };
    $('#previewBody').addEventListener('input', () => {
      this.dirty = true;
    });
  },

  async load(path) {
    try {
      const data = await api(`/api/fs/list?path=${encodeURIComponent(path || this.cwd)}`);
      this.cwd = data.path;
      $('#fsPath').value = data.path;
      this.render(data.entries);
    } catch (err) {
      toast(err.message, true);
    }
  },

  render(entries) {
    const body = $('#fsTable tbody');
    body.innerHTML = '';
    if (!entries.length) {
      body.innerHTML = '<tr><td colspan="5" class="hint" style="padding:24px;text-align:center">مجلد فارغ</td></tr>';
      return;
    }
    entries.forEach((entry) => {
      const tr = document.createElement('tr');
      tr.className = 'clickable';
      const icon = entry.dir
        ? '<svg class="ic" viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>'
        : '<svg class="ic" viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z"/><path d="M14 3v5h5"/></svg>';
      tr.innerHTML = `
        <td><div class="fs-name ${entry.dir ? 'dir' : ''}">${icon}<span>${esc(entry.name)}${entry.link ? ' ↗' : ''}</span></div></td>
        <td class="col-size">${entry.dir ? '—' : fmtBytes(entry.size)}</td>
        <td class="col-mode">${esc(entry.mode)}</td>
        <td class="col-date">${fmtDate(entry.mtime)}</td>
        <td class="col-act">
          <button class="row-act" title="حذف">
            <svg viewBox="0 0 24 24" style="width:14px;height:14px"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/></svg>
          </button>
        </td>`;
      tr.onclick = () => (entry.dir ? this.load(entry.path) : this.preview(entry));
      tr.querySelector('.row-act').onclick = async (event) => {
        event.stopPropagation();
        if (!confirm(`حذف «${entry.name}» نهائيًا؟`)) return;
        try {
          await api('/api/fs/delete', { json: { path: entry.path } });
          toast('تم الحذف');
          this.load(this.cwd);
        } catch (err) { toast(err.message, true); }
      };
      body.appendChild(tr);
    });
  },

  async preview(entry) {
    this.selected = entry;
    $('#previewTitle').textContent = entry.path;
    const area = $('#previewBody');
    try {
      const data = await api(`/api/fs/read?path=${encodeURIComponent(entry.path)}`);
      if (data.binary) {
        area.value = 'ملف ثنائي — استخدم زر التنزيل.';
        area.readOnly = true;
        $('#previewSave').disabled = true;
      } else {
        area.value = data.content;
        area.readOnly = false;
        $('#previewSave').disabled = false;
        if (data.truncated) toast('تم عرض أول جزء من الملف فقط');
      }
      $('#previewDownload').disabled = false;
      this.dirty = false;
    } catch (err) {
      toast(err.message, true);
    }
  },
};

/* -------------------------------------------------------------- processes */
const Processes = {
  data: [],
  filter: '',

  init() {
    $('#procRefresh').onclick = () => this.load();
    $('#procFilter').addEventListener('input', (event) => {
      this.filter = event.target.value.toLowerCase();
      this.render();
    });
  },

  async load() {
    try {
      const data = await api('/api/processes?limit=120');
      this.data = data.processes;
      this.render();
    } catch (err) {
      toast(err.message, true);
    }
  },

  render() {
    const body = $('#procTable tbody');
    const rows = this.data.filter((p) => (
      !this.filter || p.args.toLowerCase().includes(this.filter) || String(p.pid).includes(this.filter)
    ));
    $('#procCount').textContent = `${rows.length} / ${this.data.length}`;
    body.innerHTML = rows.map((p) => `
      <tr>
        <td class="pid">${p.pid}</td>
        <td>${esc(p.user)}</td>
        <td class="num">${p.cpu.toFixed(1)}</td>
        <td class="num">${p.mem.toFixed(1)}</td>
        <td><span class="stat-tag">${esc(p.stat)}</span></td>
        <td class="col-mode">${esc(p.etime)}</td>
        <td><div class="cmd" title="${esc(p.args)}">${esc(p.args)}</div></td>
        <td class="col-act">
          <button class="row-act" data-pid="${p.pid}" title="إنهاء العملية">
            <svg viewBox="0 0 24 24" style="width:14px;height:14px"><path d="M6 6l12 12M18 6L6 18"/></svg>
          </button>
        </td>
      </tr>`).join('');
    $$('#procTable .row-act').forEach((btn) => {
      btn.onclick = () => this.kill(Number(btn.dataset.pid));
    });
  },

  async kill(pid) {
    if (!confirm(`إنهاء العملية ${pid}؟`)) return;
    try {
      await api(`/api/processes/${pid}/signal`, { json: { signal: 'TERM' } });
      toast('تم إرسال إشارة الإنهاء');
      setTimeout(() => this.load(), 400);
    } catch (err) { toast(err.message, true); }
  },
};

/* ----------------------------------------------------------------- system */
const System = {
  timer: null,
  last: null,

  init() {},

  start() {
    this.load();
    clearInterval(this.timer);
    this.timer = setInterval(() => this.load(), 4000);
  },

  stop() {
    clearInterval(this.timer);
    this.timer = null;
  },

  async load() {
    try {
      const data = await api('/api/system');
      this.last = data;
      this.render(data);
      return data;
    } catch (err) {
      return null;
    }
  },

  gauge(id, percent, text) {
    const node = $(`#${id}`);
    if (!node) return;
    const circle = node.querySelector('.val');
    const offset = 327 * (1 - Math.min(100, Math.max(0, percent)) / 100);
    circle.style.strokeDashoffset = offset;
    circle.style.stroke = percent > 85 ? '#f87171' : percent > 65 ? '#fbbf24' : '#5b8cff';
    node.querySelector('.gauge-num').textContent = text ?? `${percent.toFixed(0)}%`;
  },

  render(data) {
    const { cpu, memory, disks, uptime } = data;

    this.gauge('gCpu', cpu.percent);
    this.gauge('gMem', memory.percent);
    const rootDisk = disks.find((d) => d.mount === '/') || disks[0] || { percent: 0 };
    this.gauge('gDisk', rootDisk.percent);

    $('#gCpuSub').textContent = `${cpu.count} cores · ${cpu.load.map((n) => n.toFixed(2)).join(' / ')}`;
    $('#gMemSub').textContent = `${fmtBytes(memory.used)} / ${fmtBytes(memory.total)}`;
    $('#gDiskSub').textContent = `${fmtBytes(rootDisk.used)} / ${fmtBytes(rootDisk.total)}`;

    const cores = $('#cores');
    if (cores && cpu.cores.length) {
      if (cores.children.length !== cpu.cores.length) {
        cores.innerHTML = cpu.cores.map((_, i) => `
          <div class="core">
            <span class="core-label">core ${i}</span>
            <div class="core-bar"><i style="width:0%"></i></div>
            <span class="core-val">0%</span>
          </div>`).join('');
      }
      cpu.cores.forEach((value, i) => {
        const node = cores.children[i];
        if (!node) return;
        node.querySelector('.core-val').textContent = `${value.toFixed(0)}%`;
        node.querySelector('.core-bar i').style.width = `${value}%`;
      });
      $('#coreHint').textContent = `${cpu.percent.toFixed(0)}% إجمالي`;
    }

    const info = $('#sysInfo');
    if (info) {
      const rows = [
        ['المضيف', data.host.hostname],
        ['النظام', data.host.platform],
        ['المستخدم', data.host.user],
        ['Python', data.host.python],
        ['مدة التشغيل', fmtDuration(uptime)],
        ['الحمل', cpu.load.map((n) => n.toFixed(2)).join(', ')],
        ['العمليات', String(data.processes)],
        ['شبكة ↑', fmtBytes(data.net.sent)],
        ['شبكة ↓', fmtBytes(data.net.recv)],
        ['Swap', `${fmtBytes(data.swap.used)} / ${fmtBytes(data.swap.total)}`],
      ];
      info.innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('');
    }

    const list = $('#diskList');
    if (list) {
      list.innerHTML = disks.map((d) => {
        const cls = d.percent > 85 ? 'bad' : d.percent > 65 ? 'warn' : '';
        return `<div class="disk-row">
          <span class="disk-name">${esc(d.mount)}</span>
          <div class="disk-bar"><i class="${cls}" style="width:${d.percent}%"></i></div>
          <span class="disk-meta">${fmtBytes(d.used)} / ${fmtBytes(d.total)} · ${d.percent}%</span>
        </div>`;
      }).join('');
    }

    $('#miniCpu').style.width = `${cpu.percent}%`;
    $('#miniCpuVal').textContent = `${cpu.percent.toFixed(0)}%`;
    $('#miniMem').style.width = `${memory.percent}%`;
    $('#miniMemVal').textContent = `${memory.percent.toFixed(0)}%`;
    $('#chipUptime').textContent = `up ${fmtDuration(uptime)}`;
    $('#chipDisk').textContent = `disk ${rootDisk.percent}%`;
  },
};

/* ----------------------------------------------------------------- metrics */
const Metrics = {
  async load() {
    try {
      const m = await api('/api/metrics');
      const cpu = $('#miniCpu');
      if (!cpu) return;
      cpu.style.width = `${m.cpu}%`;
      $('#miniCpuVal').textContent = `${m.cpu.toFixed(0)}%`;
      $('#miniMem').style.width = `${m.mem}%`;
      $('#miniMemVal').textContent = `${m.mem.toFixed(0)}%`;
      $('#chipUptime').textContent = `up ${fmtDuration(m.uptime)}`;
      $('#chipDisk').textContent = `disk ${m.disk}%`;
    } catch (_) { /* offline */ }
  },
};

/* ----------------------------------------------------------------- docker */
const Docker = {
  init() {
    $('#dockerRefresh').onclick = () => this.load();
  },

  async load() {
    const body = $('#dockerBody');
    body.innerHTML = '<div class="empty-state">جارٍ التحميل…</div>';
    try {
      const data = await api('/api/docker');
      if (!data.available) {
        body.innerHTML = `<div class="empty-state">
          <strong>Docker غير متاح</strong>
          <p>${esc(data.error || '')}</p>
          <p>لتشغيله داخل الحاوية: <code>sudo dockerd &amp;</code></p>
        </div>`;
        return;
      }
      if (!data.containers.length) {
        body.innerHTML = '<div class="empty-state"><strong>لا توجد حاويات</strong><p>ابدأ بـ <code>docker run hello-world</code></p></div>';
        return;
      }
      body.innerHTML = data.containers.map((c) => `
        <div class="docker-card">
          <div>
            <div class="docker-name">${esc(c.Names || c.ID)}</div>
            <div class="docker-sub">${esc(c.Image)} · ${esc(c.Status)}</div>
          </div>
          <span class="stat-tag">${esc(c.State)}</span>
        </div>`).join('');
    } catch (err) {
      body.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  },
};
