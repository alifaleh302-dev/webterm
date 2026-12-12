# تشغيل webterm — دليل العمليات

دليل كامل لتشغيل المشروع على حاوية جديدة: من التثبيت حتى رابط عام يعمل، مع الإعدادات
واستكشاف الأخطاء.

---

## 1) المتطلبات

| المطلوب | ملاحظة |
| --- | --- |
| Python 3.10+ | يُنشئ `run.sh` بيئة `.venv` تلقائياً |
| `tmux` | **إلزامي** — كل تبويب جلسة tmux مستقلّة؛ بدونه لا تُنشأ جلسات |
| `bash` أو `zsh` | `zsh` يُفضَّل (يبدأ أسرع) و`bash` بديل |
| منفذ حر | الافتراضي `12000` |

```bash
sudo apt-get update && sudo apt-get install -y tmux zsh git python3 python3-venv
```

---

## 2) التثبيت

```bash
git clone https://github.com/alifaleh302-dev/webterm.git /workspace/project
cd /workspace/project

python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
```

المستودع **خاص**، فإن رفض Git الطلب استخدم توكناً:

```bash
git clone https://<TOKEN>@github.com/alifaleh302-dev/webterm.git /workspace/project
```

---

## 3) كلمة المرور

كلمة المرور ليست في المستودع (`.env` مستثنى). أنشئها قبل أول تشغيل:

```bash
printf 'WEBTERM_PASSWORD=%s\n' "$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-24)" > .env
chmod 600 .env
cat .env
```

لتغييرها لاحقاً: عدّل `.env` وأعد التشغيل. كل كوكي قديم (`webterm_auth`) يصبح غير صالح.
لتشغيل بلا كلمة مرور (بيئة معزولة فقط) احذف الملف.

---

## 4) التشغيل

```bash
./run.sh            # المنفذ 12000
./run.sh 12001      # منفذ آخر
```

`run.sh` ينفّذ بالترتيب: تحميل `.env` ← إنشاء `.venv` وتثبيت الحزم إن لزم ← تشغيل
`server.py`. في المقدمة (foreground) يتوقف الخادم بـ `Ctrl+C`.

للتشغيل الدائم في الخلفية:

```bash
mkdir -p logs
nohup ./run.sh > logs/server.log 2>&1 &
echo $! > logs/server.pid
```

إعادة التشغيل بأمان:

```bash
kill "$(cat logs/server.pid)" 2>/dev/null; sleep 1
nohup ./run.sh > logs/server.log 2>&1 & echo $! > logs/server.pid
```

---

## 5) التحقق

```bash
curl -s http://127.0.0.1:12000/health          # {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12000/login   # 200
```

دخول صحيح يُرجع 303 إلى `/`:

```bash
PW=$(cut -d= -f2 .env | tr -d '"')
curl -s -o /dev/null -w '%{http_code}\n' -X POST --data-urlencode "password=$PW" \
  http://127.0.0.1:12000/login
```

---

## 6) الرابط العام

على منصة all-hands، المنفذ **12000** منشور تلقائياً على:

```
https://work-1-<معرّف-الحاوية>.prod-runtime.all-hands.dev/
```

أي منفذ آخر (مثل `12001`) يحتاج جسراً. استخدم `tools/tunnel.py` (مكتبة قياسية فقط، لا يحتاج تثبيت):

```bash
python3 tools/tunnel.py --url https://work-1-<id>.prod-runtime.all-hands.dev \
                        --port 12001 --listen 12001
```

ثم افتح `http://127.0.0.1:12001` محلياً. الجسر شفّاف بايتياً، فتبقى TLS من طرف إلى طرف.
يأخذ كلمة المرور من `WEBTERM_PASSWORD` أو من `--password` (الجسر يمرّ عبر مسار `/ws/tunnel`
في webterm نفسه، فيلزم اجتياز المصادقة).

---

## 7) الإعدادات

