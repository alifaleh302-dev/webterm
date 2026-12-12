# دليل الوكلاء — تشغيل webterm

تعليمات موجّهة لأي وكيل (أو إنسان) يحاول تشغيل هذا المشروع. مبنية على تجربة فعلية،
وتذكر الأعطال التي تستهلك وقتاً فعلاً.

---

## 0) تأكّد أولاً أنك في المشروع الصحيح

هذا المشروع = **Python + FastAPI + xterm.js**، نقطة الدخول `server.py`، ويُشغَّل بـ `run.sh`.

يوجد مشروع آخر بنفس الاسم (`webterm`) يُوزَّع كملف تنفيذي `bin/webterm` (Go/ghostty-web،
فيه «Session Dashboard» و`--landing-manifest`). إن رأيت `bin/webterm` أو `go.mod` فأنت
في المستودع الخطأ — هذا الدليل لا يخصّه.

علامة سريعة:
```bash
ls server.py run.sh requirements.txt   # يجب أن تظهر الثلاثة
```

---

## 1) المتطلبات

| المتطلب | إلزامي؟ | لماذا | فحص |
| --- | --- | --- | --- |
| Python 3.10+ | نعم | الخادم | `python3 -V` |
| `tmux` | **نعم** | كل تبويب = جلسة tmux؛ بدونه `/api/sessions` يفشل | `tmux -V` |
| `zsh` | مفضّل | صدفة أسرع وأخف من bash | `zsh --version` |
| `bash` | بديل | يعمل لو zsh غير موجود | `bash --version` |
| `openssl` | نعم عملياً | توليد كلمة المرور | `openssl version` |

```bash
sudo apt-get update && sudo apt-get install -y tmux zsh git python3 python3-venv openssl
```

`run.sh` ينشئ `.venv` ويثبّت `requirements.txt` تلقائياً، فلا حاجة لتثبيت pip يدوياً.

---

## 2) التشغيل — خمس خطوات

```bash
# 1) المشروع
cd /workspace/project            # أو مسار الاستنساخ

# 2) كلمة المرور (غير موجودة في المستودع)
printf 'WEBTERM_PASSWORD=%s\n' "$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-24)" > .env
chmod 600 .env

# 3) التشغيل
./run.sh                         # 12000 | أو: ./run.sh 12001
```

للتشغيل الدائم:

```bash
mkdir -p logs
nohup ./run.sh > logs/server.log 2>&1 &
echo $! > logs/server.pid
```

الاستنساخ من مستودع خاص:

```bash
git clone https://<TOKEN>@github.com/alifaleh302-dev/webterm.git /workspace/project
```

---

## 3) التحقق — لا تبلّغ بالنجاح قبل تنفيذه

```bash
curl -s http://127.0.0.1:12000/health        # {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12000/login   # 200

PW=$(cut -d= -f2 .env)
curl -s -o /dev/null -w '%{http_code}\n' -X POST --data-urlencode "password=$PW" \
  http://127.0.0.1:12000/login                # 303 = الدخول ناجح
```

ثم افتح الرابط العام. على منصة all-hands:

| المنفذ | الرابط |
| --- | --- |
| 12000 | `https://work-1-<runtime-id>.prod-runtime.all-hands.dev/` |
| 12001 | `https://work-2-<runtime-id>.prod-runtime.all-hands.dev/` |

`<runtime-id>` موجود في `$RUNTIME_ID` أو في اسم المضيف (`hostname`).

---

## 4) أخطاء شائعة — من التجربة الفعلية

| العرض | السبب | الحل |
| --- | --- | --- |
| الطرفية تعرض `###PS1JSON###{...}###PS1END###` خاماً | الصدفة تخرج علامات موجّه يقرأها عميل آخر. **لا يحدث مع هذا المشروع** (server.py يمرّر `-e PS1= -e PROMPT_COMMAND=` إلى tmux)؛ يحدث مع `bin/webterm` أو عند تشغيل صدفة بـ rc غريب | للمشروع الآخر: `env -u PROMPT_COMMAND -u PS1 ./bin/webterm ...` |
| `/api/sessions` خطأ أو `tmux:false` | tmux غير مثبّت | `apt-get install -y tmux` ثم أعد التشغيل |
| `Address already in use` | المنفذ مشغول (غالباً نسخة قديمة) | `ss -ltnp \| grep 12000` ثم أوقف العملية أو استخدم 12001 |
| صفحة بلا تنسيق | كاش المتصفح | `Ctrl+Shift+R`؛ الأصول تحمل `?v=N` |
| `ModuleNotFoundError` | `.venv` ناقص/تالف | `rm -rf .venv && ./run.sh` |
| 502 من الرابط العام | الخادم متوقف أو يستمع على `127.0.0.1` فقط | `curl 127.0.0.1:PORT/health`، وتأكد `WEBTERM_HOST=0.0.0.0` |
| الدخول يعيدك لصفحة الدخول | كوكي قديم بعد تغيير كلمة المرور | امسح كوكي `webterm_auth` |

---

## 5) محاذير أمنية

- `.env` يحتوي كلمة المرور الحقيقية — **لا ترفعه إلى Git ولا تنسخه إلى مستودع أو لوج**.
- لا تشغّل التطبيق بلا كلمة مرور على رابط عام: من يصل إليه يتحكّم كامل بالحاوية.
- `.venv/` و`logs/` و`__pycache__/` مستثناة في `.gitignore` — لا تدفعها.

---

## 6) للمشرف على أكثر من حاوية

- كل محادثة/حاوية معزولة: نفس المشروع يحتاج تشغيلاً مستقلاً في كل واحدة.
- إن كان المنفذ 12000 مشغولاً بتطبيق آخر، شغّل هذا على 12001 واستخدم رابط `work-2`.
- ملفات التشغيل المفصّل: [`RUN.md`](RUN.md).
