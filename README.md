# FinAgents MVP · Financial Multi-Agent Research + Signal Lab

**نسخه آزمایشی و قابل‌اجرا برای تحقیق و شبیه‌سازی. هیچ اتصال زنده به کارگزاری یا اجرای سفارش واقعی وجود ندارد.**

## قابلیت‌هایی که واقعاً پیاده‌سازی شده‌اند

- Orchestrator با سه تحلیلگر مستقل و موازی: تکنیکال، اخبار، گزارش درآمد / بنیادی؛ سپس عامل مدیریت ریسک.
- محاسبات قطعی: EMA (9/20/50/200)، RSI 14 به روش Wilder، MACD (12/26/9)، ATR 14، RVOL کندل روزانه تکمیل‌شده و محدوده مکانیکی حمایت/مقاومت ۲۰ کندل قبلی.
- VWAP واقعی جلسه و RVOL درون‌روزی **محاسبه نشده‌اند**: داده روزانه برای آن‌ها کافی نیست.
- امتیازدهی آموزشی ۰–۱۰۰، وضعیت داده، زمان آخرین کندل و ردگیری عامل‌ها.
- API و داشبورد فارسی RTL برای چهار نماد نمونه: `NVDA`, `MU`, `COHR`, `PANW`.
- وارد کردن CSV خودتان (فقط کندل روزانه کامل؛ **منبع تأیید نمی‌شود**).
- دفتر معاملات آزمایشی SQLite؛ **قیمت معامله صرفاً قیمت مرجع آخرین کندل است** و به معنی اجرای واقعی نیست.
- نقد اختیاری مبتنی بر OpenAI API، بدون اختیار تغییر امتیاز، سفارش یا محدودیت ریسک. در نبود کلید API غیرفعال است.
- تست‌های خودکار.

## اجرای محلی

Python 3.11+ لازم است.

```bash
cd financial-agent-mvp
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/generate_demo.py
python -m uvicorn app.server:app --host 127.0.0.1 --port 8000
```

مرورگر: `http://127.0.0.1:8000`

مستندات API: `http://127.0.0.1:8000/docs`

تست:

```bash
python -m pytest -q
```

## اجرای CLI (بدون مرورگر)

```bash
python -m app.cli --symbol NVDA --mode demo
python -m app.cli --symbol NVDA --mode imported --capital 5000 --max-loss 200
```

## منبع داده

- تمام فایل‌های `data/demo/*.csv` و متون demo، **مصنوعی و خیالی** هستند؛ فقط برای نشان دادن عملکرد نرم‌افزار.
- **هیچ داده زنده‌ای** به این برنامه متصل نیست. سیستم قیمت «اکنون» را ادعا نمی‌کند.
- برای ورود داده از رابط وب استفاده کنید، یا فایل‌ها را با ساختار زیر در `data/imported/SYMBOL.csv` ذخیره کنید.
- ستون‌های الزامی و ترتیب آن‌ها: `timestamp,open,high,low,close,volume`؛ زمان‌ها باید ISO 8601 و دارای ناحیه زمانی باشند.
- کندل‌ها باید **روزانه، تکمیل‌شده و مرتب‌شده** باشند. اعتبار سرویس منبع باید خارج از برنامه بررسی شود.
- برای اخبار و بنیادی اختیاری، می‌توان به‌ترتیب فایل‌های `data/imported/news.json` و `data/imported/fundamentals.json` را با ساختار نمونه‌های demo پر کرد. این داده‌ها نیز صرفاً «واردشده توسط کاربر» محسوب می‌شوند.
- برای اتصال زنده باید Adapter معتبر با API رسمی سرویس داده و بررسی زمان بازار پیاده‌سازی شود.

## تنظیم بررسی مدل زبانی (اختیاری)

```bash
export OPENAI_API_KEY="your-key-here"
export OPENAI_MODEL="a-model-id-available-in-your-API-account"
# Windows PowerShell:
# $env:OPENAI_API_KEY="..."
# $env:OPENAI_MODEL="..."
```

گزینه «نقد اختیاری» را در داشبورد فعال کنید. مدل فقط خلاصه/نقد مستند می‌نویسد؛ خروجی آن **حق تغییر سیگنال یا حدود ریسک را ندارد**. این اتصال با Responses API انجام می‌شود. کلید خود را در مخزن یا فایل عمومی قرار ندهید.

## معماری

```text
FastAPI + Web UI (RTL)
          |
     Orchestrator
          |
   +------+---------+
   |      |         |
Technical News    Earnings       [concurrent workers]
   +------+---------+
          |
   Risk Engine (deterministic)
          |
   Status & research report
          |
     Optional LLM critique (no authority)
          |
   Paper SQLite ledger (manual demo record)
```

Offline agents are independent *software analysis workers*, **not separate LLM instances**. Connecting OpenAI for optional critique does not turn all workers into autonomous AI agents. This is an honest multi-agent-compatible scaffold, not a live trading system. For a real agentic workflow, extend the adapters with sourced retrieval/tools and task-planning/hand-off with explicit limits.

## Security & limitations

- اجرا روی `127.0.0.1` و استفاده شخصی: **این پروژه برای دسترسی عمومی اینترنتی آماده نیست.** احراز هویت، HTTPS، rate limits، دسترسی چندکاربره و مدیریت اسرار برای استقرار عمومی لازم‌اند.
- `data/imported` و `paper.sqlite3` داده‌های محلی هستند و نباید بدون بررسی در Git commit شوند.
- اگر بازار باز باشد، CSV روزانهِ تکمیل‌نشده نباید به‌عنوان روز کامل وارد شود.
- تشخیص داده کهنه در MVP با آستانه ساده ۴ روز تقویمی است؛ روزهای تعطیل بازار را تشخیص نمی‌دهد. برای محیط واقعی تقویم معاملاتی لازم است.
- اعداد حمایت/مقاومت محدوده‌های مکانیکی ۲۰روزه هستند؛ نقاط تکنیکال تأییدشده نیستند.
- حد ضرر و هدف ۲R فقط محاسبات آموزشی‌اند و تضمین نمی‌شوند؛ گپ، هزینه و لغزش قیمت ممکن است زیان را بیشتر کنند.
- ثبت Paper Trade با آخرین قیمت کندل، شبیه‌سازی دقیق اجرا/کارمزد/لغزش یا P&L نیست.
- تشخیص اخبار و داده بنیادی بدون LLM به صورت دستی/شبیه‌سازی‌شده است؛ ادعای جست‌وجوی خبری خودکار وجود ندارد.

## گام بعدی

1. اتصال یک ارائه‌دهنده رسمی بازار برای **OHLCV روزانه و درون‌روزی** همراه با زمان دقیق و قرارداد داده.
2. اتصال SEC EDGAR و منبع consensus/earnings دارای مجوز، با تاریخ انتشار و شناسه منابع.
3. پیاده‌سازی واقعی session VWAP و time-adjusted RVOL از کندل‌های داخل جلسه.
4. توسعه چرخه تصمیم‌گیری Agentها همراه با tool-calling، ثبت و ارزیابی خروجی.
5. اضافه کردن بک‌تست، محاسبه هزینه معامله و Paper Trading با مدل fill واقعی‌تر.
6. احراز هویت و استقرار امن در Azure Container Apps + PostgreSQL در صورت نیاز.