| المتغيّر | الافتراضي | الوصف |
| --- | --- | --- |
| `WEBTERM_PORT` | `12000` | منفذ الاستماع (يمكن تجاوزه بوسيط `run.sh`) |
| `WEBTERM_HOST` | `0.0.0.0` | عنوان الاستماع |
| `WEBTERM_PASSWORD` | فارغ | إن حُدِّد تُطلب كلمة مرور قبل الدخول |
| `WEBTERM_CWD` | `/workspace` | مجلد البدء للجلسات الجديدة |
| `WEBTERM_TMUX_SOCKET` | `webterm` | مقبس tmux خاص بالتطبيق، منفصل عن جلساتك الأخرى |
| `WEBTERM_SHELL` | `zsh` إن وُجد | الصدفة الافتراضية (`zsh` أو `bash`) |
| `WEBTERM_DISPLAY` | `:99` | شاشة X الافتراضية لواجهة سطح المكتب (اختياري) |
| `WEBTERM_VNC_PORT` | `5900` | منفذ VNC لخادم الشاشة (اختياري) |
| `WEBTERM_WS_PORT` | `6080` | منفذ WebSocket لوسيط noVNC (اختياري) |
| `ADAPTIX_CLIENT` | `/workspace/AdaptixC2/dist/AdaptixClient` | مسار عميل Qt لواجهة سطح المكتب (اختياري) |

تُقرأ كلها من `.env` عبر `run.sh`، أو من البيئة مباشرة:

```bash
WEBTERM_PORT=12001 WEBTERM_PASSWORD='...' .venv/bin/python server.py
```

---

## 8) الجلسات والاستمرارية

- كل تبويب = جلسة tmux على المقبس `webterm`، فالأوامر تبقى حيّة بعد إغلاق المتصفح.
- إعادة الاتصال: أعد تحميل الصفحة واختر الجلسة من قائمة «الجلسات».
- إنهاء جلسة من الطرفية: `tmux -L webterm kill-session -t <الاسم>`.
- عرض الجلسات: `tmux -L webterm ls`.

---

## 9) استكشاف الأخطاء

| العرض | السبب المرجّح | الحل |
| --- | --- | --- |
| `Address already in use` | منفذ مشغول | `ss -ltnp \| grep 12000` ثم أوقف العملية أو غيّر المنفذ |
| `/api/sessions` يُرجع خطأ و`tmux:false` | tmux غير مثبّت | `sudo apt-get install -y tmux` ثم أعد التشغيل |
| صفحة بيضاء أو CSS قديم | كاش المتصفح | `Ctrl+Shift+R` (الأصول تحمل `?v=` فالتحديث يبطل الكاش) |
| 502 من الرابط العام | الخادم لا يستمع على `0.0.0.0` أو متوقف | `curl 127.0.0.1:12000/health` ثم راجع `logs/server.log` |
| `ModuleNotFoundError` | `.venv` ناقص | `rm -rf .venv && ./run.sh` |
| الدخول يعيدك لصفحة الدخول | كوكي قديم بعد تغيير كلمة المرور | امسح كوكي `webterm_auth` |

سجلّ التشغيل:

```bash
tail -50 logs/server.log
```

---

## 10) التحديث

```bash
cd /workspace/project
git pull
.venv/bin/pip install -q -r requirements.txt
kill "$(cat logs/server.pid)" 2>/dev/null; sleep 1
nohup ./run.sh > logs/server.log 2>&1 & echo $! > logs/server.pid
```

---

## 11) ملاحظات أمنية

- التطبيق يمنح تحكّماً كاملاً في الحاوية لمن يصل إليه. على رابط عام، **كلمة مرور إلزامية**.
- الكوكي `webterm_auth` يخزّن كلمة المرور نفسها؛ غيّرها دورياً وأعد التشغيل.
- `.env` بصلاحيات `600` ولا يُرفع إلى Git أبداً.
- `WEBTERM_TMUX_SOCKET` منفصل حتى لا تتأثر جلساتك الأخرى بإيقاف التطبيق.
