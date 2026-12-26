# -*- coding: utf-8 -*-
"""
================================================================================
        بوت نقاط شكراً فودافون — Shokran Points Bot v1.0 ULTRA
================================================================================
بوت تيليجرام متكامل لفحص نقاط برنامج «شكراً» من فودافون لأي عدد من الحسابات
(1000+ حساب) بشكل تسلسلي آمن، مع استيراد جماعي من ملفات أو قواعد بيانات،
لوحة تحكم كاملة للأدمن، تحويل النقاط لفلوس، تقارير، نسخ احتياطي، بروكسيات،
جدولة تلقائية، وكل ده في ملف واحد.

المميزات باختصار:
  • استيراد حسابات دفعة واحدة من: TXT / CSV / TSV / JSON / SQLite DB / XLSX
    وكذلك لصق الحسابات في الشات.
  • فحص تسلسلي (واحد ورا التاني) مع تقدّم حي، إيقاف مؤقت/استكمال/إلغاء،
    استكمال تلقائي بعد إعادة تشغيل البوت، إعادة محاولة للأخطاء المؤقتة.
  • جلب نقاط شكراً + النقاط القريبة من الانتهاء + تاريخ الانتهاء + العضوية
    + القيمة التقديرية بالجنيه + شرائح التحويل.
  • تحويل النقاط إلى فلوس على محفظة فودافون كاش (للأدمن أو من تمنحه الصلاحية).
  • جلسات محفوظة (access/refresh tokens) مشفّرة لتقليل تسجيل الدخول والحظر.
  • بصمة جهاز ثابتة لكل رقم (Sticky Fingerprint) + بروكسي اختياري/متعدد.
  • قاعدة بيانات SQLite بوضع WAL + تشفير كلمات المرور والتوكنات.
  • لوحة تحكم كاملة: مستخدمون، إحصائيات، دفعات، إعدادات، بروكسيات،
    إرسال جماعي، سجلات، سجل تحويلات، نسخة احتياطية، اشتراكات، حظر.
  • كشف تلقائي للحسابات يومياً (اختياري) + إشعارات.
  • تصدير CSV بترميز UTF-8 BOM يفتح مباشرة على Excel.

التشغيل:
  1) pip install -r requirements.txt
  2) انسخ .env.example إلى .env وضع BOT_TOKEN و OWNER_ID
  3) python "بوت نقاط شكرا لفودافون.py" --doctor
  4) python "بوت نقاط شكرا لفودافون.py"

ملاحظة أمنية: التوكن ومفتاح التشفير لا يُكتبان داخل الملف؛ من ملف .env فقط.
================================================================================
"""

from __future__ import annotations

import asyncio
import base64
import csv
import functools
import hashlib
import html
import io
import json
import logging
import os
import random
import re
import sqlite3
import string
import sys
import tempfile
import time
import traceback
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

try:
    CAIRO_TZ = ZoneInfo("Africa/Cairo")
except Exception:  # pragma: no cover
    CAIRO_TZ = None

import requests
from requests.adapters import HTTPAdapter

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, Conflict, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# python-dotenv اختياري — ولو مش متثبت فيه محلل .env مدمج بسيط
try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None


def _parse_env_file_fallback(path: Path) -> int:
    """قراءة ملف .env يدوياً (KEY=VALUE) من غير أي مكتبات خارجية. بيرجّع عدد المتغيرات."""
    loaded = 0
    try:
        raw_text = path.read_text(encoding="utf-8-sig")
    except Exception:
        return 0
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key not in os.environ:
            os.environ[key] = value
            loaded += 1
    return loaded


# ==============================================================================
#  1) الإعدادات العامة والمسارات
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
for _env_candidate in (BASE_DIR / ".env", Path.cwd() / ".env"):
    try:
        if not _env_candidate.is_file():
            continue
        if load_dotenv is not None:
            load_dotenv(_env_candidate, override=False)
        else:
            _parse_env_file_fallback(_env_candidate)
        # أول ملف .env موجود يكفي (المتغيرات المضبوطة في البيئة لها الأولوية)
        break
    except Exception:
        pass


def env_str(name: str, default: str = "") -> str:
    return (os.getenv(name) or default or "").strip()


def env_int(name: str, default: int = 0) -> int:
    raw = env_str(name)
    try:
        return int(raw) if raw else default
    except Exception:
        return default


def env_bool(name: str, default: bool = False) -> bool:
    raw = env_str(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on", "نعم", "تشغيل")


def _resolve_data_dir() -> Path:
    candidates: List[Path] = []
    env_dir = env_str("BOT_DATA_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    candidates.extend(
        [
            BASE_DIR / "data",
            BASE_DIR,
            Path.home() / ".local/share/shokran_points_bot",
            Path(tempfile.gettempdir()) / "shokran_points_bot",
        ]
    )
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return cand
        except Exception:
            continue
    fallback = Path(tempfile.gettempdir()) / "shokran_points_bot"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


DATA_DIR: Path = _resolve_data_dir()
# اسم قاعدة البيانات يقبل التغيير من البيئة (مفيد للاختبارات)
DB_PATH: Path = Path(env_str("SHOKRAN_DB_PATH", str(DATA_DIR / "shokran_bot.db"))).expanduser()
LOG_PATH: Path = DATA_DIR / "bot.log"
SECRET_PATH: Path = DATA_DIR / "secret.key"
EXPORT_DIR: Path = DATA_DIR / "exports"
TMP_DIR: Path = DATA_DIR / "tmp"
BACKUP_DIR: Path = DATA_DIR / "backups"
for _dir in (EXPORT_DIR, TMP_DIR, BACKUP_DIR):
    try:
        _dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

BOT_TOKEN: str = env_str("BOT_TOKEN")
OWNER_ID: int = env_int("OWNER_ID", 0)
ADMIN_IDS_ENV: List[int] = [OWNER_ID] if OWNER_ID else []
for _part in env_str("ADMIN_IDS").replace(";", ",").split(","):
    _part = _part.strip()
    if _part.isdigit():
        _v = int(_part)
        if _v not in ADMIN_IDS_ENV:
            ADMIN_IDS_ENV.append(_v)

APP_VERSION = "1.0.0-ULTRA"
APP_NAME = "بوت نقاط شكراً فودافون"

# فودافون — القيم دي قابلة للتغيير من البيئة (للاختبارات/التحديثات)
VODAFONE_API = env_str("VODAFONE_API_BASE", "https://mobile.vodafone.com.eg/services/dxl").rstrip("/")
VODAFONE_WEB = env_str("VODAFONE_WEB_BASE", "https://web.vodafone.com.eg/services/dxl").rstrip("/")
TOKEN_URL = env_str(
    "VODAFONE_TOKEN_URL",
    "https://mobile.vodafone.com.eg/auth/realms/vf-realm/protocol/openid-connect/token",
)
CLIENT_MAIN = {
    "client_id": env_str("VODAFONE_CLIENT_ID_MAIN", "AnaVF"),
    "client_secret": env_str("VODAFONE_CLIENT_SECRET_MAIN", "dca0pbLUWXVhXR266Gw1iT5rqwvvJQoN"),
}
SSL_VERIFY: bool = env_bool("SSL_VERIFY", True)
VODAFONE_PROXY: str = env_str("VODAFONE_PROXY")
REQUEST_TIMEOUT = 25
TOKEN_REFRESH_MARGIN_SECONDS = 120
TELEGRAM_MSG_LIMIT = 3900

# إعدادات افتراضية للبوت (تُخزّن في جدول settings)
DEFAULT_SETTINGS: Dict[str, str] = {
    # السرعة والأمان
    "check_delay_ms": "800",              # تأخير بين كل حساب وآخر (مللي ثانية)
    "check_retries": "2",                 # عدد إعادة المحاولات للأخطاء المؤقتة
    "batch_retry_delay_ms": "3000",       # تأخير أول إعادة محاولة
    "auto_pause_after_failures": "15",    # إيقاف الدفعة مؤقتاً بعد X فشل متتالي مؤقت
    "max_active_batches": "2",            # أقصى عدد دفعات شغالة في نفس الوقت على مستوى البوت
    "auto_resume_batches": "1",           # استكمال الدفعات بعد إعادة تشغيل البوت
    # الصلاحيات
    "free_mode": "1",                     # 1: البوت متاح للجميع بحدود، 0: للمشتركين فقط
    "daily_limit_free": "0",              # حد الفحص اليومي للمجاني (0 = غير محدود)
    "daily_limit_sub": "0",               # حد الفحص اليومي للمشترك (0 = غير محدود)
    "max_accounts_free": "1500",          # حد الحسابات للمستخدم المجاني
    "max_accounts_sub": "10000",          # حد الحسابات للمشترك
    "conversion_enabled": "1",            # تفعيل التحويل للنقاط (للأدمن دائماً)
    "allow_user_conversion": "0",         # السماح للمستخدمين العاديين بالتحويل
    # الاستيراد
    "max_import_rows": "5000",            # أقصى عدد صفوف في ملف استيراد واحد
    "max_batch_size": "5000",             # أقصى حجم دفعة فحص
    # عام
    "maintenance_mode": "0",              # وضع الصيانة (يمنع غير الأدمن)
    "maintenance_text": "🛠 البوت في وضع الصيانة حالياً. جرّب تاني بعد قليل.",
    "support_username": "",               # بدون @
    "channel_username": "",               # بدون @
    "referral_bonus_days": "1",           # أيام هدية لكل إحالة جديدة
    "notify_owner_errors": "1",           # إشعار المالك بالأخطاء
    # الفحص التلقائي
    "auto_check_enabled": "0",
    "auto_check_hour": "3",
    "auto_check_minute": "0",
    "auto_check_scope": "owner",          # owner / all
    # البروكسي
    "use_proxy_pool": "0",                # 1: استخدام قائمة البروكسيات بالتبديل
    "single_proxy_url": "",               # بروكسي واحد إضافي (غير VODAFONE_PROXY)
    # إحصائيات تشغيل
    "last_auto_check_date": "",
    "owner_bootstrapped": "0",
}

# قواعد التحقق من الإعدادات عند تعديلها من لوحة التحكم
SETTING_RULES: Dict[str, Dict[str, Any]] = {
    "check_delay_ms": {"type": "int", "min": 0, "max": 60000, "label": "تأخير بين الحسابات (ms)", "hint": "0 = بدون تأخير (غير مستحسن). المستحسن 600 إلى 1500."},
    "check_retries": {"type": "int", "min": 0, "max": 5, "label": "عدد إعادة المحاولات", "hint": "عدد مرات إعادة المحاولة للأخطاء المؤقتة فقط (شبكة/5xx/429)."},
    "batch_retry_delay_ms": {"type": "int", "min": 500, "max": 60000, "label": "تأخير إعادة المحاولة (ms)", "hint": "أول تأخير بعد فشل مؤقت، وبعدها يتضاعف."},
    "auto_pause_after_failures": {"type": "int", "min": 1, "max": 200, "label": "إيقاف بعد X فشل متتالي", "hint": "لو كل الحسابات بتفشل بشكل مؤقت، الدفعة تقف لوحدها عشان متضربش الحسابات."},
    "max_active_batches": {"type": "int", "min": 1, "max": 10, "label": "أقصى دفعات شغالة معاً", "hint": "يفضل 1 أو 2 لتقليل الضغط على فودافون."},
    "auto_resume_batches": {"type": "bool", "label": "استكمال الدفعات بعد إعادة التشغيل", "hint": "1 = يكمل الدفعات اللي كانت شغالة لو البوت وقف/عمل restart."},
    "free_mode": {"type": "bool", "label": "الوضع المجاني", "hint": "1 = كل المستخدمين يقدروا يستخدموا البوت بحدود. 0 = المشتركين والأدمن فقط."},
    "daily_limit_free": {"type": "int", "min": 0, "max": 1000000, "label": "حد الفحص اليومي للمجاني", "hint": "0 = غير محدود."},
    "daily_limit_sub": {"type": "int", "min": 0, "max": 1000000, "label": "حد الفحص اليومي للمشترك", "hint": "0 = غير محدود."},
    "max_accounts_free": {"type": "int", "min": 0, "max": 1000000, "label": "أقصى حسابات للمجاني", "hint": "0 = غير محدود."},
    "max_accounts_sub": {"type": "int", "min": 0, "max": 1000000, "label": "أقصى حسابات للمشترك", "hint": "0 = غير محدود."},
    "conversion_enabled": {"type": "bool", "label": "تفعيل تحويل نقاط شكراً", "hint": "0 = إيقاف التحويل للجميع (بما فيهم الأدمن)."},
    "allow_user_conversion": {"type": "bool", "label": "السماح للمستخدمين العاديين بالتحويل", "hint": "0 = التحويل للأدمن فقط."},
    "max_import_rows": {"type": "int", "min": 1, "max": 100000, "label": "أقصى صفوف في ملف استيراد", "hint": "حد أمان لحجم الملفات."},
    "max_batch_size": {"type": "int", "min": 1, "max": 50000, "label": "أقصى حجم لدفعة الفحص", "hint": "أقصى عدد حسابات في الدفعة الواحدة."},
    "maintenance_mode": {"type": "bool", "label": "وضع الصيانة", "hint": "1 = إيقاف البوت مؤقتاً لغير الأدمن."},
    "maintenance_text": {"type": "text", "max_len": 500, "label": "رسالة الصيانة", "hint": "الرسالة الظاهرة للمستخدمين وقت الصيانة."},
    "support_username": {"type": "text", "max_len": 64, "label": "يوزر الدعم (بدون @)", "hint": "مثال: VodafoneSupport"},
    "channel_username": {"type": "text", "max_len": 64, "label": "يوزر القناة (بدون @)", "hint": "مثال: MyChannel"},
    "referral_bonus_days": {"type": "int", "min": 0, "max": 365, "label": "أيام هدية الإحالة", "hint": "أيام اشتراك هدية لمن يدعو مستخدماً جديداً."},
    "notify_owner_errors": {"type": "bool", "label": "إشعار المالك بالأخطاء", "hint": "1 = إرسال الأخطاء للمالك."},
    "auto_check_enabled": {"type": "bool", "label": "الفحص التلقائي اليومي", "hint": "1 = فحص كل الحسابات يومياً في الوقت المحدد."},
    "auto_check_hour": {"type": "int", "min": 0, "max": 23, "label": "ساعة الفحص التلقائي", "hint": "بتوقيت القاهرة (0-23)."},
    "auto_check_minute": {"type": "int", "min": 0, "max": 59, "label": "دقيقة الفحص التلقائي", "hint": "0-59."},
    "auto_check_scope": {"type": "enum", "values": ["owner", "all"], "label": "نطاق الفحص التلقائي", "hint": "owner = حسابات المالك فقط، all = كل حسابات البوت."},
    "use_proxy_pool": {"type": "bool", "label": "استخدام قائمة البروكسيات", "hint": "1 = توزيع الطلبات على البروكسيات المضافة من لوحة التحكم."},
    "single_proxy_url": {"type": "text", "max_len": 300, "label": "بروكسي واحد إضافي", "hint": "مثال: http://user:pass@ip:port (فاضي = بدون)."},
}

SETTING_GROUPS: Dict[str, List[str]] = {
    "speed": ["check_delay_ms", "check_retries", "batch_retry_delay_ms", "auto_pause_after_failures", "max_active_batches", "auto_resume_batches"],
    "limits": ["free_mode", "daily_limit_free", "daily_limit_sub", "max_accounts_free", "max_accounts_sub", "conversion_enabled", "allow_user_conversion"],
    "import": ["max_import_rows", "max_batch_size"],
    "auto": ["auto_check_enabled", "auto_check_hour", "auto_check_minute", "auto_check_scope"],
    "general": ["maintenance_mode", "maintenance_text", "support_username", "channel_username", "referral_bonus_days", "notify_owner_errors", "use_proxy_pool", "single_proxy_url"],
}

SETTING_GROUP_TITLES: Dict[str, str] = {
    "speed": "⏱ السرعة والتأخير",
    "limits": "🔐 الصلاحيات والحدود",
    "import": "📥 الاستيراد والدفعات",
    "auto": "🤖 الفحص التلقائي",
    "general": "🛠 إعدادات عامة",
}

# حالات الحساب
STATUS_LABELS: Dict[str, str] = {
    "unchecked": "⏳ لم يُفحص بعد",
    "ok": "✅ تم الفحص",
    "no_loyalty": "ℹ️ لا يوجد اشتراك شكراً/نقاط",
    "invalid_credentials": "❌ الرقم أو كلمة المرور غلط",
    "locked": "🔒 الحساب مقفول مؤقتاً",
    "otp_required": "📲 مطلوب توثيق OTP",
    "forbidden": "🚫 مرفوض من فودافون (غالباً IP/بروكسي)",
    "rate_limited": "⏳ محاولات كتير (429)",
    "network_error": "🌐 خطأ شبكة/تايم أوت",
    "server_error": "⚠️ سيرفر فودافون مشغول",
    "loyalty_error": "🎁 فشل جلب نقاط شكراً",
    "loyalty_forbidden": "🚫 فودافون رفضت طلب النقاط (403)",
    "unknown_error": "❓ خطأ غير معروف",
}
FAILED_STATUSES = {
    "invalid_credentials", "locked", "otp_required", "forbidden", "rate_limited",
    "network_error", "server_error", "loyalty_error", "loyalty_forbidden", "unknown_error",
}
TRANSIENT_STATUSES = {"rate_limited", "network_error", "server_error", "loyalty_error"}


# ==============================================================================
#  2) اللوج
# ==============================================================================
logger = logging.getLogger("shokran")
logger.setLevel(logging.INFO)


def setup_logging(verbose: bool = False) -> None:
    if getattr(setup_logging, "_done", False):
        return
    setup_logging._done = True  # type: ignore[attr-defined]
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S")
    try:
        fh = RotatingFileHandler(str(LOG_PATH), maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    # تقليل ضجيج مكتبات الطرف الثالث
    for noisy in ("httpx", "httpcore", "telegram.ext.Application", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def mask_phone(phone: str) -> str:
    p = str(phone or "")
    if len(p) >= 8:
        return f"{p[:4]}****{p[-3:]}"
    return "***"


# ==============================================================================
#  3) أدوات الوقت والتنسيق
# ==============================================================================
def now_cairo() -> datetime:
    if CAIRO_TZ is not None:
        return datetime.now(CAIRO_TZ).replace(tzinfo=None)
    return datetime.utcnow() + timedelta(hours=2)


def ts_str(dt: Optional[datetime] = None) -> str:
    return (dt or now_cairo()).strftime("%Y-%m-%d %H:%M:%S")


def parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = str(value).strip().replace("T", " ").replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:26], fmt)
        except Exception:
            continue
    return None


def human_dt(value: Any) -> str:
    dt = parse_ts(value)
    if not dt:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M")


def human_duration(seconds: float) -> str:
    try:
        total = int(max(0, seconds))
    except Exception:
        total = 0
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts: List[str] = []
    if days:
        parts.append(f"{days} يوم")
    if hours:
        parts.append(f"{hours} ساعة")
    if minutes and not days:
        parts.append(f"{minutes} دقيقة")
    if not parts:
        parts.append(f"{secs} ثانية")
    return " و ".join(parts)


def fmt_num(value: Any, decimals: int = 2) -> str:
    if value is None or value == "":
        return "—"
    try:
        num = float(value)
    except Exception:
        return html.escape(str(value))
    if abs(num - int(num)) < 1e-9:
        return f"{int(num):,}"
    return f"{num:,.{decimals}f}"


def fmt_egp(value: Any) -> str:
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value):,.2f}"
    except Exception:
        return html.escape(str(value))


def progress_bar(percent: float, width: int = 12) -> str:
    percent = max(0.0, min(100.0, float(percent or 0)))
    filled = int(round(width * percent / 100.0))
    return "█" * filled + "░" * (width - filled)


def e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def safe_text(value: Any, limit: int = 300) -> str:
    text = str(value if value is not None else "").replace("\n", " ").strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def normalize_phone(raw: Any) -> Optional[str]:
    """يرجّع رقم مصري موحّد 01XXXXXXXXX أو None."""
    if raw is None:
        return None
    s = str(raw).strip().replace(" ", "").replace("-", "").replace("_", "").replace("(", "").replace(")", "")
    if s.endswith(".0"):
        s = s[:-2]
    if s.startswith("+20"):
        s = "0" + s[3:]
    elif s.startswith("0020"):
        s = "0" + s[4:]
    elif s.startswith("20") and len(s) == 12:
        s = "0" + s[2:]
    elif s.startswith("1") and len(s) == 10:
        s = "0" + s
    if re.fullmatch(r"01[0125][0-9]{8}", s):
        return s
    return None


def validate_phone(raw: Any) -> Tuple[bool, str]:
    phone = normalize_phone(raw)
    if not phone:
        return False, "❌ رقم غير صحيح. لازم يكون رقم موبايل مصري 11 رقم يبدأ بـ 010/011/012/015."
    return True, phone


# ==============================================================================
#  4) التشفير (Fernet + بديل AES-GCM)
# ==============================================================================
class SecretCipher:
    """تشفير كلمات المرور والتوكنات. المفتاح 32 بايت base64 urlsafe."""

    def __init__(self, key_b64: bytes):
        self.key_b64 = key_b64
        self._fernet = None
        self._aesgcm = None
        try:
            from cryptography.fernet import Fernet  # type: ignore
            self._fernet = Fernet(key_b64)
        except Exception:
            self._fernet = None
        if self._fernet is None:
            try:
                from Crypto.Cipher import AES  # type: ignore
                self._aesgcm = AES
            except Exception as exc:  # pragma: no cover
                raise RuntimeError("مكتبة التشفير غير متاحة. ثبّت cryptography أو pycryptodome.") from exc
        try:
            raw = base64.urlsafe_b64decode(key_b64)
            if len(raw) != 32:
                raise ValueError("bad key length")
        except Exception as exc:
            raise RuntimeError("مفتاح التشفير غير صالح") from exc

    def encrypt(self, text: Optional[str]) -> str:
        if text is None or text == "":
            return ""
        data = str(text).encode("utf-8")
        if self._fernet is not None:
            return "enc1:f:" + self._fernet.encrypt(data).decode("ascii")
        nonce = os.urandom(12)
        cipher = self._aesgcm.new(key=base64.urlsafe_b64decode(self.key_b64), mode=self._aesgcm.MODE_GCM, nonce=nonce)
        ct, tag = cipher.encrypt_and_digest(data)
        blob = base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")
        return "enc1:g:" + blob

    def decrypt(self, value: Optional[str]) -> str:
        if value is None or value == "":
            return ""
        text = str(value)
        try:
            if text.startswith("enc1:f:"):
                if self._fernet is None:
                    raise RuntimeError("Fernet غير متاح")
                return self._fernet.decrypt(text[7:].encode("ascii")).decode("utf-8")
            if text.startswith("enc1:g:"):
                if self._aesgcm is None:
                    raise RuntimeError("AES-GCM غير متاح")
                blob = base64.urlsafe_b64decode(text[7:].encode("ascii"))
                nonce, tag, ct = blob[:12], blob[12:28], blob[28:]
                cipher = self._aesgcm.new(key=base64.urlsafe_b64decode(self.key_b64), mode=self._aesgcm.MODE_GCM, nonce=nonce)
                return cipher.decrypt_and_verify(ct, tag).decode("utf-8")
            if text.startswith("gAAAAA") and self._fernet is not None:
                # توكن Fernet قديم بدون بادئة
                return self._fernet.decrypt(text.encode("ascii")).decode("utf-8")
            # نص قديم غير مشفّر (للترحيل)
            return text
        except Exception:
            return ""


def _normalize_master_key(raw: str) -> bytes:
    raw = (raw or "").strip()
    if not raw:
        raw = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    candidate = raw.encode("ascii", errors="ignore")
    try:
        decoded = base64.urlsafe_b64decode(candidate)
        if len(decoded) == 32:
            return candidate
    except Exception:
        pass
    if len(raw.encode("utf-8")) == 32:
        return base64.urlsafe_b64encode(raw.encode("utf-8"))
    return base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest())


def _load_or_create_key() -> bytes:
    env_key = env_str("PASSWORD_ENCRYPTION_KEY")
    if env_key:
        return _normalize_master_key(env_key)
    try:
        if SECRET_PATH.is_file():
            stored = SECRET_PATH.read_text(encoding="utf-8").strip()
            if stored:
                return _normalize_master_key(stored)
        key = _normalize_master_key("")
        SECRET_PATH.write_text(key.decode("ascii"), encoding="utf-8")
        try:
            os.chmod(SECRET_PATH, 0o600)
        except Exception:
            pass
        return key
    except Exception:
        return _normalize_master_key("")


CIPHER: Optional[SecretCipher] = None


def get_cipher() -> SecretCipher:
    global CIPHER
    if CIPHER is None:
        CIPHER = SecretCipher(_load_or_create_key())
    return CIPHER


def encrypt_secret(text: Optional[str]) -> str:
    if not text:
        return ""
    return get_cipher().encrypt(text)


def decrypt_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    return get_cipher().decrypt(value)


# ==============================================================================
#  5) قاعدة البيانات
# ==============================================================================
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id INTEGER PRIMARY KEY,
    username TEXT DEFAULT '',
    first_name TEXT DEFAULT '',
    role TEXT DEFAULT 'user',
    is_banned INTEGER DEFAULT 0,
    can_convert INTEGER DEFAULT 0,
    subscription_until TEXT,
    daily_date TEXT DEFAULT '',
    daily_checks INTEGER DEFAULT 0,
    referred_by INTEGER,
    referral_rewarded INTEGER DEFAULT 0,
    created_at TEXT,
    last_active TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    phone TEXT NOT NULL,
    password_enc TEXT NOT NULL DEFAULT '',
    label TEXT DEFAULT '',
    token_enc TEXT DEFAULT '',
    token_expiry TEXT,
    refresh_enc TEXT DEFAULT '',
    token_source TEXT DEFAULT 'mobile',
    service_class_code TEXT DEFAULT '',
    contract_type TEXT DEFAULT '',
    points REAL,
    points_to_expire REAL,
    points_expiry TEXT DEFAULT '',
    membership TEXT DEFAULT '',
    member_status TEXT DEFAULT '',
    egp REAL,
    tiers_json TEXT DEFAULT '[]',
    status TEXT DEFAULT 'unchecked',
    last_error TEXT DEFAULT '',
    last_checked TEXT,
    last_success TEXT,
    checks_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0,
    fail_count INTEGER DEFAULT 0,
    source TEXT DEFAULT 'manual',
    proxy TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(user_id, phone)
);
CREATE INDEX IF NOT EXISTS idx_accounts_user ON accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_accounts_status ON accounts(status);
CREATE INDEX IF NOT EXISTS idx_accounts_points ON accounts(points DESC);
CREATE INDEX IF NOT EXISTS idx_accounts_user_status ON accounts(user_id, status);

CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT DEFAULT '',
    status TEXT DEFAULT 'pending',
    total INTEGER DEFAULT 0,
    processed INTEGER DEFAULT 0,
    success INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    total_points REAL DEFAULT 0,
    total_egp REAL DEFAULT 0,
    current_phone TEXT DEFAULT '',
    delay_ms INTEGER,
    retries INTEGER,
    scope TEXT DEFAULT 'all',
    options_json TEXT DEFAULT '{}',
    chat_id INTEGER,
    message_id INTEGER,
    last_update_ts REAL DEFAULT 0,
    created_at TEXT,
    started_at TEXT,
    finished_at TEXT,
    paused_at TEXT,
    paused_reason TEXT DEFAULT '',
    error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_batches_user ON batches(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_batches_status ON batches(status);

CREATE TABLE IF NOT EXISTS batch_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    status TEXT DEFAULT 'pending',
    points REAL,
    egp REAL,
    error TEXT DEFAULT '',
    attempts INTEGER DEFAULT 0,
    processed_at TEXT,
    UNIQUE(batch_id, account_id)
);
CREATE INDEX IF NOT EXISTS idx_batch_items_batch ON batch_items(batch_id, seq);
CREATE INDEX IF NOT EXISTS idx_batch_items_status ON batch_items(batch_id, status);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS proxies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE NOT NULL,
    enabled INTEGER DEFAULT 1,
    fail_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0,
    last_ok TEXT,
    last_error TEXT DEFAULT '',
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action TEXT DEFAULT '',
    details TEXT DEFAULT '',
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(id DESC);

CREATE TABLE IF NOT EXISTS conversions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    account_id INTEGER,
    phone TEXT,
    tier_id TEXT,
    tier_label TEXT,
    points_before REAL,
    points_after REAL,
    egp REAL,
    status TEXT,
    message TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_conversions_created ON conversions(id DESC);
"""


@contextmanager
def db_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
    except Exception:
        pass
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, decl: str = "TEXT DEFAULT ''") -> None:
    try:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    except Exception:
        pass


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=8000")
        conn.executescript(SCHEMA_SQL)
        # ترقيات أمان مستقبلية
        _ensure_column(conn, "users", "can_convert", "INTEGER DEFAULT 0")
        _ensure_column(conn, "users", "daily_date", "TEXT DEFAULT ''")
        _ensure_column(conn, "users", "daily_checks", "INTEGER DEFAULT 0")
        _ensure_column(conn, "users", "referred_by", "INTEGER")
        _ensure_column(conn, "users", "referral_rewarded", "INTEGER DEFAULT 0")
        _ensure_column(conn, "accounts", "token_source", "TEXT DEFAULT 'mobile'")
        _ensure_column(conn, "accounts", "service_class_code", "TEXT DEFAULT ''")
        _ensure_column(conn, "accounts", "contract_type", "TEXT DEFAULT ''")
        _ensure_column(conn, "accounts", "source", "TEXT DEFAULT 'manual'")
        _ensure_column(conn, "accounts", "proxy", "TEXT DEFAULT ''")
        _ensure_column(conn, "accounts", "notes", "TEXT DEFAULT ''")
        _ensure_column(conn, "batches", "scope", "TEXT DEFAULT 'all'")
        _ensure_column(conn, "batches", "paused_reason", "TEXT DEFAULT ''")
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))
        # ضبط الأدمن من البيئة
        now = ts_str()
        if OWNER_ID:
            conn.execute(
                "INSERT INTO users(telegram_id, role, created_at, last_active) VALUES(?, 'owner', ?, ?) "
                "ON CONFLICT(telegram_id) DO UPDATE SET role='owner'",
                (OWNER_ID, now, now),
            )
        for aid in ADMIN_IDS_ENV:
            if aid == OWNER_ID:
                continue
            conn.execute(
                "INSERT INTO users(telegram_id, role, created_at, last_active) VALUES(?, 'admin', ?, ?) "
                "ON CONFLICT(telegram_id) DO NOTHING",
                (aid, now, now),
            )
            conn.execute("UPDATE users SET role='admin' WHERE telegram_id=? AND role='user'", (aid,))
        conn.commit()
    finally:
        conn.close()


# ------------------------------ الإعدادات ------------------------------
_SETTINGS_CACHE: Dict[str, str] = {}


def get_setting(key: str, default: Optional[str] = None) -> str:
    if key in _SETTINGS_CACHE:
        return _SETTINGS_CACHE[key]
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is not None and row[0] is not None:
            _SETTINGS_CACHE[key] = str(row[0])
            return _SETTINGS_CACHE[key]
    except Exception:
        pass
    value = DEFAULT_SETTINGS.get(key, "" if default is None else str(default))
    _SETTINGS_CACHE[key] = value
    return value


def get_int_setting(key: str, default: int = 0) -> int:
    try:
        return int(float(get_setting(key, str(default))))
    except Exception:
        return default


def get_bool_setting(key: str, default: bool = False) -> bool:
    return get_setting(key, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on", "نعم", "تشغيل")


def set_setting(key: str, value: Any) -> None:
    val = str(value)
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, val),
        )
    _SETTINGS_CACHE[key] = val


def refresh_settings_cache() -> None:
    _SETTINGS_CACHE.clear()

# ==============================================================================
#  6) دوال المستخدمين والصلاحيات
# ==============================================================================
def log_event(user_id: Optional[int], action: str, details: str = "") -> None:
    try:
        with db_conn() as conn:
            conn.execute(
                "INSERT INTO logs(user_id, action, details, created_at) VALUES(?,?,?,?)",
                (int(user_id) if user_id is not None else None, str(action)[:80], str(details)[:800], ts_str()),
            )
    except Exception:
        pass
    try:
        logger.info("ACTION user=%s action=%s details=%s", user_id, action, safe_text(details, 300))
    except Exception:
        pass


def get_user(tid: int) -> Optional[Dict[str, Any]]:
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (int(tid),)).fetchone()
        return dict(row) if row else None
    except Exception:
        return None


def _role_from_env(tid: int) -> str:
    if OWNER_ID and int(tid) == OWNER_ID:
        return "owner"
    if int(tid) in ADMIN_IDS_ENV:
        return "admin"
    return "user"


def get_or_create_user(tg_user: Any) -> Tuple[Dict[str, Any], bool]:
    """إنشاء/تحديث المستخدم. أول مستخدم في البوت يبقى مالك تلقائياً لو مفيش مالك."""
    tid = int(getattr(tg_user, "id", 0) or 0)
    username = (getattr(tg_user, "username", "") or "").strip()
    first_name = (getattr(tg_user, "first_name", "") or "").strip()[:64]
    now = ts_str()
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (tid,)).fetchone()
        is_new = row is None
        if is_new:
            role = _role_from_env(tid)
            if role == "user":
                owners = conn.execute("SELECT COUNT(*) FROM users WHERE role='owner'").fetchone()[0]
                if int(owners or 0) == 0:
                    role = "owner"
                    logger.warning("[BOOTSTRAP] أول مستخدم %s أصبح المالك تلقائياً (OWNER_ID غير مضبوط)", tid)
            conn.execute(
                "INSERT INTO users(telegram_id, username, first_name, role, created_at, last_active) VALUES(?,?,?,?,?,?)",
                (tid, username, first_name, role, now, now),
            )
        else:
            conn.execute(
                "UPDATE users SET username=?, first_name=?, last_active=? WHERE telegram_id=?",
                (username, first_name, now, tid),
            )
            if _role_from_env(tid) == "owner" and row["role"] != "owner":
                conn.execute("UPDATE users SET role='owner' WHERE telegram_id=?", (tid,))
            elif _role_from_env(tid) == "admin" and row["role"] == "user":
                conn.execute("UPDATE users SET role='admin' WHERE telegram_id=?", (tid,))
        row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (tid,)).fetchone()
    return dict(row), is_new


def touch_user(tid: int) -> None:
    try:
        with db_conn() as conn:
            conn.execute("UPDATE users SET last_active=? WHERE telegram_id=?", (ts_str(), int(tid)))
    except Exception:
        pass


def get_user_role(tid: int) -> str:
    if OWNER_ID and int(tid) == OWNER_ID:
        return "owner"
    user = get_user(tid)
    if user and user.get("role") in ("owner", "admin"):
        return user["role"]
    if int(tid) in ADMIN_IDS_ENV:
        return "admin"
    return "user"


def is_owner(tid: int) -> bool:
    return get_user_role(tid) == "owner"


def is_admin_user(tid: int) -> bool:
    return get_user_role(tid) in ("owner", "admin")


def is_banned_user(tid: int) -> bool:
    user = get_user(tid)
    return bool(user and int(user.get("is_banned") or 0) == 1)


def set_user_role(tid: int, role: str) -> None:
    if role not in ("user", "admin", "owner"):
        return
    with db_conn() as conn:
        conn.execute("UPDATE users SET role=? WHERE telegram_id=?", (role, int(tid)))


def set_user_banned(tid: int, banned: bool) -> None:
    with db_conn() as conn:
        conn.execute("UPDATE users SET is_banned=? WHERE telegram_id=?", (1 if banned else 0, int(tid)))


def set_can_convert(tid: int, allowed: bool) -> None:
    with db_conn() as conn:
        conn.execute("UPDATE users SET can_convert=? WHERE telegram_id=?", (1 if allowed else 0, int(tid)))


def is_subscribed(user: Optional[Dict[str, Any]]) -> bool:
    if not user:
        return False
    until = parse_ts(user.get("subscription_until"))
    return bool(until and until > now_cairo())


def grant_subscription(tid: int, days: int) -> Optional[str]:
    try:
        days = int(days)
    except Exception:
        return None
    if days <= 0 or days > 3650:
        return None
    with db_conn() as conn:
        row = conn.execute("SELECT subscription_until FROM users WHERE telegram_id=?", (int(tid),)).fetchone()
        if not row:
            return None
        current = parse_ts(row["subscription_until"])
        base = current if (current and current > now_cairo()) else now_cairo()
        new_until = base + timedelta(days=days)
        conn.execute("UPDATE users SET subscription_until=? WHERE telegram_id=?", (ts_str(new_until), int(tid)))
    log_event(tid, "SUB_GRANT", f"+{days} يوم حتى {ts_str(new_until)}")
    return ts_str(new_until)


def revoke_subscription(tid: int) -> None:
    with db_conn() as conn:
        conn.execute("UPDATE users SET subscription_until=NULL WHERE telegram_id=?", (int(tid),))
    log_event(tid, "SUB_REVOKE", "")


def check_access(user: Dict[str, Any]) -> Tuple[bool, str]:
    """هل المستخدم مسموح له باستخدام البوت؟ يرجّع (مسموح، سبب الرفض)."""
    if int(user.get("is_banned") or 0) == 1:
        return False, "🚫 تم حظرك من استخدام البوت. تواصل مع الدعم لو ده حصل بالغلط."
    if get_user_role(int(user["telegram_id"])) in ("owner", "admin"):
        return True, ""
    if get_bool_setting("maintenance_mode") and not is_admin_user(int(user["telegram_id"])):
        return False, get_setting("maintenance_text") or "🛠 البوت في وضع الصيانة حالياً. جرّب تاني بعد قليل."
    if not get_bool_setting("free_mode") and not is_subscribed(user):
        support = get_setting("support_username").strip().lstrip("@")
        contact = f"\n📩 للاشتراك تواصل مع: @{e(support)}" if support else ""
        return False, "💎 البوت متاح للمشتركين فقط حالياً." + contact
    return True, ""


def max_accounts_for(user: Dict[str, Any]) -> int:
    """0 = غير محدود."""
    if get_user_role(int(user["telegram_id"])) in ("owner", "admin"):
        return 0
    if is_subscribed(user):
        return max(0, get_int_setting("max_accounts_sub", 10000))
    return max(0, get_int_setting("max_accounts_free", 1500))


def daily_limit_for(user: Dict[str, Any]) -> int:
    """0 = غير محدود."""
    if get_user_role(int(user["telegram_id"])) in ("owner", "admin"):
        return 0
    if is_subscribed(user):
        return max(0, get_int_setting("daily_limit_sub", 0))
    if get_bool_setting("free_mode"):
        return max(0, get_int_setting("daily_limit_free", 0))
    return 0


def get_daily_used(tid: int) -> int:
    today = now_cairo().strftime("%Y-%m-%d")
    with db_conn() as conn:
        row = conn.execute("SELECT daily_date, daily_checks FROM users WHERE telegram_id=?", (int(tid),)).fetchone()
        if not row:
            return 0
        if row["daily_date"] != today:
            return 0
        return int(row["daily_checks"] or 0)


def consume_daily_check(user: Dict[str, Any]) -> Tuple[bool, str]:
    """يزوّد عدّاد الفحص اليومي ويقول هل مسموح. الأدمن/غير المحدود مبيتزودش."""
    limit = daily_limit_for(user)
    if limit <= 0:
        return True, ""
    tid = int(user["telegram_id"])
    today = now_cairo().strftime("%Y-%m-%d")
    with db_conn() as conn:
        row = conn.execute("SELECT daily_date, daily_checks FROM users WHERE telegram_id=?", (tid,)).fetchone()
        used = int(row["daily_checks"] or 0) if row and row["daily_date"] == today else 0
        if used >= limit:
            return False, f"⏳ وصلت للحد اليومي للفحص ({limit} حساب/اليوم). جرّب بكرة أو فعّل الاشتراك."
        conn.execute(
            "UPDATE users SET daily_date=?, daily_checks=? WHERE telegram_id=?",
            (today, used + 1, tid),
        )
    return True, ""


def list_users(page: int = 0, per_page: int = 8) -> Tuple[List[Dict[str, Any]], int]:
    page = max(0, int(page or 0))
    with db_conn() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        rows = conn.execute(
            "SELECT * FROM users ORDER BY (role='owner') DESC, (role='admin') DESC, last_active DESC LIMIT ? OFFSET ?",
            (per_page, page * per_page),
        ).fetchall()
    return [dict(r) for r in rows], total


def count_users() -> Dict[str, int]:
    today = now_cairo().strftime("%Y-%m-%d")
    with db_conn() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        banned = int(conn.execute("SELECT COUNT(*) FROM users WHERE is_banned=1").fetchone()[0])
        subs = int(conn.execute("SELECT COUNT(*) FROM users WHERE subscription_until IS NOT NULL AND subscription_until > ?", (ts_str(),)).fetchone()[0])
        active_today = int(conn.execute("SELECT COUNT(*) FROM users WHERE last_active LIKE ?", (today + "%",)).fetchone()[0])
        admins = int(conn.execute("SELECT COUNT(*) FROM users WHERE role IN ('owner','admin')").fetchone()[0])
    return {"total": total, "banned": banned, "subs": subs, "active_today": active_today, "admins": admins}


# ==============================================================================
#  7) دوال الحسابات
# ==============================================================================
def get_account(account_id: int) -> Optional[Dict[str, Any]]:
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id=?", (int(account_id),)).fetchone()
        return dict(row) if row else None
    except Exception:
        return None


def get_account_by_phone(user_id: int, phone: str) -> Optional[Dict[str, Any]]:
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM accounts WHERE user_id=? AND phone=?", (int(user_id), phone)).fetchone()
    return dict(row) if row else None


def count_accounts(user_id: Optional[int] = None) -> int:
    with db_conn() as conn:
        if user_id is None:
            return int(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
        return int(conn.execute("SELECT COUNT(*) FROM accounts WHERE user_id=?", (int(user_id),)).fetchone()[0])


def add_or_update_account(
    user_id: int,
    phone: str,
    password_plain: str,
    label: str = "",
    source: str = "manual",
) -> Tuple[Optional[int], str]:
    """إضافة/تحديث حساب. يرجّع (id, الحالة: created/updated/unchanged)."""
    now = ts_str()
    pwd_enc = encrypt_secret(password_plain)
    label = (label or "").strip()[:80]
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM accounts WHERE user_id=? AND phone=?", (int(user_id), phone)).fetchone()
        if row:
            aid = int(row["id"])
            changed = False
            if password_plain and get_cipher().decrypt(row["password_enc"]) != password_plain:
                conn.execute(
                    "UPDATE accounts SET password_enc=?, token_enc='', token_expiry=NULL, refresh_enc='', "
                    "status='unchecked', last_error='', last_checked=NULL, updated_at=? WHERE id=?",
                    (pwd_enc, now, aid),
                )
                changed = True
            if label and label != (row["label"] or ""):
                conn.execute("UPDATE accounts SET label=?, updated_at=? WHERE id=?", (label, now, aid))
                changed = True
            return aid, ("updated" if changed else "unchanged")
        cur = conn.execute(
            "INSERT INTO accounts(user_id, phone, password_enc, label, status, source, created_at, updated_at) "
            "VALUES(?,?,?,?, 'unchecked', ?, ?, ?)",
            (int(user_id), phone, pwd_enc, label, source[:30], now, now),
        )
        return int(cur.lastrowid), "created"


def delete_account(account_id: int) -> None:
    with db_conn() as conn:
        conn.execute("DELETE FROM accounts WHERE id=?", (int(account_id),))


def rename_account(account_id: int, label: str) -> None:
    with db_conn() as conn:
        conn.execute("UPDATE accounts SET label=?, updated_at=? WHERE id=?", ((label or "").strip()[:80], ts_str(), int(account_id)))


def set_account_password(account_id: int, password_plain: str) -> None:
    with db_conn() as conn:
        conn.execute(
            "UPDATE accounts SET password_enc=?, token_enc='', token_expiry=NULL, refresh_enc='', "
            "status='unchecked', last_error='', last_checked=NULL, updated_at=? WHERE id=?",
            (encrypt_secret(password_plain), ts_str(), int(account_id)),
        )


def get_account_password(account_id: int) -> str:
    acc = get_account(account_id)
    if not acc:
        return ""
    return decrypt_secret(acc.get("password_enc"))


def update_account_tokens(
    account_id: int,
    token: str,
    expiry: str,
    refresh_token: str = "",
    source: str = "mobile",
    service_class_code: str = "",
    contract_type: str = "",
    label: str = "",
) -> None:
    with db_conn() as conn:
        row = conn.execute("SELECT label FROM accounts WHERE id=?", (int(account_id),)).fetchone()
        if not row:
            return
        new_label = row["label"] or ""
        if (not new_label or new_label in ("صديقي", "بطل", "VF-app")) and label:
            new_label = label[:80]
        conn.execute(
            "UPDATE accounts SET token_enc=?, token_expiry=?, refresh_enc=?, token_source=?, "
            "service_class_code=?, contract_type=?, label=?, updated_at=? WHERE id=?",
            (
                encrypt_secret(token),
                expiry,
                encrypt_secret(refresh_token) if refresh_token else "",
                source or "mobile",
                service_class_code or "",
                contract_type or "",
                new_label,
                ts_str(),
                int(account_id),
            ),
        )


def clear_account_tokens(account_id: int) -> None:
    with db_conn() as conn:
        conn.execute(
            "UPDATE accounts SET token_enc='', token_expiry=NULL, refresh_enc='' WHERE id=?",
            (int(account_id),),
        )


def save_check_result(account_id: int, result: Dict[str, Any]) -> None:
    """حفظ نتيجة فحص حساب (نجاح أو فشل) + تحديث العدادات."""
    now = ts_str()
    ok = bool(result.get("ok"))
    with db_conn() as conn:
        row = conn.execute("SELECT id, checks_count, success_count, fail_count FROM accounts WHERE id=?", (int(account_id),)).fetchone()
        if not row:
            return
        if ok:
            conn.execute(
                "UPDATE accounts SET points=?, points_to_expire=?, points_expiry=?, membership=?, member_status=?, "
                "egp=?, tiers_json=?, status=?, last_error='', last_checked=?, last_success=?, "
                "checks_count=checks_count+1, success_count=success_count+1, updated_at=? WHERE id=?",
                (
                    result.get("points"),
                    result.get("points_to_expire"),
                    result.get("expiry_date") or "",
                    result.get("membership") or "",
                    result.get("member_status") or "",
                    result.get("egp"),
                    json.dumps(result.get("tiers") or [], ensure_ascii=False),
                    result.get("status") or "ok",
                    now,
                    now,
                    now,
                    int(account_id),
                ),
            )
        else:
            conn.execute(
                "UPDATE accounts SET status=?, last_error=?, last_checked=?, "
                "checks_count=checks_count+1, fail_count=fail_count+1, updated_at=? WHERE id=?",
                (
                    result.get("status") or "unknown_error",
                    safe_text(result.get("message") or "", 400),
                    now,
                    now,
                    int(account_id),
                ),
            )
            if result.get("clear_tokens"):
                conn.execute("UPDATE accounts SET token_enc='', token_expiry=NULL, refresh_enc='' WHERE id=?", (int(account_id),))
        if result.get("label"):
            conn.execute(
                "UPDATE accounts SET label=? WHERE id=? AND (label IS NULL OR label='' OR label IN ('صديقي','بطل','VF-app'))",
                (str(result["label"])[:80], int(account_id)),
            )


def list_accounts(
    user_id: int,
    page: int = 0,
    per_page: int = 8,
    status_filter: Optional[str] = None,
    search: str = "",
) -> Tuple[List[Dict[str, Any]], int]:
    page = max(0, int(page or 0))
    where = ["user_id=?"]
    params: List[Any] = [int(user_id)]
    if status_filter == "ok":
        where.append("status IN ('ok','no_loyalty')")
    elif status_filter == "failed":
        where.append("status NOT IN ('ok','no_loyalty','unchecked')")
    elif status_filter == "unchecked":
        where.append("status='unchecked'")
    elif status_filter == "points":
        where.append("points IS NOT NULL AND points > 0")
    if search:
        s = f"%{search}%"
        where.append("(phone LIKE ? OR label LIKE ?)")
        params.extend([s, s])
    clause = " AND ".join(where)
    with db_conn() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM accounts WHERE {clause}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM accounts WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [per_page, page * per_page],
        ).fetchall()
    return [dict(r) for r in rows], total


def accounts_summary(user_id: Optional[int] = None) -> Dict[str, Any]:
    where = ""
    params: List[Any] = []
    if user_id is not None:
        where = "WHERE user_id=?"
        params = [int(user_id)]
    with db_conn() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM accounts {where}", params).fetchone()[0])
        by_status_rows = conn.execute(
            f"SELECT status, COUNT(*) AS c FROM accounts {where} GROUP BY status", params
        ).fetchall()
        by_status = {str(r["status"] or "unchecked"): int(r["c"]) for r in by_status_rows}
        agg = conn.execute(
            f"SELECT COALESCE(SUM(CASE WHEN points IS NOT NULL AND points>0 THEN points ELSE 0 END),0) AS pts, "
            f"COALESCE(SUM(CASE WHEN egp IS NOT NULL AND egp>0 THEN egp ELSE 0 END),0) AS egp, "
            f"COALESCE(SUM(CASE WHEN points_to_expire IS NOT NULL AND points_to_expire>0 THEN points_to_expire ELSE 0 END),0) AS exp_pts, "
            f"SUM(CASE WHEN status IN ('ok','no_loyalty') THEN 1 ELSE 0 END) AS okc, "
            f"SUM(CASE WHEN status IS NOT NULL AND status NOT IN ('ok','no_loyalty','unchecked') THEN 1 ELSE 0 END) AS failc, "
            f"SUM(CASE WHEN last_checked IS NOT NULL THEN 1 ELSE 0 END) AS checked "
            f"FROM accounts {where}",
            params,
        ).fetchone()
        last = conn.execute(f"SELECT MAX(last_checked) FROM accounts {where}", params).fetchone()[0]
    okc = int(agg["okc"] or 0)
    failc = int(agg["failc"] or 0)
    return {
        "total": total,
        "by_status": by_status,
        "checked": int(agg["checked"] or 0),
        "ok": okc,
        "failed": failc,
        "unchecked": max(0, total - okc - failc - int(by_status.get("unchecked", 0))),
        "points_sum": float(agg["pts"] or 0),
        "egp_sum": float(agg["egp"] or 0),
        "expiring_sum": float(agg["exp_pts"] or 0),
        "last_checked": last or "",
    }


def top_accounts(user_id: Optional[int], limit: int = 10, with_points_only: bool = True) -> List[Dict[str, Any]]:
    where = ["points IS NOT NULL"]
    params: List[Any] = []
    if user_id is not None:
        where.append("user_id=?")
        params.append(int(user_id))
    if with_points_only:
        where.append("points > 0")
    sql = f"SELECT * FROM accounts WHERE {' AND '.join(where)} ORDER BY points DESC, id ASC LIMIT ?"
    with db_conn() as conn:
        rows = conn.execute(sql, params + [int(limit)]).fetchall()
    return [dict(r) for r in rows]


def expiring_accounts(user_id: Optional[int], limit: int = 8) -> List[Dict[str, Any]]:
    where = ["points_to_expire IS NOT NULL", "points_to_expire > 0"]
    params: List[Any] = []
    if user_id is not None:
        where.append("user_id=?")
        params.append(int(user_id))
    with db_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM accounts WHERE {' AND '.join(where)} ORDER BY points_to_expire DESC LIMIT ?",
            params + [int(limit)],
        ).fetchall()
    return [dict(r) for r in rows]


def export_accounts(user_id: Optional[int], kind: str = "results") -> List[Dict[str, Any]]:
    where: List[str] = []
    params: List[Any] = []
    if user_id is not None:
        where.append("user_id=?")
        params.append(int(user_id))
    if kind == "points":
        where.append("points IS NOT NULL AND points > 0")
    elif kind == "failed":
        where.append("status NOT IN ('ok','no_loyalty','unchecked')")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    order = "ORDER BY points DESC" if kind == "points" else "ORDER BY id ASC"
    with db_conn() as conn:
        rows = conn.execute(f"SELECT * FROM accounts {clause} {order}", params).fetchall()
    return [dict(r) for r in rows]


# ==============================================================================
#  8) السجلات والبروكسيات وسجل التحويلات
# ==============================================================================
def list_logs(page: int = 0, per_page: int = 12) -> Tuple[List[Dict[str, Any]], int]:
    page = max(0, int(page or 0))
    with db_conn() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM logs").fetchone()[0])
        rows = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ? OFFSET ?", (per_page, page * per_page)).fetchall()
    return [dict(r) for r in rows], total


def clear_logs() -> int:
    with db_conn() as conn:
        cur = conn.execute("DELETE FROM logs")
        return int(cur.rowcount or 0)


_PROXY_URL_RE = re.compile(
    r"^(https?|socks5h?|socks4)://(?:[^\s/]+@)?(?:\[[0-9a-fA-F:]+\]|[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?):(\d{1,5})/?$",
    re.I,
)


def proxy_url_error(url: str) -> str:
    """التحقق من رابط بروكسي (scheme + host + port). يرجّع رسالة خطأ أو ''."""
    text = str(url or "").strip()
    if len(text) > 300:
        return "❌ رابط البروكسي أطول من 300 حرف."
    m = _PROXY_URL_RE.match(text)
    if not m or not (1 <= int(m.group(2)) <= 65535):
        return "❌ رابط البروكسي غير صحيح. مثال: http://user:pass@1.2.3.4:8080"
    return ""


def add_proxy(url: str) -> Tuple[bool, str]:
    url = (url or "").strip()
    err = proxy_url_error(url)
    if err:
        return False, err
    try:
        with db_conn() as conn:
            conn.execute("INSERT INTO proxies(url, enabled, created_at) VALUES(?,1,?)", (url, ts_str()))
        return True, "✅ تم إضافة البروكسي."
    except sqlite3.IntegrityError:
        return False, "ℹ️ البروكسي ده مضاف بالفعل."
    except Exception as exc:
        return False, f"❌ فشل الحفظ: {safe_text(exc, 120)}"


def list_proxies() -> List[Dict[str, Any]]:
    with db_conn() as conn:
        rows = conn.execute("SELECT * FROM proxies ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def get_proxy(proxy_id: int) -> Optional[Dict[str, Any]]:
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM proxies WHERE id=?", (int(proxy_id),)).fetchone()
    return dict(row) if row else None


def toggle_proxy(proxy_id: int) -> Optional[bool]:
    with db_conn() as conn:
        row = conn.execute("SELECT enabled FROM proxies WHERE id=?", (int(proxy_id),)).fetchone()
        if not row:
            return None
        new_val = 0 if int(row["enabled"] or 0) else 1
        conn.execute("UPDATE proxies SET enabled=? WHERE id=?", (new_val, int(proxy_id)))
    return bool(new_val)


def delete_proxy(proxy_id: int) -> None:
    with db_conn() as conn:
        conn.execute("DELETE FROM proxies WHERE id=?", (int(proxy_id),))


def pick_pool_proxy() -> str:
    """يختار بروكسي من القائمة (الأقل فشلاً) لو التبديل مفعّل."""
    if not get_bool_setting("use_proxy_pool"):
        return ""
    try:
        with db_conn() as conn:
            rows = conn.execute(
                "SELECT url FROM proxies WHERE enabled=1 ORDER BY fail_count ASC, RANDOM() LIMIT 3"
            ).fetchall()
        if not rows:
            return ""
        return str(random.choice(rows)["url"])
    except Exception:
        return ""


def record_proxy_result(url: str, ok: bool, error: str = "") -> None:
    if not url:
        return
    try:
        with db_conn() as conn:
            if ok:
                conn.execute(
                    "UPDATE proxies SET success_count=success_count+1, fail_count=0, last_ok=?, last_error='' WHERE url=?",
                    (ts_str(), url),
                )
            else:
                conn.execute(
                    "UPDATE proxies SET fail_count=fail_count+1, last_error=? WHERE url=?",
                    (safe_text(error, 200), url),
                )
    except Exception:
        pass


def record_conversion(
    user_id: int,
    account_id: int,
    phone: str,
    tier_id: str,
    tier_label: str,
    points_before: Optional[float],
    points_after: Optional[float],
    egp: Optional[float],
    status: str,
    message: str = "",
) -> None:
    try:
        with db_conn() as conn:
            conn.execute(
                "INSERT INTO conversions(user_id, account_id, phone, tier_id, tier_label, points_before, points_after, egp, status, message, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    int(user_id), int(account_id), phone, tier_id, tier_label,
                    points_before, points_after, egp, status, safe_text(message, 400), ts_str(),
                ),
            )
    except Exception:
        pass
    log_event(user_id, "CONVERT", f"acc={account_id} {tier_label} -> {status} {safe_text(message, 120)}")


def list_conversions(page: int = 0, per_page: int = 8) -> Tuple[List[Dict[str, Any]], int]:
    page = max(0, int(page or 0))
    with db_conn() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM conversions").fetchone()[0])
        rows = conn.execute("SELECT * FROM conversions ORDER BY id DESC LIMIT ? OFFSET ?", (per_page, page * per_page)).fetchall()
    return [dict(r) for r in rows], total

# ==============================================================================
#  9) محرك فودافون: البصمة، الشبكة، تسجيل الدخول، نقاط شكراً
# ==============================================================================
import threading

DEVICE_PROFILES: List[Tuple[str, str, str, str]] = [
    ("Samsung SM-A515F", "13", "2026.2.3", "1117"),
    ("Samsung SM-S918B", "14", "2026.4.1", "1139"),
    ("OPPO CPH2473", "13", "2026.3.1", "1125"),
    ("Xiaomi M2101K7AG", "12", "2026.1.2", "1105"),
    ("Realme RMX3630", "13", "2026.4.1", "1139"),
    ("Infinix X6833B", "13", "2026.2.3", "1117"),
    ("Vivo V2202", "14", "2026.3.1", "1125"),
    ("Samsung SM-A165F", "15", "2025.12.2", "1080"),
]
_STICKY_FP_CACHE: Dict[str, Dict[str, str]] = {}


def get_sticky_fingerprint(msisdn: Optional[str] = None) -> Dict[str, str]:
    """بصمة جهاز ثابتة لكل رقم — نفس الرقم = نفس الجهاز دايماً."""
    if not msisdn:
        model, os_v, app_v, build_n = random.choice(DEVICE_PROFILES)
        return {
            "device_model": model, "os_version": os_v, "app_ver": app_v, "build_num": build_n,
            "device_id": uuid.uuid4().hex[:16],
            "digital_id": "".join(random.choices(string.ascii_uppercase + string.digits, k=13)),
        }
    key = str(msisdn)
    cached = _STICKY_FP_CACHE.get(key)
    if cached:
        return cached
    seed = hashlib.sha256(f"VF_SHOKRAN_{key}_SALT2026".encode("utf-8")).hexdigest()
    idx = int(seed[:8], 16) % len(DEVICE_PROFILES)
    model, os_v, app_v, build_n = DEVICE_PROFILES[idx]
    chars = string.ascii_uppercase + string.digits
    fp = {
        "device_model": model,
        "os_version": os_v,
        "app_ver": app_v,
        "build_num": build_n,
        "device_id": seed[8:24],
        "digital_id": "".join(chars[int(seed[24 + i * 2: 26 + i * 2], 16) % len(chars)] for i in range(13)),
    }
    _STICKY_FP_CACHE[key] = fp
    return fp


def build_app_headers(extra: Optional[Dict[str, str]] = None, msisdn: Optional[str] = None) -> Dict[str, str]:
    fp = get_sticky_fingerprint(msisdn)
    headers = {
        "User-Agent": "okhttp/4.12.0",
        "Connection": "Keep-Alive",
        "Accept": "application/json",
        "device-id": fp["device_id"],
        "x-agent-operatingsystem": fp["os_version"],
        "clientId": "AnaVodafoneAndroid",
        "x-agent-device": fp["device_model"],
        "x-agent-version": fp["app_ver"],
        "x-agent-build": fp["build_num"],
        "Accept-Language": "ar",
        "Content-Type": "application/json; charset=UTF-8",
        "digitalId": fp["digital_id"],
    }
    if extra:
        headers.update(extra)
    return headers


def build_web_headers(msisdn: str, token: str, *, referer: str = "https://web.vodafone.com.eg/spa/loyaltyPoints", lang: str = "ar") -> Dict[str, str]:
    fp = get_sticky_fingerprint(msisdn)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        ),
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Accept-Language": lang,
        "Origin": "https://web.vodafone.com.eg",
        "Referer": referer,
        "DNT": "1",
        "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="131", "Google Chrome";v="131"',
        "sec-ch-ua-mobile": "?1",
        "sec-ch-ua-platform": '"Android"',
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "clientId": "WebsiteConsumer",
        "device-id": fp["device_id"],
        "digitalId": fp["digital_id"],
    }
    if msisdn:
        headers["msisdn"] = str(msisdn)
    if token:
        headers["Authorization"] = f"Bearer {token.replace('Bearer ', '').strip()}"
    return headers


_THREAD_HTTP = threading.local()


def _get_thread_session() -> requests.Session:
    sess = getattr(_THREAD_HTTP, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        sess.trust_env = False
        _THREAD_HTTP.session = sess
    return sess


@dataclass
class HttpResult:
    status: int = 0
    body: Any = None
    raw: str = ""
    error: str = ""
    retry_after: float = 0.0


def default_proxy() -> str:
    return (get_setting("single_proxy_url").strip() or VODAFONE_PROXY or "").strip()


def effective_proxy(account: Optional[Dict[str, Any]] = None) -> str:
    """بروكسي الحساب إن وجد، وإلا من قائمة البروكسيات (لو مفعّلة)، وإلا البروكسي الفردي."""
    if account:
        p = (account.get("proxy") or "").strip()
        if p:
            return p
    pool = pick_pool_proxy()
    if pool:
        return pool
    return default_proxy()


def _http_once(
    method: str,
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Dict[str, Any]] = None,
    json_body: Any = None,
    data: Any = None,
    timeout: int = REQUEST_TIMEOUT,
    proxy: str = "",
) -> HttpResult:
    """تنفيذ طلب HTTP واحد في Thread. لا يرفع استثناء أبداً."""
    proxy = (proxy or "").strip()
    try:
        sess = _get_thread_session()
        kwargs: Dict[str, Any] = {
            "headers": headers,
            "params": params,
            "timeout": (min(10, timeout), timeout),
            "verify": SSL_VERIFY,
            "allow_redirects": True,
        }
        if json_body is not None:
            kwargs["json"] = json_body
        if data is not None:
            kwargs["data"] = data
        if proxy:
            kwargs["proxies"] = {"http": proxy, "https": proxy}
        resp = sess.request(method.upper(), url, **kwargs)
        raw = resp.text or ""
        body: Any = None
        try:
            body = resp.json()
        except Exception:
            body = None
        retry_after = 0.0
        try:
            if resp.headers.get("Retry-After"):
                retry_after = float(resp.headers.get("Retry-After"))
        except Exception:
            retry_after = 0.0
        return HttpResult(status=resp.status_code, body=body, raw=raw, retry_after=retry_after)
    except requests.exceptions.Timeout:
        return HttpResult(status=0, error="TIMEOUT")
    except requests.exceptions.ProxyError as exc:
        return HttpResult(status=0, error=f"PROXY_ERROR: {safe_text(exc, 160)}")
    except requests.exceptions.SSLError as exc:
        return HttpResult(status=0, error=f"SSL_ERROR: {safe_text(exc, 160)}")
    except Exception as exc:
        return HttpResult(status=0, error=f"NET_ERROR: {type(exc).__name__}: {safe_text(exc, 160)}")


def _is_transient_status(status: int, error: str = "") -> bool:
    return bool(error) or status in (0, -1, 408, 425, 429, 500, 502, 503, 504)


async def http_request(
    method: str,
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Dict[str, Any]] = None,
    json_body: Any = None,
    data: Any = None,
    timeout: int = REQUEST_TIMEOUT,
    proxy: Optional[str] = None,
    attempts: int = 2,
    retry_base: float = 0.7,
) -> HttpResult:
    """طلب غير متزامن مع إعادة محاولة أسّية للأعطال المؤقتة فقط (بدون retry على 401/403)."""
    last = HttpResult(status=0, error="NO_ATTEMPT")
    total = max(1, int(attempts))
    use_proxy = effective_proxy() if proxy is None else proxy
    for i in range(total):
        last = await asyncio.to_thread(
            _http_once, method, url,
            headers=headers, params=params, json_body=json_body, data=data,
            timeout=timeout, proxy=use_proxy,
        )
        if not _is_transient_status(last.status, last.error) or i >= total - 1:
            return last
        if last.status == 429:
            delay = max(last.retry_after, 3.0 * (i + 1))
        else:
            delay = retry_base * (2 ** i) + random.uniform(0, 0.3)
        logger.warning(
            "[HTTP] %s %s transient status=%s err=%s attempt=%s/%s retry=%.1fs",
            method.upper(), safe_text(urlparse(url).path, 80), last.status, safe_text(last.error, 80), i + 1, total, delay,
        )
        await asyncio.sleep(delay)
    return last


# ------------------------------ JWT ------------------------------
def parse_jwt_payload(token: str) -> Dict[str, Any]:
    try:
        clean = (token or "").replace("Bearer ", "").strip()
        parts = clean.split(".")
        if len(parts) < 2:
            return {}
        b64 = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
        data = json.loads(base64.urlsafe_b64decode(b64).decode("utf-8", errors="ignore"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def jwt_user_info(token: str) -> Dict[str, Any]:
    data = parse_jwt_payload(token)
    ui = data.get("userInfo") if isinstance(data.get("userInfo"), dict) else {}
    ui = ui or {}

    def pick(*keys: Any) -> str:
        for src in (ui, data):
            for k in keys:
                v = src.get(k)
                if v not in (None, ""):
                    return str(v).strip()
        return ""

    first = pick("firstName", "given_name")
    last = pick("lastName", "family_name")
    full_name = f"{first} {last}".strip() or pick("name", "fullName", "preferred_username")
    if full_name and (full_name.isdigit() or full_name.startswith("01")):
        full_name = ""
    contract_type = pick("contractType", "customerType").lower()
    return {
        "full_name": full_name,
        "msisdn": pick("msisdn", "primaryMsisdn"),
        "service_class_code": pick("serviceClassCode"),
        "service_class_name": pick("serviceClassName"),
        "contract_type": contract_type,
        "contract_sub_type": pick("contractSubType"),
        "tariff_model_name": pick("tariffModelName"),
        "customer_id": pick("customerID", "customerId"),
        "cin": pick("cin", "nationalId"),
    }


# ------------------------------ تسجيل الدخول ------------------------------
@dataclass
class LoginResult:
    ok: bool = False
    access_token: str = ""
    refresh_token: str = ""
    expiry: str = ""
    status: str = ""
    message: str = ""
    label: str = ""
    service_class_code: str = ""
    contract_type: str = ""
    clear_tokens: bool = False


def _login_err_text(body: Any, raw: str) -> str:
    parts: List[str] = []
    if isinstance(body, dict):
        for k in ("error", "error_description", "message", "reason"):
            v = body.get(k)
            if v:
                parts.append(str(v))
    if raw and len(parts) < 2:
        parts.append(raw[:300])
    return " ".join(parts).lower()


def classify_login_failure(status: int, body: Any, raw: str = "", error: str = "") -> LoginResult:
    text = _login_err_text(body, raw)
    if error and ("PROXY" in error.upper() or "SSL" in error.upper()):
        return LoginResult(ok=False, status="network_error", message=f"🌐 مشكلة في البروكسي/الاتصال: {safe_text(error, 100)}", clear_tokens=False)
    if error or status in (0, -1):
        return LoginResult(ok=False, status="network_error", message="🌐 مشكلة اتصال أو تايم أوت مع فودافون. اتأكد من النت/البروكسي.", clear_tokens=False)
    if status == 429:
        return LoginResult(ok=False, status="rate_limited", message="⏳ محاولات كتير على فودافون (429). استنى دقيقة وجرّب تاني.", clear_tokens=False)
    if status >= 500:
        return LoginResult(ok=False, status="server_error", message=f"⚠️ سيرفر فودافون مشغول حالياً (كود {status}).", clear_tokens=False)
    if status == 403:
        return LoginResult(ok=False, status="forbidden", message="🚫 فودافون رفضت الدخول (403). غالباً محتاج بروكسي مصري أو الشبكة محظورة.", clear_tokens=False)
    need_otp = any(k in text for k in ("otp", "verification code", "two-factor", "2fa", "not fully set up", "required action", "verify", "authenticator", "رمز التحقق"))
    if status == 428 or need_otp:
        return LoginResult(ok=False, status="otp_required", message="📲 فودافون طالبة توثيق إضافي (OTP). افتح تطبيق أنا فودافون وسجّل دخول مرة وبعدين جرّب تاني.", clear_tokens=False)
    if any(k in text for k in ("disabled", "locked", "temporarily", "too many failed", "brute", "مقفول", "موقوف")):
        return LoginResult(ok=False, status="locked", message="🔒 الحساب مقفول مؤقتاً من فودافون. استنى 15-30 دقيقة أو سجّل دخول من التطبيق الرسمي.", clear_tokens=True)
    if status == 401 or any(k in text for k in ("invalid user credentials", "invalid_grant", "invalid username or password", "invalid credentials", "unauthorized", "بيانات الدخول غير صحيحة")):
        return LoginResult(ok=False, status="invalid_credentials", message="❌ الرقم أو كلمة المرور غلط.", clear_tokens=True)
    if status == 400:
        return LoginResult(ok=False, status="unknown_error", message=f"❓ فودافون رفضت الطلب (400): {safe_text(text, 120)}", clear_tokens=False)
    return LoginResult(ok=False, status="unknown_error", message=f"❓ فشل تسجيل الدخول (كود {status}). {safe_text(text, 100)}", clear_tokens=False)


def _expiry_from_token_response(body: Dict[str, Any]) -> str:
    expires_in = 3600
    try:
        expires_in = int(float(body.get("expires_in") or 3600))
    except Exception:
        expires_in = 3600
    exp_dt = now_cairo() + timedelta(seconds=max(60, expires_in - 90))
    return ts_str(exp_dt)


async def login_account(phone: str, password: str, proxy: Optional[str] = None) -> LoginResult:
    """تسجيل الدخول بمسار تطبيق أنا فودافون (Password Grant) مع بصمة ثابتة."""
    payload = {
        "grant_type": "password",
        "username": phone,
        "password": password,
        **CLIENT_MAIN,
    }
    extra = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Encoding": "gzip",
        "silentLogin": "true",
        "msisdn": phone,
    }
    headers = build_app_headers(extra, msisdn=phone)
    res = await http_request(
        "POST", TOKEN_URL, headers=headers, data=payload, timeout=25,
        proxy=proxy, attempts=2, retry_base=0.8,
    )
    if res.status == 200 and isinstance(res.body, dict) and res.body.get("access_token"):
        body = res.body
        token = str(body["access_token"])
        info = jwt_user_info(token)
        return LoginResult(
            ok=True,
            access_token=token,
            refresh_token=str(body.get("refresh_token") or ""),
            expiry=_expiry_from_token_response(body),
            label=info.get("full_name", ""),
            service_class_code=info.get("service_class_code", ""),
            contract_type=info.get("contract_type", ""),
        )
    result = classify_login_failure(res.status, res.body, res.raw, res.error)
    logger.info("[LOGIN] failed phone=%s status=%s kind=%s err=%s", mask_phone(phone), res.status, result.status, safe_text(res.error or res.raw, 100))
    return result


async def refresh_access_token(phone: str, refresh_token: str, proxy: Optional[str] = None) -> LoginResult:
    if not refresh_token:
        return LoginResult(ok=False, status="no_refresh", message="لا يوجد refresh token")
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        **CLIENT_MAIN,
    }
    headers = build_app_headers(
        {"Content-Type": "application/x-www-form-urlencoded", "Accept-Encoding": "gzip", "msisdn": phone},
        msisdn=phone,
    )
    res = await http_request("POST", TOKEN_URL, headers=headers, data=payload, timeout=20, proxy=proxy, attempts=1)
    if res.status == 200 and isinstance(res.body, dict) and res.body.get("access_token"):
        body = res.body
        token = str(body["access_token"])
        info = jwt_user_info(token)
        return LoginResult(
            ok=True,
            access_token=token,
            refresh_token=str(body.get("refresh_token") or refresh_token),
            expiry=_expiry_from_token_response(body),
            label=info.get("full_name", ""),
            service_class_code=info.get("service_class_code", ""),
            contract_type=info.get("contract_type", ""),
        )
    return LoginResult(ok=False, status="refresh_failed", message=f"فشل تجديد التوكن ({res.status})")


async def ensure_access_token(
    account: Dict[str, Any],
    proxy: Optional[str] = None,
    *,
    force_login: bool = False,
) -> Tuple[str, Optional[LoginResult]]:
    """
    يرجّع (access_token, None) أو ("", LoginResult فشل).
    الترتيب: توكن صالح محفوظ ← refresh_token ← كلمة المرور.
    """
    aid = int(account["id"])
    phone = account["phone"]
    if proxy is None:
        proxy = effective_proxy(account)
    now = now_cairo()
    if not force_login and account.get("token_enc"):
        expiry = parse_ts(account.get("token_expiry"))
        if expiry and (expiry - now).total_seconds() > 90:
            tok = decrypt_secret(account.get("token_enc"))
            if tok:
                return tok, None
    if not force_login and account.get("refresh_enc"):
        rt = decrypt_secret(account.get("refresh_enc"))
        if rt:
            refresh_res = await refresh_access_token(phone, rt, proxy=proxy)
            if refresh_res.ok:
                update_account_tokens(
                    aid, refresh_res.access_token, refresh_res.expiry, refresh_res.refresh_token,
                    account.get("token_source") or "mobile", refresh_res.service_class_code or account.get("service_class_code") or "",
                    refresh_res.contract_type or account.get("contract_type") or "", refresh_res.label or "",
                )
                return refresh_res.access_token, None
    password = decrypt_secret(account.get("password_enc"))
    if not password:
        return "", LoginResult(ok=False, status="unknown_error", message="🔑 مفيش كلمة مرور محفوظة للحساب. أضف الباسورد تاني.", clear_tokens=True)
    res = await login_account(phone, password, proxy=proxy)
    if res.ok:
        update_account_tokens(
            aid, res.access_token, res.expiry, res.refresh_token, "mobile",
            res.service_class_code, res.contract_type, res.label,
        )
        return res.access_token, None
    return "", res


# ------------------------------ نقاط شكراً ------------------------------
def _to_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        cleaned = str(value).replace(",", "").replace("٬", "").strip()
        return float(cleaned) if cleaned else None
    except Exception:
        return None


def _norm_date(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.replace(".", "", 1).isdigit() and len(value) >= 10):
        try:
            num = float(value)
            if num > 1e12:
                num /= 1000.0
            if num > 1e9:
                return datetime.fromtimestamp(num).strftime("%Y-%m-%d")
        except Exception:
            pass
    text = str(value).strip()
    dt = parse_ts(text)
    if dt:
        return dt.strftime("%Y-%m-%d")
    # تواريخ ISO مع منطقة زمنية (مثال: 2026-06-30T00:00:00.000+02:00)
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    return text[:40]


def _deep_get(obj: Any, path: Sequence[str]) -> Any:
    cur = obj
    for key in path:
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list):
            try:
                cur = cur[int(key)]
            except Exception:
                return None
        else:
            return None
    return cur


def _collect_characteristics(obj: Any, out: Optional[Dict[str, Any]] = None, depth: int = 0) -> Dict[str, Any]:
    """يجمع كل خصائص characteristics من أي مكان في الرد (بأمان ومن غير تكرار عميق)."""
    if out is None:
        out = {}
    if depth > 8 or obj is None:
        return out
    if isinstance(obj, dict):
        chars = obj.get("characteristics")
        if isinstance(chars, list):
            for ch in chars:
                if isinstance(ch, dict) and ch.get("name") not in (None, ""):
                    name = str(ch.get("name"))
                    if name not in out and ch.get("value") is not None:
                        out[name] = ch.get("value")
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _collect_characteristics(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:15]:
            _collect_characteristics(v, out, depth + 1)
    return out


def parse_loyalty_payload(data: Any) -> Dict[str, Any]:
    """تحليل رد loyaltyProgramProduct?@type=LoyaltyPoint مهما اختلف شكله (قائمة/كائن)."""
    item: Any = None
    if isinstance(data, list):
        for it in data:
            if isinstance(it, dict) and (it.get("loyaltyAccount") or it.get("characteristics")):
                item = it
                break
        if item is None and data and isinstance(data[0], dict):
            item = data[0]
    elif isinstance(data, dict):
        item = data
        for key in ("loyaltyProgramProduct", "items", "data"):
            inner = data.get(key)
            if isinstance(inner, list) and inner and isinstance(inner[0], dict):
                item = inner[0]
                break
            if isinstance(inner, dict) and (inner.get("loyaltyAccount") or inner.get("characteristics")):
                item = inner
                break
    if not isinstance(item, dict):
        return {}

    chars = _collect_characteristics(data)
    points = _to_float(_deep_get(item, ["loyaltyAccount", "loyaltyBalance", "quantity", "balance"]))
    if points is None:
        points = _to_float(_deep_get(item, ["loyaltyBalance", "quantity", "balance"]))
    if points is None:
        points = _to_float(chars.get("currentPoints") or chars.get("CURRENT_POINTS") or chars.get("balance") or chars.get("POINTS_BALANCE"))
    if points is None:
        points = _to_float(item.get("balance"))
    expire_pts = _to_float(chars.get("POINTS_ABOUT_TO_EXPIRE") or chars.get("pointsToExpire") or chars.get("POINTS_TO_EXPIRE"))
    expiry_raw = (
        chars.get("RAMADAN_EXPIRY_DATE") or chars.get("EXPIRY_DATE") or chars.get("pointsExpiryDate")
        or chars.get("POINTS_EXPIRY_DATE") or chars.get("expiryDate")
    )
    membership = str(chars.get("memberSegment2") or chars.get("membership") or chars.get("MEMBER_SEGMENT") or "")
    member_status = str(chars.get("memberStatus") or chars.get("MEMBER_STATUS") or "")
    amount_egp = _to_float(chars.get("AMOUNT") or chars.get("amount") or chars.get("AMOUNT_EGP") or chars.get("amountEgp"))
    has_account = isinstance(item.get("loyaltyAccount"), dict) and bool(item.get("loyaltyAccount"))
    return {
        "found": bool(has_account or points is not None or chars),
        "points": points,
        "points_to_expire": expire_pts,
        "expiry_date": _norm_date(expiry_raw),
        "membership": membership[:40],
        "member_status": member_status[:40],
        "amount_egp": amount_egp,
    }


@dataclass
class LoyaltyResult:
    kind: str = "error"          # ok / no_loyalty / auth_error / forbidden / rate_limited / error
    points: Optional[float] = None
    points_to_expire: Optional[float] = None
    expiry_date: str = ""
    membership: str = ""
    member_status: str = ""
    amount_egp: Optional[float] = None
    status_code: int = 0
    message: str = ""


async def fetch_loyalty_points(phone: str, token: str, proxy: Optional[str] = None) -> LoyaltyResult:
    url = f"{VODAFONE_WEB}/loyaltymng/loyaltyProgramMember/{phone}/loyaltyProgramProduct"
    headers = build_web_headers(phone, token)
    res = await http_request("GET", url, headers=headers, params={"@type": "LoyaltyPoint"}, timeout=25, proxy=proxy, attempts=2)
    if res.error or res.status in (0, -1):
        return LoyaltyResult(kind="error", status_code=res.status, message="تعذر الاتصال بالسيرفر")
    if res.status == 401:
        return LoyaltyResult(kind="auth_error", status_code=401, message="التوكن مرفوض (401)")
    if res.status == 403:
        return LoyaltyResult(kind="forbidden", status_code=403, message="مرفوض (403)")
    if res.status == 429:
        return LoyaltyResult(kind="rate_limited", status_code=429, message="محاولات كتير (429)")
    if res.status >= 500 or res.status == 404:
        return LoyaltyResult(kind="error", status_code=res.status, message=f"خطأ سيرفر ({res.status})")
    if res.status != 200:
        return LoyaltyResult(kind="error", status_code=res.status, message=f"كود غير متوقع ({res.status})")
    parsed = parse_loyalty_payload(res.body)
    if not parsed or parsed.get("points") is None:
        # رد 200 من غير نقاط = الخط مش مشترك في شكراً أو مفيش رصيد
        return LoyaltyResult(kind="no_loyalty", status_code=200, message="لا توجد بيانات نقاط شكراً")
    return LoyaltyResult(
        kind="ok",
        points=parsed.get("points"),
        points_to_expire=parsed.get("points_to_expire"),
        expiry_date=parsed.get("expiry_date") or "",
        membership=parsed.get("membership") or "",
        member_status=parsed.get("member_status") or "",
        amount_egp=parsed.get("amount_egp"),
        status_code=200,
    )


# ------------------------------ الشرائح والتحويل ------------------------------
STATIC_TIERS: List[Dict[str, Any]] = [
    {"tier_id": "", "from_points": 1000.0, "to_points": 2999.0, "egp": 20.0, "label": "1000 نقطة = 20 ج.م", "estimated": True},
    {"tier_id": "", "from_points": 3000.0, "to_points": 4999.0, "egp": 100.0, "label": "3000 نقطة = 100 ج.م", "estimated": True},
    {"tier_id": "", "from_points": 5000.0, "to_points": 999999.0, "egp": 200.0, "label": "5000 نقطة = 200 ج.م", "estimated": True},
]


def parse_tiers_payload(data: Any) -> List[Dict[str, Any]]:
    items: List[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("items", "productOffering", "data"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        if not items:
            items = [data]
    tiers: List[Dict[str, Any]] = []
    seen = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        tier_id = str(it.get("id") or it.get("tierId") or "")
        if not tier_id or tier_id in seen:
            continue
        price = _deep_get(it, ["productOfferingPrice", 0, "price", "taxIncludedAmount", "value"])
        if price is None:
            price = _deep_get(it, ["price", "taxIncludedAmount", "value"])
        if price is None:
            price = it.get("tierEMoney") or it.get("value") or it.get("amount")
        from_pts = _deep_get(it, ["productOfferingPrice", 0, "prodSpecCharValueUse", 0, "minCardinality"])
        to_pts = _deep_get(it, ["productOfferingPrice", 0, "prodSpecCharValueUse", 0, "maxCardinality"])
        if from_pts is None:
            from_pts = it.get("minCardinality") or it.get("fromPoints") or it.get("from")
        if to_pts is None:
            to_pts = it.get("maxCardinality") or it.get("maxPoints") or it.get("to")
        from_num = _to_float(from_pts)
        to_num = _to_float(to_pts)
        egp = _to_float(price)
        if from_num is None or egp is None:
            continue
        if to_num is None:
            to_num = from_num + 999999
        tiers.append({
            "tier_id": tier_id,
            "from_points": from_num,
            "to_points": to_num,
            "egp": egp,
            "label": f"{fmt_num(from_num)} نقطة = {fmt_egp(egp)} ج.م",
            "estimated": False,
        })
        seen.add(tier_id)
    tiers.sort(key=lambda t: (t["from_points"], t["egp"]))
    return tiers


def _tier_cache_key(scc: str, ct: str) -> str:
    return f"tier_cache_v1:{scc}:{ct}"


def get_cached_tiers(scc: str, ct: str, max_age_minutes: int = 720) -> List[Dict[str, Any]]:
    if not scc:
        return []
    raw = get_setting(_tier_cache_key(scc, ct), "")
    if not raw:
        return []
    try:
        obj = json.loads(raw)
        if time.time() - float(obj.get("ts", 0)) > max_age_minutes * 60:
            return []
        tiers = obj.get("tiers")
        return tiers if isinstance(tiers, list) else []
    except Exception:
        return []


def set_cached_tiers(scc: str, ct: str, tiers: List[Dict[str, Any]]) -> None:
    if not scc or not tiers:
        return
    try:
        set_setting(_tier_cache_key(scc, ct), json.dumps({"ts": time.time(), "tiers": tiers}, ensure_ascii=False))
    except Exception:
        pass


async def fetch_loyalty_tiers(phone: str, token: str, service_class_code: str, contract_type: str, proxy: Optional[str] = None) -> List[Dict[str, Any]]:
    if not service_class_code:
        return []
    ct = (contract_type or "prepaid").strip().lower()
    variants = [ct] + [v for v in ("prepaid", "postpaid") if v != ct]
    for variant in variants:
        url = f"{VODAFONE_WEB}/catalog/productOffering/{service_class_code}"
        headers = build_web_headers(phone, token, referer="https://web.vodafone.com.eg/spa/loyaltyPoints")
        res = await http_request(
            "GET", url, headers=headers,
            params={"@type": "LoyaltyTiersCatalog", "category.@referredType": variant},
            timeout=20, proxy=proxy, attempts=1,
        )
        if res.status == 200 and isinstance(res.body, (list, dict)):
            tiers = parse_tiers_payload(res.body)
            if tiers:
                set_cached_tiers(service_class_code, variant, tiers)
                return tiers
    return []


async def get_tiers_cached_or_fetch(phone: str, token: str, scc: str, ct: str, proxy: Optional[str] = None) -> List[Dict[str, Any]]:
    ct_norm = (ct or "prepaid").strip().lower()
    cached = get_cached_tiers(scc, ct_norm)
    if cached:
        return cached
    tiers = await fetch_loyalty_tiers(phone, token, scc, ct_norm, proxy=proxy)
    if not tiers and ct_norm != "prepaid":
        tiers = await fetch_loyalty_tiers(phone, token, scc, "prepaid", proxy=proxy)
    return tiers


def estimate_egp(points: Optional[float], tiers: Optional[List[Dict[str, Any]]] = None) -> Optional[float]:
    if points is None:
        return None
    usable = [t for t in (tiers or []) if not t.get("estimated")] or STATIC_TIERS
    eligible = [t for t in usable if points >= float(t.get("from_points") or 0) and float(t.get("egp") or 0) > 0]
    if not eligible:
        return 0.0
    best = max(eligible, key=lambda t: (float(t.get("from_points") or 0), float(t.get("egp") or 0)))
    return float(best["egp"])


def _failure_result(login: LoginResult) -> Dict[str, Any]:
    return {
        "ok": False,
        "status": login.status or "unknown_error",
        "message": login.message or "فشل تسجيل الدخول",
        "clear_tokens": bool(login.clear_tokens) or login.status in ("invalid_credentials", "locked"),
    }


async def check_account_full(account: Dict[str, Any], proxy: Optional[str] = None) -> Dict[str, Any]:
    """فحص حساب واحد بالكامل: توكن ← نقاط شكراً ← شرائح ← قيمة تقديرية."""
    phone = account["phone"]
    aid = int(account["id"])
    if proxy is None:
        proxy = effective_proxy(account)
    token, fail = await ensure_access_token(account, proxy=proxy)
    if not token:
        return _failure_result(fail or LoginResult(status="unknown_error", message="فشل تسجيل الدخول"))
    fresh = get_account(aid) or account
    loy = await fetch_loyalty_points(phone, token, proxy=proxy)
    if loy.kind == "auth_error":
        # التوكن مرفوض على الويب → جدد/سجّل دخول مرة واحدة
        fresh = get_account(aid) or fresh
        token, fail = await ensure_access_token(fresh, proxy=proxy, force_login=True)
        if not token:
            return _failure_result(fail or LoginResult(status="unknown_error", message="فشل تجديد الجلسة"))
        fresh = get_account(aid) or fresh
        loy = await fetch_loyalty_points(phone, token, proxy=proxy)
        if loy.kind == "auth_error":
            return {"ok": False, "status": "loyalty_error", "message": "🎁 فودافون رفضت قراءة النقاط رغم نجاح الدخول (401).", "clear_tokens": True}

    if loy.kind == "forbidden":
        return {"ok": False, "status": "loyalty_forbidden", "message": "🚫 فودافون رفضت طلب نقاط شكراً (403). جرّب بروكسي مصري مختلف أو استنى شوية."}
    if loy.kind == "rate_limited":
        return {"ok": False, "status": "rate_limited", "message": "⏳ فودافون مرديتش بسرعة (429) أثناء قراءة النقاط."}
    if loy.kind == "error":
        return {"ok": False, "status": "loyalty_error", "message": f"🎁 فشل جلب نقاط شكراً: {safe_text(loy.message, 100)}"}
    if loy.kind == "no_loyalty":
        info = jwt_user_info(decrypt_secret(fresh.get("token_enc")) or "")
        return {
            "ok": True, "status": "no_loyalty", "points": 0.0, "points_to_expire": 0.0,
            "expiry_date": "", "membership": "", "member_status": "NO_LOYALTY",
            "egp": 0.0, "tiers": [], "label": info.get("full_name", ""),
            "message": "تم الدخول بنجاح لكن الخط مش مشترك في برنامج شكراً أو ليس له نقاط حالياً.",
        }

    points = float(loy.points or 0)
    scc = fresh.get("service_class_code") or ""
    ct = fresh.get("contract_type") or ""
    tiers: List[Dict[str, Any]] = []
    if scc:
        tiers = await get_tiers_cached_or_fetch(phone, token, scc, ct, proxy=proxy)
    egp = loy.amount_egp if (loy.amount_egp is not None and loy.amount_egp >= 0) else estimate_egp(points, tiers)
    token_now = decrypt_secret((get_account(aid) or fresh).get("token_enc")) or token
    info = jwt_user_info(token_now)
    return {
        "ok": True,
        "status": "ok",
        "points": points,
        "points_to_expire": loy.points_to_expire,
        "expiry_date": loy.expiry_date,
        "membership": loy.membership,
        "member_status": loy.member_status,
        "egp": egp,
        "tiers": tiers,
        "label": info.get("full_name", ""),
        "message": "",
    }


async def check_account_with_retries(
    account: Dict[str, Any],
    retries: int = 2,
    retry_base_ms: Optional[int] = None,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """فحص مع إعادة محاولة للأخطاء المؤقتة فقط، وتدوير بروكسي بين المحاولات."""
    attempts = max(0, min(5, int(retries))) + 1
    base_sec = (int(retry_base_ms) if retry_base_ms is not None else get_int_setting("batch_retry_delay_ms", 3000)) / 1000.0
    last: Dict[str, Any] = {"ok": False, "status": "unknown_error", "message": "لم تتم المحاولة"}
    for i in range(attempts):
        proxy = effective_proxy(account)
        try:
            res = await check_account_full(account, proxy=proxy)
        except Exception as exc:  # noqa: BLE001
            logger.exception("[CHECK] unexpected error acc=%s", account.get("id"))
            res = {"ok": False, "status": "unknown_error", "message": f"خطأ غير متوقع: {type(exc).__name__}"}
        last = res
        last["attempts"] = i + 1
        last["proxy_used"] = proxy
        if proxy:
            record_proxy_result(proxy, bool(res.get("ok")), res.get("status", "") if not res.get("ok") else "")
        if res.get("ok") or res.get("status") not in TRANSIENT_STATUSES or i >= attempts - 1:
            return res
        delay = base_sec * (2 ** i) + random.uniform(0, 0.5)
        if res.get("status") == "rate_limited":
            delay = max(delay, 6.0 + 4.0 * i)
        if progress_cb:
            try:
                await progress_cb(i + 1, attempts, res.get("status", ""))
            except Exception:
                pass
        logger.info("[CHECK] retry acc=%s attempt=%s/%s status=%s delay=%.1fs", account.get("id"), i + 1, attempts, res.get("status"), delay)
        await asyncio.sleep(delay)
    return last


async def convert_points_to_emoney(account: Dict[str, Any], tier_id: str, proxy: Optional[str] = None) -> Dict[str, Any]:
    """تحويل النقاط لفلوس (Vodafone Cash) عبر PATCH ConvertPointToEMoney بعد التحقق من الرصيد."""
    phone = account["phone"]
    aid = int(account["id"])
    if proxy is None:
        proxy = effective_proxy(account)
    fresh = await check_account_full(get_account(aid) or account, proxy=proxy)
    if not fresh.get("ok"):
        return {"ok": False, "status": fresh.get("status", "error"), "message": f"تعذر التحقق من الرصيد الحالي: {fresh.get('message', '')}".strip()}
    if fresh.get("status") == "no_loyalty":
        return {"ok": False, "status": "no_points", "message": "ℹ️ مفيش نقاط شكراً على الحساب ده."}
    points_before = float(fresh.get("points") or 0)
    tiers = fresh.get("tiers") or []
    tier = next((t for t in tiers if str(t.get("tier_id")) == str(tier_id)), None)
    if not tier:
        return {"ok": False, "status": "no_tier", "message": "ℹ️ شريحة التحويل غير متاحة حالياً. حدّث الصفحة وجرّب تاني."}
    need = float(tier.get("from_points") or 0)
    if points_before < need:
        return {"ok": False, "status": "insufficient", "message": f"❌ النقاط غير كافية. محتاج {fmt_num(need)} نقطة وعندك {fmt_num(points_before)}."}
    acc_now = get_account(aid) or account
    token, fail = await ensure_access_token(acc_now, proxy=proxy)
    if not token:
        return _failure_result(fail or LoginResult(status="unknown_error"))
    url = f"{VODAFONE_WEB}/loyaltymng/loyaltyProgramMember/{phone}/loyaltyProgramProduct/{tier_id}"
    headers = build_web_headers(phone, token)
    res = await http_request("PATCH", url, headers=headers, params={"@type": "ConvertPointToEMoney"}, json_body={}, timeout=30, proxy=proxy, attempts=1)
    if res.status in (200, 201, 202, 204):
        # تحديث النقاط بعد التحويل
        points_after: Optional[float] = None
        try:
            loy_after = await fetch_loyalty_points(phone, token, proxy=proxy)
            if loy_after.kind == "ok" and loy_after.points is not None:
                points_after = float(loy_after.points)
        except Exception:
            points_after = None
        if points_after is not None:
            acc_after = get_account(aid) or acc_now
            save_check_result(aid, {
                "ok": True, "status": "ok", "points": points_after,
                "points_to_expire": acc_after.get("points_to_expire"),
                "expiry_date": acc_after.get("points_expiry"),
                "membership": acc_after.get("membership"),
                "member_status": acc_after.get("member_status"),
                "egp": estimate_egp(points_after, tiers),
                "tiers": tiers, "label": "",
            })
        detail = ""
        if isinstance(res.body, dict):
            for k in ("message", "reason", "status", "description"):
                if res.body.get(k):
                    detail = safe_text(res.body.get(k), 120)
                    break
        return {
            "ok": True, "status": "converted", "points_before": points_before, "points_after": points_after,
            "tier": tier, "message": f"✅ تم تحويل {fmt_num(need)} نقطة إلى {fmt_egp(tier.get('egp'))} ج.م على محفظة فودافون كاش." + (f" ({detail})" if detail else ""),
        }
    if res.status == 401:
        return {"ok": False, "status": "auth_error", "message": "🔑 الجلسة انتهت أثناء التحويل. أعد الفحص وجرّب تاني."}
    if res.status == 403:
        return {"ok": False, "status": "forbidden", "message": "🚫 فودافون رفضت التحويل (403). جرّب بروكسي مصري مختلف."}
    if res.status == 429:
        return {"ok": False, "status": "rate_limited", "message": "⏳ محاولات كتير (429). استنى دقيقة وجرّب تاني."}
    reason = ""
    if isinstance(res.body, dict):
        for k in ("reason", "message", "error", "error_description", "detail"):
            if res.body.get(k):
                reason = safe_text(res.body.get(k), 150)
                break
        if not reason:
            reason = safe_text(json.dumps(res.body, ensure_ascii=False), 150)
    elif res.raw:
        reason = safe_text(res.raw, 150)
    return {"ok": False, "status": "rejected", "message": f"❌ فودافون رفضت التحويل (كود {res.status}). {reason}".strip()}


async def fetch_account_vouchers(account: Dict[str, Any], proxy: Optional[str] = None) -> Dict[str, Any]:
    """جلب قسائم شكراً + رصيد الفلوس المحوّلة (إن كانت الخدمة متاحة)."""
    aid = int(account["id"])
    phone = account["phone"]
    if proxy is None:
        proxy = effective_proxy(account)
    acc_now = get_account(aid) or account
    token, fail = await ensure_access_token(acc_now, proxy=proxy)
    if not token:
        return {"ok": False, "message": (fail.message if fail else "فشل تسجيل الدخول")}
    headers = build_web_headers(phone, token)
    vouchers: List[Dict[str, Any]] = []
    balance_text = ""
    try:
        res = await http_request(
            "GET", f"{VODAFONE_WEB}/pv/paymentVoucherAPI/paymentVoucher", headers=headers,
            params={"type": "LoyaltyVoucher", "redeemerId": phone}, timeout=20, proxy=proxy, attempts=1,
        )
        if res.status == 200 and res.body is not None:
            items: List[Any] = []
            if isinstance(res.body, dict):
                for key in ("PaymentVoucher", "vouchers", "items", "data"):
                    if isinstance(res.body.get(key), list):
                        items = res.body[key]
                        break
                if not items and ("voucherCode" in res.body or "id" in res.body):
                    items = [res.body]
            elif isinstance(res.body, list):
                items = res.body
            for v in items[:15]:
                if isinstance(v, dict):
                    vouchers.append(v)
    except Exception:
        pass
    try:
        res2 = await http_request(
            "GET", f"{VODAFONE_WEB}/promo/promotion", headers=headers,
            params={"@type": "Cash", "$.context.type": "CashGifts", "@baseType": "EM", "lifecycleStatus": "UNDER_PROCESSING,PARTIALLY_REDEEMED"},
            timeout=20, proxy=proxy, attempts=1,
        )
        if res2.status == 200 and isinstance(res2.body, (list, dict)):
            chars = _collect_characteristics(res2.body)
            val = chars.get("TotalRemainingAmount") or chars.get("balance") or chars.get("AMOUNT")
            exp = _norm_date(_deep_get(res2.body, [0, "pattern", 0, "validFor", "endDateTime"]) if isinstance(res2.body, list) else None)
            if val is not None:
                balance_text = f"{fmt_egp(_to_float(val))} ج.م" + (f" (صالح حتى {exp})" if exp else "")
    except Exception:
        pass
    return {"ok": True, "vouchers": vouchers, "balance": balance_text}

# ==============================================================================
#  10) الاستيراد الجماعي (TXT / CSV / JSON / SQLite / XLSX) والتصدير
# ==============================================================================
from telegram import LinkPreviewOptions

_LINK_PREVIEW_OFF = LinkPreviewOptions(is_disabled=True)


class ImportParseError(Exception):
    """خطأ في قراءة/تحليل ملف الاستيراد برسالة عربية واضحة."""


@dataclass
class ParsedAccount:
    phone: str
    password: str
    label: str = ""


@dataclass
class ImportResult:
    accounts: List[ParsedAccount] = field(default_factory=list)
    total_rows: int = 0
    invalid: int = 0
    duplicates: int = 0
    truncated: int = 0
    errors: List[str] = field(default_factory=list)
    fmt: str = ""


PHONE_HEADERS = {
    "phone", "phones", "msisdn", "mobile", "number", "tel", "telephone", "phone_number",
    "phone number", "account", "username", "user", "login", "line",
    "الرقم", "رقم", "رقم الموبايل", "رقم الهاتف", "الموبايل", "موبايل", "الهاتف", "هاتف",
    "الرقم الهاتفي", "رقم الخط", "رقم التليفون", "التليفون",
}
PASSWORD_HEADERS = {
    "password", "pass", "pwd", "passwd", "secret", "pin", "pass_word", "password_hash",
    "الباسورد", "باسورد", "كلمة المرور", "كلمة السر", "الرقم السري", "الرمز السري", "السر",
    "كلمه المرور", "كلمه السر", "باس وورد",
}
LABEL_HEADERS = {
    "label", "name", "note", "notes", "title", "account_name", "desc", "description",
    "الاسم", "اسم", "ملاحظة", "ملاحظات", "اسم الحساب", "الوصف", "وصف", "تسمية", "عنوان",
}


def _detect_delimiter(sample: str) -> str:
    counts = {d: sample.count(d) for d in ("\t", ",", ";", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def _header_indices(cells: Sequence[Any]) -> Optional[Dict[str, int]]:
    """لو أول صف عناوين أعمدة، يرجّع خريطة phone/password/label → رقم العمود."""
    if not cells or len(cells) < 2:
        return None
    found: Dict[str, int] = {}
    for idx, raw in enumerate(cells):
        key = str(raw or "").strip().lower().lstrip("\ufeff")
        key = re.sub(r"\s+", " ", key)
        if not key:
            continue
        if "phone" not in found and key in PHONE_HEADERS:
            found["phone"] = idx
        elif "password" not in found and key in PASSWORD_HEADERS:
            found["password"] = idx
        elif "label" not in found and key in LABEL_HEADERS:
            found["label"] = idx
    if "phone" in found and "password" in found:
        return found
    return None


def _split_line_tokens(line: str) -> Tuple[List[str], str]:
    """تقسيم سطر إلى حقول بأي فاصل شائع. يرجّع (الحقول، الفاصل المستخدم)."""
    s = line.strip()
    for delim in ("\t", "|", ",", ";"):
        if delim in s:
            return [p.strip() for p in s.split(delim)], delim
    if ":" in s:
        return [p.strip() for p in s.split(":")], ":"
    return [p.strip() for p in re.split(r"\s+", s) if p.strip()], " "


def _finalize_import(
    candidates: Sequence[Tuple[Any, Any, Any, int]],
    total_rows: int,
    truncated: int,
    fmt: str,
) -> ImportResult:
    res = ImportResult(total_rows=max(total_rows, len(candidates)), truncated=max(0, int(truncated)), fmt=fmt)
    seen: Dict[str, ParsedAccount] = {}
    for raw_phone, raw_pass, raw_label, line_no in candidates:
        raw_phone_s = "" if raw_phone is None else str(raw_phone).strip()
        phone = normalize_phone(raw_phone_s)
        if not phone:
            res.invalid += 1
            if len(res.errors) < 12:
                res.errors.append(f"سطر {line_no}: رقم غير صحيح «{safe_text(raw_phone_s, 30)}»")
            continue
        pwd = "" if raw_pass is None else str(raw_pass).strip()
        if not pwd:
            res.invalid += 1
            if len(res.errors) < 12:
                res.errors.append(f"سطر {line_no}: كلمة المرور فاضية")
            continue
        if len(pwd) > 128:
            res.invalid += 1
            if len(res.errors) < 12:
                res.errors.append(f"سطر {line_no}: كلمة المرور أطول من 128 حرف")
            continue
        label = safe_text(raw_label or "", 60) if raw_label is not None else ""
        if phone in seen:
            res.duplicates += 1
            old = seen[phone]
            seen[phone] = ParsedAccount(phone, pwd, label or old.label)
        else:
            seen[phone] = ParsedAccount(phone, pwd, label)
    res.accounts = list(seen.values())
    if res.total_rows < res.invalid + len(res.accounts) + res.duplicates:
        res.total_rows = res.invalid + len(res.accounts) + res.duplicates
    return res


def parse_account_line(line: str, line_no: int = 0) -> Tuple[Optional[Tuple[Any, Any, Any, int]], str]:
    """تحليل سطر واحد: phone,password[,label] أو phone:password أو phone password."""
    s = (line or "").strip()
    if not s or s.startswith("#") or s.startswith("//"):
        return None, ""
    tokens, _delim = _split_line_tokens(s)
    if not tokens:
        return None, ""
    phone_raw = tokens[0]
    password = tokens[1] if len(tokens) > 1 else ""
    label = tokens[2] if len(tokens) > 2 else ""
    if not password:
        return (phone_raw, "", "", line_no), "missing_password"
    return (phone_raw, password, label, line_no), ""


def parse_accounts_text(text: str, max_rows: Optional[int] = None) -> ImportResult:
    """تحليل نص حر: سطر لكل حساب، مع دعم العناوين والفاصلات (comma/tab/colon/space)."""
    cap = int(max_rows) if max_rows and int(max_rows) > 0 else 100000
    lines = (text or "").splitlines()
    header_map: Optional[Dict[str, int]] = None
    header_delim: str = ","
    header_mode = False
    candidates: List[Tuple[Any, Any, Any, int]] = []
    total_rows = 0

    for idx, raw_line in enumerate(lines):
        line = raw_line.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if not header_mode:
            header_mode = True
            tokens, delim = _split_line_tokens(line)
            hdr = _header_indices(tokens) if delim != " " else None
            if hdr:
                header_map = hdr
                header_delim = delim if delim != " " else ","
                continue
        total_rows += 1
        if len(candidates) >= cap:
            continue
        if header_map is not None:
            if header_delim in line:
                cells = [p.strip() for p in line.split(header_delim)]
                pi = header_map.get("phone", 0)
                wi = header_map.get("password", 1)
                li = header_map.get("label")
                phone_raw = cells[pi] if pi < len(cells) else ""
                pwd = cells[wi] if wi < len(cells) else ""
                label = cells[li] if (li is not None and li < len(cells)) else ""
                candidates.append((phone_raw, pwd, label, idx + 1))
                continue
        cand, _err = parse_account_line(line, idx + 1)
        if cand is not None:
            candidates.append(cand)
        else:
            # سطر معلّق/فاضي بعد التنظيف — مش محسوب
            total_rows -= 1
    truncated = max(0, total_rows - len(candidates))
    res = _finalize_import(candidates, total_rows, truncated, "نص/سطور")
    # السطور اللي فيها رقم من غير باسورد تُحسب invalid
    return res


def parse_accounts_csv_text(text: str, max_rows: Optional[int] = None) -> ImportResult:
    content = (text or "").lstrip("\ufeff")
    lines = [ln for ln in content.splitlines() if ln.strip()]
    if not lines:
        return ImportResult(fmt="CSV")
    delim = _detect_delimiter(lines[0])
    cap = int(max_rows) if max_rows and int(max_rows) > 0 else 100000
    reader = csv.reader(io.StringIO(content), delimiter=delim)
    header_map: Optional[Dict[str, int]] = None
    rows: List[Tuple[int, List[str]]] = []
    for i, row in enumerate(reader):
        if not row or all(not str(c).strip() for c in row):
            continue
        cleaned = [str(c).strip() for c in row]
        if cleaned[0].startswith("#") or cleaned[0].startswith("//"):
            continue
        if header_map is None and not rows:
            hdr = _header_indices(cleaned)
            if hdr:
                header_map = hdr
                continue
        rows.append((i + 1, cleaned))

    candidates: List[Tuple[Any, Any, Any, int]] = []
    total_rows = 0
    for line_no, cells in rows:
        total_rows += 1
        if len(candidates) >= cap:
            continue
        if header_map is not None:
            pi = header_map.get("phone", 0)
            wi = header_map.get("password", 1)
            li = header_map.get("label")
            phone_raw = cells[pi] if pi < len(cells) else ""
            pwd = cells[wi] if wi < len(cells) else ""
            label = cells[li] if (li is not None and li < len(cells)) else ""
            candidates.append((phone_raw, pwd, label, line_no))
        elif len(cells) >= 2:
            label = cells[2] if len(cells) > 2 else ""
            candidates.append((cells[0], cells[1], label, line_no))
        else:
            cand, _err = parse_account_line(cells[0] if cells else "", line_no)
            candidates.append(cand if cand is not None else ("", "", "", line_no))
    truncated = max(0, total_rows - len(candidates))
    return _finalize_import(candidates, total_rows, truncated, "CSV/جدول")


def parse_accounts_json_text(text: str, max_rows: Optional[int] = None) -> ImportResult:
    """JSON: قائمة كائنات {phone,password,label} أو قائمة مصفوفات أو قائمة نصوص."""
    data = json.loads((text or "").lstrip("\ufeff"))
    if isinstance(data, dict):
        for key in ("accounts", "data", "items", "users", "result", "rows"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [data]
    if not isinstance(data, list):
        raise ImportParseError("ملف JSON لازم يكون قائمة حسابات.")
    cap = int(max_rows) if max_rows and int(max_rows) > 0 else 100000
    candidates: List[Tuple[Any, Any, Any, int]] = []
    total_rows = 0
    for idx, item in enumerate(data):
        line_no = idx + 1
        if item is None:
            continue
        total_rows += 1
        if len(candidates) >= cap:
            continue
        if isinstance(item, dict):
            low = {str(k).strip().lower(): v for k, v in item.items()}
            phone_raw = ""
            for k in ("phone", "msisdn", "mobile", "number", "tel", "username", "user", "login", "account", "الرقم", "رقم"):
                if low.get(k) not in (None, ""):
                    phone_raw = low[k]
                    break
            pwd = ""
            for k in ("password", "pass", "pwd", "passwd", "secret", "pin", "الباسورد", "كلمة المرور"):
                if low.get(k) not in (None, ""):
                    pwd = low[k]
                    break
            label = ""
            for k in ("label", "name", "note", "notes", "title", "الاسم", "ملاحظة"):
                if low.get(k) not in (None, ""):
                    label = low[k]
                    break
            candidates.append((phone_raw, pwd, label, line_no))
        elif isinstance(item, (list, tuple)):
            vals = list(item) + ["", "", ""]
            candidates.append((vals[0], vals[1], vals[2], line_no))
        elif isinstance(item, str):
            cand, _err = parse_account_line(item, line_no)
            candidates.append(cand if cand is not None else ("", "", "", line_no))
        else:
            candidates.append(("", "", "", line_no))
    truncated = max(0, total_rows - len(candidates))
    return _finalize_import(candidates, total_rows, truncated, "JSON")


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def parse_accounts_sqlite_file(path: Path, max_rows: Optional[int] = None) -> ImportResult:
    cap = int(max_rows) if max_rows and int(max_rows) > 0 else 100000
    candidates: List[Tuple[Any, Any, Any, int]] = []
    total_rows = 0
    found_any = False
    try:
        uri = "file:" + quote(str(Path(path).resolve())) + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=8)
    except Exception as exc:
        raise ImportParseError(f"تعذر فتح قاعدة البيانات: {safe_text(exc, 120)}") from exc
    try:
        try:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        except sqlite3.DatabaseError as exc:
            raise ImportParseError("الملف ده مش قاعدة بيانات SQLite صالحة.") from exc
        line_counter = 0
        for table in tables[:60]:
            if str(table).lower().startswith("sqlite_"):
                continue
            try:
                cols = conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
            except Exception:
                continue
            phone_col = pwd_col = label_col = None
            for col in cols:
                cname = str(col[1])
                low = cname.strip().lower()
                if phone_col is None and low in PHONE_HEADERS:
                    phone_col = cname
                elif pwd_col is None and low in PASSWORD_HEADERS:
                    pwd_col = cname
                elif label_col is None and low in LABEL_HEADERS:
                    label_col = cname
            if phone_col is None or pwd_col is None:
                continue
            found_any = True
            select_cols = [_quote_ident(phone_col), _quote_ident(pwd_col)]
            if label_col is not None:
                select_cols.append(_quote_ident(label_col))
            try:
                count_row = conn.execute(f"SELECT COUNT(*) FROM {_quote_ident(table)}").fetchone()
                table_count = int(count_row[0] or 0) if count_row else 0
            except Exception:
                table_count = 0
            total_rows += table_count
            if len(candidates) >= cap:
                continue
            try:
                cur = conn.execute(f"SELECT {', '.join(select_cols)} FROM {_quote_ident(table)}")
                for r in cur:
                    line_counter += 1
                    if len(candidates) >= cap:
                        break
                    label_val = r[2] if len(r) > 2 else ""
                    candidates.append((r[0], r[1], label_val, line_counter))
            except Exception:
                continue
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not found_any:
        raise ImportParseError(
            "مفيش جدول في قاعدة البيانات فيه أعمدة رقم (phone/msisdn) وباسورد (password/pass)."
        )
    truncated = max(0, total_rows - len(candidates))
    res = _finalize_import(candidates, total_rows, truncated, "قاعدة بيانات SQLite")
    res.fmt = "قاعدة بيانات SQLite"
    return res


def parse_accounts_xlsx_file(path: Path, max_rows: Optional[int] = None) -> ImportResult:
    try:
        import openpyxl  # type: ignore
    except Exception as exc:
        raise ImportParseError("قراءة XLSX محتاجة مكتبة openpyxl. حوّل الملف إلى CSV أو TXT وارفعهم.") from exc
    cap = int(max_rows) if max_rows and int(max_rows) > 0 else 100000
    candidates: List[Tuple[Any, Any, Any, int]] = []
    header_map: Optional[Dict[str, int]] = None
    total_rows = 0
    try:
        wb = openpyxl.load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception as exc:
        raise ImportParseError(f"تعذر فتح ملف Excel: {safe_text(exc, 120)}") from exc
    try:
        for ws in wb.worksheets[:5]:
            header_map = None
            first = True
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                cells = [("" if c is None else str(c).strip()) for c in row]
                while cells and not cells[-1]:
                    cells.pop()
                if not cells or not any(cells):
                    continue
                if first:
                    first = False
                    hdr = _header_indices(cells)
                    if hdr:
                        header_map = hdr
                        continue
                total_rows += 1
                if len(candidates) >= cap:
                    continue
                if header_map is not None:
                    pi = header_map.get("phone", 0)
                    wi = header_map.get("password", 1)
                    li = header_map.get("label")
                    phone_raw = cells[pi] if pi < len(cells) else ""
                    pwd = cells[wi] if wi < len(cells) else ""
                    label = cells[li] if (li is not None and li < len(cells)) else ""
                    candidates.append((phone_raw, pwd, label, idx + 1))
                elif len(cells) >= 2:
                    candidates.append((cells[0], cells[1], cells[2] if len(cells) > 2 else "", idx + 1))
                else:
                    cand, _e = parse_account_line(cells[0], idx + 1)
                    candidates.append(cand if cand is not None else ("", "", "", idx + 1))
            break
    finally:
        try:
            wb.close()
        except Exception:
            pass
    truncated = max(0, total_rows - len(candidates))
    return _finalize_import(candidates, total_rows, truncated, "XLSX/Excel")


def decode_bytes(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16", errors="replace")
        except Exception:
            pass
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")


def parse_accounts_file(path: Path, orig_name: str = "", max_rows: Optional[int] = None) -> ImportResult:
    """يحلل أي ملف استيراد حسب الامتداد: TXT / CSV / TSV / JSON / DB / SQLITE / XLSX."""
    p = Path(path)
    ext = Path(orig_name or p.name).suffix.lower()
    if ext in (".db", ".sqlite", ".sqlite3"):
        return parse_accounts_sqlite_file(p, max_rows)
    if ext in (".xlsx", ".xlsm"):
        return parse_accounts_xlsx_file(p, max_rows)
    try:
        raw = p.read_bytes()
    except Exception as exc:
        raise ImportParseError(f"تعذر قراءة الملف: {safe_text(exc, 100)}") from exc
    if not raw:
        raise ImportParseError("الملف فاضي.")
    if raw[:16].startswith(b"SQLite format 3"):
        # ملف قاعدة بيانات حتى لو الامتداد مش .db
        return parse_accounts_sqlite_file(p, max_rows)
    text = decode_bytes(raw)
    if ext == ".json":
        try:
            return parse_accounts_json_text(text, max_rows)
        except ImportParseError:
            raise
        except Exception:
            res = parse_accounts_text(text, max_rows)
            return res
    if ext in (".csv", ".tsv"):
        return parse_accounts_csv_text(text, max_rows)
    return parse_accounts_text(text, max_rows)


def import_accounts_to_user(
    user_id: int,
    accounts: Sequence[ParsedAccount],
    source: str = "import",
    respect_limit: bool = True,
) -> Dict[str, int]:
    """إدخال/تحديث الحسابات في صفقة واحدة (سريع لآلاف الحسابات) مع تشفير كلمات المرور."""
    result: Dict[str, int] = {"created": 0, "updated": 0, "unchanged": 0, "overflow": 0, "total": len(accounts)}
    if not accounts:
        return result
    user = get_user(user_id) or {"telegram_id": int(user_id)}
    limit = max_accounts_for(user) if respect_limit else 0
    cipher = get_cipher()
    now = ts_str()
    created = 0
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT id, phone, password_enc, label FROM accounts WHERE user_id=?", (int(user_id),)
        ).fetchall()
        existing = {str(r["phone"]): r for r in rows}
        for pa in accounts:
            row = existing.get(pa.phone)
            if row is not None:
                changed = False
                if pa.password and cipher.decrypt(row["password_enc"]) != pa.password:
                    conn.execute(
                        "UPDATE accounts SET password_enc=?, token_enc='', token_expiry=NULL, refresh_enc='', "
                        "status='unchecked', last_error='', last_checked=NULL, updated_at=? WHERE id=?",
                        (cipher.encrypt(pa.password), now, int(row["id"])),
                    )
                    changed = True
                if pa.label and pa.label != (row["label"] or ""):
                    conn.execute(
                        "UPDATE accounts SET label=?, updated_at=? WHERE id=?",
                        (pa.label[:80], now, int(row["id"])),
                    )
                    changed = True
                result["updated" if changed else "unchanged"] += 1
                continue
            if limit > 0 and (len(existing) + created) >= limit:
                result["overflow"] += 1
                continue
            try:
                conn.execute(
                    "INSERT INTO accounts(user_id, phone, password_enc, label, status, source, created_at, updated_at) "
                    "VALUES(?,?,?,?,'unchecked',?,?,?)",
                    (
                        int(user_id), pa.phone, cipher.encrypt(pa.password), (pa.label or "")[:80],
                        str(source)[:30], now, now,
                    ),
                )
                created += 1
            except sqlite3.IntegrityError:
                result["unchanged"] += 1
    result["created"] = created
    log_event(
        user_id, "IMPORT",
        f"src={source} created={result['created']} updated={result['updated']} "
        f"unchanged={result['unchanged']} overflow={result['overflow']}",
    )
    return result


# ------------------------------ التصدير ------------------------------
EXPORT_CSV_HEADERS = [
    "phone", "label", "status", "status_label", "points", "points_to_expire", "points_expiry",
    "membership", "member_status", "egp", "last_checked", "last_success", "last_error",
    "checks_count", "success_count", "fail_count",
]


def account_export_row(acc: Dict[str, Any]) -> Dict[str, Any]:
    st = acc.get("status") or "unchecked"
    return {
        "phone": acc.get("phone") or "",
        "label": acc.get("label") or "",
        "status": st,
        "status_label": STATUS_LABELS.get(st, st),
        "points": acc.get("points"),
        "points_to_expire": acc.get("points_to_expire"),
        "points_expiry": acc.get("points_expiry") or "",
        "membership": acc.get("membership") or "",
        "member_status": acc.get("member_status") or "",
        "egp": acc.get("egp"),
        "last_checked": acc.get("last_checked") or "",
        "last_success": acc.get("last_success") or "",
        "last_error": acc.get("last_error") or "",
        "checks_count": int(acc.get("checks_count") or 0),
        "success_count": int(acc.get("success_count") or 0),
        "fail_count": int(acc.get("fail_count") or 0),
    }


def _safe_file_stem(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", str(text or "export"))[:60]


def write_export_file(user_id: int, kind: str = "all", fmt: str = "csv") -> Tuple[Path, int]:
    """تصدير حسابات المستخدم (بدون باسوردات/توكنات) إلى CSV (UTF-8 BOM) أو JSON."""
    kind = kind if kind in ("all", "points", "failed") else "all"
    fmt = fmt if fmt in ("csv", "json") else "csv"
    accounts = export_accounts(int(user_id), kind)
    rows = [account_export_row(a) for a in accounts]
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = now_cairo().strftime("%Y%m%d_%H%M%S")
    path = EXPORT_DIR / f"shokran_{kind}_u{int(user_id)}_{ts}.{fmt}"
    if fmt == "json":
        payload = {"exported_at": ts_str(), "kind": kind, "count": len(rows), "accounts": rows}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=EXPORT_CSV_HEADERS, extrasaction="ignore")
            writer.writeheader()
            for r in rows:
                writer.writerow(r)
    log_event(int(user_id), "EXPORT", f"kind={kind} fmt={fmt} count={len(rows)}")
    return path, len(rows)


def write_batch_export_file(batch_id: int) -> Tuple[Path, int]:
    """تصدير نتائج دفعة معينة CSV."""
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT bi.seq AS seq, a.phone AS phone, a.label AS label, bi.status AS item_status, "
            "a.status AS status, bi.points AS points, bi.egp AS egp, a.points_to_expire AS points_to_expire, "
            "a.points_expiry AS points_expiry, a.membership AS membership, a.last_error AS error, "
            "bi.processed_at AS processed_at "
            "FROM batch_items bi LEFT JOIN accounts a ON a.id = bi.account_id "
            "WHERE bi.batch_id=? ORDER BY bi.seq ASC",
            (int(batch_id),),
        ).fetchall()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = now_cairo().strftime("%Y%m%d_%H%M%S")
    path = EXPORT_DIR / f"shokran_batch_{int(batch_id)}_{ts}.csv"
    headers = [
        "seq", "phone", "label", "item_status", "status", "status_label", "points", "egp",
        "points_to_expire", "points_expiry", "membership", "error", "processed_at",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for r in rows:
            st = r["status"] if r["status"] is not None else ""
            writer.writerow([
                r["seq"], r["phone"] or "", r["label"] or "", r["item_status"] or "",
                st, STATUS_LABELS.get(st, st) if st else "",
                r["points"] if r["item_status"] == "ok" else "",
                r["egp"] if r["item_status"] == "ok" else "",
                r["points_to_expire"] if r["item_status"] == "ok" else "",
                r["points_expiry"] or "", r["membership"] or "",
                r["error"] or "", r["processed_at"] or "",
            ])
    return path, len(rows)


# ------------------------------ تنسيقات العرض ------------------------------
def status_label(status: Optional[str]) -> str:
    return STATUS_LABELS.get(status or "unchecked", status or "—")


def format_tiers_short(tiers: Any, limit: int = 4) -> str:
    if not isinstance(tiers, list) or not tiers:
        return "—"
    labels: List[str] = []
    seen = set()
    for t in tiers:
        if not isinstance(t, dict):
            continue
        lab = str(t.get("label") or "").strip()
        if lab and lab not in seen:
            seen.add(lab)
            labels.append(lab)
    if not labels:
        return "—"
    txt = " • ".join(e(l) for l in labels[:limit])
    if len(labels) > limit:
        txt += " …"
    return txt


def account_tiers(acc: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        tiers = json.loads(acc.get("tiers_json") or "[]")
        return [t for t in tiers if isinstance(t, dict)] if isinstance(tiers, list) else []
    except Exception:
        return []


def format_account_card(acc: Dict[str, Any], banner: str = "") -> str:
    phone = acc.get("phone") or ""
    title = acc.get("label") or "بدون اسم"
    lines: List[str] = []
    if banner:
        lines.append(banner)
        lines.append("")
    lines.append(f"📱 <b>{e(phone)}</b>  <i>({e(title)})</i>")
    lines.append(f"🔖 الحالة: {e(status_label(acc.get('status')))}")
    pts = acc.get("points")
    if pts is not None:
        lines.append(f"⭐ النقاط: <b>{fmt_num(pts)}</b> نقطة")
    else:
        lines.append("⭐ النقاط: —")
    exp_pts = acc.get("points_to_expire")
    exp_date = acc.get("points_expiry") or ""
    if exp_pts is not None and float(exp_pts or 0) > 0:
        tail = f" (تنتهي: {e(exp_date)})" if exp_date else ""
        lines.append(f"⌛ نقاط قرب الانتهاء: <b>{fmt_num(exp_pts)}</b>{tail}")
    elif exp_date:
        lines.append(f"📅 تاريخ الانتهاء: {e(exp_date)}")
    if acc.get("membership") or acc.get("member_status"):
        lines.append(
            f"🏅 العضوية: {e(acc.get('membership') or '—')} | الحالة: {e(acc.get('member_status') or '—')}"
        )
    if acc.get("egp") is not None:
        lines.append(f"💰 القيمة التقديرية: <b>{fmt_egp(acc.get('egp'))}</b> ج.م")
    tiers = account_tiers(acc)
    if tiers:
        lines.append(f"🎁 شرائح التحويل: {format_tiers_short(tiers)}")
    lines.append(f"🕒 آخر فحص: {e(human_dt(acc.get('last_checked')))}")
    if acc.get("last_error"):
        lines.append(f"⚠️ آخر خطأ: {e(str(acc.get('last_error'))[:300])}")
    lines.append(
        f"🔁 الفحوصات: {int(acc.get('checks_count') or 0)} "
        f"(نجاح {int(acc.get('success_count') or 0)} / فشل {int(acc.get('fail_count') or 0)})"
    )
    lines.append(f"🆔 كود الحساب: <code>{int(acc.get('id') or 0)}</code>")
    return "\n".join(lines)


def format_import_summary(imp: ImportResult, dbres: Dict[str, int]) -> str:
    lines = [
        "📥 <b>نتيجة الاستيراد</b>",
        f"📄 الصيغة: {e(imp.fmt or '—')}",
        f"🔢 إجمالي الصفوف: <b>{fmt_num(imp.total_rows)}</b>",
        f"✅ تمت إضافته: <b>{fmt_num(dbres.get('created', 0))}</b>",
        f"♻️ تم تحديثه: <b>{fmt_num(dbres.get('updated', 0))}</b>",
        f"➖ موجود من غير تغيير: <b>{fmt_num(dbres.get('unchanged', 0))}</b>",
        f"🎯 مكرر داخل الملف: <b>{fmt_num(imp.duplicates)}</b>",
        f"⛔ صفوف غير صالحة: <b>{fmt_num(imp.invalid)}</b>",
    ]
    if imp.truncated > 0:
        lines.append(f"✂️ صفوف زيادة عن الحد وتم تجاهلها: <b>{fmt_num(imp.truncated)}</b>")
    if dbres.get("overflow", 0) > 0:
        lines.append(f"🚧 تجاوز حد الحسابات المسموح: <b>{fmt_num(dbres['overflow'])}</b>")
    if imp.errors:
        lines.append("")
        lines.append("📝 <b>أمثلة أخطاء:</b>")
        for err in imp.errors[:6]:
            lines.append(f"• {e(err)}")
    return "\n".join(lines)

# ==============================================================================
#  11) محرك الدفعات: فحص تسلسلي آمن (واحد ورا التاني) مع تقدّم حي وتحكم كامل
# ==============================================================================
BATCH_SCOPE_LABELS: Dict[str, str] = {
    "unchecked": "حسابات لم تُفحص",
    "failed": "الحسابات الفاشلة",
    "with_points": "حسابات عليها نقاط",
    "all": "كل الحسابات",
    "custom": "حسابات محددة",
}

BATCH_STATUS_LABELS: Dict[str, str] = {
    "pending": "⏳ في الانتظار",
    "running": "⚡ جاري الفحص",
    "pausing": "⏸ جاري الإيقاف المؤقت",
    "paused": "⏸ متوقفة مؤقتاً",
    "cancelling": "🛑 جاري الإلغاء",
    "cancelled": "🛑 ملغية",
    "done": "✅ مكتملة",
    "error": "⚠️ خطأ",
}

ACTIVE_BATCH_STATUSES = ("pending", "running", "pausing", "cancelling")
FINAL_BATCH_STATUSES = ("done", "cancelled", "error")

_SHUTTING_DOWN = False


def get_batch(batch_id: int) -> Optional[Dict[str, Any]]:
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT * FROM batches WHERE id=?", (int(batch_id),)).fetchone()
        return dict(row) if row else None
    except Exception:
        return None


def get_batch_status(batch_id: int) -> str:
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT status FROM batches WHERE id=?", (int(batch_id),)).fetchone()
        return str(row["status"]) if row else ""
    except Exception:
        return ""


def set_batch_message(batch_id: int, chat_id: int, message_id: int) -> None:
    with db_conn() as conn:
        conn.execute(
            "UPDATE batches SET chat_id=?, message_id=? WHERE id=?",
            (int(chat_id), int(message_id), int(batch_id)),
        )


def _scope_where(scope: str) -> Tuple[str, List[Any]]:
    if scope == "unchecked":
        return "status='unchecked'", []
    if scope == "failed":
        return "status NOT IN ('ok','no_loyalty','unchecked')", []
    if scope == "with_points":
        return "points IS NOT NULL AND points > 0", []
    return "1=1", []


def count_batch_scope(user_id: int, scope: str) -> int:
    clause, extra = _scope_where(scope)
    with db_conn() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) FROM accounts WHERE user_id=? AND {clause}",
            [int(user_id)] + extra,
        ).fetchone()
    return int(row[0] or 0) if row else 0


def _select_scope_ids(user_id: int, scope: str, limit: int) -> List[int]:
    clause, extra = _scope_where(scope)
    with db_conn() as conn:
        rows = conn.execute(
            f"SELECT id FROM accounts WHERE user_id=? AND {clause} ORDER BY id ASC LIMIT ?",
            [int(user_id)] + extra + [int(limit)],
        ).fetchall()
    return [int(r["id"]) for r in rows]


def consume_daily_checks(user: Dict[str, Any], count: int) -> int:
    """يستهلك عدد فحوصات من الحد اليومي (لو موجود) ويرجّع الكمية المسموح بيها فعلاً."""
    want = max(0, int(count))
    limit = daily_limit_for(user)
    if limit <= 0:
        return want
    tid = int(user["telegram_id"])
    today = now_cairo().strftime("%Y-%m-%d")
    with db_conn() as conn:
        row = conn.execute("SELECT daily_date, daily_checks FROM users WHERE telegram_id=?", (tid,)).fetchone()
        used = int(row["daily_checks"] or 0) if (row and row["daily_date"] == today) else 0
        allow = min(want, max(0, limit - used))
        if allow > 0:
            conn.execute(
                "UPDATE users SET daily_date=?, daily_checks=? WHERE telegram_id=?",
                (today, used + allow, tid),
            )
        return allow


def create_batch(
    user_id: int,
    scope: str,
    *,
    title: str = "",
    auto: bool = False,
    account_ids: Optional[Sequence[int]] = None,
    enforce_daily: bool = True,
    delay_ms: Optional[int] = None,
    retries: Optional[int] = None,
    retry_base_ms: Optional[int] = None,
    chat_id: Optional[int] = None,
    message_id: Optional[int] = None,
) -> Tuple[Optional[int], str]:
    """إنشاء دفعة جديدة. يرجّع (batch_id, '') أو (None, رسالة الخطأ)."""
    user = get_user(int(user_id))
    if not auto:
        if not user:
            return None, "❌ المستخدم غير موجود."
        allowed, reason = check_access(user)
        if not allowed:
            return None, reason
    max_batch = max(1, get_int_setting("max_batch_size", 5000))
    if account_ids is not None:
        scope = "custom"
        seen_ids: List[int] = []
        idset = set()
        for x in account_ids:
            xi = int(x)
            if xi not in idset:
                idset.add(xi)
                seen_ids.append(xi)
        if not seen_ids:
            return None, "مفيش حسابات محددة."
        # نتأكد إن الحسابات تخص المستخدم
        with db_conn() as conn:
            marks = ",".join("?" for _ in seen_ids)
            owned = {
                int(r["id"])
                for r in conn.execute(
                    f"SELECT id FROM accounts WHERE user_id=? AND id IN ({marks})",
                    [int(user_id)] + seen_ids,
                ).fetchall()
            }
        ids = [i for i in seen_ids if i in owned][:max_batch]
        if not ids:
            return None, "مفيش حسابات صالحة للفحص."
    else:
        if scope not in ("unchecked", "failed", "with_points", "all"):
            return None, "❌ نوع الدفعة غير معروف."
        ids = _select_scope_ids(int(user_id), scope, max_batch)
        if not ids:
            if scope == "unchecked":
                return None, "✅ مفيش حسابات لم تُفحص حالياً. كل حساباتك تم فحصها."
            if scope == "failed":
                return None, "✅ مفيش حسابات فاشلة حالياً."
            if scope == "with_points":
                return None, "ℹ️ مفيش حسابات عليها نقاط حالياً."
            return None, "📭 مفيش حسابات. ضيف حساب أو استورد ملف حسابات الأول."
    if not auto and enforce_daily and user is not None:
        limit = daily_limit_for(user)
        if limit > 0:
            take = consume_daily_checks(user, len(ids))
            if take <= 0:
                return None, f"⏳ وصلت للحد اليومي للفحص ({limit} حساب/اليوم). جرّب بكرة أو فعّل الاشتراك."
            ids = ids[:take]
    if not ids:
        return None, "مفيش حسابات للفحص."
    now = ts_str()
    delay_val = int(delay_ms) if delay_ms is not None else get_int_setting("check_delay_ms", 800)
    retries_val = int(retries) if retries is not None else get_int_setting("check_retries", 2)
    retry_base_val = (
        int(retry_base_ms) if retry_base_ms is not None else get_int_setting("batch_retry_delay_ms", 3000)
    )
    options = {
        "retry_base_ms": retry_base_val,
        "auto_pause_after": get_int_setting("auto_pause_after_failures", 15),
        "auto": bool(auto),
    }
    title_final = (title or f"فحص {BATCH_SCOPE_LABELS.get(scope, scope)}")[:80]
    with db_conn() as conn:
        cur = conn.execute(
            "INSERT INTO batches(user_id, title, status, total, delay_ms, retries, scope, options_json, "
            "chat_id, message_id, created_at, paused_reason, error) "
            "VALUES(?,?, 'pending', ?,?,?,?,?,?,?,?, '', '')",
            (
                int(user_id), title_final, len(ids), delay_val, retries_val, scope,
                json.dumps(options, ensure_ascii=False), chat_id, message_id, now,
            ),
        )
        bid = int(cur.lastrowid)
        conn.executemany(
            "INSERT INTO batch_items(batch_id, account_id, seq, status) VALUES(?,?,?, 'pending')",
            [(bid, int(aid), i + 1) for i, aid in enumerate(ids)],
        )
    log_event(user_id, "BATCH_CREATE", f"batch={bid} scope={scope} total={len(ids)} auto={int(auto)}")
    return bid, ""


def get_next_pending_item(batch_id: int) -> Optional[Dict[str, Any]]:
    with db_conn() as conn:
        row = conn.execute(
            "SELECT * FROM batch_items WHERE batch_id=? AND status='pending' ORDER BY seq ASC LIMIT 1",
            (int(batch_id),),
        ).fetchone()
    return dict(row) if row else None


def batch_apply_item(batch_id: int, item_id: int, account: Dict[str, Any], res: Dict[str, Any]) -> None:
    """تسجيل نتيجة عنصر واحد في الدفعة + تحديث عدادات الدفعة."""
    ok = bool(res.get("ok"))
    item_status = "ok" if ok else "failed"
    pts = float(res.get("points") or 0) if ok else 0.0
    egp = float(res.get("egp") or 0) if ok else 0.0
    msg = "" if ok else safe_text(res.get("message") or status_label(res.get("status")), 300)
    attempts = int(res.get("attempts") or 1)
    now = ts_str()
    phone = str(account.get("phone") or "")
    with db_conn() as conn:
        conn.execute(
            "UPDATE batch_items SET status=?, points=?, egp=?, error=?, attempts=?, processed_at=? "
            "WHERE id=? AND status='pending'",
            (item_status, pts if ok else None, egp if ok else None, msg, attempts, now, int(item_id)),
        )
        conn.execute(
            "UPDATE batches SET processed=processed+1, success=success+?, failed=failed+?, "
            "total_points=total_points+?, total_egp=total_egp+?, current_phone=?, last_update_ts=? WHERE id=?",
            (1 if ok else 0, 0 if ok else 1, pts, egp, phone, time.time(), int(batch_id)),
        )


def finalize_batch_cancelled(batch_id: int) -> int:
    """إلغاء نهائي: كل العناصر المتبقية تتحول skipped والدفعة cancelled."""
    now = ts_str()
    with db_conn() as conn:
        n = int(
            conn.execute(
                "SELECT COUNT(*) FROM batch_items WHERE batch_id=? AND status='pending'", (int(batch_id),)
            ).fetchone()[0]
        )
        conn.execute(
            "UPDATE batch_items SET status='skipped', error='تم إلغاء الدفعة', processed_at=? "
            "WHERE batch_id=? AND status='pending'",
            (now, int(batch_id)),
        )
        conn.execute(
            "UPDATE batches SET skipped=skipped+?, processed=processed+?, status='cancelled', "
            "finished_at=?, current_phone='', paused_at=NULL WHERE id=?",
            (n, n, now, int(batch_id)),
        )
    return n


def request_pause(batch_id: int) -> Tuple[bool, str]:
    batch = get_batch(batch_id)
    if not batch:
        return False, "الدفعة غير موجودة."
    st = batch["status"]
    now = ts_str()
    if st == "pending":
        with db_conn() as conn:
            cur = conn.execute(
                "UPDATE batches SET status='paused', paused_at=?, paused_reason=? WHERE id=? AND status='pending'",
                (now, "إيقاف مؤقت بواسطة المستخدم", int(batch_id)),
            )
            changed = int(cur.rowcount or 0) > 0
        if changed:
            return True, "⏸ تم الإيقاف المؤقت."
        batch = get_batch(batch_id) or batch
        st = batch["status"]
    if st == "running":
        with db_conn() as conn:
            cur = conn.execute(
                "UPDATE batches SET status='pausing', paused_reason=? WHERE id=? AND status='running'",
                ("إيقاف مؤقت بواسطة المستخدم", int(batch_id)),
            )
            changed = int(cur.rowcount or 0) > 0
        if changed:
            return True, "⏸ جاري الإيقاف المؤقت بعد انتهاء الحساب الحالي..."
        return False, "الدفعة غيرت حالتها، جرّب تاني."
    if st == "pausing":
        return True, "⏸ جاري الإيقاف المؤقت بالفعل..."
    if st == "paused":
        return False, "الدفعة متوقفة مؤقتاً بالفعل."
    return False, "الدفعة منتهية بالفعل."


def request_resume(batch_id: int) -> Tuple[bool, str]:
    batch = get_batch(batch_id)
    if not batch:
        return False, "الدفعة غير موجودة."
    if batch["status"] != "paused":
        return False, "الدفعة مش متوقفة مؤقتاً."
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE batches SET status='pending', paused_at=NULL, paused_reason='', error='' "
            "WHERE id=? AND status='paused'",
            (int(batch_id),),
        )
        changed = int(cur.rowcount or 0) > 0
    if changed:
        log_event(batch["user_id"], "BATCH_RESUME", f"batch={batch_id}")
        return True, "▶️ جاري الاستكمال..."
    return False, "تعذر الاستكمال، جرّب تاني."


def request_cancel(batch_id: int) -> Tuple[bool, str]:
    batch = get_batch(batch_id)
    if not batch:
        return False, "الدفعة غير موجودة."
    st = batch["status"]
    if st in ("pending", "paused"):
        # لو pending وطابور التنفيذ بيشتغل عليه في نفس اللحظة، بنحوّلها cancelling أولاً بأمان
        with db_conn() as conn:
            cur = conn.execute(
                "UPDATE batches SET status='cancelling' WHERE id=? AND status IN ('pending','paused')",
                (int(batch_id),),
            )
            changed = int(cur.rowcount or 0) > 0
        if not changed:
            return request_cancel(batch_id)
        # لو فيه task شغال عليها، هيلتقط cancelling؛ لو مفيش، نكمّل إلغاء فوري
        n = finalize_batch_cancelled(batch_id)
        log_event(batch["user_id"], "BATCH_CANCEL", f"batch={batch_id} skipped={n}")
        return True, "🛑 تم إلغاء الدفعة."
    if st in ("running", "pausing"):
        with db_conn() as conn:
            cur = conn.execute(
                "UPDATE batches SET status='cancelling' WHERE id=? AND status IN ('running','pausing')",
                (int(batch_id),),
            )
            changed = int(cur.rowcount or 0) > 0
        if changed:
            log_event(batch["user_id"], "BATCH_CANCEL_REQ", f"batch={batch_id}")
            return True, "🛑 جاري الإلغاء بعد انتهاء الحساب الحالي..."
        return request_cancel(batch_id)
    if st == "cancelling":
        return True, "🛑 جاري الإلغاء بالفعل..."
    return False, "الدفعة منتهية بالفعل."


def pause_all_batches() -> int:
    now = ts_str()
    count = 0
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE batches SET status='paused', paused_at=?, paused_reason=? WHERE status='pending'",
            (now, "إيقاف عام من الإدارة"),
        )
        count += max(0, int(cur.rowcount or 0))
        cur = conn.execute(
            "UPDATE batches SET status='pausing', "
            "paused_reason=CASE WHEN paused_reason IS NULL OR paused_reason='' THEN ? ELSE paused_reason END "
            "WHERE status='running'",
            ("إيقاف عام من الإدارة",),
        )
        count += max(0, int(cur.rowcount or 0))
    if count:
        log_event(None, "BATCH_PAUSE_ALL", f"count={count}")
    return count


def resume_all_batches() -> int:
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE batches SET status='pending', paused_at=NULL, paused_reason='' WHERE status='paused' AND paused_reason LIKE '%إدارة%'"
        )
        n = max(0, int(cur.rowcount or 0))
        if n == 0:
            cur = conn.execute(
                "UPDATE batches SET status='pending', paused_at=NULL, paused_reason='' WHERE status='paused'"
            )
            n = max(0, int(cur.rowcount or 0))
    if n:
        log_event(None, "BATCH_RESUME_ALL", f"count={n}")
    return n


def cancel_all_batches() -> int:
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT id FROM batches WHERE status IN ('pending','running','pausing','paused')"
        ).fetchall()
    count = 0
    for r in rows:
        ok, _msg = request_cancel(int(r["id"]))
        if ok:
            count += 1
    if count:
        log_event(None, "BATCH_CANCEL_ALL", f"count={count}")
    return count


def list_batches(user_id: Optional[int], page: int = 0, per_page: int = 5) -> Tuple[List[Dict[str, Any]], int]:
    page = max(0, int(page or 0))
    where = ""
    params: List[Any] = []
    if user_id is not None:
        where = "WHERE user_id=?"
        params = [int(user_id)]
    with db_conn() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM batches {where}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM batches {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [per_page, page * per_page],
        ).fetchall()
    return [dict(r) for r in rows], total


def count_active_batches() -> int:
    with db_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM batches WHERE status IN ('pending','running','pausing','cancelling')"
        ).fetchone()
    return int(row[0] or 0) if row else 0


def batch_owner_id(batch: Dict[str, Any]) -> int:
    return int(batch.get("user_id") or 0)


# ------------------------------ عرض الدفعة ------------------------------
def format_batch_progress(batch: Dict[str, Any]) -> str:
    bid = int(batch["id"])
    total = int(batch.get("total") or 0)
    processed = int(batch.get("processed") or 0)
    success = int(batch.get("success") or 0)
    failed = int(batch.get("failed") or 0)
    skipped = int(batch.get("skipped") or 0)
    st = str(batch.get("status") or "pending")
    if st == "done":
        percent = 100.0
    elif total > 0:
        percent = min(100.0, 100.0 * processed / total)
    else:
        percent = 0.0
    started = parse_ts(batch.get("started_at"))
    finished = parse_ts(batch.get("finished_at"))
    elapsed = 0.0
    if started:
        end = finished or now_cairo()
        elapsed = max(0.0, (end - started).total_seconds())
    avg = (elapsed / processed) if (processed > 0 and elapsed > 0) else 0.0
    remaining = max(0, total - processed)
    eta = avg * remaining if avg > 0 else 0.0

    title = batch.get("title") or "فحص حسابات"
    lines: List[str] = [
        f"📦 <b>دفعة #{bid}</b> — {BATCH_STATUS_LABELS.get(st, st)}",
        f"📌 {e(title)}",
        f"{progress_bar(percent)} <b>{percent:.0f}%</b>  ({fmt_num(processed)}/{fmt_num(total)})",
        f"✅ ناجح: <b>{fmt_num(success)}</b> | ❌ فاشل: <b>{fmt_num(failed)}</b>"
        + (f" | ⏭ متخطى: <b>{fmt_num(skipped)}</b>" if skipped else ""),
    ]
    if st in ("running", "pausing") and batch.get("current_phone"):
        lines.append(f"📱 الحالي: <code>{e(mask_phone(str(batch['current_phone'])))}</code>")
    lines.append(
        f"⭐ النقاط: <b>{fmt_num(batch.get('total_points') or 0)}</b> | "
        f"💰 <b>{fmt_egp(batch.get('total_egp') or 0)}</b> ج.م"
    )
    timing: List[str] = []
    if started:
        timing.append(f"بدأت: {e(human_dt(batch.get('started_at')))}")
    if elapsed > 0:
        timing.append(f"مضى: {e(human_duration(elapsed))}")
    if st == "running" and remaining > 0 and eta > 0:
        timing.append(f"متبقي تقريباً: {e(human_duration(eta))}")
    if finished:
        timing.append(f"انتهت: {e(human_dt(batch.get('finished_at')))}")
    if timing:
        lines.append("⏱ " + " | ".join(timing))
    if st == "paused" and batch.get("paused_reason"):
        lines.append(f"⏸ السبب: {e(str(batch.get('paused_reason'))[:200])}")
    if st == "error" and batch.get("error"):
        lines.append(f"⚠️ الخطأ: {e(str(batch.get('error'))[:300])}")
    if st == "pending":
        limit = get_int_setting("max_active_batches", 2)
        lines.append(f"ℹ️ في انتظار دورها في التنفيذ (أقصى {limit} دفعات شغالة معاً).")
    return "\n".join(lines)


def batch_summary_text(batch: Dict[str, Any]) -> str:
    text = format_batch_progress(batch)
    bid = int(batch["id"])
    try:
        with db_conn() as conn:
            top = conn.execute(
                "SELECT a.phone AS phone, a.label AS label, bi.points AS points, bi.egp AS egp "
                "FROM batch_items bi JOIN accounts a ON a.id=bi.account_id "
                "WHERE bi.batch_id=? AND bi.status='ok' AND bi.points IS NOT NULL AND bi.points > 0 "
                "ORDER BY bi.points DESC LIMIT 5",
                (bid,),
            ).fetchall()
            fails = conn.execute(
                "SELECT a.status AS status, COUNT(*) AS c FROM batch_items bi "
                "JOIN accounts a ON a.id=bi.account_id "
                "WHERE bi.batch_id=? AND bi.status='failed' GROUP BY a.status ORDER BY c DESC LIMIT 6",
                (bid,),
            ).fetchall()
    except Exception:
        top, fails = [], []
    if top:
        text += "\n\n🏆 <b>أعلى الحسابات نقاطاً في الدفعة:</b>"
        for i, r in enumerate(top, 1):
            label = f" — {e(r['label'])}" if r["label"] else ""
            text += (
                f"\n{i}. <code>{e(r['phone'])}</code>{label}: <b>{fmt_num(r['points'])}</b> نقطة"
                f" (~{fmt_egp(r['egp'])} ج.م)"
            )
    if fails:
        text += "\n\n⚠️ <b>أسباب الفشل:</b>"
        for r in fails:
            text += f"\n• {e(status_label(r['status']))}: {fmt_num(r['c'])}"
    return text


def batch_keyboard(batch: Dict[str, Any]) -> InlineKeyboardMarkup:
    bid = int(batch["id"])
    st = str(batch.get("status") or "pending")
    rows: List[List[InlineKeyboardButton]] = []
    if st == "pending":
        rows.append([
            InlineKeyboardButton("⏸ إيقاف مؤقت", callback_data=f"b:pause:{bid}"),
            InlineKeyboardButton("❌ إلغاء", callback_data=f"b:cancel:{bid}"),
        ])
        rows.append([InlineKeyboardButton("🔄 تحديث", callback_data=f"b:refresh:{bid}")])
    elif st == "running":
        rows.append([
            InlineKeyboardButton("⏸ إيقاف مؤقت", callback_data=f"b:pause:{bid}"),
            InlineKeyboardButton("❌ إلغاء", callback_data=f"b:cancel:{bid}"),
        ])
        rows.append([InlineKeyboardButton("🔄 تحديث", callback_data=f"b:refresh:{bid}")])
    elif st == "pausing":
        rows.append([InlineKeyboardButton("❌ إلغاء", callback_data=f"b:cancel:{bid}")])
        rows.append([InlineKeyboardButton("🔄 تحديث", callback_data=f"b:refresh:{bid}")])
    elif st == "cancelling":
        rows.append([InlineKeyboardButton("🔄 تحديث", callback_data=f"b:refresh:{bid}")])
    elif st == "paused":
        rows.append([
            InlineKeyboardButton("▶️ استكمال", callback_data=f"b:resume:{bid}"),
            InlineKeyboardButton("❌ إلغاء", callback_data=f"b:cancel:{bid}"),
        ])
        rows.append([InlineKeyboardButton("🔄 تحديث", callback_data=f"b:refresh:{bid}")])
    else:
        rows.append([
            InlineKeyboardButton("📊 النتائج والتفاصيل", callback_data=f"b:view:{bid}"),
            InlineKeyboardButton("📤 تصدير CSV", callback_data=f"b:csv:{bid}"),
        ])
        rows.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def batch_screen(batch: Dict[str, Any]) -> Tuple[str, InlineKeyboardMarkup]:
    if batch.get("status") in FINAL_BATCH_STATUSES:
        text = batch_summary_text(batch)
    else:
        text = format_batch_progress(batch)
    return text, batch_keyboard(batch)


async def edit_batch_card(bot: Any, batch_id: int) -> None:
    """تحديث رسالة تقدّم الدفعة (لو محفوظ مكانها)."""
    if bot is None:
        return
    batch = get_batch(batch_id)
    if not batch or not batch.get("chat_id") or not batch.get("message_id"):
        return
    text, markup = batch_screen(batch)
    try:
        await bot.edit_message_text(
            text=text[:TELEGRAM_MSG_LIMIT],
            chat_id=int(batch["chat_id"]),
            message_id=int(batch["message_id"]),
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
            link_preview_options=_LINK_PREVIEW_OFF,
        )
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            logger.warning("[BATCH] edit failed id=%s: %s", batch_id, safe_text(exc, 160))
    except RetryAfter as exc:
        ra = getattr(exc, "retry_after", 1)
        try:
            ra_sec = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
        except Exception:
            ra_sec = 1.0
        logger.warning("[BATCH] edit flood id=%s retry=%.1fs", batch_id, ra_sec)
    except Exception as exc:
        logger.warning("[BATCH] edit error id=%s: %s", batch_id, safe_text(exc, 160))


async def notify_batch(
    bot: Any,
    batch: Optional[Dict[str, Any]],
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    if bot is None or not batch:
        return
    chat_id = batch.get("chat_id")
    if not chat_id:
        return
    try:
        await bot.send_message(
            chat_id=int(chat_id),
            text=text[:TELEGRAM_MSG_LIMIT],
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup,
            link_preview_options=_LINK_PREVIEW_OFF,
        )
    except Exception as exc:
        logger.warning("[BATCH] notify failed batch=%s: %s", batch.get("id"), safe_text(exc, 160))


async def interruptible_sleep(batch_id: int, seconds: float) -> bool:
    """نوم قابل للمقاطعة: يرجّع True لو حالة الدفعة اتغيرت عن running."""
    end = time.monotonic() + max(0.0, seconds)
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return False
        await asyncio.sleep(min(0.35, left))
        if get_batch_status(batch_id) != "running":
            return True


async def _process_batch_loop(bot: Any, bid: int) -> None:
    batch = get_batch(bid)
    if not batch:
        return
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE batches SET status='running', started_at=COALESCE(started_at, ?), current_phone='', error='' "
            "WHERE id=? AND status='pending'",
            (ts_str(), bid),
        )
        updated = int(cur.rowcount or 0)
    if updated == 0:
        return
    batch = get_batch(bid)
    if not batch:
        return
    if bot is not None:
        await edit_batch_card(bot, bid)
    delay_ms = int(batch["delay_ms"]) if batch.get("delay_ms") is not None else get_int_setting("check_delay_ms", 800)
    retries = int(batch["retries"]) if batch.get("retries") is not None else get_int_setting("check_retries", 2)
    try:
        opts = json.loads(batch.get("options_json") or "{}")
        if not isinstance(opts, dict):
            opts = {}
    except Exception:
        opts = {}
    retry_base_ms = int(opts.get("retry_base_ms") or get_int_setting("batch_retry_delay_ms", 3000))
    pause_after = int(opts.get("auto_pause_after") or get_int_setting("auto_pause_after_failures", 15))
    consecutive_transient = 0
    last_edit = time.monotonic() - 10.0

    try:
        while True:
            fresh = get_batch(bid)
            if not fresh:
                return
            st = str(fresh.get("status") or "")
            if st == "running":
                pass
            elif st == "pausing":
                with db_conn() as conn:
                    conn.execute(
                        "UPDATE batches SET status='paused', paused_at=?, "
                        "paused_reason=CASE WHEN paused_reason IS NULL OR paused_reason='' THEN ? ELSE paused_reason END, "
                        "current_phone='' WHERE id=? AND status='pausing'",
                        (ts_str(), "إيقاف مؤقت بواسطة المستخدم", bid),
                    )
                if bot is not None:
                    await edit_batch_card(bot, bid)
                return
            elif st == "cancelling":
                n_skip = finalize_batch_cancelled(bid)
                log_event(fresh.get("user_id"), "BATCH_CANCELLED", f"batch={bid} skipped={n_skip}")
                if bot is not None:
                    await edit_batch_card(bot, bid)
                    done_b = get_batch(bid)
                    await notify_batch(
                        bot, done_b, f"🛑 <b>تم إلغاء الدفعة #{bid}</b>\nتم تخطي {fmt_num(n_skip)} حساب متبقي.",
                        reply_markup=batch_keyboard(done_b) if done_b else None,
                    )
                return
            else:
                return

            item = get_next_pending_item(bid)
            if item is None:
                break
            item_id = int(item["id"])
            acc = get_account(int(item["account_id"]))
            if acc is None:
                with db_conn() as conn:
                    conn.execute(
                        "UPDATE batch_items SET status='skipped', error='الحساب غير موجود', processed_at=? "
                        "WHERE id=? AND status='pending'",
                        (ts_str(), item_id),
                    )
                    conn.execute(
                        "UPDATE batches SET processed=processed+1, skipped=skipped+1 WHERE id=?", (bid,)
                    )
                continue
            phone = str(acc.get("phone") or "")
            with db_conn() as conn:
                conn.execute(
                    "UPDATE batches SET current_phone=?, last_update_ts=? WHERE id=?",
                    (phone, time.time(), bid),
                )
            if bot is not None and (time.monotonic() - last_edit) >= 3.2:
                await edit_batch_card(bot, bid)
                last_edit = time.monotonic()
            res = await check_account_with_retries(acc, retries=retries, retry_base_ms=retry_base_ms)
            save_check_result(int(acc["id"]), res)
            batch_apply_item(bid, item_id, acc, res)
            st_code = str(res.get("status") or "")
            if res.get("ok"):
                consecutive_transient = 0
            elif st_code in TRANSIENT_STATUSES:
                consecutive_transient += 1
            else:
                consecutive_transient = 0
            if bot is not None and (time.monotonic() - last_edit) >= 3.2:
                await edit_batch_card(bot, bid)
                last_edit = time.monotonic()
            if pause_after > 0 and consecutive_transient >= pause_after:
                reason = f"إيقاف تلقائي بعد {consecutive_transient} أخطاء مؤقتة متتالية"
                with db_conn() as conn:
                    conn.execute(
                        "UPDATE batches SET status='paused', paused_at=?, paused_reason=?, current_phone='' "
                        "WHERE id=? AND status='running'",
                        (ts_str(), reason, bid),
                    )
                if bot is not None:
                    await edit_batch_card(bot, bid)
                    paused_b = get_batch(bid)
                    await notify_batch(
                        bot, paused_b,
                        f"⏸ <b>الدفعة #{bid} اتوقفت تلقائياً</b>\nالسبب: {e(reason)}.\n"
                        "راجع الاتصال/البروكسي ثم اضغط ▶️ استكمال.",
                        reply_markup=batch_keyboard(paused_b) if paused_b else None,
                    )
                return
            if delay_ms > 0:
                delay_s = delay_ms / 1000.0 + random.uniform(0.0, min(0.25, delay_ms / 4000.0 + 0.03))
                changed = await interruptible_sleep(bid, delay_s)
                if changed:
                    continue

        # خلصت كل العناصر
        with db_conn() as conn:
            conn.execute(
                "UPDATE batches SET status='done', finished_at=?, current_phone='', error='' "
                "WHERE id=? AND status='running'",
                (ts_str(), bid),
            )
        done_b = get_batch(bid)
        log_event(done_b.get("user_id") if done_b else None, "BATCH_DONE", f"batch={bid}")
        if bot is not None and done_b is not None:
            await edit_batch_card(bot, bid)
            await notify_batch(
                bot, done_b,
                f"🔔 <b>الدفعة #{bid} خلصت!</b>\n\n" + batch_summary_text(done_b),
                reply_markup=batch_keyboard(done_b),
            )
    except asyncio.CancelledError:
        st = get_batch_status(bid)
        if st == "cancelling":
            finalize_batch_cancelled(bid)
        elif st in ("running", "pausing"):
            # إيقاف البوت: نسيبها pending عشان تكمل تلقائياً بعد التشغيل
            with db_conn() as conn:
                conn.execute(
                    "UPDATE batches SET status='pending', current_phone='' WHERE id=? AND status IN ('running','pausing')",
                    (bid,),
                )
        raise
    except Exception as exc:
        logger.exception("[BATCH] failed bid=%s", bid)
        with db_conn() as conn:
            conn.execute(
                "UPDATE batches SET status='error', error=?, finished_at=?, current_phone='' WHERE id=?",
                (safe_text(f"{type(exc).__name__}: {exc}", 300), ts_str(), bid),
            )
        if bot is not None:
            try:
                await edit_batch_card(bot, bid)
                err_b = get_batch(bid)
                await notify_batch(
                    bot, err_b,
                    f"⚠️ <b>حصل خطأ غير متوقع في الدفعة #{bid}</b>\n{e(safe_text(exc, 200))}",
                    reply_markup=batch_keyboard(err_b) if err_b else None,
                )
            except Exception:
                pass


class BatchManager:
    """يدير مهام الدفعات المتزامنة حسب حد max_active_batches."""

    def __init__(self) -> None:
        self.bot: Any = None
        self.tasks: Dict[int, asyncio.Task] = {}
        self._lock: Optional[asyncio.Lock] = None

    def set_bot(self, bot: Any) -> None:
        self.bot = bot

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _prune(self) -> None:
        for bid in [b for b, t in self.tasks.items() if t.done()]:
            self.tasks.pop(bid, None)

    def active_task_count(self) -> int:
        self._prune()
        return len(self.tasks)

    async def schedule(self) -> None:
        """يبدأ أقدم الدفعات في الانتظار لحد ما نوصل للحد الأقصى المسموح."""
        if _SHUTTING_DOWN:
            return
        lock = self._get_lock()
        async with lock:
            self._prune()
            if _SHUTTING_DOWN:
                return
            max_active = max(1, get_int_setting("max_active_batches", 2))
            slots = max_active - len(self.tasks)
            if slots <= 0:
                return
            try:
                with db_conn() as conn:
                    rows = conn.execute(
                        "SELECT id FROM batches WHERE status='pending' ORDER BY id ASC LIMIT ?",
                        (int(slots),),
                    ).fetchall()
            except Exception:
                logger.exception("[BATCH] schedule query failed")
                return
            for r in rows:
                bid = int(r["id"])
                if bid in self.tasks:
                    continue
                task = asyncio.create_task(self._run_wrapper(bid))
                self.tasks[bid] = task

    async def _run_wrapper(self, bid: int) -> None:
        try:
            await _process_batch_loop(self.bot, bid)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("[BATCH] wrapper error bid=%s", bid)
        finally:
            self.tasks.pop(bid, None)
            if not _SHUTTING_DOWN:
                try:
                    asyncio.get_running_loop().create_task(self.schedule())
                except Exception:
                    pass

    async def resume_pending_after_restart(self) -> None:
        """بعد تشغيل البوت: يظبط حالات الدفعات اللي اتقطعت ويكمّل المناسب."""
        auto_resume = get_bool_setting("auto_resume_batches", True)
        try:
            with db_conn() as conn:
                rows = conn.execute(
                    "SELECT id FROM batches WHERE status IN ('running','pausing','cancelling')"
                ).fetchall()
        except Exception:
            rows = []
        for r in rows:
            bid = int(r["id"])
            st = get_batch_status(bid)
            if st == "cancelling":
                finalize_batch_cancelled(bid)
                if self.bot is not None:
                    await edit_batch_card(self.bot, bid)
        now = ts_str()
        with db_conn() as conn:
            if auto_resume:
                conn.execute("UPDATE batches SET status='pending' WHERE status IN ('running','pausing')")
            else:
                conn.execute(
                    "UPDATE batches SET status='paused', paused_at=COALESCE(paused_at, ?), "
                    "paused_reason=CASE WHEN paused_reason IS NULL OR paused_reason='' THEN ? ELSE paused_reason END, "
                    "current_phone='' WHERE status IN ('running','pausing')",
                    (now, "البوت اتعاد تشغيله"),
                )
                conn.execute(
                    "UPDATE batches SET status='paused', paused_at=COALESCE(paused_at, ?), "
                    "paused_reason=CASE WHEN paused_reason IS NULL OR paused_reason='' THEN ? ELSE paused_reason END, "
                    "current_phone='' WHERE status='pending' AND started_at IS NOT NULL",
                    (now, "البوت اتعاد تشغيله"),
                )
        await self.schedule()

    async def shutdown(self) -> None:
        """إيقاف آمن: إلغاء المهام مع إرجاع الدفعات الشغالة إلى pending لتكمل بعد التشغيل."""
        tasks = list(self.tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()


BATCH_MANAGER = BatchManager()

# ==============================================================================
#  12) أدوات واجهة تيليجرام + حالات المحادثة + الأوامر
# ==============================================================================
USER_STATE: Dict[int, Dict[str, Any]] = {}
STATE_TTL_SECONDS = 1800


def set_state(tid: int, **data: Any) -> None:
    data["_ts"] = time.time()
    USER_STATE[int(tid)] = data


def get_state(tid: int) -> Optional[Dict[str, Any]]:
    st = USER_STATE.get(int(tid))
    if not st:
        return None
    if time.time() - float(st.get("_ts", 0)) > STATE_TTL_SECONDS:
        USER_STATE.pop(int(tid), None)
        return None
    return st


def clear_state(tid: int) -> None:
    USER_STATE.pop(int(tid), None)


def _int_or(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return default


def split_text(text: str, limit: int = TELEGRAM_MSG_LIMIT) -> List[str]:
    text = str(text or "")
    if len(text) <= limit:
        return [text]
    chunks: List[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = line
        else:
            current = (current + "\n" + line) if current else line
    if current:
        chunks.append(current)
    return chunks or [""]


async def safe_answer(q: Any, text: Optional[str] = None, show_alert: bool = False) -> None:
    if q is None:
        return
    try:
        await q.answer(text=(str(text)[:195] if text else None), show_alert=bool(show_alert))
    except Exception:
        pass


async def notify_owner_error(context: Any, text: str) -> None:
    try:
        if not OWNER_ID or not get_bool_setting("notify_owner_errors", True):
            return
        if context is None or getattr(context, "bot", None) is None:
            return
        await context.bot.send_message(
            chat_id=int(OWNER_ID),
            text="⚠️ <b>خطأ في البوت</b>\n<code>" + e(safe_text(text, 3200)) + "</code>",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


async def send_screen(context: Any, chat_id: int, text: str, reply_markup: Any = None) -> Optional[Any]:
    parts = split_text(text)
    msg = None
    for i, part in enumerate(parts):
        markup = reply_markup if i == len(parts) - 1 else None
        msg = await context.bot.send_message(
            chat_id=int(chat_id),
            text=part,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
            link_preview_options=_LINK_PREVIEW_OFF,
        )
    return msg


async def edit_or_send(q: Any, context: Any, text: str, reply_markup: Any = None) -> Optional[Any]:
    """تعديل رسالة الكولبااك، ولو مش ممكن يبعت رسالة جديدة."""
    msg_obj = getattr(q, "message", None)
    chat_id = msg_obj.chat.id if msg_obj is not None and getattr(msg_obj, "chat", None) is not None else q.from_user.id
    parts = split_text(text)
    try:
        if len(parts) == 1:
            return await q.edit_message_text(
                text=parts[0], parse_mode=ParseMode.HTML, reply_markup=reply_markup,
                link_preview_options=_LINK_PREVIEW_OFF,
            )
        await q.edit_message_text(
            text=parts[0], parse_mode=ParseMode.HTML, link_preview_options=_LINK_PREVIEW_OFF
        )
        msg = None
        for i, part in enumerate(parts[1:], start=1):
            msg = await context.bot.send_message(
                chat_id=int(chat_id), text=part, parse_mode=ParseMode.HTML,
                reply_markup=reply_markup if i == len(parts) - 1 else None,
                link_preview_options=_LINK_PREVIEW_OFF,
            )
        return msg
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return msg_obj
        return await send_screen(context, chat_id, text, reply_markup=reply_markup)
    except TelegramError:
        return await send_screen(context, chat_id, text, reply_markup=reply_markup)


async def edit_screen(context: Any, chat_id: int, message_id: int, text: str, reply_markup: Any = None) -> Optional[Any]:
    """تعديل رسالة عادية بالـ chat_id/message_id، ولو فشل يبعت جديدة."""
    try:
        if message_id:
            return await context.bot.edit_message_text(
                chat_id=int(chat_id), message_id=int(message_id), text=text[:TELEGRAM_MSG_LIMIT],
                parse_mode=ParseMode.HTML, reply_markup=reply_markup, link_preview_options=_LINK_PREVIEW_OFF,
            )
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return None
    except TelegramError:
        pass
    return await send_screen(context, chat_id, text, reply_markup=reply_markup)


async def send_chat_action(context: Any, chat_id: int, action: str = ChatAction.TYPING) -> None:
    try:
        await context.bot.send_chat_action(chat_id=int(chat_id), action=action)
    except Exception:
        pass


async def send_document_file(bot: Any, chat_id: int, path: Path, caption: str = "") -> bool:
    try:
        with open(path, "rb") as fh:
            await bot.send_document(
                chat_id=int(chat_id), document=fh, filename=Path(path).name,
                caption=(caption or "")[:1000],
            )
        return True
    except Exception as exc:
        logger.warning("[DOC] send failed: %s", safe_text(exc, 200))
        return False


def guard_callback(func: Any) -> Any:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        try:
            await func(update, context)
        except RetryAfter as exc:
            ra = getattr(exc, "retry_after", 1)
            try:
                sec = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
            except Exception:
                sec = 1.0
            logger.warning("[CB] flood in %s wait=%.1fs", func.__name__, sec)
            await asyncio.sleep(min(5.0, max(0.5, float(sec))))
            try:
                await func(update, context)
            except Exception:
                logger.exception("[CB] retry failed in %s", func.__name__)
        except TelegramError as exc:
            logger.warning("[CB] telegram error in %s: %s", func.__name__, safe_text(exc, 200))
            await safe_answer(q, "⚠️ مشكلة مؤقتة في تيليجرام، جرّب تاني.", show_alert=False)
        except Exception as exc:
            logger.exception("[CB] error in %s", func.__name__)
            await safe_answer(q, "❌ حصل خطأ غير متوقع. جرّب تاني أو /start", show_alert=True)
            await notify_owner_error(
                context, f"Callback {func.__name__}: {type(exc).__name__}: {safe_text(exc, 300)}\n{traceback.format_exc()[-900:]}"
            )
    return wrapper


def guard_message(func: Any) -> Any:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            await func(update, context)
        except RetryAfter as exc:
            ra = getattr(exc, "retry_after", 1)
            try:
                sec = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
            except Exception:
                sec = 1.0
            logger.warning("[MSG] flood in %s wait=%.1fs", func.__name__, sec)
            await asyncio.sleep(min(5.0, max(0.5, float(sec))))
            try:
                await func(update, context)
            except Exception:
                logger.exception("[MSG] retry failed in %s", func.__name__)
        except TelegramError as exc:
            logger.warning("[MSG] telegram error in %s: %s", func.__name__, safe_text(exc, 200))
        except Exception as exc:
            logger.exception("[MSG] error in %s", func.__name__)
            chat_id = None
            try:
                chat_id = update.effective_chat.id
            except Exception:
                pass
            if chat_id:
                try:
                    await context.bot.send_message(chat_id=int(chat_id), text="❌ حصل خطأ غير متوقع. جرّب تاني أو ابعت /start")
                except Exception:
                    pass
            await notify_owner_error(
                context, f"Message {func.__name__}: {type(exc).__name__}: {safe_text(exc, 300)}\n{traceback.format_exc()[-900:]}"
            )
    return wrapper


async def callback_prelude(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Tuple[Any, Optional[Dict[str, Any]]]:
    """فحوصات أمان موحّدة لكل الكولباكات: خاص فقط + الحظر/الصيانة/الاشتراك."""
    q = update.callback_query
    if q is None:
        return None, None
    msg_obj = getattr(q, "message", None)
    chat = getattr(msg_obj, "chat", None) if msg_obj is not None else None
    chat_type = getattr(chat, "type", None)
    if chat_type and chat_type != "private":
        await safe_answer(q, "🔒 استخدم البوت في المحادثة الخاصة مع البوت.", show_alert=True)
        return None, None
    user, _is_new = get_or_create_user(q.from_user)
    allowed, reason = check_access(user)
    if not allowed:
        await safe_answer(q, reason, show_alert=True)
        return None, None
    return q, user


# ------------------------------ القوائم العامة ------------------------------
def cancel_kb(cancel_data: str = "menu:main", label: str = "❌ إلغاء") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=cancel_data)]])


def home_kb(extra_rows: Optional[List[List[InlineKeyboardButton]]] = None) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = list(extra_rows or [])
    rows.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def subscription_text(user: Dict[str, Any]) -> str:
    until = parse_ts(user.get("subscription_until"))
    if until and until > now_cairo():
        return f"💎 مشترك حتى {until:%Y-%m-%d %H:%M}"
    if get_bool_setting("free_mode"):
        return "🆓 مجاني حالياً"
    return "🔒 غير مشترك"


def daily_usage_text(user: Dict[str, Any]) -> str:
    limit = daily_limit_for(user)
    if limit <= 0:
        return "غير محدود"
    used = get_daily_used(int(user["telegram_id"]))
    return f"{used}/{limit} النهارده"


def user_can_convert(user: Dict[str, Any]) -> Tuple[bool, str]:
    if not get_bool_setting("conversion_enabled"):
        return False, "🚫 خدمة تحويل النقاط متوقفة حالياً من الإدارة."
    if get_user_role(int(user["telegram_id"])) in ("owner", "admin"):
        return True, ""
    if not get_bool_setting("allow_user_conversion"):
        return False, "🔒 تحويل النقاط متاح حالياً للأدمن فقط. تواصل مع الدعم لو محتاج الصلاحية."
    if int(user.get("can_convert") or 0) != 1:
        return False, "🔒 حسابك مش مفعّل فيه صلاحية التحويل. تواصل مع الدعم لتفعيلها."
    return True, ""


def main_menu_screen(user: Dict[str, Any]) -> Tuple[str, InlineKeyboardMarkup]:
    tid = int(user["telegram_id"])
    s = accounts_summary(tid)
    name = e(user.get("first_name") or "صديقي")
    role = get_user_role(tid)
    role_txt = {"owner": "👑 المالك", "admin": "🛡 أدمن", "user": "👤 مستخدم"}.get(role, "👤 مستخدم")
    lines = [
        f"👋 أهلاً <b>{name}</b>!",
        f"🔹 <b>{APP_NAME}</b> • v{APP_VERSION}",
        f"🎭 صلاحيتك: {role_txt} | {subscription_text(user)}",
        "",
        "📊 <b>ملخص حساباتك:</b>",
        f"• الإجمالي: <b>{fmt_num(s['total'])}</b> | ✅ ناجح: <b>{fmt_num(s['ok'])}</b> | ❌ فاشل: <b>{fmt_num(s['failed'])}</b> | ⏳ لم يُفحص: <b>{fmt_num(s['by_status'].get('unchecked', 0))}</b>",
        f"• ⭐ إجمالي النقاط: <b>{fmt_num(s['points_sum'])}</b> | 💰 <b>{fmt_egp(s['egp_sum'])}</b> ج.م",
    ]
    if float(s.get("expiring_sum") or 0) > 0:
        lines.append(f"• ⌛ نقاط قرب الانتهاء: <b>{fmt_num(s['expiring_sum'])}</b>")
    lines.append(f"• 🔢 فحوصات النهارده: {e(daily_usage_text(user))}")
    lines.append("")
    lines.append("اختار من الأزرار 👇")
    rows: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton("➕ إضافة حساب", callback_data="acc:add"), InlineKeyboardButton("⚡ فحص سريع", callback_data="menu:quick")],
        [InlineKeyboardButton("📋 حساباتي", callback_data="menu:accounts"), InlineKeyboardButton("🚀 فحص جماعي (دفعة)", callback_data="menu:check")],
        [InlineKeyboardButton("📥 استيراد حسابات", callback_data="menu:import"), InlineKeyboardButton("📤 تصدير النتائج", callback_data="menu:export")],
        [InlineKeyboardButton("💰 تحويل النقاط", callback_data="menu:convert"), InlineKeyboardButton("📦 الدفعات", callback_data="menu:batches")],
        [InlineKeyboardButton("📊 إحصائيات مفصلة", callback_data="menu:stats"), InlineKeyboardButton("💎 الاشتراك", callback_data="menu:sub")],
        [InlineKeyboardButton("ℹ️ مساعدة وطريقة الاستخدام", callback_data="menu:help")],
    ]
    if is_admin_user(tid):
        rows.append([InlineKeyboardButton("🛠 لوحة التحكم", callback_data="adm:home")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def send_main_menu(context: Any, chat_id: int, user: Dict[str, Any]) -> Optional[Any]:
    text, kb = main_menu_screen(user)
    return await send_screen(context, chat_id, text, reply_markup=kb)


HELP_TEXT = (
    "ℹ️ <b>طريقة الاستخدام بالترتيب الصحيح:</b>\n\n"
    "1️⃣ <b>أضف حساباتك</b>\n"
    "• حساب واحد: «➕ إضافة حساب» أو «⚡ فحص سريع».\n"
    "• كتير (1000+): «📥 استيراد حسابات» وارفع ملف أو الصق النص.\n"
    "الصيغ المدعومة: TXT / CSV / TSV / JSON / SQLite DB / XLSX.\n"
    "كل سطر: <code>الرقم,الباسورد,اسم اختياري</code> أو <code>الرقم:الباسورد</code>.\n\n"
    "2️⃣ <b>افحص الحسابات</b>\n"
    "• «⚡ فحص سريع» لحساب واحد فوراً.\n"
    "• «🚀 فحص جماعي» لفحص تسلسلي (حساب ورا حساب) مع تقدّم حي وأزرار إيقاف/استكمال/إلغاء.\n"
    "• الفحص بيجيب: النقاط، النقاط القريبة من الانتهاء وتاريخها، العضوية، شرائح التحويل، والقيمة بالجنيه.\n\n"
    "3️⃣ <b>راجع النتائج وصدّرها</b>\n"
    "• «📋 حساباتي» لكل حساب على حدة، و«📤 تصدير النتائج» CSV/JSON.\n\n"
    "4️⃣ <b>حوّل النقاط لفلوس (اختياري)</b>\n"
    "• من بطاقة الحساب: «💰 تحويل النقاط» ← اختار الشريحة.\n"
    "• المبلغ بيتضاف لمحفظة فودافون كاش المرتبطة بالرقم (لازم تكون مفعّلة).\n"
    "• التحويل نهائي ومش ممكن التراجع فيه — راجع الرقم والشريحة كويس.\n\n"
    "⚠️ <b>ملاحظات:</b>\n"
    "• كلمات المرور مشفّرة في قاعدة البيانات ومش بتظهر في التصدير.\n"
    "• الفحص بيمشي بهدوء (تأخير بسيط بين الحسابات) لتقليل الحظر.\n"
    "• لو ظهرت أخطاء مؤقتة كتير (429/شبكة) البوت بيعيد المحاولة وبيوقف الدفعة تلقائياً.\n"
    "• الأرقام المصرية بس (010/011/012/015) والكود بيوحّدها تلقائياً (+20/0020...).\n"
    "• لو البوت اتقفل واتفتح تاني، الدفعات الشغالة بتكمل تلقائياً (تقدر تتحكم من الإعدادات)."
)


# ------------------------------ الأوامر ------------------------------
@guard_message
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    tg = update.effective_user
    if not msg or not chat or not tg:
        return
    if chat.type != "private":
        await context.bot.send_message(
            chat_id=chat.id, text="🔒 استخدم البوت في المحادثة الخاصة: افتح شات مع البوت واضغط /start."
        )
        return
    user, is_new = get_or_create_user(tg)
    clear_state(tg.id)
    try:
        PENDING_BROADCAST.pop(int(tg.id), None)
    except Exception:
        pass
    allowed, reason = check_access(user)
    if not allowed:
        await send_screen(context, chat.id, f"⛔ {e(reason)}")
        return
    if is_new and OWNER_ID and int(tg.id) != int(OWNER_ID):
        try:
            await context.bot.send_message(
                chat_id=int(OWNER_ID),
                text=(
                    "👤 <b>مستخدم جديد دخل البوت</b>\n"
                    f"الاسم: {e(user.get('first_name') or '—')}\n"
                    f"اليوزر: @{e(user.get('username') or '—')}\n"
                    f"الآي دي: <code>{int(tg.id)}</code>"
                ),
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass
    await send_main_menu(context, chat.id, user)


@guard_message
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    tg = update.effective_user
    if not msg or not chat or not tg or chat.type != "private":
        return
    clear_state(tg.id)
    try:
        PENDING_BROADCAST.pop(int(tg.id), None)
    except Exception:
        pass
    user, _ = get_or_create_user(tg)
    allowed, reason = check_access(user)
    if not allowed:
        await send_screen(context, chat.id, f"⛔ {e(reason)}")
        return
    await send_screen(context, chat.id, "✅ تم إلغاء العملية الحالية.")
    await send_main_menu(context, chat.id, user)


@guard_message
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    tg = update.effective_user
    if not msg or not chat or not tg or chat.type != "private":
        return
    user, _ = get_or_create_user(tg)
    allowed, reason = check_access(user)
    if not allowed:
        await send_screen(context, chat.id, f"⛔ {e(reason)}")
        return
    await send_screen(
        context, chat.id, HELP_TEXT,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="menu:main")]]),
    )


@guard_message
async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    tg = update.effective_user
    chat = update.effective_chat
    if not msg or not tg or not chat:
        return
    await send_screen(
        context, chat.id,
        f"🆔 <b>بياناتك:</b>\n• آي دي حسابك: <code>{int(tg.id)}</code>\n• آي دي الشات: <code>{int(chat.id)}</code>",
    )


@guard_message
async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    tg = update.effective_user
    if not msg or not chat or not tg or chat.type != "private":
        return
    user, _ = get_or_create_user(tg)
    if not is_admin_user(int(tg.id)):
        await send_screen(context, chat.id, "⛔ الأمر ده للأدمن فقط.")
        return
    clear_state(tg.id)
    text, kb = admin_home_screen(user)
    await send_screen(context, chat.id, text, reply_markup=kb)


@guard_message
async def cmd_unknown(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    tg = update.effective_user
    if not msg or not chat or not tg or chat.type != "private":
        return
    await send_screen(context, chat.id, "❓ الأمر غير معروف. استخدم /start للقائمة الرئيسية أو /help للمساعدة.")


# ------------------------------ حالات إدخال النصوص ------------------------------
async def flow_add_account(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    step = state.get("step")
    if step == "phone":
        ok, res = validate_phone(text)
        if not ok:
            await send_screen(context, msg.chat.id, "❌ رقم غير صحيح. لازم رقم موبايل مصري 11 رقم يبدأ بـ 010/011/012/015.\nابعت الرقم تاني:", reply_markup=cancel_kb())
            return
        existing = get_account_by_phone(tid, res)
        set_state(tid, flow="add", step="password", phone=res)
        note = "\n♻️ الرقم ده متسجل عندك قبل كده — لو كتبت باسورد جديد هيتم تحديثه." if existing else ""
        await send_screen(
            context, msg.chat.id,
            f"✅ الرقم: <code>{e(res)}</code>{note}\n\n🔑 ابعت <b>كلمة المرور</b> دلوقتي:",
            reply_markup=cancel_kb(),
        )
        return
    if step == "password":
        pwd = text.strip()
        if not pwd or len(pwd) > 128:
            await send_screen(context, msg.chat.id, "❌ كلمة المرور لازم تكون من 1 إلى 128 حرف. ابعت تاني:", reply_markup=cancel_kb())
            return
        phone = str(state.get("phone") or "")
        aid, action = add_or_update_account(tid, phone, pwd, source="manual")
        clear_state(tid)
        if aid is None:
            await send_screen(context, msg.chat.id, "❌ تعذر حفظ الحساب.")
            return
        log_event(tid, "ACCOUNT_ADD", f"acc={aid} action={action}")
        acc = get_account(aid) or {"id": aid, "phone": phone, "status": "unchecked"}
        banner = "✅ <b>تم حفظ الحساب!</b> 🔐 كلمة المرور مشفّرة.\n" + (
            "♻️ تم تحديث كلمة المرور." if action == "updated" else "ℹ️ الحساب كان محفوظ بنفس الباسورد."
        )
        await send_screen(
            context, msg.chat.id, format_account_card(acc, banner=banner),
            reply_markup=account_actions_kb(acc, user, back_data="menu:accounts"),
        )
        return
    clear_state(tid)
    await send_main_menu(context, msg.chat.id, user)


async def flow_quick_check(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    acc_obj: Optional[Dict[str, Any]] = None
    single = normalize_phone(text)
    if single:
        acc_obj = get_account_by_phone(tid, single)
        if not acc_obj:
            await send_screen(
                context, msg.chat.id,
                "ℹ️ الرقم ده مش متسجل عندك. ابعته بالشكل: <code>الرقم,الباسورد</code> عشان نضيفه ونفحصه.",
                reply_markup=cancel_kb(),
            )
            return
    else:
        cand, _err = parse_account_line(text, 1)
        parsed: Optional[ParsedAccount] = None
        if cand is not None:
            tmp = _finalize_import([cand], 1, 0, "نص")
            if tmp.accounts:
                parsed = tmp.accounts[0]
        if parsed is None:
            await send_screen(
                context, msg.chat.id,
                "❌ الصيغة غلط. ابعت: <code>الرقم,الباسورد</code>\nأو ابعت رقم متسجل عندك لفحصه لوحده.",
                reply_markup=cancel_kb(),
            )
            return
        aid, _action = add_or_update_account(tid, parsed.phone, parsed.password, label=parsed.label, source="quick")
        acc_obj = get_account(aid) if aid else None
    clear_state(tid)
    if not acc_obj:
        await send_screen(context, msg.chat.id, "❌ تعذر تجهيز الحساب.")
        return
    limit = daily_limit_for(user)
    if limit > 0 and consume_daily_checks(user, 1) <= 0:
        await send_screen(
            context, msg.chat.id,
            f"⏳ وصلت للحد اليومي للفحص ({fmt_num(limit)} حساب/اليوم). جرّب بكرة أو فعّل الاشتراك.",
            reply_markup=home_kb([[InlineKeyboardButton("📋 حساباتي", callback_data="menu:accounts")]]),
        )
        return
    status_msg = await send_screen(context, msg.chat.id, f"⏳ جاري فحص <code>{e(acc_obj['phone'])}</code>...")
    await send_chat_action(context, msg.chat.id)
    res = await check_account_with_retries(
        acc_obj,
        retries=get_int_setting("check_retries", 2),
        retry_base_ms=get_int_setting("batch_retry_delay_ms", 3000),
    )
    save_check_result(int(acc_obj["id"]), res)
    fresh = get_account(int(acc_obj["id"])) or acc_obj
    log_event(tid, "QUICK_CHECK", f"acc={fresh.get('id')} status={res.get('status')}")
    await edit_screen(
        context, msg.chat.id, int(status_msg.message_id) if status_msg else 0,
        format_account_card(fresh, banner=result_banner(res)),
        reply_markup=account_actions_kb(fresh, user),
    )


async def flow_import_text(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    clear_state(tid)
    max_rows = max(1, get_int_setting("max_import_rows", 5000))
    status_msg = await send_screen(context, msg.chat.id, "⏳ جاري تحليل الحسابات...")
    try:
        imp = await asyncio.to_thread(parse_accounts_text, text, max_rows)
    except Exception as exc:
        await edit_screen(
            context, msg.chat.id, int(status_msg.message_id) if status_msg else 0,
            f"❌ فشل تحليل النص: {e(safe_text(exc, 200))}",
            reply_markup=home_kb([[InlineKeyboardButton("🔄 محاولة تاني", callback_data="menu:import")]]),
        )
        return
    await finish_import(context, msg.chat.id, tg_user=user, imp=imp, source="text", edit_message_id=int(status_msg.message_id) if status_msg else 0)


async def finish_import(context: Any, chat_id: int, tg_user: Dict[str, Any], imp: ImportResult, source: str, edit_message_id: int = 0) -> None:
    tid = int(tg_user["telegram_id"])
    if not imp.accounts:
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 محاولة تاني", callback_data="menu:import"),
            InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
        ]])
        text = format_import_summary(imp, {"created": 0, "updated": 0, "unchanged": 0, "overflow": 0})
        if imp.total_rows == 0:
            text = "📭 مفيش صفوف/حسابات صالحة في الملف."
        out = "⚠️ <b>لم يتم استيراد أي حساب.</b>\n\n" + text
        if edit_message_id:
            await edit_screen(context, chat_id, edit_message_id, out, reply_markup=kb)
        else:
            await send_screen(context, chat_id, out, reply_markup=kb)
        return
    dbres = await asyncio.to_thread(import_accounts_to_user, tid, imp.accounts, source, True)
    text = format_import_summary(imp, dbres)
    kb_rows: List[List[InlineKeyboardButton]] = []
    if dbres["created"] + dbres["updated"] > 0:
        text += "\n\n🚀 جاهز تبدأ فحص الحسابات الجديدة/المتغيرة؟"
        kb_rows.append([InlineKeyboardButton("🚀 فحص الحسابات (لم تُفحص)", callback_data="batch:new:unchecked")])
    kb_rows.append([InlineKeyboardButton("📋 حساباتي", callback_data="menu:accounts"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    if edit_message_id:
        await edit_screen(context, chat_id, edit_message_id, text, reply_markup=InlineKeyboardMarkup(kb_rows))
    else:
        await send_screen(context, chat_id, text, reply_markup=InlineKeyboardMarkup(kb_rows))


async def flow_rename(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    aid = _int_or(state.get("acc_id"), 0)
    clear_state(tid)
    acc = get_account(aid)
    if not acc or int(acc.get("user_id") or 0) != tid:
        await send_screen(context, msg.chat.id, "❌ الحساب غير موجود.")
        return
    label = text.strip()
    if len(label) > 40:
        await send_screen(context, msg.chat.id, "❌ الاسم طويل جداً (أقصى 40 حرف). جرّب اسم أقصر.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:view:{aid}")]]))
        return
    rename_account(aid, label)
    fresh = get_account(aid) or acc
    await send_screen(
        context, msg.chat.id,
        format_account_card(fresh, banner="✏️ <b>تم تعديل اسم الحساب.</b>"),
        reply_markup=account_actions_kb(fresh, user),
    )


async def flow_changepass(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    aid = _int_or(state.get("acc_id"), 0)
    acc = get_account(aid)
    if not acc or int(acc.get("user_id") or 0) != tid:
        clear_state(tid)
        await send_screen(context, msg.chat.id, "❌ الحساب غير موجود.")
        return
    pwd = text.strip()
    if not pwd or len(pwd) > 128:
        await send_screen(context, msg.chat.id, "❌ كلمة المرور لازم تكون من 1 إلى 128 حرف. ابعت تاني:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:view:{aid}")]]))
        return
    clear_state(tid)
    set_account_password(aid, pwd)
    log_event(tid, "ACCOUNT_PASS_CHANGE", f"acc={aid}")
    fresh = get_account(aid) or acc
    await send_screen(
        context, msg.chat.id,
        format_account_card(fresh, banner="🔑 <b>تم تغيير كلمة المرور.</b>\nℹ️ الجلسة المحفوظة اتمسحت والحالة رجعت «لم يُفحص» — اعمل فحص من جديد."),
        reply_markup=account_actions_kb(fresh, user),
    )


@guard_message
async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    tg = update.effective_user
    chat = update.effective_chat
    if not msg or not tg or not chat or chat.type != "private" or not msg.text:
        return
    user, _is_new = get_or_create_user(tg)
    allowed, reason = check_access(user)
    if not allowed:
        await send_screen(context, chat.id, f"⛔ {e(reason)}")
        return
    state = get_state(tg.id)
    if not state:
        text, kb = main_menu_screen(user)
        await send_screen(context, chat.id, "👇 اختار من القائمة الرئيسية:", reply_markup=kb)
        return
    text = msg.text.strip()
    flow = state.get("flow")
    if flow == "add":
        await flow_add_account(context, msg, user, state, text)
    elif flow == "quick":
        await flow_quick_check(context, msg, user, state, text)
    elif flow == "import_text":
        await flow_import_text(context, msg, user, state, text)
    elif flow == "rename":
        await flow_rename(context, msg, user, state, text)
    elif flow == "changepass":
        await flow_changepass(context, msg, user, state, text)
    elif flow == "adm_set":
        await flow_admin_setting(context, msg, user, state, text)
    elif flow == "adm_proxy_add":
        await flow_admin_proxy_add(context, msg, user, state, text)
    elif flow == "adm_broadcast":
        await flow_admin_broadcast(context, msg, user, state, text)
    else:
        clear_state(tg.id)
        await send_main_menu(context, chat.id, user)


@guard_message
async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    tg = update.effective_user
    chat = update.effective_chat
    if not msg or not tg or not chat or chat.type != "private":
        return
    user, _is_new = get_or_create_user(tg)
    allowed, reason = check_access(user)
    if not allowed:
        await send_screen(context, chat.id, f"⛔ {e(reason)}")
        return
    doc = msg.document
    if doc is None:
        return
    clear_state(tg.id)
    ext = Path(doc.file_name or "file.txt").suffix.lower()
    if ext not in (".txt", ".csv", ".tsv", ".json", ".db", ".sqlite", ".sqlite3", ".xlsx", ".xlsm"):
        await send_screen(
            context, chat.id,
            "❌ نوع الملف غير مدعوم. الأنواع المدعومة: TXT / CSV / TSV / JSON / DB / SQLITE / XLSX.\n"
            "مثال: ملف CSV أو TXT فيه كل سطر <code>الرقم,الباسورد</code>.",
            reply_markup=home_kb([[InlineKeyboardButton("📥 استيراد", callback_data="menu:import")]]),
        )
        return
    if int(doc.file_size or 0) > 25 * 1024 * 1024:
        await send_screen(context, chat.id, "❌ الملف أكبر من 25 ميجا. قسّمه لأجزاء أصغر وارفعها بالتوالي.")
        return
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = TMP_DIR / f"imp_{tg.id}_{uuid.uuid4().hex[:10]}{ext}"
    status_msg = await send_screen(context, chat.id, "📥 جاري تحميل الملف وتحليله...")
    msg_id = int(status_msg.message_id) if status_msg else 0
    try:
        tg_file = await doc.get_file()
        await tg_file.download_to_drive(custom_path=str(tmp_path))
        max_rows = max(1, get_int_setting("max_import_rows", 5000))
        imp = await asyncio.to_thread(parse_accounts_file, tmp_path, doc.file_name or tmp_path.name, max_rows)
    except ImportParseError as exc:
        await edit_screen(
            context, chat.id, msg_id, f"❌ {e(str(exc))}",
            reply_markup=home_kb([[InlineKeyboardButton("📥 صفحة الاستيراد", callback_data="menu:import")]]),
        )
        return
    except Exception as exc:
        logger.exception("[IMPORT] file failed")
        await edit_screen(
            context, chat.id, msg_id, f"❌ فشل قراءة الملف: {e(safe_text(exc, 200))}",
            reply_markup=home_kb([[InlineKeyboardButton("📥 صفحة الاستيراد", callback_data="menu:import")]]),
        )
        return
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
    await finish_import(context, chat.id, tg_user=user, imp=imp, source=f"file:{ext.lstrip('.') or 'txt'}", edit_message_id=msg_id)


@guard_message
async def unsupported_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat or chat.type != "private":
        return
    await send_screen(context, chat.id, "ℹ️ ابعت نص أو ملف حسابات فقط. استخدم /start للقائمة الرئيسية.")

# ==============================================================================
#  13) شاشات المستخدم (حساباتي / فحص / استيراد / تصدير / إحصائيات)
# ==============================================================================
ACCOUNT_FILTERS: List[Tuple[str, str]] = [
    ("all", "الكل"),
    ("ok", "ناجح"),
    ("failed", "فاشل"),
    ("unchecked", "لم يُفحص"),
    ("points", "عليه نقاط"),
]


def account_actions_kb(acc: Dict[str, Any], user: Dict[str, Any], back_data: str = "acc:list:all:0") -> InlineKeyboardMarkup:
    aid = int(acc.get("id") or 0)
    rows: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("🔍 فحص الآن", callback_data=f"acc:check:{aid}"),
            InlineKeyboardButton("💰 تحويل النقاط", callback_data=f"acc:convert:{aid}"),
        ],
        [
            InlineKeyboardButton("🎟 القسائم والرصيد", callback_data=f"acc:vouchers:{aid}"),
            InlineKeyboardButton("🎁 الشرائح", callback_data=f"acc:tiers:{aid}"),
        ],
        [
            InlineKeyboardButton("✏️ تعديل الاسم", callback_data=f"acc:rename:{aid}"),
            InlineKeyboardButton("🔑 تغيير الباسورد", callback_data=f"acc:pass:{aid}"),
        ],
        [InlineKeyboardButton("🗑 حذف الحساب", callback_data=f"acc:del:{aid}")],
        [
            InlineKeyboardButton("⬅️ رجوع", callback_data=back_data),
            InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def result_banner(res: Dict[str, Any]) -> str:
    if res.get("ok") and res.get("status") == "no_loyalty":
        return "ℹ️ <b>تم الدخول بنجاح لكن مفيش اشتراك/نقاط شكراً.</b>"
    if res.get("ok"):
        return f"✅ <b>تم الفحص بنجاح!</b> النقاط: <b>{fmt_num(res.get('points'))}</b>"
    return f"❌ <b>فشل الفحص:</b> {e(safe_text(res.get('message') or status_label(res.get('status')), 200))}"


async def load_owned_account_or_alert(q: Any, user: Dict[str, Any], aid: int) -> Optional[Dict[str, Any]]:
    acc = get_account(aid)
    if not acc or int(acc.get("user_id") or 0) != int(user["telegram_id"]):
        await safe_answer(q, "❌ الحساب غير موجود أو مش بتاعك.", show_alert=True)
        return None
    return acc


async def do_account_check(q: Any, context: Any, user: Dict[str, Any], acc: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    chat_id = q.message.chat.id if getattr(q, "message", None) is not None else q.from_user.id
    limit = daily_limit_for(user)
    if limit > 0 and consume_daily_checks(user, 1) <= 0:
        text, kb = main_menu_screen(get_user(tid) or user)
        await edit_or_send(
            q, context,
            f"⏳ وصلت للحد اليومي للفحص ({fmt_num(limit)} حساب/اليوم). جرّب بكرة أو فعّل الاشتراك.",
            reply_markup=home_kb([[InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{int(acc['id'])}")]]),
        )
        return
    await edit_or_send(q, context, f"⏳ جاري فحص الحساب <code>{e(acc['phone'])}</code>...\nقد يستغرق ده ثواني.")
    await send_chat_action(context, chat_id)
    res = await check_account_with_retries(
        acc,
        retries=get_int_setting("check_retries", 2),
        retry_base_ms=get_int_setting("batch_retry_delay_ms", 3000),
    )
    save_check_result(int(acc["id"]), res)
    fresh = get_account(int(acc["id"])) or acc
    log_event(tid, "ACCOUNT_CHECK", f"acc={fresh.get('id')} status={res.get('status')}")
    await edit_or_send(
        q, context, format_account_card(fresh, banner=result_banner(res)),
        reply_markup=account_actions_kb(fresh, user),
    )


async def show_accounts_list(q: Any, context: Any, user: Dict[str, Any], flt: str = "all", page: int = 0) -> None:
    tid = int(user["telegram_id"])
    valid_flts = {k for k, _ in ACCOUNT_FILTERS}
    if flt not in valid_flts:
        flt = "all"
    per_page = 6
    status_filter = None if flt == "all" else flt
    page = max(0, int(page or 0))
    items, total = list_accounts(tid, page, per_page, status_filter=status_filter)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        items, total = list_accounts(tid, page, per_page, status_filter=status_filter)
    s = accounts_summary(tid)
    flt_label = dict(ACCOUNT_FILTERS).get(flt, "الكل")
    lines = [
        "📋 <b>حساباتي</b>",
        f"🔎 الفلتر: <b>{e(flt_label)}</b> — النتائج: <b>{fmt_num(total)}</b> من <b>{fmt_num(s['total'])}</b>",
        f"⭐ إجمالي النقاط: <b>{fmt_num(s['points_sum'])}</b> | 💰 <b>{fmt_egp(s['egp_sum'])}</b> ج.م",
    ]
    if flt == "all" and not items:
        lines += ["", "📭 لسه مضفتش أي حسابات.", "اضغط «➕ إضافة حساب» تحت أو «📥 استيراد حسابات» من القائمة الرئيسية."]
    elif not items:
        lines += ["", "📭 مفيش حسابات في الفلتر ده."]
    else:
        lines += ["", "اضغط على أي حساب لعرض تفاصيله والإجراءات:"]
    rows: List[List[InlineKeyboardButton]] = []
    for acc in items:
        st = acc.get("status") or "unchecked"
        if st == "ok":
            icon = "✅"
        elif st == "no_loyalty":
            icon = "ℹ️"
        elif st == "unchecked":
            icon = "⏳"
        else:
            icon = "❌"
        pts = acc.get("points")
        if st == "ok" and pts is not None:
            status_txt = f"{fmt_num(pts)} نقطة"
        elif st == "no_loyalty":
            status_txt = "لا يوجد شكراً"
        elif st == "unchecked":
            status_txt = "لم يُفحص"
        else:
            status_txt = STATUS_LABELS.get(st, st).split(" ", 1)[-1] if st in STATUS_LABELS else st
        label_txt = f" • {acc.get('label')}" if acc.get("label") else ""
        btn_txt = f"{icon} {acc['phone']}{label_txt} — {status_txt}"
        if len(btn_txt) > 58:
            btn_txt = btn_txt[:57] + "…"
        rows.append([InlineKeyboardButton(btn_txt, callback_data=f"acc:view:{int(acc['id'])}")])
    filter_btns: List[InlineKeyboardButton] = []
    for key, label in ACCOUNT_FILTERS:
        prefix = "• " if key == flt else ""
        filter_btns.append(InlineKeyboardButton(f"{prefix}{label}", callback_data=f"acc:list:{key}:0"))
    rows.append(filter_btns[:3])
    rows.append(filter_btns[3:])
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"acc:list:{flt}:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"acc:list:{flt}:{page + 1}"))
        rows.append(nav)
    rows.append([
        InlineKeyboardButton("➕ إضافة حساب", callback_data="acc:add"),
        InlineKeyboardButton("📥 استيراد حسابات", callback_data="menu:import"),
    ])
    rows.append([InlineKeyboardButton("🚀 فحص جماعي", callback_data="menu:check"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_convert_for_account(q: Any, context: Any, user: Dict[str, Any], acc: Dict[str, Any]) -> None:
    aid = int(acc["id"])
    back_kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
        InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
    ]])
    allowed, why = user_can_convert(user)
    if not allowed:
        await edit_or_send(q, context, f"💰 <b>تحويل نقاط شكراً لفلوس</b>\n\n{why}", reply_markup=back_kb)
        return
    if acc.get("points") is None:
        await edit_or_send(
            q, context,
            f"💰 <b>تحويل نقاط شكراً لفلوس</b>\n\n📱 الحساب: <code>{e(acc['phone'])}</code>\n"
            "ℹ️ الحساب ده لسه مش متفحص أو مفيش رصيد نقاط معروف. اضغط «فحص الآن» الأول.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 فحص الآن", callback_data=f"acc:check:{aid}"),
                InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
            ]]),
        )
        return
    pts = float(acc.get("points") or 0)
    tiers = account_tiers(acc)
    valid = [
        t for t in tiers
        if str(t.get("tier_id") or "").strip() and _to_float(t.get("egp")) and float(t.get("egp") or 0) > 0 and not t.get("estimated")
    ]
    lines = [
        "💰 <b>تحويل نقاط شكراً لفلوس</b>",
        f"📱 الحساب: <code>{e(acc['phone'])}</code>",
        f"⭐ رصيدك الحالي: <b>{fmt_num(pts)}</b> نقطة",
        "",
    ]
    if not valid:
        lines.append(
            "ℹ️ مفيش شرائح تحويل محفوظة للحساب ده. اضغط 🔄 «فحص لتحديث البيانات» عشان نجيب الشرائح المتاحة من فودافون."
        )
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 فحص لتحديث البيانات", callback_data=f"acc:check:{aid}"),
            InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
        ]])
        await edit_or_send(q, context, "\n".join(lines), reply_markup=kb)
        return
    eligible: List[Tuple[int, Dict[str, Any]]] = []
    for i, t in enumerate(valid):
        need = float(t.get("from_points") or 0)
        if pts >= need and float(t.get("egp") or 0) > 0:
            eligible.append((i, t))
    if not eligible:
        lowest = min(float(t.get("from_points") or 0) for t in valid)
        lines.append(
            f"ℹ️ أقل شريحة تحويل متاحة محتاجة <b>{fmt_num(lowest)}</b> نقطة — رصيدك الحالي مش كفاية.\n"
            "تقدر تستنى لما النقاط تزيد أو تفحص تاني لو حصل تحديث."
        )
        await edit_or_send(
            q, context, "\n".join(lines),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 فحص لتحديث الرصيد", callback_data=f"acc:check:{aid}"),
                InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
            ]]),
        )
        return
    lines.append("اختار الشريحة اللي عايز تحوّلها:")
    rows: List[List[InlineKeyboardButton]] = []
    for i, t in eligible:
        need = float(t.get("from_points") or 0)
        egp = float(t.get("egp") or 0)
        rows.append([InlineKeyboardButton(
            f"تحويل {fmt_num(need)} نقطة → {fmt_egp(egp)} ج.م",
            callback_data=f"conv:ask:{aid}:{i}",
        )])
        lines.append(f"• {fmt_num(need)} نقطة = <b>{fmt_egp(egp)}</b> ج.م")
    lines.append("")
    lines.append(
        "⚠️ <b>تنبيه:</b> التحويل نهائي ومش ممكن التراجع فيه. المبلغ بيتضاف لمحفظة فودافون كاش "
        "المرتبطة بالرقم (لازم تكون مفعّلة)."
    )
    rows.append([
        InlineKeyboardButton("🔄 تحديث الرصيد", callback_data=f"acc:check:{aid}"),
        InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
    ])
    rows.append([InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


def _voucher_line(v: Dict[str, Any], idx: int) -> str:
    code = ""
    for k in ("voucherCode", "code", "voucherNumber", "serialNumber", "id"):
        val = v.get(k)
        if val not in (None, "") and isinstance(val, (str, int, float)):
            code = str(val)
            break
    amount = ""
    for k in ("amount", "value", "voucherValue", "price", "balance"):
        val = v.get(k)
        if val not in (None, "") and isinstance(val, (str, int, float)):
            amount = str(val)
            break
    exp = ""
    for k in ("expiryDate", "expirationDate", "validUntil", "endDateTime", "validFor"):
        val = v.get(k)
        if val not in (None, "") and isinstance(val, (str, int, float)):
            exp = str(val)
            break
    parts = [f"#{idx}"]
    if code:
        parts.append(f"كود: <code>{e(code[:40])}</code>")
    if amount:
        parts.append(f"القيمة: {e(amount[:30])}")
    if exp:
        parts.append(f"الانتهاء: {e(_norm_date(exp))}")
    return "• " + " — ".join(parts)


async def do_account_vouchers(q: Any, context: Any, user: Dict[str, Any], acc: Dict[str, Any]) -> None:
    aid = int(acc["id"])
    chat_id = q.message.chat.id if getattr(q, "message", None) is not None else q.from_user.id
    await edit_or_send(q, context, f"⏳ جاري جلب القسائم ورصيد فودافون كاش للحساب <code>{e(acc['phone'])}</code>...")
    await send_chat_action(context, chat_id)
    try:
        res = await asyncio.wait_for(fetch_account_vouchers(acc), timeout=55)
    except asyncio.TimeoutError:
        res = {"ok": False, "message": "انتهت المهلة (Timeout) — فودافون مردتش بسرعة."}
    except Exception as exc:
        logger.exception("[VOUCHERS] acc=%s", aid)
        res = {"ok": False, "message": f"خطأ غير متوقع: {type(exc).__name__}"}
    back = InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
        InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
    ]])
    if not res.get("ok"):
        await edit_or_send(q, context, f"❌ <b>تعذر جلب القسائم</b>\n\n{e(safe_text(res.get('message') or 'فشل غير معروف', 250))}", reply_markup=back)
        return
    vouchers = res.get("vouchers") or []
    balance = res.get("balance") or ""
    lines = ["🎟 <b>قسائم شكراً ورصيد فودافون كاش</b>", f"📱 الحساب: <code>{e(acc['phone'])}</code>", ""]
    if vouchers:
        lines.append(f"🎟 <b>عدد القسائم الظاهرة:</b> {fmt_num(len(vouchers))}")
        for i, v in enumerate(vouchers[:8], 1):
            lines.append(_voucher_line(v if isinstance(v, dict) else {}, i))
    else:
        lines.append("🎟 القسائم: لا توجد قسائم ظاهرة حالياً.")
    lines.append(f"💵 رصيد الفلوس المحوّلة: <b>{e(balance)}</b>" if balance else "💵 رصيد الفلوس المحوّلة: لا يوجد رصيد ظاهر حالياً.")
    lines.append("")
    lines.append("ℹ️ البيانات دي من خدمات القسائم والعروض في فودافون، ولو الخدمة مش متاحة للخط هتظهر فاضية.")
    await edit_or_send(q, context, "\n".join(lines), reply_markup=back)


async def show_account_tiers(q: Any, context: Any, user: Dict[str, Any], acc: Dict[str, Any]) -> None:
    aid = int(acc["id"])
    tiers = account_tiers(acc)
    pts = acc.get("points")
    lines = ["🎁 <b>شرائح تحويل نقاط شكراً</b>", f"📱 الحساب: <code>{e(acc['phone'])}</code>", ""]
    if pts is not None:
        lines.append(f"⭐ رصيدك الحالي: <b>{fmt_num(pts)}</b> نقطة")
    else:
        lines.append("⭐ رصيدك الحالي: غير معروف (اعمل فحص)")
    lines.append("")
    if not tiers:
        lines.append("ℹ️ مفيش شرائح محفوظة للحساب ده حالياً. اعمل فحص لتحديث البيانات.")
    else:
        for t in tiers:
            if not isinstance(t, dict):
                continue
            fr = t.get("from_points")
            egp = t.get("egp")
            mark = "✅" if (pts is not None and fr is not None and float(pts) >= float(fr)) else "•"
            lines.append(f"{mark} من {fmt_num(fr)} نقطة → <b>{fmt_egp(egp)}</b> ج.م")
    lines.append("")
    lines.append("ℹ️ الشرائح دي بتيجي من كتالوج فودافون وقت الفحص، والقيمة النهائية بتتأكد لحظة التحويل.")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 فحص لتحديث الشرائح", callback_data=f"acc:check:{aid}"), InlineKeyboardButton("💰 تحويل", callback_data=f"acc:convert:{aid}")],
        [InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=kb)


async def show_check_menu(q: Any, context: Any, user: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    total = count_accounts(tid)
    rows: List[List[InlineKeyboardButton]] = []
    lines = [
        "🚀 <b>فحص جماعي (دفعة جديدة)</b>",
        "",
        "الفحص بيمشي <b>تسلسلي</b>: حساب ورا حساب بتأخير بسيط للأمان، مع تقدّم حي وأزرار إيقاف/استكمال/إلغاء.",
        "",
    ]
    if total == 0:
        lines.append("📭 مفيش حسابات. ضيف أو استورد حسابات الأول.")
        rows.append([InlineKeyboardButton("➕ إضافة حساب", callback_data="acc:add"), InlineKeyboardButton("📥 استيراد حسابات", callback_data="menu:import")])
    else:
        counts = {
            "unchecked": count_batch_scope(tid, "unchecked"),
            "failed": count_batch_scope(tid, "failed"),
            "with_points": count_batch_scope(tid, "with_points"),
            "all": total,
        }
        lines.append(f"📊 حساباتك: <b>{fmt_num(total)}</b>")
        lines.append(f"• ⏳ لم تُفحص: <b>{fmt_num(counts['unchecked'])}</b>")
        lines.append(f"• ❌ فاشلة (تحتاج إعادة محاولة): <b>{fmt_num(counts['failed'])}</b>")
        lines.append(f"• ⭐ عليها نقاط: <b>{fmt_num(counts['with_points'])}</b>")
        lines.append("")
        lines.append(
            f"⏱ التأخير الحالي بين الحسابات: <b>{fmt_num(get_int_setting('check_delay_ms', 800))}</b> ms | "
            f"🔁 إعادة المحاولات: <b>{fmt_num(get_int_setting('check_retries', 2))}</b>"
        )
        lines.append("")
        lines.append("اختار نطاق الدفعة:")
        rows.append([
            InlineKeyboardButton(f"⏳ لم تُفحص ({fmt_num(counts['unchecked'])})", callback_data="batch:new:unchecked"),
            InlineKeyboardButton(f"♻️ الفاشلة ({fmt_num(counts['failed'])})", callback_data="batch:new:failed"),
        ])
        rows.append([
            InlineKeyboardButton(f"⭐ عليها نقاط ({fmt_num(counts['with_points'])})", callback_data="batch:new:with_points"),
            InlineKeyboardButton(f"📋 الكل ({fmt_num(total)})", callback_data="batch:new:all"),
        ])
        max_b = max(1, get_int_setting("max_batch_size", 5000))
        if total > max_b:
            lines.append("")
            lines.append(f"ℹ️ أقصى حجم للدفعة الواحدة: <b>{fmt_num(max_b)}</b> حساب (الأولوية للأقدم).")
    rows.append([InlineKeyboardButton("📦 الدفعات السابقة", callback_data="menu:batches"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_import_menu(q: Any, context: Any, user: Dict[str, Any]) -> None:
    max_rows = max(1, get_int_setting("max_import_rows", 5000))
    text = (
        "📥 <b>استيراد حسابات (دفعة واحدة)</b>\n\n"
        "ارفع ملف أو الصق النص، والبوت هيضيف/يحدّث كل الحسابات مرة واحدة.\n\n"
        "📄 <b>الصيغ المدعومة:</b>\n"
        "• TXT / CSV / TSV — كل سطر: <code>الرقم,الباسورد,اسم اختياري</code> (أو <code>الرقم:الباسورد</code>)\n"
        "• JSON — قائمة كائنات فيها <code>phone</code> و <code>password</code> (و <code>label</code> اختياري)\n"
        "• SQLite DB — جدول فيه أعمدة <code>phone/msisdn</code> + <code>password/pass</code>\n"
        "• XLSX — أول صف عناوين أعمدة (اختياري)\n"
        "• ممكن تلصق الحسابات كنص في الشات مباشرة.\n\n"
        "🔒 كلمات المرور بتتخزن مشفّرة ومش بتظهر في التصدير.\n"
        f"📦 أقصى عدد صفوف في الملف: <b>{fmt_num(max_rows)}</b>"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📄 رفع ملف حسابات", callback_data="imp:file"), InlineKeyboardButton("📝 لصق نص حسابات", callback_data="imp:text")],
        [InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ])
    await edit_or_send(q, context, text, reply_markup=kb)


async def show_export_menu(q: Any, context: Any, user: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    s = accounts_summary(tid)
    by_status = s.get("by_status") or {}
    points_owners = max(0, int(s.get("ok") or 0) - int(by_status.get("no_loyalty", 0)))
    text = (
        "📤 <b>تصدير النتائج</b>\n\n"
        "اختار الصيغة اللي تناسبك — الملفات مش بتشمل كلمات المرور أو التوكنات.\n\n"
        f"📊 حساباتك: <b>{fmt_num(s['total'])}</b> | ⭐ أصحاب نقاط: <b>{fmt_num(points_owners)}</b> | ❌ فاشلة: <b>{fmt_num(s['failed'])}</b>\n"
        "• CSV بترميز UTF-8 BOM يفتح مباشرة على Excel."
    )
    rows = [
        [InlineKeyboardButton("📊 كل الحسابات CSV", callback_data="exp:csv:all"), InlineKeyboardButton("⭐ أصحاب النقاط CSV", callback_data="exp:csv:points")],
        [InlineKeyboardButton("❌ الفاشلة CSV", callback_data="exp:csv:failed"), InlineKeyboardButton("🧾 JSON شامل", callback_data="exp:json:all")],
        [InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ]
    await edit_or_send(q, context, text, reply_markup=InlineKeyboardMarkup(rows))


async def show_convert_menu(q: Any, context: Any, user: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    allowed, why = user_can_convert(user)
    lines = ["💰 <b>تحويل نقاط شكراً إلى فلوس</b>", ""]
    rows: List[List[InlineKeyboardButton]] = []
    if not allowed:
        lines.append(why)
        lines.append("")
        lines.append("ℹ️ التحويل بيتم من بطاقة الحساب بعد الفحص. تواصل مع الدعم لو محتاج تفعيل الصلاحية.")
    else:
        lines.append("اختار الحساب اللي عايز تحوّل نقاطه. التحويل نهائي ومش بيرجع، والمبلغ بيتضاف لمحفظة فودافون كاش المرتبطة بالرقم.")
        lines.append("")
        with db_conn() as conn:
            accs = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM accounts WHERE user_id=? AND points IS NOT NULL AND points > 0 ORDER BY points DESC, id ASC LIMIT 20",
                    (tid,),
                ).fetchall()
            ]
        if not accs:
            lines.append("ℹ️ مفيش حسابات عليها نقاط حالياً. افحص حساباتك الأول.")
            rows.append([InlineKeyboardButton("🚀 فحص جماعي", callback_data="menu:check")])
        else:
            for a in accs:
                label = f" — {a['label']}" if a.get("label") else ""
                btn = f"💰 {a['phone']}{label} ({fmt_num(a['points'])} نقطة)"
                if len(btn) > 58:
                    btn = btn[:57] + "…"
                rows.append([InlineKeyboardButton(btn, callback_data=f"acc:convert:{int(a['id'])}")])
    rows.append([InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_stats(q: Any, context: Any, user: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    s = accounts_summary(tid)
    by_status = s.get("by_status") or {}
    no_loyalty = int(by_status.get("no_loyalty", 0))
    ok_with = max(0, int(s.get("ok") or 0) - no_loyalty)
    lines = [
        "📊 <b>إحصائيات حساباتك</b>",
        "",
        f"📱 الإجمالي: <b>{fmt_num(s['total'])}</b>",
        f"✅ ناجح: <b>{fmt_num(s['ok'])}</b> (منهم بنقاط: {fmt_num(ok_with)} | بدون شكراً: {fmt_num(no_loyalty)})",
        f"❌ فاشل: <b>{fmt_num(s['failed'])}</b>",
        f"⏳ لم يُفحص: <b>{fmt_num(by_status.get('unchecked', 0))}</b>",
        f"⭐ مجموع النقاط: <b>{fmt_num(s['points_sum'])}</b>",
        f"💰 القيمة التقديرية: <b>{fmt_egp(s['egp_sum'])}</b> ج.م",
    ]
    if float(s.get("expiring_sum") or 0) > 0:
        lines.append(f"⌛ نقاط قرب الانتهاء: <b>{fmt_num(s['expiring_sum'])}</b>")
    lines.append(f"🕒 آخر فحص: {e(human_dt(s.get('last_checked')))}")
    top = top_accounts(tid, 3, True)
    if top:
        lines.append("")
        lines.append("🏆 <b>أعلى الحسابات نقاطاً:</b>")
        for i, a in enumerate(top, 1):
            lab = f" — {e(a['label'])}" if a.get("label") else ""
            lines.append(f"{i}. <code>{e(a['phone'])}</code>{lab}: <b>{fmt_num(a.get('points'))}</b> نقطة (~{fmt_egp(a.get('egp'))} ج.م)")
    fails = [(st, int(c)) for st, c in sorted(by_status.items(), key=lambda kv: -int(kv[1])) if st not in ("ok", "no_loyalty", "unchecked") and int(c) > 0]
    if fails:
        lines.append("")
        lines.append("⚠️ <b>أسباب الفشل:</b>")
        for st, c in fails[:8]:
            lines.append(f"• {e(STATUS_LABELS.get(st, st))}: {fmt_num(c)}")
    exp = expiring_accounts(tid, 3)
    if exp:
        lines.append("")
        lines.append("⌛ <b>نقاط قرب الانتهاء:</b>")
        for a in exp:
            lines.append(f"• <code>{e(a['phone'])}</code>: {fmt_num(a.get('points_to_expire'))} نقطة (تنتهي {e(a.get('points_expiry') or '—')})")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 حساباتي", callback_data="menu:accounts"), InlineKeyboardButton("🚀 فحص جماعي", callback_data="menu:check")],
        [InlineKeyboardButton("📤 تصدير", callback_data="menu:export"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=kb)


async def show_subscription(q: Any, context: Any, user: Dict[str, Any]) -> None:
    tid = int(user["telegram_id"])
    fresh = get_user(tid) or user
    until = parse_ts(fresh.get("subscription_until"))
    role = get_user_role(tid)
    max_acc = max_accounts_for(fresh)
    limit = daily_limit_for(fresh)
    used = get_daily_used(tid)
    allowed, why = user_can_convert(fresh)
    support = get_setting("support_username").strip().lstrip("@")
    channel = get_setting("channel_username").strip().lstrip("@")
    lines = [
        "💎 <b>الاشتراك والحدود</b>",
        "",
        f"👤 المستخدم: {e(fresh.get('first_name') or '—')} (<code>{tid}</code>)",
        f"🎭 الصلاحية: <b>{ {'owner': '👑 المالك', 'admin': '🛡 أدمن', 'user': '👤 مستخدم'}.get(role, role) }</b>",
    ]
    if until and until > now_cairo():
        left = until - now_cairo()
        lines.append(f"📅 حالة الاشتراك: <b>💎 مشترك</b> حتى {until:%Y-%m-%d %H:%M} (باقي {e(human_duration(left.total_seconds()))})")
    else:
        lines.append("📅 حالة الاشتراك: <b>" + ("🆓 استخدام مجاني" if get_bool_setting("free_mode") else "🔒 غير مشترك") + "</b>")
    lines += [
        "",
        "📱 أقصى عدد حسابات: <b>" + ("غير محدود" if max_acc <= 0 else fmt_num(max_acc)) + "</b>",
        "🔢 الحد اليومي للفحص: <b>" + ("غير محدود" if limit <= 0 else f"{fmt_num(limit)} (مستخدم {fmt_num(used)})") + "</b>",
        "💰 تحويل النقاط: <b>" + ("✅ متاح" if allowed else "❌ غير متاح") + "</b>" + ("" if allowed else f"\n   ℹ️ {e(why)}"),
        "🆓 الوضع المجاني العام: <b>" + ("مفعّل" if get_bool_setting("free_mode") else "متوقف") + "</b>",
    ]
    if support:
        lines.append(f"📩 الدعم: @{e(support)}")
    if channel:
        lines.append(f"📣 القناة: @{e(channel)}")
    lines.append("")
    lines.append("ℹ️ للاشتراك أو زيادة الحدود أو تفعيل التحويل تواصل مع الدعم.")
    await edit_or_send(
        q, context, "\n".join(lines),
        reply_markup=home_kb([[InlineKeyboardButton("📋 حساباتي", callback_data="menu:accounts")]]),
    )


async def show_batches_list(q: Any, context: Any, user: Dict[str, Any], page: int = 0) -> None:
    tid = int(user["telegram_id"])
    per_page = 5
    page = max(0, int(page or 0))
    items, total = list_batches(tid, page, per_page)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        items, total = list_batches(tid, page, per_page)
    lines = [
        "📦 <b>الدفعات</b>",
        f"📊 إجمالي دفعاتك: <b>{fmt_num(total)}</b>",
        "",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    if not items:
        lines.append("📭 مفيش دفعات لسه. ابدأ دفعة فحص جديدة من «🚀 فحص جماعي».")
    else:
        lines.append("اضغط على أي دفعة لعرض التفاصيل أو التحكم فيها:")
        for b in items:
            st = str(b.get("status") or "pending")
            icon = BATCH_STATUS_LABELS.get(st, st).split(" ", 1)[0]
            title = str(b.get("title") or "فحص")[:30]
            btn = f"{icon} #{int(b['id'])} • {b.get('processed', 0)}/{b.get('total', 0)} • {title}"
            if len(btn) > 58:
                btn = btn[:57] + "…"
            rows.append([InlineKeyboardButton(btn, callback_data=f"b:view:{int(b['id'])}")])
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"menu:batches:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"menu:batches:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton("🚀 دفعة جديدة", callback_data="menu:check"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


# ------------------------------ كولباكات القائمة ------------------------------
@guard_callback
async def menu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    data = q.data or ""
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else "main"
    clear_state(tid)
    if action == "quick":
        set_state(tid, flow="quick")
        await safe_answer(q, "⚡ ابعت الرقم أو الرقم,الباسورد")
        await edit_or_send(
            q, context,
            "⚡ <b>فحص سريع</b>\n\n"
            "ابعت في رسالة واحدة:\n"
            "• <code>الرقم,الباسورد</code> — لإضافة/تحديث الحساب وفحصه فوراً.\n"
            "• أو رقم متسجل عندك — لفحصه فوراً.\n\n"
            "مثال: <code>01012345678,MyPass123</code>",
            reply_markup=cancel_kb(),
        )
        return
    if action == "main":
        await safe_answer(q)
        text, kb = main_menu_screen(get_user(tid) or user)
        await edit_or_send(q, context, text, reply_markup=kb)
        return
    if action == "accounts":
        await safe_answer(q)
        await show_accounts_list(q, context, user, "all", 0)
        return
    if action == "check":
        await safe_answer(q)
        await show_check_menu(q, context, user)
        return
    if action == "import":
        await safe_answer(q)
        await show_import_menu(q, context, user)
        return
    if action == "export":
        await safe_answer(q)
        await show_export_menu(q, context, user)
        return
    if action == "convert":
        await safe_answer(q)
        await show_convert_menu(q, context, user)
        return
    if action == "batches":
        page = _int_or(parts[2] if len(parts) > 2 else 0, 0)
        await safe_answer(q)
        await show_batches_list(q, context, user, page)
        return
    if action == "stats":
        await safe_answer(q)
        await show_stats(q, context, user)
        return
    if action == "sub":
        await safe_answer(q)
        await show_subscription(q, context, user)
        return
    if action == "help":
        await safe_answer(q)
        await edit_or_send(
            q, context, HELP_TEXT,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="menu:main")]]),
        )
        return
    await safe_answer(q)
    text, kb = main_menu_screen(get_user(tid) or user)
    await edit_or_send(q, context, text, reply_markup=kb)


# ------------------------------ كولباكات الحسابات ------------------------------
@guard_callback
async def accounts_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    clear_state(tid)

    if action == "add":
        set_state(tid, flow="add", step="phone")
        await safe_answer(q, "➕ إضافة حساب")
        await edit_or_send(
            q, context,
            "➕ <b>إضافة حساب جديد</b>\n\n"
            "📱 ابعت <b>رقم الموبايل</b> المصري (11 رقم، يبدأ بـ 010/011/012/015).\n"
            "مثال: <code>01012345678</code>",
            reply_markup=cancel_kb(),
        )
        return

    if action == "list":
        flt = parts[2] if len(parts) > 2 else "all"
        page = _int_or(parts[3] if len(parts) > 3 else 0, 0)
        await safe_answer(q)
        await show_accounts_list(q, context, user, flt, page)
        return

    aid = _int_or(parts[2] if len(parts) > 2 else 0, 0)
    acc = await load_owned_account_or_alert(q, user, aid)
    if acc is None:
        return

    if action == "view":
        await safe_answer(q)
        fresh = get_account(aid) or acc
        await edit_or_send(q, context, format_account_card(fresh), reply_markup=account_actions_kb(fresh, user))
        return

    if action == "check":
        limit = daily_limit_for(user)
        if limit > 0 and get_daily_used(tid) >= limit:
            await safe_answer(q, f"⏳ وصلت للحد اليومي للفحص ({fmt_num(limit)} حساب/اليوم). جرّب بكرة أو فعّل الاشتراك.", show_alert=True)
            return
        await safe_answer(q, "🔍 جاري فحص الحساب...")
        await do_account_check(q, context, user, acc)
        return

    if action == "convert":
        await safe_answer(q)
        await show_convert_for_account(q, context, user, acc)
        return

    if action == "vouchers":
        await safe_answer(q, "🎟 جاري جلب القسائم...")
        await do_account_vouchers(q, context, user, acc)
        return

    if action == "tiers":
        await safe_answer(q)
        await show_account_tiers(q, context, user, acc)
        return

    if action == "rename":
        set_state(tid, flow="rename", acc_id=aid)
        await safe_answer(q)
        await edit_or_send(
            q, context,
            f"✏️ ابعت <b>الاسم الجديد</b> للحساب <code>{e(acc['phone'])}</code> (أقصى 40 حرف):",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:view:{aid}")]]),
        )
        return

    if action == "pass":
        set_state(tid, flow="changepass", acc_id=aid)
        await safe_answer(q)
        await edit_or_send(
            q, context,
            f"🔑 ابعت <b>كلمة المرور الجديدة</b> للحساب <code>{e(acc['phone'])}</code>.\n\n"
            "ℹ️ هيتم مسح الجلسة المحفوظة والحالة هترجع «لم يُفحص».",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:view:{aid}")]]),
        )
        return

    if action == "del":
        await safe_answer(q)
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ تأكيد الحذف", callback_data=f"acc:delok:{aid}"),
            InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:view:{aid}"),
        ]])
        await edit_or_send(
            q, context,
            f"🗑 <b>تأكيد حذف الحساب</b>\n\nهل أنت متأكد إنك عايز تحذف الحساب <code>{e(acc['phone'])}</code>؟\n"
            "الحساب ونتائجه هيتشالوا نهائياً.",
            reply_markup=kb,
        )
        return

    if action == "delok":
        await safe_answer(q, "🗑 جاري الحذف...")
        delete_account(aid)
        log_event(tid, "ACCOUNT_DELETE", f"acc={aid} phone={acc.get('phone')}")
        await edit_or_send(
            q, context,
            f"🗑 <b>تم حذف الحساب</b> <code>{e(acc['phone'])}</code>.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📋 حساباتي", callback_data="acc:list:all:0"),
                InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
            ]]),
        )
        return

    await safe_answer(q)


# ------------------------------ كولباكات الدفعات (إنشاء) ------------------------------
@guard_callback
async def batch_builder_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    scope = parts[2] if len(parts) > 2 else ""
    clear_state(tid)
    if scope not in ("unchecked", "failed", "with_points", "all"):
        await safe_answer(q, "❌ نطاق غير معروف.", show_alert=True)
        return
    scope_label = BATCH_SCOPE_LABELS.get(scope, scope)

    if action == "new":
        total = count_accounts(tid)
        cnt = total if scope == "all" else count_batch_scope(tid, scope)
        if cnt <= 0:
            await safe_answer(q, f"ℹ️ مفيش حسابات في «{scope_label}».", show_alert=True)
            return
        max_b = max(1, get_int_setting("max_batch_size", 5000))
        n = min(cnt, max_b)
        notes: List[str] = []
        limit = daily_limit_for(user)
        if limit > 0:
            remaining = max(0, limit - get_daily_used(tid))
            if remaining <= 0:
                await safe_answer(q, f"⏳ وصلت للحد اليومي للفحص ({fmt_num(limit)} حساب/اليوم).", show_alert=True)
                return
            if remaining < n:
                notes.append(f"⏳ الحد اليومي المتبقي: {fmt_num(remaining)} — الدفعة هتاخد {fmt_num(remaining)} حساب بس.")
                n = remaining
        if n < cnt and limit <= 0:
            notes.append(f"ℹ️ العدد أكبر من أقصى حجم للدفعة ({fmt_num(max_b)}) — الدفعة هتاخد أول {fmt_num(n)} حساب.")
        delay_ms = get_int_setting("check_delay_ms", 800)
        retries = get_int_setting("check_retries", 2)
        pause_after = get_int_setting("auto_pause_after_failures", 15)
        est_sec = n * (delay_ms / 1000.0 + 2.6)
        lines = [
            "🚀 <b>تأكيد بدء دفعة فحص</b>",
            "",
            f"📌 النطاق: <b>{e(scope_label)}</b>",
            f"🔢 عدد الحسابات في الدفعة: <b>{fmt_num(n)}</b>" + (f" (من أصل {fmt_num(cnt)})" if n != cnt else ""),
            f"⏱ التأخير بين كل حساب: <b>{fmt_num(delay_ms)}</b> ms",
            f"🔁 إعادة المحاولات للأخطاء المؤقتة: <b>{fmt_num(retries)}</b>",
            f"⏸ إيقاف تلقائي بعد: <b>{fmt_num(pause_after)}</b> خطأ مؤقت متتالي",
            f"🕒 الوقت التقديري: <b>{e(human_duration(est_sec))}</b> (تقريبي حسب سرعة استجابة فودافون)",
        ]
        if notes:
            lines.append("")
            lines.extend(notes)
        lines.append("")
        lines.append("الفحص هيبدأ فوراً بالتسلسل: حساب ورا حساب. تقدر توقف/تستكمل/تلغي من رسالة التقدّم.")
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚀 ابدأ الفحص الآن", callback_data=f"batch:go:{scope}")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="menu:check"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
        ])
        await safe_answer(q)
        await edit_or_send(q, context, "\n".join(lines), reply_markup=kb)
        return

    if action == "go":
        chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid
        message_id = int(q.message.message_id) if getattr(q, "message", None) is not None else None
        bid, err = create_batch(tid, scope, chat_id=chat_id, message_id=message_id)
        if bid is None:
            await safe_answer(q, "⚠️ تعذر بدء الدفعة", show_alert=True)
            await edit_or_send(
                q, context, f"⚠️ <b>تعذر بدء الدفعة</b>\n\n{e(err)}",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("⬅️ رجوع", callback_data="menu:check"),
                    InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
                ]]),
            )
            return
        batch = get_batch(bid)
        await safe_answer(q, f"🚀 بدأت الدفعة #{bid}")
        if batch is not None:
            text, kb = batch_screen(batch)
            await edit_or_send(q, context, text, reply_markup=kb)
        await BATCH_MANAGER.schedule()
        return

    await safe_answer(q)


# ------------------------------ كولباكات الاستيراد ------------------------------
@guard_callback
async def import_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    action = ((q.data or "").split(":") + [""])[1]
    if action == "file":
        set_state(tid, flow="import_file")
        await safe_answer(q)
        await edit_or_send(
            q, context,
            "📄 <b>رفع ملف حسابات</b>\n\n"
            "ابعت الملف دلوقتي كـ <b>Document</b> (مش صورة) — الأنواع: TXT / CSV / TSV / JSON / DB / XLSX.\n\n"
            "• الملف أقصى حجم 25 ميجا.\n"
            "• لو الملف CSV/TXT: كل سطر <code>الرقم,الباسورد,اسم اختياري</code>.\n"
            "• ممكن يكون فيه صف عناوين أعمدة (phone, password, label) وهيتعرف عليه تلقائياً.\n\n"
            "⏳ مستني الملف...",
            reply_markup=cancel_kb("menu:import", "❌ إلغاء"),
        )
        return
    if action == "text":
        set_state(tid, flow="import_text")
        await safe_answer(q)
        await edit_or_send(
            q, context,
            "📝 <b>لصق نص حسابات</b>\n\n"
            "ابعت دلوقتي رسالة فيها الحسابات، كل حساب في سطر:\n"
            "<code>الرقم,الباسورد,اسم اختياري</code>\n"
            "أو <code>الرقم:الباسورد</code> أو <code>الرقم الباسورد</code>.\n\n"
            "مثال:\n<code>01012345678,Pass1234,حساب أحمد\n01112345678,Pass5678</code>\n\n"
            "ممكن تلصق لحد 1000+ سطر مرة واحدة.\n⏳ مستني النص...",
            reply_markup=cancel_kb("menu:import", "❌ إلغاء"),
        )
        return
    await safe_answer(q)
    await show_import_menu(q, context, user)


# ------------------------------ كولباكات التصدير ------------------------------
@guard_callback
async def export_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    parts = (q.data or "").split(":")
    fmt = parts[1] if len(parts) > 1 else "csv"
    kind = parts[2] if len(parts) > 2 else "all"
    if fmt not in ("csv", "json"):
        fmt = "csv"
    if kind not in ("all", "points", "failed"):
        kind = "all"
    clear_state(tid)
    await safe_answer(q, "⏳ جاري تجهيز الملف...")
    chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid
    try:
        path, count = await asyncio.to_thread(write_export_file, tid, kind, fmt)
    except Exception as exc:
        logger.exception("[EXPORT] failed")
        await send_screen(context, chat_id, f"❌ تعذر تجهيز ملف التصدير: {e(safe_text(exc, 160))}")
        return
    if count <= 0:
        await send_screen(
            context, chat_id,
            "ℹ️ مفيش حسابات في النوع ده للتصدير. جرّب نوع تاني أو افحص حساباتك الأول.",
            reply_markup=home_kb([[InlineKeyboardButton("📤 صفحة التصدير", callback_data="menu:export")]]),
        )
        return
    kind_label = {"all": "كل الحسابات", "points": "أصحاب النقاط", "failed": "الحسابات الفاشلة"}.get(kind, kind)
    caption = f"📤 تصدير {kind_label} — {count} حساب — {ts_str()} — {fmt.upper()}"
    ok = await send_document_file(context.bot, chat_id, path, caption)
    if not ok:
        await send_screen(context, chat_id, "❌ تعذر إرسال الملف على تيليجرام. جرّب تاني.")

# ==============================================================================
#  14) كولباكات تشغيل الدفعات + تنفيذ التحويل
# ==============================================================================
@guard_callback
async def batch_runtime_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    bid = _int_or(parts[2] if len(parts) > 2 else 0, 0)
    clear_state(tid)
    batch = get_batch(bid)
    if not batch:
        await safe_answer(q, "❌ الدفعة غير موجودة.", show_alert=True)
        return
    if int(batch.get("user_id") or 0) != tid and not is_admin_user(tid):
        await safe_answer(q, "❌ الدفعة دي مش بتاعتك.", show_alert=True)
        return
    chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid

    if action == "pause":
        ok, msg = request_pause(bid)
        await safe_answer(q, msg, show_alert=not ok)
        if ok:
            log_event(tid, "BATCH_PAUSE", f"batch={bid}")
            await edit_batch_card(context.bot, bid)
            updated = get_batch(bid)
            if updated is not None:
                text, kb = batch_screen(updated)
                await edit_or_send(q, context, text, reply_markup=kb)
        return

    if action == "resume":
        ok, msg = request_resume(bid)
        await safe_answer(q, msg, show_alert=not ok)
        if ok:
            log_event(tid, "BATCH_RESUME", f"batch={bid}")
            updated = get_batch(bid)
            if updated is not None:
                text, kb = batch_screen(updated)
                await edit_or_send(q, context, text, reply_markup=kb)
            await BATCH_MANAGER.schedule()
        return

    if action == "cancel":
        ok, msg = request_cancel(bid)
        await safe_answer(q, msg, show_alert=True)
        if ok:
            log_event(tid, "BATCH_CANCEL", f"batch={bid}")
            await edit_batch_card(context.bot, bid)
            updated = get_batch(bid)
            if updated is not None:
                text, kb = batch_screen(updated)
                await edit_or_send(q, context, text, reply_markup=kb)
            await BATCH_MANAGER.schedule()
        return

    if action in ("view", "refresh"):
        await safe_answer(q)
        updated = get_batch(bid) or batch
        text, kb = batch_screen(updated)
        await edit_or_send(q, context, text, reply_markup=kb)
        return

    if action == "csv":
        await safe_answer(q, "📤 جاري تجهيز الملف...")
        await send_chat_action(context, chat_id, ChatAction.UPLOAD_DOCUMENT)
        try:
            path, count = await asyncio.to_thread(write_batch_export_file, bid)
        except Exception as exc:
            logger.exception("[BATCH] csv export failed")
            await send_screen(context, chat_id, f"❌ تعذر تجهيز الملف: {e(safe_text(exc, 150))}")
            return
        if count <= 0:
            await send_screen(context, chat_id, "ℹ️ الدفعة لسه مفيش فيها نتائج.")
            return
        if not await send_document_file(context.bot, chat_id, path, f"📤 نتائج الدفعة #{bid} — {count} حساب — {ts_str()}"):
            await send_screen(context, chat_id, "❌ تعذر إرسال الملف على تيليجرام. جرّب تاني.")
        return

    await safe_answer(q)


@guard_callback
async def convert_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    aid = _int_or(parts[2] if len(parts) > 2 else 0, 0)
    idx = _int_or(parts[3] if len(parts) > 3 else -1, -1)
    clear_state(tid)
    if action not in ("ask", "go"):
        await safe_answer(q)
        return
    allowed, why = user_can_convert(user)
    if not allowed:
        await safe_answer(q, why, show_alert=True)
        return
    acc = get_account(aid)
    if not acc or int(acc.get("user_id") or 0) != tid:
        await safe_answer(q, "❌ الحساب غير موجود أو مش بتاعك.", show_alert=True)
        return
    tiers = account_tiers(acc)
    valid = [
        t for t in tiers
        if str(t.get("tier_id") or "").strip() and _to_float(t.get("egp")) and float(t.get("egp") or 0) > 0 and not t.get("estimated")
    ]
    if idx < 0 or idx >= len(valid):
        await safe_answer(q, "⚠️ الشرائح اتغيرت. هنعرض عليك الاختيارات المحدثة.", show_alert=True)
        await show_convert_for_account(q, context, get_user(tid) or user, acc)
        return
    tier = valid[idx]
    tier_id = str(tier.get("tier_id"))
    need = float(tier.get("from_points") or 0)
    egp = float(tier.get("egp") or 0)
    tier_label = f"{fmt_num(need)} نقطة = {fmt_egp(egp)} ج.م"
    cur_points = float(acc.get("points") or 0)
    if cur_points < need:
        await safe_answer(
            q, f"⚠️ رصيد النقاط مش كفاية للشريحة دي (محتاج {fmt_num(need)} نقطة). اعمل فحص لتحديث الرصيد.", show_alert=True,
        )
        await show_convert_for_account(q, context, get_user(tid) or user, acc)
        return
    chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid
    if action == "ask":
        # خطوة تأكيد إجبارية قبل التحويل النهائي (مش ممكن التراجع فيه)
        await safe_answer(q)
        await edit_or_send(
            q, context,
            "⚠️ <b>تأكيد تحويل النقاط إلى فلوس</b>\n\n"
            f"📱 الحساب: <code>{e(acc['phone'])}</code>\n"
            f"🎁 الشريحة: <b>{e(tier_label)}</b>\n"
            f"⭐ رصيدك الحالي: <b>{fmt_num(cur_points)}</b> نقطة\n"
            f"⭐ المتوقع بعد التحويل: <b>{fmt_num(max(0.0, cur_points - need))}</b> نقطة\n"
            f"💰 المبلغ: <b>{fmt_egp(egp)}</b> ج.م على محفظة فودافون كاش\n\n"
            "⚠️ <b>تنبيه مهم:</b> التحويل نهائي ومش ممكن التراجع فيه، والمبلغ بيتضاف لمحفظة "
            "فودافون كاش المرتبطة بالرقم (لازم تكون مفعّلة).\n\n"
            "لو متأكد اضغط «✅ تأكيد التحويل»:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ تأكيد التحويل", callback_data=f"conv:go:{aid}:{idx}")],
                [
                    InlineKeyboardButton("❌ إلغاء", callback_data=f"acc:convert:{aid}"),
                    InlineKeyboardButton("⬅️ رجوع للحساب", callback_data=f"acc:view:{aid}"),
                ],
            ]),
        )
        return
    await safe_answer(q, "⏳ جاري تنفيذ التحويل...")
    await edit_or_send(
        q, context,
        f"⏳ <b>جاري تحويل {fmt_num(need)} نقطة إلى {fmt_egp(egp)} ج.م</b>\n"
        f"📱 الحساب: <code>{e(acc['phone'])}</code>\n\nمن فضلك استنى...",
    )
    await send_chat_action(context, chat_id)
    try:
        res = await asyncio.wait_for(convert_points_to_emoney(acc, tier_id), timeout=95)
    except asyncio.TimeoutError:
        res = {
            "ok": False, "status": "timeout",
            "message": "انتهت المهلة (Timeout) — فودافون مردتش. راجع الحساب (اعمل فحص) قبل أي محاولة تانية.",
        }
    except Exception as exc:
        logger.exception("[CONVERT] failed acc=%s", aid)
        res = {"ok": False, "status": "error", "message": f"خطأ غير متوقع: {type(exc).__name__}: {safe_text(exc, 120)}"}
    ok = bool(res.get("ok"))
    try:
        record_conversion(
            user_id=tid,
            account_id=aid,
            phone=str(acc.get("phone") or ""),
            tier_id=tier_id,
            tier_label=tier_label,
            points_before=res.get("points_before", acc.get("points")),
            points_after=res.get("points_after"),
            egp=egp if ok else None,
            status=str(res.get("status") or ("converted" if ok else "error")),
            message=str(res.get("message") or ""),
        )
    except Exception:
        logger.exception("[CONVERT] record failed")
    if ok:
        pa = res.get("points_after")
        text = (
            "✅ <b>تم التحويل بنجاح!</b>\n\n"
            f"📱 الحساب: <code>{e(acc['phone'])}</code>\n"
            f"🎁 الشريحة: {e(tier_label)}\n"
            f"⭐ النقاط قبل: <b>{fmt_num(res.get('points_before', acc.get('points')))}</b>\n"
            f"⭐ النقاط بعد: <b>{fmt_num(pa) if pa is not None else '—'}</b>\n"
            f"💰 المبلغ المحوّل: <b>{fmt_egp(egp)}</b> ج.م\n\n"
            "ℹ️ المبلغ بيتضاف لمحفظة فودافون كاش المرتبطة بالرقم (ممكن يتأخر ظهوره لحظات).\n"
            "ℹ️ اضغط «عرض الحساب» للتأكد من الرصيد المحدّث."
        )
        if res.get("message"):
            text += f"\n\n📝 {e(safe_text(res['message'], 200))}"
    else:
        text = (
            "❌ <b>فشل التحويل</b>\n\n"
            f"📱 الحساب: <code>{e(acc['phone'])}</code>\n"
            f"🎁 الشريحة: {e(tier_label)}\n\n"
            f"⚠️ {e(safe_text(res.get('message') or 'سبب غير معروف', 400))}\n\n"
            "ℹ️ لو النقاط اتخصمت والمبلغ مظهرش، استنى شوية واعمل فحص قبل أي محاولة تانية."
        )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 عرض الحساب", callback_data=f"acc:view:{aid}"),
            InlineKeyboardButton("📋 حساباتي", callback_data="acc:list:all:0"),
        ],
        [InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ])
    await edit_or_send(q, context, text, reply_markup=kb)

# ==============================================================================
#  15) لوحة التحكم — الشاشات والأدوات
# ==============================================================================
BOT_START_TIME = time.time()
SUB_DAYS_OPTIONS = [1, 7, 14, 30, 90, 180, 365]


def setting_group_of(key: str) -> str:
    for grp, keys in SETTING_GROUPS.items():
        if key in keys:
            return grp
    return "general"


def setting_is_on(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "on", "yes", "نعم", "تشغيل")


def setting_display(key: str, value: str) -> str:
    rule = SETTING_RULES.get(key, {})
    if rule.get("type") == "bool":
        return "✅ مفعّل" if setting_is_on(value) else "❌ متوقف"
    if value == "":
        return "—"
    if key == "single_proxy_url":
        value = mask_proxy_url(value)
    return e(safe_text(value, 70))


def validate_setting_value(key: str, raw: str) -> Tuple[bool, str, str]:
    rule = SETTING_RULES.get(key)
    if not rule:
        return False, "", "إعداد غير معروف."
    typ = rule.get("type")
    text = str(raw or "").strip()
    if typ == "int":
        cleaned = text.replace(",", "").replace("٬", "").replace(" ", "")
        try:
            num = int(cleaned)
        except Exception:
            return False, "", "❌ لازم تكتب رقم صحيح (مثال: 800)."
        lo = int(rule.get("min", -10**9))
        hi = int(rule.get("max", 10**9))
        if num < lo or num > hi:
            return False, "", f"❌ القيمة لازم تكون بين {fmt_num(lo)} و {fmt_num(hi)}."
        return True, str(num), ""
    if typ == "enum":
        values = list(rule.get("values") or [])
        if text in values:
            return True, text, ""
        return False, "", "❌ القيم المسموحة: " + " / ".join(values)
    if typ == "text":
        # كلمات التفريغ الموحّدة (نقطة / مسح) تتحول لقيمة فاضية
        if text in (".", "مسح", "تفريغ", "clear", "-"):
            text = ""
        if key in ("support_username", "channel_username"):
            text = text.lstrip("@").strip()
            if text and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,63}", text):
                return False, "", "❌ اسم المستخدم لازم يبدأ بحرف إنجليزي ويحتوي حروف/أرقام/underscore فقط (بدون @)."
            return True, text, ""
        if key == "single_proxy_url" and text:
            err = proxy_url_error(text)
            if err:
                return False, "", err
            return True, text, ""
        max_len = int(rule.get("max_len", 500))
        if len(text) > max_len:
            return False, "", f"❌ أقصى طول {fmt_num(max_len)} حرف."
        return True, text, ""
    return False, "", "❌ نوع الإعداد غير مدعوم."


def can_manage_user(actor_tid: int, target: Optional[Dict[str, Any]]) -> bool:
    if not target:
        return False
    if int(target.get("telegram_id") or 0) == int(actor_tid):
        return False
    actor_role = get_user_role(int(actor_tid))
    if actor_role == "owner":
        return True
    if actor_role == "admin":
        return str(target.get("role") or "user") == "user"
    return False


def mask_proxy_url(url: str) -> str:
    try:
        parsed = urlparse(str(url))
        scheme = parsed.scheme or "http"
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        creds = "***@" if (parsed.username or parsed.password) else ""
        return f"{scheme}://{creds}{host}{port}"
    except Exception:
        return safe_text(url, 40)


def admin_home_screen(user: Dict[str, Any]) -> Tuple[str, InlineKeyboardMarkup]:
    uc = count_users()
    s = accounts_summary(None)
    active_batches = count_active_batches()
    uptime = time.time() - BOT_START_TIME
    text = (
        f"🛠 <b>لوحة التحكم — {APP_NAME}</b>\n"
        f"👤 أنت: {e(user.get('first_name') or '')} (<code>{int(user['telegram_id'])}</code>) | 👑 المالك: <code>{OWNER_ID or '—'}</code>\n"
        f"⏱ مدة التشغيل: {e(human_duration(uptime))}\n\n"
        f"👥 المستخدمون: <b>{fmt_num(uc['total'])}</b> — نشط اليوم: {fmt_num(uc['active_today'])} | مشتركين: {fmt_num(uc['subs'])} | محظور: {fmt_num(uc['banned'])} | أدمن: {fmt_num(uc['admins'])}\n"
        f"📱 الحسابات: <b>{fmt_num(s['total'])}</b> — ✅ {fmt_num(s['ok'])} | ❌ {fmt_num(s['failed'])} | ⏳ {fmt_num(s['by_status'].get('unchecked', 0))}\n"
        f"⭐ إجمالي النقاط: <b>{fmt_num(s['points_sum'])}</b> | 💰 <b>{fmt_egp(s['egp_sum'])}</b> ج.م\n"
        f"📦 دفعات شغالة/في الانتظار: <b>{fmt_num(active_batches)}</b>\n"
        f"🆓 الوضع المجاني: <b>{'مفعّل' if get_bool_setting('free_mode') else 'متوقف'}</b> | 🛠 الصيانة: <b>{'مفعّلة' if get_bool_setting('maintenance_mode') else 'متوقفة'}</b>\n"
        f"💰 التحويل: <b>{'مفعّل' if get_bool_setting('conversion_enabled') else 'متوقف'}</b> | للمستخدمين العاديين: <b>{'مسموح' if get_bool_setting('allow_user_conversion') else 'ممنوع'}</b>"
    )
    rows: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton("👥 المستخدمون", callback_data="adm:users:0"), InlineKeyboardButton("📊 الإحصائيات", callback_data="adm:stats")],
        [InlineKeyboardButton("⚙️ الإعدادات", callback_data="adm:set"), InlineKeyboardButton("🔌 البروكسيات", callback_data="adm:px")],
        [InlineKeyboardButton("📦 كل الدفعات", callback_data="adm:batches:0"), InlineKeyboardButton("🎁 سجل التحويلات", callback_data="adm:convs:0")],
        [InlineKeyboardButton("📣 إرسال جماعي", callback_data="adm:bcs"), InlineKeyboardButton("💾 نسخة احتياطية", callback_data="adm:backup")],
        [InlineKeyboardButton("🧰 أدوات وتحكم", callback_data="adm:tools"), InlineKeyboardButton("📝 السجلات", callback_data="adm:logs:0")],
        [InlineKeyboardButton("🩺 تشخيص النظام", callback_data="adm:diag")],
        [InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="menu:main")],
    ]
    return text, InlineKeyboardMarkup(rows)


def admin_stats_screen() -> Tuple[str, InlineKeyboardMarkup]:
    uc = count_users()
    s = accounts_summary(None)
    by_status = s.get("by_status") or {}
    with db_conn() as conn:
        conv_total = int(conn.execute("SELECT COUNT(*) FROM conversions").fetchone()[0])
        conv_ok = int(conn.execute("SELECT COUNT(*) FROM conversions WHERE status='converted'").fetchone()[0])
        batches_total = int(conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0])
        proxies_total = int(conn.execute("SELECT COUNT(*) FROM proxies").fetchone()[0])
        proxies_enabled = int(conn.execute("SELECT COUNT(*) FROM proxies WHERE enabled=1").fetchone()[0])
        top_users = conn.execute(
            "SELECT u.telegram_id AS tid, u.username AS username, u.first_name AS first_name, u.role AS role, "
            "COUNT(a.id) AS accs, "
            "COALESCE(SUM(CASE WHEN a.points IS NOT NULL AND a.points > 0 THEN a.points ELSE 0 END), 0) AS pts, "
            "COALESCE(SUM(CASE WHEN a.egp IS NOT NULL AND a.egp > 0 THEN a.egp ELSE 0 END), 0) AS egp "
            "FROM users u LEFT JOIN accounts a ON a.user_id = u.telegram_id "
            "GROUP BY u.telegram_id ORDER BY pts DESC, accs DESC LIMIT 8"
        ).fetchall()
    lines = [
        "📊 <b>إحصائيات البوت الشاملة</b>",
        "",
        f"👥 المستخدمون: <b>{fmt_num(uc['total'])}</b> (نشط اليوم: {fmt_num(uc['active_today'])} | مشتركين: {fmt_num(uc['subs'])} | محظور: {fmt_num(uc['banned'])})",
        f"📱 الحسابات: <b>{fmt_num(s['total'])}</b> | تم فحصها: <b>{fmt_num(s['checked'])}</b>",
        f"✅ ناجح: <b>{fmt_num(s['ok'])}</b> (بدون شكراً: {fmt_num(by_status.get('no_loyalty', 0))}) | ❌ فاشل: <b>{fmt_num(s['failed'])}</b> | ⏳ لم يُفحص: <b>{fmt_num(by_status.get('unchecked', 0))}</b>",
        f"⭐ إجمالي النقاط: <b>{fmt_num(s['points_sum'])}</b> | 💰 <b>{fmt_egp(s['egp_sum'])}</b> ج.م",
        "",
        "⚠️ <b>توزيع الحالات:</b>",
    ]
    for st, cnt in sorted(by_status.items(), key=lambda kv: -int(kv[1])):
        if int(cnt) <= 0:
            continue
        lines.append(f"• {e(STATUS_LABELS.get(st, st))}: {fmt_num(cnt)}")
    lines += [
        "",
        f"📦 الدفعات: <b>{fmt_num(batches_total)}</b> (شغالة/منتظرة: {fmt_num(count_active_batches())})",
        f"🔌 البروكسيات: <b>{fmt_num(proxies_enabled)}</b> مفعّل من {fmt_num(proxies_total)}",
        f"💰 التحويلات: <b>{fmt_num(conv_total)}</b> (ناجحة: {fmt_num(conv_ok)})",
        "",
        "🏆 <b>أعلى المستخدمين بالنقاط:</b>",
    ]
    for u in top_users:
        uname = f"@{e(u['username'])}" if u["username"] else e(u["first_name"] or "—")
        lines.append(
            f"• <code>{int(u['tid'])}</code> {uname}: {fmt_num(u['accs'])} حساب | ⭐ {fmt_num(u['pts'])} | 💰 {fmt_egp(u['egp'])} ج.م"
        )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"),
        InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
    ]])
    return "\n".join(lines), kb


async def show_admin_home(q: Any, context: Any, user: Dict[str, Any]) -> None:
    text, kb = admin_home_screen(user)
    await edit_or_send(q, context, text, reply_markup=kb)


async def show_admin_stats(q: Any, context: Any) -> None:
    text, kb = admin_stats_screen()
    await edit_or_send(q, context, text, reply_markup=kb)


async def show_admin_users(q: Any, context: Any, page: int = 0) -> None:
    per_page = 6
    page = max(0, int(page or 0))
    users, total = list_users(page, per_page)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        users, total = list_users(page, per_page)
    lines = [
        "👥 <b>المستخدمون</b>",
        f"📊 الإجمالي: <b>{fmt_num(total)}</b> — صفحة {page + 1}/{pages}",
        "",
        "اضغط على أي مستخدم لعرض تفاصيله والتحكم فيه:",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    for u in users:
        role = str(u.get("role") or "user")
        icon = {"owner": "👑", "admin": "🛡"}.get(role, "👤")
        flags = ""
        if int(u.get("is_banned") or 0) == 1:
            flags += " 🚫"
        if is_subscribed(u):
            flags += " 💎"
        if int(u.get("can_convert") or 0) == 1:
            flags += " 💰"
        name = (u.get("first_name") or "").strip() or "—"
        username = f"@{u['username']}" if u.get("username") else "—"
        btn = f"{icon} {int(u['telegram_id'])} • {name} ({username}){flags}"
        if len(btn) > 58:
            btn = btn[:57] + "…"
        rows.append([InlineKeyboardButton(btn, callback_data=f"adm:u:{int(u['telegram_id'])}:{page}")])
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"adm:users:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"adm:users:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_user(q: Any, context: Any, actor: Dict[str, Any], target_tid: int, page: int = 0) -> None:
    actor_tid = int(actor["telegram_id"])
    target = get_user(int(target_tid))
    if not target:
        await edit_or_send(
            q, context, "❌ المستخدم غير موجود.",
            reply_markup=home_kb([[InlineKeyboardButton("⬅️ المستخدمون", callback_data="adm:users:0")]]),
        )
        return
    role = str(target.get("role") or "user")
    s = accounts_summary(int(target_tid))
    with db_conn() as conn:
        batches_cnt = int(conn.execute("SELECT COUNT(*) FROM batches WHERE user_id=?", (int(target_tid),)).fetchone()[0])
        conv_ok = int(conn.execute("SELECT COUNT(*) FROM conversions WHERE user_id=? AND status='converted'", (int(target_tid),)).fetchone()[0])
    until = parse_ts(target.get("subscription_until"))
    if until and until > now_cairo():
        sub_txt = f"💎 مشترك حتى {until:%Y-%m-%d %H:%M}"
    else:
        sub_txt = "غير مشترك"
    lines = [
        f"👤 <b>تفاصيل المستخدم</b> <code>{int(target_tid)}</code>",
        "",
        f"📛 الاسم: {e(target.get('first_name') or '—')} | 🔗 اليوزر: {('@' + e(target['username'])) if target.get('username') else '—'}",
        f"🎭 الصلاحية: <b>{ {'owner': '👑 المالك', 'admin': '🛡 أدمن', 'user': '👤 مستخدم'}.get(role, role) }</b>",
        f"📅 الاشتراك: <b>{e(sub_txt)}</b>",
        f"🚫 محظور: <b>{'نعم' if int(target.get('is_banned') or 0) == 1 else 'لا'}</b> | 💰 صلاحية التحويل: <b>{'✅ نعم' if int(target.get('can_convert') or 0) == 1 else '❌ لا'}</b>",
        f"🕒 آخر نشاط: {e(human_dt(target.get('last_active')))} | 📅 التسجيل: {e(human_dt(target.get('created_at')))}",
        "",
        f"📱 الحسابات: <b>{fmt_num(s['total'])}</b> (✅ {fmt_num(s['ok'])} | ❌ {fmt_num(s['failed'])} | ⏳ {fmt_num(s['by_status'].get('unchecked', 0))})",
        f"⭐ النقاط: <b>{fmt_num(s['points_sum'])}</b> | 💰 <b>{fmt_egp(s['egp_sum'])}</b> ج.م",
        f"📦 الدفعات: <b>{fmt_num(batches_cnt)}</b> | 💸 تحويلات ناجحة: <b>{fmt_num(conv_ok)}</b>",
        f"🔢 فحوصات النهارده: <b>{fmt_num(get_daily_used(int(target_tid)))}</b>",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    can_manage = can_manage_user(actor_tid, target)
    if can_manage:
        banned = int(target.get("is_banned") or 0) == 1
        rows.append([
            InlineKeyboardButton("✅ فك الحظر" if banned else "🚫 حظر", callback_data=f"adm:uban:{int(target_tid)}:{page}"),
            InlineKeyboardButton("💎 الاشتراك", callback_data=f"adm:usub:{int(target_tid)}:{page}"),
        ])
        rows.append([
            InlineKeyboardButton(
                "💰 إلغاء صلاحية التحويل" if int(target.get("can_convert") or 0) == 1 else "💰 منح صلاحية التحويل",
                callback_data=f"adm:uconv:{int(target_tid)}:{page}",
            )
        ])
    if get_user_role(actor_tid) == "owner" and int(target_tid) != actor_tid and role != "owner":
        rows.append([InlineKeyboardButton(
            "🛡 تنزيل لمستخدم" if role == "admin" else "🛡 ترقية لأدمن",
            callback_data=f"adm:urole:{int(target_tid)}:{page}",
        )])
    rows.append([
        InlineKeyboardButton("🔄 تحديث", callback_data=f"adm:u:{int(target_tid)}:{page}"),
        InlineKeyboardButton("⬅️ المستخدمون", callback_data=f"adm:users:{page}"),
    ])
    rows.append([InlineKeyboardButton("🏠 لوحة التحكم", callback_data="adm:home")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_user_sub(q: Any, context: Any, actor: Dict[str, Any], target_tid: int, page: int = 0) -> None:
    actor_tid = int(actor["telegram_id"])
    target = get_user(int(target_tid))
    if not target:
        await edit_or_send(q, context, "❌ المستخدم غير موجود.", reply_markup=home_kb())
        return
    until = parse_ts(target.get("subscription_until"))
    sub_txt = f"💎 مشترك حتى {until:%Y-%m-%d %H:%M}" if (until and until > now_cairo()) else "غير مشترك"
    lines = [
        f"💎 <b>اشتراك المستخدم</b> <code>{int(target_tid)}</code>",
        f"📛 {e(target.get('first_name') or '—')} | 🔗 {('@' + e(target['username'])) if target.get('username') else '—'}",
        f"📅 الحالة الحالية: <b>{e(sub_txt)}</b>",
        "",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    if can_manage_user(actor_tid, target):
        lines.append("اختار مدة الإضافة (بتتضاف على الاشتراك الحالي لو لسه شغال):")
        day_row: List[InlineKeyboardButton] = []
        for d in SUB_DAYS_OPTIONS:
            day_row.append(InlineKeyboardButton(f"+{d} يوم", callback_data=f"adm:usubd:{int(target_tid)}:{d}:{page}"))
            if len(day_row) == 4:
                rows.append(day_row)
                day_row = []
        if day_row:
            rows.append(day_row)
        rows.append([InlineKeyboardButton("🗑 إلغاء الاشتراك نهائياً", callback_data=f"adm:usubr:{int(target_tid)}:{page}")])
    else:
        lines.append("ℹ️ مش مسموح لك بتعديل اشتراك المستخدم ده (أدمن يقدر يعدّل المستخدمين العاديين فقط، والمالك يقدر يعدّل الجميع ما عدا نفسه).")
    rows.append([InlineKeyboardButton("⬅️ رجوع للمستخدم", callback_data=f"adm:u:{int(target_tid)}:{page}"), InlineKeyboardButton("🏠 لوحة التحكم", callback_data="adm:home")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


def settings_groups_screen() -> Tuple[str, InlineKeyboardMarkup]:
    lines = [
        "⚙️ <b>إعدادات البوت</b>",
        "",
        "اختار القسم اللي عايز تعدّل إعداداته:",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    for grp, title in SETTING_GROUP_TITLES.items():
        keys = SETTING_GROUPS.get(grp, [])
        lines.append(f"• {e(title)}: {len(keys)} إعداد")
        rows.append([InlineKeyboardButton(title, callback_data=f"adm:setg:{grp}")])
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def settings_group_screen(group: str) -> Tuple[str, InlineKeyboardMarkup]:
    if group not in SETTING_GROUPS:
        group = "general"
    title = SETTING_GROUP_TITLES.get(group, group)
    lines = [
        f"⚙️ <b>{e(title)}</b>",
        "",
        "اضغط على أي إعداد لتعديله. الإعدادات ✅/❌ بتتغير بضغطة واحدة، والباقي هيطلب منك القيمة الجديدة.",
        "",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    for key in SETTING_GROUPS[group]:
        rule = SETTING_RULES.get(key, {})
        val = get_setting(key, DEFAULT_SETTINGS.get(key, ""))
        label = str(rule.get("label") or key)
        if rule.get("type") == "bool":
            on = setting_is_on(val)
            lines.append(f"• <b>{e(label)}</b>: {'✅ مفعّل' if on else '❌ متوقف'}")
            rows.append([InlineKeyboardButton(f"{'✅' if on else '❌'} {label}", callback_data=f"adm:setk:{key}")])
        else:
            display_val = mask_proxy_url(val) if (key == "single_proxy_url" and val != "") else val
            shown_text = safe_text(display_val, 70) if display_val != "" else "—"
            lines.append(f"• <b>{e(label)}</b>: <code>{e(shown_text)}</code>")
            btn_val = safe_text(display_val, 24) if display_val != "" else "—"
            btn_txt = f"✏️ {label}: {btn_val}"
            if len(btn_txt) > 60:
                btn_txt = btn_txt[:59] + "…"
            rows.append([InlineKeyboardButton(btn_txt, callback_data=f"adm:setk:{key}")])
        hint = str(rule.get("hint") or "").strip()
        if hint and rule.get("type") != "bool":
            lines.append(f"   <i>{e(hint)}</i>")
    rows.append([
        InlineKeyboardButton("⬅️ رجوع للإعدادات", callback_data="adm:set"),
        InlineKeyboardButton("🏠 لوحة التحكم", callback_data="adm:home"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def show_admin_settings_groups(q: Any, context: Any) -> None:
    text, kb = settings_groups_screen()
    await edit_or_send(q, context, text, reply_markup=kb)


async def show_admin_settings_group(q: Any, context: Any, group: str) -> None:
    text, kb = settings_group_screen(group)
    await edit_or_send(q, context, text, reply_markup=kb)


async def show_admin_proxies(q: Any, context: Any) -> None:
    proxies = list_proxies()
    single = get_setting("single_proxy_url").strip()
    env_proxy = VODAFONE_PROXY.strip()
    lines = [
        "🔌 <b>إدارة البروكسيات</b>",
        "",
        f"• استخدام قائمة البروكسيات: <b>{'✅ مفعّل' if get_bool_setting('use_proxy_pool') else '❌ متوقف'}</b>",
        f"• بروكسي إعدادات (single_proxy_url): <b>{e(mask_proxy_url(single)) if single else '—'}</b>",
        f"• بروكسي البيئة (VODAFONE_PROXY): <b>{'موجود ✅' if env_proxy else '—'}</b>",
        f"• عدد البروكسيات في القائمة: <b>{fmt_num(len(proxies))}</b>",
        "",
        "ملاحظة: لو القائمة مفعّلة، كل حساب بياخد بروكسي من القائمة (الأقل فشلاً)؛ وإلا يُستخدم بروكسي الحساب ثم البروكسي الفردي/البيئة.",
        "",
    ]
    rows: List[List[InlineKeyboardButton]] = []
    for p in proxies:
        enabled = int(p.get("enabled") or 0) == 1
        label = mask_proxy_url(str(p.get("url") or ""))
        if len(label) > 34:
            label = label[:33] + "…"
        stats = f"✅{int(p.get('success_count') or 0)} / ❌{int(p.get('fail_count') or 0)}"
        rows.append([
            InlineKeyboardButton(f"{'✅' if enabled else '❌'} #{int(p['id'])} {label} ({stats})", callback_data=f"adm:pxt:{int(p['id'])}"),
            InlineKeyboardButton("🗑", callback_data=f"adm:pxd:{int(p['id'])}"),
        ])
    if not proxies:
        lines.append("📭 مفيش بروكسيات مضافة في القائمة.")
    rows.append([InlineKeyboardButton("➕ إضافة بروكسي", callback_data="adm:pxa"), InlineKeyboardButton("🔄 تحديث", callback_data="adm:px")])
    rows.append([
        InlineKeyboardButton("⚙️ إعدادات البروكسي", callback_data="adm:setk:use_proxy_pool"),
        InlineKeyboardButton("🔗 بروكسي واحد", callback_data="adm:setg:general"),
    ])
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_logs(q: Any, context: Any, page: int = 0) -> None:
    per_page = 10
    page = max(0, int(page or 0))
    logs, total = list_logs(page, per_page)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        logs, total = list_logs(page, per_page)
    lines = ["📝 <b>سجل الأحداث</b>", f"📊 الإجمالي: <b>{fmt_num(total)}</b> — صفحة {page + 1}/{pages}", ""]
    if not logs:
        lines.append("📭 مفيش سجلات.")
    for r in logs:
        who = str(r.get("user_id")) if r.get("user_id") is not None else "نظام"
        details = safe_text(r.get("details") or "", 110)
        lines.append(
            f"• <code>{e(str(r.get('created_at') or '')[:16])}</code> | 👤 <code>{e(who)}</code> | <b>{e(r.get('action') or '')}</b>"
            + (f"\n   {e(details)}" if details else "")
        )
    rows: List[List[InlineKeyboardButton]] = []
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ الأحدث", callback_data=f"adm:logs:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("الأقدم ➡️", callback_data=f"adm:logs:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_convs(q: Any, context: Any, page: int = 0) -> None:
    per_page = 6
    page = max(0, int(page or 0))
    convs, total = list_conversions(page, per_page)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        convs, total = list_conversions(page, per_page)
    lines = ["🎁 <b>سجل تحويلات النقاط</b>", f"📊 الإجمالي: <b>{fmt_num(total)}</b> — صفحة {page + 1}/{pages}", ""]
    if not convs:
        lines.append("📭 مفيش تحويلات لسه.")
    for c in convs:
        icon = "✅" if c.get("status") == "converted" else "❌"
        before = fmt_num(c.get("points_before")) if c.get("points_before") is not None else "—"
        after = fmt_num(c.get("points_after")) if c.get("points_after") is not None else "—"
        lines.append(
            f"{icon} <code>{e(str(c.get('created_at') or '')[:16])}</code> | 👤 <code>{int(c.get('user_id') or 0)}</code> | "
            f"📱 <code>{e(str(c.get('phone') or ''))}</code>\n"
            f"   🎁 {e(str(c.get('tier_label') or ''))} | ⭐ {before} → {after} | 💰 {fmt_egp(c.get('egp')) if c.get('egp') is not None else '—'} ج.م"
            + (f"\n   ℹ️ {e(safe_text(c.get('message') or '', 90))}" if c.get("message") else "")
        )
    rows: List[List[InlineKeyboardButton]] = []
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ الأحدث", callback_data=f"adm:convs:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("الأقدم ➡️", callback_data=f"adm:convs:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_batches(q: Any, context: Any, page: int = 0) -> None:
    per_page = 6
    page = max(0, int(page or 0))
    batches, total = list_batches(None, page, per_page)
    pages = max(1, (int(total) + per_page - 1) // per_page)
    if page >= pages:
        page = pages - 1
        batches, total = list_batches(None, page, per_page)
    lines = ["📦 <b>كل دفعات البوت</b>", f"📊 الإجمالي: <b>{fmt_num(total)}</b> — صفحة {page + 1}/{pages}", ""]
    if not batches:
        lines.append("📭 مفيش دفعات لسه.")
    else:
        lines.append("اضغط على أي دفعة للتحكم فيها (إيقاف/استكمال/إلغاء/تصدير):")
    rows: List[List[InlineKeyboardButton]] = []
    for b in batches:
        st = str(b.get("status") or "pending")
        icon = BATCH_STATUS_LABELS.get(st, st).split(" ", 1)[0]
        title = str(b.get("title") or "فحص")[:24]
        btn = f"{icon} #{int(b['id'])} • 👤{int(b.get('user_id') or 0)} • {b.get('processed', 0)}/{b.get('total', 0)} • {title}"
        if len(btn) > 58:
            btn = btn[:57] + "…"
        rows.append([InlineKeyboardButton(btn, callback_data=f"b:view:{int(b['id'])}")])
    if pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"adm:batches:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"adm:batches:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home")])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))


async def show_admin_tools(q: Any, context: Any) -> None:
    active = count_active_batches()
    text = (
        "🧰 <b>أدوات وتحكم عام</b>\n\n"
        f"📦 دفعات شغالة/في الانتظار حالياً: <b>{fmt_num(active)}</b>\n"
        f"🤖 الفحص التلقائي اليومي: <b>{'مفعّل' if get_bool_setting('auto_check_enabled') else 'متوقف'}</b> "
        f"(الساعة {fmt_num(get_int_setting('auto_check_hour', 3))}:{get_int_setting('auto_check_minute', 0):02d} بتوقيت القاهرة)\n"
        f"📅 آخر تشغيل تلقائي: <b>{e(get_setting('last_auto_check_date') or '—')}</b>\n\n"
        "⚠️ العمليات الجماعية (إيقاف/إلغاء كل الدفعات، حذف السجلات) بتطلب تأكيد قبل التنفيذ."
    )
    rows = [
        [InlineKeyboardButton("⏸ إيقاف كل الدفعات مؤقتاً", callback_data="adm:ask:pauseall"), InlineKeyboardButton("▶️ استكمال الكل", callback_data="adm:ask:resumeall")],
        [InlineKeyboardButton("🛑 إلغاء كل الدفعات", callback_data="adm:ask:cancelall"), InlineKeyboardButton("🧹 حذف السجلات", callback_data="adm:ask:clearlogs")],
        [InlineKeyboardButton("🗑 مسح كاش الشرائح", callback_data="adm:ask:cleartiers"), InlineKeyboardButton("🤖 تشغيل الفحص التلقائي الآن", callback_data="adm:ask:autorun")],
        [InlineKeyboardButton("🩺 تشخيص النظام", callback_data="adm:diag"), InlineKeyboardButton("🔌 البروكسيات", callback_data="adm:px")],
        [InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ]
    await edit_or_send(q, context, text, reply_markup=InlineKeyboardMarkup(rows))


ADMIN_CONFIRM_META: Dict[str, Tuple[str, str, str]] = {
    "pauseall": ("إيقاف كل الدفعات مؤقتاً", "هيتم إيقاف كل الدفعات الشغالة/المنتظرة مؤقتاً. الدفعة الحالية لكل مستخدم هتخلص حسابها الحالي وبعدين تقف، وتقدر تستكملها بعدين.", "⏸ إيقاف الكل"),
    "resumeall": ("استكمال كل الدفعات", "هيتم إرجاع كل الدفعات المتوقفة مؤقتاً لقائمة الانتظار واستكمالها حسب حد التشغيل المتزامن.", "▶️ استكمال الكل"),
    "cancelall": ("إلغاء كل الدفعات", "⚠️ هيتم إلغاء كل الدفعات الشغالة/المنتظرة/المتوقفة نهائياً، والحسابات المتبقية هتتحول «متخطاة». العملية دي مش ممكن التراجع عنها.", "🛑 إلغاء الكل"),
    "clearlogs": ("حذف كل السجلات", "هيتم حذف كل سطور سجل الأحداث نهائياً. الإحصائيات والحسابات مش هتتأثر.", "🧹 حذف السجلات"),
    "cleartiers": ("مسح كاش الشرائح", "هيتم مسح الشرائح المحفوظة مؤقتاً لكل أنواع الخطوط، وهتتجدد تلقائياً مع الفحص الجاي.", "🗑 مسح الكاش"),
    "autorun": ("تشغيل الفحص التلقائي الآن", "هيتم إنشاء دفعات فحص تلقائي لكل الحسابات (أو حسابات المالك حسب الإعداد) وتشغيلها فوراً، حتى لو الفحص اليومي مش مفعّل.", "🤖 تشغيل الآن"),
}


async def show_admin_confirm(q: Any, context: Any, action: str) -> None:
    meta = ADMIN_CONFIRM_META.get(action)
    if not meta:
        await safe_answer(q, "إجراء غير معروف.", show_alert=True)
        return
    title, desc, btn_label = meta
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(btn_label, callback_data=f"adm:do:{action}")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="adm:tools")],
    ])
    await edit_or_send(q, context, f"⚠️ <b>{e(title)}</b>\n\n{desc}\n\nتأكد إنك عايز تنفّذ الإجراء ده.", reply_markup=kb)


def create_db_backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = now_cairo().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"shokran_backup_{ts}.db"
    src = sqlite3.connect(str(DB_PATH), timeout=30)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        try:
            dst.close()
        finally:
            src.close()
    return dest


async def show_admin_diag(q: Any, context: Any, user: Dict[str, Any]) -> None:
    db_size = 0
    try:
        db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    except Exception:
        pass
    uc = count_users()
    s = accounts_summary(None)
    proxies = list_proxies()
    enabled_proxies = sum(1 for p in proxies if int(p.get("enabled") or 0) == 1)
    bot_username = ""
    try:
        me = await context.bot.get_me()
        bot_username = me.username or ""
    except Exception:
        pass
    net_line = "⏳ جاري اختبار الاتصال بفودافون..."
    # اختبار اتصال حقيقي (طلب ببيانات وهمية: 401 = السيرفر شغال ومتاح)
    payload = {
        "grant_type": "password", "username": "01000000000", "password": "x",
        "client_id": CLIENT_MAIN["client_id"], "client_secret": CLIENT_MAIN["client_secret"],
    }
    headers = build_app_headers({"Content-Type": "application/x-www-form-urlencoded", "msisdn": "01000000000"}, msisdn="01000000000")
    proxy = default_proxy()
    try:
        res = await asyncio.wait_for(
            asyncio.to_thread(_http_once, "POST", TOKEN_URL, data=payload, headers=headers, timeout=10, proxy=proxy),
            timeout=16,
        )
        if res.error:
            net_line = f"❌ تعذر الاتصال بفودافون: {e(safe_text(res.error, 120))}"
        elif res.status == 401:
            net_line = "✅ سيرفر فودافون متاح (رد 401 طبيعي للبيانات الوهمية)."
        elif res.status == 200:
            net_line = "⚠️ رد غير متوقع (200) — راجع الإعدادات."
        elif res.status == 429:
            net_line = "⚠️ السيرفر متاح لكن بيرد 429 (محاولات كتير من الـ IP الحالي)."
        elif res.status == 403:
            net_line = "⚠️ السيرفر رفض الطلب (403) — غالباً الـ IP محظور/محتاج بروكسي مصري."
        else:
            net_line = f"⚠️ رد السيرفر: HTTP {res.status}"
    except asyncio.TimeoutError:
        net_line = "❌ اختبار الاتصال أخد وقت أطول من المسموح (Timeout)."
    except Exception as exc:
        net_line = f"❌ خطأ اختبار الاتصال: {e(safe_text(exc, 120))}"
    used_proxy = mask_proxy_url(proxy) if proxy else "بدون بروكسي"
    lines = [
        "🩺 <b>تشخيص النظام</b>",
        "",
        f"🤖 البوت: @{e(bot_username or '—')} | v{APP_VERSION}",
        f"🐍 Python: {sys.version.split()[0]} | PTB: {getattr(__import__('telegram'), '__version__', '?')}",
        f"🕒 توقيت القاهرة: {e(ts_str())} | ⏱ التشغيل: {e(human_duration(time.time() - BOT_START_TIME))}",
        "",
        f"🗄 قاعدة البيانات: <code>{e(str(DB_PATH))}</code>",
        f"📦 الحجم: {fmt_num(db_size / 1024.0)} KB | 👥 مستخدمين: {fmt_num(uc['total'])} | 📱 حسابات: {fmt_num(s['total'])}",
        f"📦 دفعات نشطة: {fmt_num(count_active_batches())} | ⚙️ مهام شغالة الآن: {fmt_num(BATCH_MANAGER.active_task_count())}",
        f"🔌 بروكسيات مفعّلة: {fmt_num(enabled_proxies)} من {fmt_num(len(proxies))} | القائمة: {'مفعّلة' if get_bool_setting('use_proxy_pool') else 'متوقفة'}",
        f"🌐 الاختبار عبر: {e(used_proxy)}",
        f"📡 فودافون: {net_line}",
        f"🔗 Token URL: <code>{e(TOKEN_URL)}</code>",
        f"🔗 Web API: <code>{e(VODAFONE_WEB)}</code>",
        "",
        f"🔐 تشفير البيانات: {'✅ جاهز' if CIPHER is not None or SECRET_PATH.exists() or env_str('PASSWORD_ENCRYPTION_KEY') else '⏳ يتولد عند أول استخدام'} | SSL_VERIFY={SSL_VERIFY}",
        f"🗂 مجلد البيانات: <code>{e(str(DATA_DIR))}</code>",
    ]
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔄 إعادة التشخيص", callback_data="adm:diag"),
        InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="adm:home"),
    ]])
    await edit_or_send(q, context, "\n".join(lines), reply_markup=kb)


def broadcast_confirm_screen(text: str, nonce: str = "") -> Tuple[str, InlineKeyboardMarkup]:
    uc = count_users()
    recipients = max(0, int(uc["total"]) - int(uc["banned"]))
    preview = e(text[:1500]) + ("…" if len(text) > 1500 else "")
    body = (
        "📣 <b>تأكيد الإرسال الجماعي</b>\n\n"
        f"👥 المستلمون (غير المحظورين): <b>{fmt_num(recipients)}</b>\n"
        f"🔤 عدد الحروف: <b>{fmt_num(len(text))}</b>\n\n"
        "<b>معاينة الرسالة:</b>\n"
        "──────────────\n"
        f"{preview}\n"
        "──────────────\n\n"
        "⚠️ الرسالة هتوصل لكل المستخدمين غير المحظورين. متقدرش تتراجع بعد الإرسال."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 إرسال الآن", callback_data=f"adm:bcsend:{nonce}" if nonce else "adm:bcsend")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="adm:home")],
    ])
    return body, kb


async def run_broadcast(bot: Any, admin_id: int, chat_id: int, text: str) -> None:
    try:
        with db_conn() as conn:
            rows = conn.execute("SELECT telegram_id FROM users WHERE is_banned=0 ORDER BY telegram_id").fetchall()
        ids = [int(r["telegram_id"]) for r in rows]
        ok = 0
        fail = 0
        for uid in ids:
            try:
                await bot.send_message(chat_id=uid, text=text, link_preview_options=_LINK_PREVIEW_OFF)
                ok += 1
            except RetryAfter as exc:
                ra = getattr(exc, "retry_after", 2)
                try:
                    sec = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
                except Exception:
                    sec = 2.0
                await asyncio.sleep(min(30.0, max(1.0, sec)))
                try:
                    await bot.send_message(chat_id=uid, text=text, link_preview_options=_LINK_PREVIEW_OFF)
                    ok += 1
                except Exception:
                    fail += 1
            except Exception:
                fail += 1
            await asyncio.sleep(0.07)
        log_event(admin_id, "BROADCAST", f"ok={ok} fail={fail} total={len(ids)}")
        await bot.send_message(
            chat_id=chat_id,
            text=(
                "📣 <b>خلص الإرسال الجماعي</b>\n\n"
                f"✅ وصلت لـ: <b>{fmt_num(ok)}</b>\n"
                f"❌ فشلت لـ: <b>{fmt_num(fail)}</b>\n"
                f"👥 الإجمالي: <b>{fmt_num(len(ids))}</b>"
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🛠 لوحة التحكم", callback_data="adm:home"),
                InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main"),
            ]]),
        )
    except Exception as exc:
        logger.exception("[BROADCAST] failed")
        try:
            await bot.send_message(chat_id=chat_id, text=f"❌ فشل الإرسال الجماعي: {safe_text(exc, 200)}")
        except Exception:
            pass

# ==============================================================================
#  16) حالات إدخال لوحة التحكم + كولباكات الأدمن الكاملة
# ==============================================================================
PENDING_BROADCAST: Dict[int, Dict[str, Any]] = {}
_BG_TASKS: set = set()


def _track_task(task: Any) -> None:
    try:
        _BG_TASKS.add(task)
        task.add_done_callback(lambda t: _BG_TASKS.discard(t))
    except Exception:
        pass


async def flow_admin_setting(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    key = str(state.get("key") or "")
    group = str(state.get("group") or setting_group_of(key))
    rule = SETTING_RULES.get(key)
    if not rule:
        clear_state(tid)
        await send_screen(context, msg.chat.id, "❌ إعداد غير معروف. تم إلغاء العملية.", reply_markup=home_kb([[InlineKeyboardButton("⚙️ الإعدادات", callback_data="adm:set")]]))
        return
    ok, clean, err = validate_setting_value(key, text)
    if not ok:
        await send_screen(
            context, msg.chat.id, f"{e(err)}\n\nابعت القيمة الصحيحة للإعداد <b>{e(rule.get('label') or key)}</b>، أو /cancel للإلغاء:",
            reply_markup=cancel_kb(f"adm:setg:{group}", "❌ إلغاء"),
        )
        return
    clear_state(tid)
    set_setting(key, clean)
    shown = mask_proxy_url(clean) if (key == "single_proxy_url" and clean != "") else clean
    # السجل بيحفظ القيمة مقنّعة عشان بيانات البروكسي متتسربش
    log_event(tid, "ADMIN_SETTING", f"{key}={safe_text(shown, 120)}")
    title, kb = settings_group_screen(group)
    msg_text = (
        f"✅ <b>تم حفظ الإعداد:</b> {e(rule.get('label') or key)}\n"
        f"القيمة الجديدة: <code>{e(safe_text(shown, 120) if shown != '' else '—')}</code>\n\n"
        + title
    )
    await send_screen(context, msg.chat.id, msg_text, reply_markup=kb)


async def flow_admin_proxy_add(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    ok, res = add_proxy(text.strip())
    clear_state(tid)
    if ok:
        log_event(tid, "ADMIN_PROXY_ADD", mask_proxy_url(text.strip()))
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔌 عرض البروكسيات", callback_data="adm:px"),
        InlineKeyboardButton("🏠 لوحة التحكم", callback_data="adm:home"),
    ]])
    await send_screen(context, msg.chat.id, res, reply_markup=kb)


async def flow_admin_broadcast(context: Any, msg: Any, user: Dict[str, Any], state: Dict[str, Any], text: str) -> None:
    tid = int(user["telegram_id"])
    body = str(text or "").strip()
    if not body:
        await send_screen(
            context, msg.chat.id, "❌ الرسالة فاضية. ابعت نص الرسالة أو /cancel للإلغاء:",
            reply_markup=cancel_kb("adm:home", "❌ إلغاء"),
        )
        return
    if len(body) > 3500:
        await send_screen(
            context, msg.chat.id,
            f"❌ الرسالة طويلة ({fmt_num(len(body))} حرف). أقصى طول 3500 حرف. ابعت نسخة أقصر أو /cancel:",
            reply_markup=cancel_kb("adm:home", "❌ إلغاء"),
        )
        return
    clear_state(tid)
    nonce = uuid.uuid4().hex[:12]
    PENDING_BROADCAST[tid] = {"body": body, "nonce": nonce, "ts": time.time()}
    text_out, kb = broadcast_confirm_screen(body, nonce)
    await send_screen(context, msg.chat.id, text_out, reply_markup=kb)


def _setting_prompt(key: str) -> str:
    rule = SETTING_RULES.get(key, {})
    label = rule.get("label") or key
    lines = [
        f"✏️ <b>تعديل الإعداد:</b> {e(label)}",
        f"🔑 المفتاح: <code>{e(key)}</code>",
        f"📌 القيمة الحالية: <code>{e(setting_display(key, get_setting(key, DEFAULT_SETTINGS.get(key, ''))))}</code>",
        "",
    ]
    hint = str(rule.get("hint") or "").strip()
    if hint:
        lines.append(f"ℹ️ {e(hint)}")
    typ = rule.get("type")
    if typ == "int":
        lines.append(f"🔢 ابعت رقم صحيح بين {fmt_num(rule.get('min', 0))} و {fmt_num(rule.get('max', 0))}.")
    elif typ == "enum":
        lines.append("🔤 ابعت واحدة من القيم دي بالظبط: " + " / ".join(f"<code>{e(v)}</code>" for v in rule.get("values") or []))
    elif key == "single_proxy_url":
        lines.append("🔗 ابعت رابط البروكسي (مثال: <code>http://user:pass@1.2.3.4:8080</code>) أو كلمة <code>مسح</code> أو نقطة <code>.</code> لتفريغه.")
    else:
        lines.append("✍️ ابعت القيمة الجديدة (أو نقطة <code>.</code> لتفريغ الحقل).")
    lines.append("")
    lines.append("❌ أو /cancel للإلغاء.")
    return "\n".join(lines)


async def _show_backup_screen(q: Any, context: Any) -> None:
    tid = int(q.from_user.id)
    chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid
    await safe_answer(q, "⏳ جاري إنشاء نسخة احتياطية...")
    try:
        path = await asyncio.to_thread(create_db_backup)
    except Exception as exc:
        logger.exception("[BACKUP] failed")
        await edit_or_send(
            q, context, f"❌ فشل إنشاء النسخة الاحتياطية: {e(safe_text(exc, 180))}",
            reply_markup=home_kb([[InlineKeyboardButton("🔄 محاولة تاني", callback_data="adm:backup")]]),
        )
        return
    size_kb = 0.0
    try:
        size_kb = path.stat().st_size / 1024.0
    except Exception:
        pass
    ok = await send_document_file(
        context.bot, chat_id, path,
        f"💾 نسخة احتياطية من قاعدة بيانات {APP_NAME} — {ts_str()} — {fmt_num(size_kb)} KB",
    )
    log_event(tid, "ADMIN_BACKUP", f"size_kb={size_kb:.1f} ok={int(ok)}")
    await edit_or_send(
        q, context,
        ("✅ <b>تم إنشاء النسخة الاحتياطية وإرسالها.</b>" if ok else "⚠️ اتعملت النسخة بس تعذر إرسالها على تيليجرام. جرّب تاني.")
        + f"\n📦 الحجم: {fmt_num(size_kb)} KB\n🕒 {e(ts_str())}",
        reply_markup=home_kb([[InlineKeyboardButton("💾 نسخة جديدة", callback_data="adm:backup")]]),
    )


async def _run_admin_confirm_action(q: Any, context: Any, user: Dict[str, Any], action: str) -> None:
    tid = int(user["telegram_id"])
    await safe_answer(q, "⏳ جاري تنفيذ الإجراء...")
    try:
        if action == "pauseall":
            n = pause_all_batches()
            result = f"⏸ <b>تم إيقاف {fmt_num(n)} دفعة مؤقتاً.</b>" if n else "ℹ️ مفيش دفعات شغالة أو منتظرة حالياً."
        elif action == "resumeall":
            n = resume_all_batches()
            result = f"▶️ <b>تم إرجاع {fmt_num(n)} دفعة للتنفيذ.</b>" if n else "ℹ️ مفيش دفعات متوقفة مؤقتاً."
        elif action == "cancelall":
            n = cancel_all_batches()
            result = f"🛑 <b>تم إلغاء {fmt_num(n)} دفعة.</b>" if n else "ℹ️ مفيش دفعات شغالة/منتظرة/متوقفة للإلغاء."
        elif action == "clearlogs":
            n = clear_logs()
            log_event(tid, "ADMIN_CLEAR_LOGS", f"removed={n}")
            result = f"🧹 <b>تم حذف {fmt_num(n)} سجل.</b>"
        elif action == "cleartiers":
            n = 0
            with db_conn() as conn:
                cur = conn.execute("DELETE FROM settings WHERE key LIKE 'tier_cache_v1:%'")
                n = max(0, int(cur.rowcount or 0))
            refresh_settings_cache()
            log_event(tid, "ADMIN_CLEAR_TIERS", f"removed={n}")
            result = f"🗑 <b>تم مسح كاش الشرائح ({fmt_num(n)} عنصر).</b> هيتجدد تلقائياً مع الفحص الجاي."
        elif action == "autorun":
            result = await run_auto_check_now(context.bot, force=True)
        else:
            result = "❌ إجراء غير معروف."
    except Exception as exc:
        logger.exception("[ADMIN] action failed: %s", action)
        result = f"❌ فشل تنفيذ الإجراء: {e(safe_text(exc, 200))}"
    log_event(tid, "ADMIN_ACTION", action)
    if action in ("pauseall", "resumeall", "cancelall"):
        try:
            await BATCH_MANAGER.schedule()
        except Exception:
            pass
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🧰 أدوات وتحكم", callback_data="adm:tools"), InlineKeyboardButton("📦 كل الدفعات", callback_data="adm:batches:0")],
        [InlineKeyboardButton("🏠 لوحة التحكم", callback_data="adm:home"), InlineKeyboardButton("🏠 الرئيسية", callback_data="menu:main")],
    ])
    await edit_or_send(q, context, result, reply_markup=kb)


@guard_callback
async def admin_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q, user = await callback_prelude(update, context)
    if not q or not user:
        return
    tid = int(user["telegram_id"])
    if not is_admin_user(tid):
        await safe_answer(q, "⛔ لوحة التحكم للأدمن فقط.", show_alert=True)
        return
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else "home"
    arg1 = parts[2] if len(parts) > 2 else ""
    arg2 = parts[3] if len(parts) > 3 else ""
    arg3 = parts[4] if len(parts) > 4 else ""
    clear_state(tid)
    if action != "bcsend":
        # أي إجراء تاني من لوحة التحكم يلغي أي رسالة جماعية معلّقة
        PENDING_BROADCAST.pop(tid, None)

    if action == "home":
        await safe_answer(q)
        await show_admin_home(q, context, user)
        return

    if action == "stats":
        await safe_answer(q)
        await show_admin_stats(q, context)
        return

    if action == "users":
        await safe_answer(q)
        await show_admin_users(q, context, _int_or(arg1, 0))
        return

    if action == "u":
        await safe_answer(q)
        await show_admin_user(q, context, user, _int_or(arg1, 0), _int_or(arg2, 0))
        return

    if action == "uban":
        target_tid = _int_or(arg1, 0)
        page = _int_or(arg2, 0)
        target = get_user(target_tid)
        if not can_manage_user(tid, target):
            await safe_answer(q, "⛔ مش مسموح لك بإدارة المستخدم ده.", show_alert=True)
            return
        new_banned = int(target.get("is_banned") or 0) != 1
        set_user_banned(target_tid, new_banned)
        log_event(tid, "ADMIN_USER_BAN" if new_banned else "ADMIN_USER_UNBAN", f"target={target_tid}")
        await safe_answer(q, "🚫 تم حظر المستخدم." if new_banned else "✅ تم فك الحظر.")
        await show_admin_user(q, context, user, target_tid, page)
        return

    if action == "uconv":
        target_tid = _int_or(arg1, 0)
        page = _int_or(arg2, 0)
        target = get_user(target_tid)
        if not can_manage_user(tid, target):
            await safe_answer(q, "⛔ مش مسموح لك بإدارة المستخدم ده.", show_alert=True)
            return
        new_allow = int(target.get("can_convert") or 0) != 1
        set_can_convert(target_tid, new_allow)
        log_event(tid, "ADMIN_USER_CONVERT", f"target={target_tid} allowed={int(new_allow)}")
        await safe_answer(q, "💰 تم منح صلاحية التحويل." if new_allow else "💰 تم إلغاء صلاحية التحويل.")
        await show_admin_user(q, context, user, target_tid, page)
        return

    if action == "usub":
        target_tid = _int_or(arg1, 0)
        page = _int_or(arg2, 0)
        await safe_answer(q)
        await show_admin_user_sub(q, context, user, target_tid, page)
        return

    if action == "usubd":
        target_tid = _int_or(arg1, 0)
        days = _int_or(arg2, 0)
        page = _int_or(arg3, 0)
        target = get_user(target_tid)
        if not can_manage_user(tid, target):
            await safe_answer(q, "⛔ مش مسموح لك بتعديل اشتراك المستخدم ده.", show_alert=True)
            return
        if days not in SUB_DAYS_OPTIONS:
            await safe_answer(q, "❌ مدة غير مسموحة.", show_alert=True)
            return
        until = grant_subscription(target_tid, days)
        log_event(tid, "ADMIN_SUB_GRANT", f"target={target_tid} days={days}")
        await safe_answer(q, f"💎 تمت إضافة {days} يوم. ينتهي: {until or '—'}"[:190])
        await show_admin_user_sub(q, context, user, target_tid, page)
        return

    if action == "usubr":
        target_tid = _int_or(arg1, 0)
        page = _int_or(arg2, 0)
        target = get_user(target_tid)
        if not can_manage_user(tid, target):
            await safe_answer(q, "⛔ مش مسموح لك بتعديل اشتراك المستخدم ده.", show_alert=True)
            return
        revoke_subscription(target_tid)
        log_event(tid, "ADMIN_SUB_REVOKE", f"target={target_tid}")
        await safe_answer(q, "🗑 تم إلغاء اشتراك المستخدم.")
        await show_admin_user_sub(q, context, user, target_tid, page)
        return

    if action == "urole":
        target_tid = _int_or(arg1, 0)
        page = _int_or(arg2, 0)
        if get_user_role(tid) != "owner":
            await safe_answer(q, "⛔ تغيير الصلاحيات للمالك فقط.", show_alert=True)
            return
        target = get_user(target_tid)
        if not target:
            await safe_answer(q, "❌ المستخدم غير موجود.", show_alert=True)
            return
        if target_tid == tid or (OWNER_ID and target_tid == OWNER_ID) or str(target.get("role") or "") == "owner":
            await safe_answer(q, "⛔ مش ممكن تغيير صلاحية المالك.", show_alert=True)
            return
        new_role = "user" if str(target.get("role") or "user") == "admin" else "admin"
        set_user_role(target_tid, new_role)
        log_event(tid, "ADMIN_USER_ROLE", f"target={target_tid} role={new_role}")
        await safe_answer(q, "🛡 تمت الترقية لأدمن." if new_role == "admin" else "👤 تم تنزيل المستخدم لأدمن عادي.")
        await show_admin_user(q, context, user, target_tid, page)
        return

    if action == "set":
        await safe_answer(q)
        text, kb = settings_groups_screen()
        await edit_or_send(q, context, text, reply_markup=kb)
        return

    if action == "setg":
        await safe_answer(q)
        text, kb = settings_group_screen(arg1 or "general")
        await edit_or_send(q, context, text, reply_markup=kb)
        return

    if action == "setk":
        key = arg1
        rule = SETTING_RULES.get(key)
        if not rule:
            await safe_answer(q, "❌ إعداد غير معروف.", show_alert=True)
            return
        group = setting_group_of(key)
        if rule.get("type") == "bool":
            new_val = "0" if get_bool_setting(key) else "1"
            set_setting(key, new_val)
            log_event(tid, "ADMIN_SETTING", f"{key}={new_val}")
            await safe_answer(q, f"{'✅ تم التفعيل' if new_val == '1' else '❌ تم الإيقاف'}: {rule.get('label') or key}")
            text, kb = settings_group_screen(group)
            await edit_or_send(q, context, text, reply_markup=kb)
            return
        set_state(tid, flow="adm_set", key=key, group=group)
        await safe_answer(q)
        await edit_or_send(q, context, _setting_prompt(key), reply_markup=cancel_kb(f"adm:setg:{group}", "❌ إلغاء"))
        return

    if action == "px":
        await safe_answer(q)
        await show_admin_proxies(q, context)
        return

    if action == "pxa":
        set_state(tid, flow="adm_proxy_add")
        await safe_answer(q)
        await edit_or_send(
            q, context,
            "➕ <b>إضافة بروكسي</b>\n\n"
            "ابعت رابط البروكسي بالشكل:\n"
            "<code>http://user:pass@1.2.3.4:8080</code>\n"
            "<code>socks5://user:pass@1.2.3.4:1080</code>\n\n"
            "ℹ️ الأنواع المدعومة: http / https / socks5 / socks5h / socks4.\n"
            "⏳ مستني الرابط...",
            reply_markup=cancel_kb("adm:px", "❌ إلغاء"),
        )
        return

    if action == "pxt":
        pid = _int_or(arg1, 0)
        new_state = toggle_proxy(pid)
        if new_state is None:
            await safe_answer(q, "❌ البروكسي غير موجود.", show_alert=True)
            return
        log_event(tid, "ADMIN_PROXY_TOGGLE", f"id={pid} enabled={int(new_state)}")
        await safe_answer(q, "✅ تم تفعيل البروكسي." if new_state else "❌ تم تعطيل البروكسي.")
        await show_admin_proxies(q, context)
        return

    if action == "pxd":
        pid = _int_or(arg1, 0)
        p = get_proxy(pid)
        if not p:
            await safe_answer(q, "❌ البروكسي غير موجود.", show_alert=True)
            return
        delete_proxy(pid)
        log_event(tid, "ADMIN_PROXY_DELETE", f"id={pid} url={mask_proxy_url(str(p.get('url') or ''))}")
        await safe_answer(q, "🗑 تم حذف البروكسي.")
        await show_admin_proxies(q, context)
        return

    if action == "bcs":
        set_state(tid, flow="adm_broadcast")
        await safe_answer(q)
        await edit_or_send(
            q, context,
            "📣 <b>إرسال جماعي لكل المستخدمين (غير المحظورين)</b>\n\n"
            "✍️ ابعت نص الرسالة دلوقتي في رسالة واحدة (أقصى 3500 حرف).\n"
            "ℹ️ النص هيتبعت كما هو من غير تنسيق HTML.\n"
            "ℹ️ هيظهر لك تأكيد بالعدد والمعاينة قبل الإرسال الفعلي.\n\n"
            "⏳ مستني نص الرسالة...\n(أو /cancel للإلغاء)",
            reply_markup=cancel_kb("adm:home", "❌ إلغاء"),
        )
        return

    if action == "bcsend":
        pending = PENDING_BROADCAST.get(tid)
        pending_text = pending.get("body") if isinstance(pending, dict) else ""
        nonce_ok = bool(isinstance(pending, dict) and arg1 and arg1 == pending.get("nonce"))
        age_ok = bool(isinstance(pending, dict) and (time.time() - float(pending.get("ts") or 0)) <= 1800)
        if not isinstance(pending, dict) or not pending_text:
            PENDING_BROADCAST.pop(tid, None)
            await safe_answer(q, "ℹ️ مفيش رسالة معلّقة صالحة للإرسال. ابدأ من جديد.", show_alert=True)
            await show_admin_home(q, context, user)
            return
        if not nonce_ok:
            # زر قديم من رسالة سابقة — منمسحش الرسالة المعلّقة الحالية
            await safe_answer(q, "ℹ️ التأكيد ده قديم/ملغي. استخدم أحدث رسالة تأكيد أو ابدأ من جديد.", show_alert=True)
            return
        if not age_ok:
            PENDING_BROADCAST.pop(tid, None)
            await safe_answer(q, "⌛ صلاحية التأكيد انتهت (أكثر من 30 دقيقة). ابدأ الإرسال الجماعي من جديد.", show_alert=True)
            await show_admin_home(q, context, user)
            return
        PENDING_BROADCAST.pop(tid, None)
        chat_id = int(q.message.chat.id) if getattr(q, "message", None) is not None else tid
        await safe_answer(q, "📣 جاري الإرسال الجماعي في الخلفية...")
        task = asyncio.create_task(run_broadcast(context.bot, tid, chat_id, pending_text))
        _track_task(task)
        await edit_or_send(
            q, context,
            "📣 <b>تم بدء الإرسال الجماعي في الخلفية.</b>\n\n"
            "هيوصلك هنا تقرير بالنتيجة (عدد اللي وصلهم واللي فشلوا) أول ما يخلص. تقدر تكمل استخدام البوت عادي.",
            reply_markup=home_kb([[InlineKeyboardButton("🛠 لوحة التحكم", callback_data="adm:home")]]),
        )
        return

    if action == "backup":
        await _show_backup_screen(q, context)
        return

    if action == "logs":
        await safe_answer(q)
        await show_admin_logs(q, context, _int_or(arg1, 0))
        return

    if action == "convs":
        await safe_answer(q)
        await show_admin_convs(q, context, _int_or(arg1, 0))
        return

    if action == "batches":
        await safe_answer(q)
        await show_admin_batches(q, context, _int_or(arg1, 0))
        return

    if action == "tools":
        await safe_answer(q)
        await show_admin_tools(q, context)
        return

    if action == "ask":
        await safe_answer(q)
        await show_admin_confirm(q, context, arg1)
        return

    if action == "do":
        await _run_admin_confirm_action(q, context, user, arg1)
        return

    if action == "diag":
        await safe_answer(q, "🩺 جاري التشخيص...")
        await show_admin_diag(q, context, user)
        return

    await safe_answer(q)
    await show_admin_home(q, context, user)

# ==============================================================================
#  17) الجدولة والفحص التلقائي
# ==============================================================================
def _auto_targets(scope: str) -> List[int]:
    scope = (scope or "owner").strip().lower()
    if scope == "all":
        with db_conn() as conn:
            rows = conn.execute(
                "SELECT u.telegram_id AS tid FROM users u "
                "WHERE u.is_banned=0 AND EXISTS(SELECT 1 FROM accounts a WHERE a.user_id=u.telegram_id) "
                "ORDER BY u.telegram_id ASC"
            ).fetchall()
        return [int(r["tid"]) for r in rows]
    if OWNER_ID:
        return [int(OWNER_ID)] if get_user(int(OWNER_ID)) else []
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT telegram_id FROM users WHERE role='owner' ORDER BY created_at ASC LIMIT 1"
        ).fetchall()
    return [int(r["telegram_id"]) for r in rows]


def _user_has_active_batch(tid: int) -> bool:
    try:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM batches WHERE user_id=? AND status IN ('pending','running','pausing','cancelling')",
                (int(tid),),
            ).fetchone()
        return int(row[0] or 0) > 0
    except Exception:
        return False


async def run_auto_check_now(bot: Any = None, force: bool = False) -> str:
    """إنشاء دفعات الفحص التلقائي (كل الحسابات) وتشغيلها حسب الإعدادات. يرجّع ملخص HTML."""
    scope = (get_setting("auto_check_scope", "owner") or "owner").strip().lower()
    if scope not in ("owner", "all"):
        scope = "owner"
    targets = _auto_targets(scope)
    created: List[int] = []
    skipped_active: List[int] = []
    skipped_empty: List[int] = []
    errors: List[str] = []
    for tid in targets:
        try:
            if count_accounts(tid) <= 0:
                skipped_empty.append(tid)
                continue
            if _user_has_active_batch(tid):
                skipped_active.append(tid)
                continue
            bid, err = create_batch(
                tid, "all", title="فحص تلقائي يومي", auto=True, chat_id=int(tid),
            )
            if bid is None:
                if "مفيش حسابات" not in (err or ""):
                    errors.append(f"{tid}: {safe_text(err, 90)}")
                continue
            created.append(bid)
            log_event(None, "AUTO_CHECK_BATCH", f"batch={bid} user={tid} scope={scope}")
        except Exception as exc:
            logger.exception("[AUTO] target failed tid=%s", tid)
            errors.append(f"{tid}: {type(exc).__name__}")
    today = now_cairo().strftime("%Y-%m-%d")
    try:
        set_setting("last_auto_check_date", today)
    except Exception:
        pass
    scope_label = "حسابات المالك" if scope == "owner" else "كل المستخدمين (غير المحظورين)"
    lines = [
        f"🤖 <b>الفحص التلقائي اليومي</b> — {e(scope_label)}",
        f"📅 التاريخ: <b>{e(today)}</b> | 🕒 {e(now_cairo().strftime('%H:%M'))}",
        "",
    ]
    if created:
        ids_txt = "، ".join(f"#{b}" for b in created[:20]) + ("…" if len(created) > 20 else "")
        lines.append(f"✅ <b>تم إنشاء {fmt_num(len(created))} دفعة فحص:</b> {ids_txt}")
        lines.append("⚡ الدفعات اتصفت في قائمة الانتظار وهتبدأ حسب حد التشغيل المتزامن.")
    else:
        lines.append("ℹ️ لم يتم إنشاء أي دفعات جديدة.")
    if skipped_active:
        lines.append(f"⏭ تم تخطي {fmt_num(len(skipped_active))} مستخدم لديه دفعة شغالة/في الانتظار بالفعل.")
    if skipped_empty:
        lines.append(f"📭 تم تخطي {fmt_num(len(skipped_empty))} مستخدم بدون حسابات.")
    if errors:
        lines.append("⚠️ أخطاء: " + e("؛ ".join(errors[:5]), 300))
    if not targets:
        lines.append("📭 مفيش مستخدمين مستهدفين للفحص التلقائي.")
    log_event(None, "AUTO_CHECK_RUN", f"scope={scope} created={len(created)} skipped_active={len(skipped_active)} errors={len(errors)}")
    if created:
        try:
            await BATCH_MANAGER.schedule()
        except Exception:
            logger.exception("[AUTO] schedule failed")
    return "\n".join(lines)


async def scheduler_loop(bot: Any) -> None:
    """حلقة خفيفة كل 20 ثانية: تشغيل الفحص التلقائي اليومي + تحفيز طابور الدفعات."""
    logger.info("[SCHED] scheduler loop started")
    try:
        while not _SHUTTING_DOWN:
            try:
                if get_bool_setting("auto_check_enabled"):
                    now = now_cairo()
                    today = now.strftime("%Y-%m-%d")
                    hour = max(0, min(23, get_int_setting("auto_check_hour", 3)))
                    minute = max(0, min(59, get_int_setting("auto_check_minute", 0)))
                    if (now.hour, now.minute) >= (hour, minute) and get_setting("last_auto_check_date") != today:
                        logger.info("[SCHED] auto check due %s %02d:%02d", today, hour, minute)
                        summary = await run_auto_check_now(bot, force=False)
                        log_event(None, "AUTO_CHECK_SCHED", safe_text(summary.replace("\n", " | "), 300))
                        if OWNER_ID:
                            try:
                                await bot.send_message(
                                    chat_id=int(OWNER_ID),
                                    text="🔔 <b>الفحص التلقائي اليومي اتنفذ</b>\n\n" + summary,
                                    parse_mode=ParseMode.HTML,
                                    link_preview_options=_LINK_PREVIEW_OFF,
                                )
                            except Exception:
                                pass
                await BATCH_MANAGER.schedule()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("[SCHED] loop iteration failed")
            await asyncio.sleep(20.0)
    except asyncio.CancelledError:
        logger.info("[SCHED] scheduler loop cancelled")
        raise


# ==============================================================================
#  18) دورة حياة التطبيق + تسجيل الهاندلرز + التشغيل
# ==============================================================================
async def post_init(application: Application) -> None:
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = False
    BATCH_MANAGER.set_bot(application.bot)
    # قائمة الأوامر
    try:
        await application.bot.set_my_commands([
            BotCommand("start", "القائمة الرئيسية"),
            BotCommand("help", "طريقة الاستخدام والمساعدة"),
            BotCommand("cancel", "إلغاء العملية الحالية"),
            BotCommand("id", "عرض آي دي حسابك والشات"),
            BotCommand("admin", "لوحة التحكم (للأدمن)"),
        ])
    except Exception as exc:
        logger.warning("[BOOT] set_my_commands failed: %s", safe_text(exc, 160))
    # استكمال الدفعات اللي اتقطعت
    try:
        await BATCH_MANAGER.resume_pending_after_restart()
    except Exception:
        logger.exception("[BOOT] resume pending batches failed")
    # حلقة الجدولة
    sched_task = asyncio.create_task(scheduler_loop(application.bot))
    application.bot_data["scheduler_task"] = sched_task
    try:
        await BATCH_MANAGER.schedule()
    except Exception:
        logger.exception("[BOOT] initial schedule failed")
    logger.info("[BOOT] %s v%s started (DB=%s, owner=%s)", APP_NAME, APP_VERSION, DB_PATH, OWNER_ID or "auto")


async def post_shutdown(application: Application) -> None:
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = True
    logger.info("[SHUTDOWN] stopping scheduler and batches...")
    sched_task = application.bot_data.pop("scheduler_task", None)
    if sched_task is not None:
        sched_task.cancel()
        try:
            await sched_task
        except (asyncio.CancelledError, Exception):
            pass
    for t in list(_BG_TASKS):
        try:
            t.cancel()
        except Exception:
            pass
    if _BG_TASKS:
        await asyncio.gather(*list(_BG_TASKS), return_exceptions=True)
    try:
        await BATCH_MANAGER.shutdown()
    except Exception:
        logger.exception("[SHUTDOWN] batch manager shutdown failed")
    logger.info("[SHUTDOWN] done")


async def error_handler(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
    err = getattr(context, "error", None)
    if err is not None:
        logger.error("[PTB] unhandled error: %s: %s", type(err).__name__, safe_text(err, 300), exc_info=err)
    update_id = None
    try:
        update_id = update.update_id if update is not None else None
    except Exception:
        pass
    try:
        await notify_owner_error(
            context,
            f"PTB unhandled update={update_id}: {type(err).__name__ if err else 'unknown'}: {safe_text(err, 400) if err else ''}",
        )
    except Exception:
        pass


@guard_callback
async def noop_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q is not None:
        await safe_answer(q)


@guard_callback
async def unknown_cb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q is not None:
        await safe_answer(q, "⚠️ الزر ده قديم أو غير معروف. استخدم /start للقائمة الرئيسية.", show_alert=False)


def register_handlers(application: Application) -> None:
    # أوامر
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("cancel", cmd_cancel))
    application.add_handler(CommandHandler("id", cmd_id))
    application.add_handler(CommandHandler("admin", cmd_admin))
    application.add_handler(MessageHandler(filters.COMMAND, cmd_unknown))
    # كولباكات
    application.add_handler(CallbackQueryHandler(noop_cb, pattern=r"^noop$"))
    application.add_handler(CallbackQueryHandler(menu_cb, pattern=r"^menu:"))
    application.add_handler(CallbackQueryHandler(accounts_cb, pattern=r"^acc:"))
    application.add_handler(CallbackQueryHandler(batch_builder_cb, pattern=r"^batch:"))
    application.add_handler(CallbackQueryHandler(batch_runtime_cb, pattern=r"^b:"))
    application.add_handler(CallbackQueryHandler(import_cb, pattern=r"^imp:"))
    application.add_handler(CallbackQueryHandler(export_cb, pattern=r"^exp:"))
    application.add_handler(CallbackQueryHandler(convert_cb, pattern=r"^conv:"))
    application.add_handler(CallbackQueryHandler(admin_cb, pattern=r"^adm:"))
    application.add_handler(CallbackQueryHandler(unknown_cb))
    # رسائل
    application.add_handler(MessageHandler(filters.Document.ALL, document_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    application.add_handler(MessageHandler(~filters.COMMAND, unsupported_handler))
    application.add_error_handler(error_handler)


def _print_doctor_header() -> None:
    print("=" * 64)
    print(f"  {APP_NAME} — v{APP_VERSION} — فحص التشغيل (Doctor)")
    print("=" * 64)


def run_doctor() -> int:
    """فحص شامل للإعدادات والاتصال. يرجّع 0 لو كله تمام، 1 لو فيه مشكلة أساسية."""
    _print_doctor_header()
    problems = 0
    warnings = 0

    def ok(msg: str) -> None:
        print("  ✅ " + msg)

    def warn(msg: str) -> None:
        nonlocal warnings
        warnings += 1
        print("  ⚠️  " + msg)

    def bad(msg: str) -> None:
        nonlocal problems
        problems += 1
        print("  ❌ " + msg)

    print("• البيئة:")
    ok(f"Python {sys.version.split()[0]}")
    try:
        tg_ver = getattr(__import__("telegram"), "__version__", "?")
        ok(f"python-telegram-bot {tg_ver}")
    except Exception as exc:
        bad(f"مكتبة python-telegram-bot غير متاحة: {exc}")
    try:
        import cryptography
        ok(f"cryptography {getattr(cryptography, '__version__', '?')} (تشفير البيانات)")
    except Exception as exc:
        bad(f"مكتبة cryptography غير متاحة: {exc}")
    if load_dotenv is None:
        warn("python-dotenv غير متاحة — محلل .env المدمج شغال عادي؛ للتثبيت الكامل: pip install -r requirements.txt.")
    else:
        ok("python-dotenv متاحة")

    print("• الإعدادات:")
    if not BOT_TOKEN:
        bad("BOT_TOKEN غير مضبوط. ضعه في ملف .env أو متغيرات البيئة.")
    elif not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", BOT_TOKEN):
        bad("شكل BOT_TOKEN غير صحيح. انسخه من @BotFather بالكامل.")
    else:
        ok(f"BOT_TOKEN موجود (prefix={BOT_TOKEN.split(':', 1)[0]})")
    if OWNER_ID:
        ok(f"OWNER_ID = {OWNER_ID}")
    else:
        warn("OWNER_ID غير مضبوط — أول مستخدم يستخدم البوت هيبقى المالك تلقائياً.")
    extra_admins = [a for a in ADMIN_IDS_ENV if a != OWNER_ID]
    print(f"  ℹ️  أدمن إضافيين: {len(extra_admins)} | SSL_VERIFY={SSL_VERIFY} | بروكسي بيئة: {'موجود' if VODAFONE_PROXY else 'لا'}")
    print(f"  ℹ️  قاعدة البيانات: {DB_PATH}")
    print(f"  ℹ️  مجلد البيانات: {DATA_DIR}")

    print("• قاعدة البيانات والتشفير:")
    try:
        init_db()
        with db_conn() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        needed = {"users", "accounts", "batches", "batch_items", "settings", "proxies", "logs", "conversions"}
        missing = sorted(needed - tables)
        if missing:
            bad("جداول ناقصة: " + "، ".join(missing))
        else:
            ok(f"قاعدة البيانات جاهزة ({fmt_num(DB_PATH.stat().st_size / 1024.0 if DB_PATH.exists() else 0)} KB)")
        uc = count_users()
        print(f"  ℹ️  المستخدمون: {uc['total']} | الحسابات: {count_accounts()} | الدفعات النشطة: {count_active_batches()}")
    except Exception as exc:
        bad(f"فشل تهيئة قاعدة البيانات: {type(exc).__name__}: {safe_text(exc, 160)}")
    try:
        sample = "doctor-test-" + uuid.uuid4().hex[:8]
        enc = encrypt_secret(sample)
        dec = decrypt_secret(enc)
        if enc != sample and dec == sample:
            ok("التشفير يعمل بشكل صحيح (اختبار تشفير/فك تشفير ناجح).")
        else:
            bad("فشل اختبار التشفير — راجع مجلد البيانات وصلاحيات الكتابة.")
    except Exception as exc:
        bad(f"فشل اختبار التشفير: {type(exc).__name__}: {safe_text(exc, 160)}")

    print("• الاتصال بفودافون (اختبار ببيانات وهمية):")
    try:
        payload = {
            "grant_type": "password", "username": "01000000000", "password": "x",
            "client_id": CLIENT_MAIN["client_id"], "client_secret": CLIENT_MAIN["client_secret"],
        }
        headers = build_app_headers({"Content-Type": "application/x-www-form-urlencoded", "msisdn": "01000000000"}, msisdn="01000000000")
        res = _http_once("POST", TOKEN_URL, data=payload, headers=headers, timeout=8, proxy=default_proxy())
        if res.error:
            bad(f"تعذر الوصول لسيرفر فودافون: {res.error} (لو محتاج بروكسي مصري اضبط VODAFONE_PROXY)")
        elif res.status == 401:
            ok("سيرفر فودافون متاح (رد 401 طبيعي للبيانات الوهمية) — الدخول المتوقع شغال.")
        elif res.status == 403:
            warn("سيرفر فودافون رد 403 — غالباً الـ IP الحالي محظور/محتاج بروكسي مصري.")
        elif res.status == 429:
            warn("سيرفر فودافون رد 429 — محاولات كتير من الـ IP الحالي. استنى أو غيّر البروكسي.")
        else:
            warn(f"رد غير متوقع من سيرفر فودافون: HTTP {res.status} (متوقع 401).")
    except Exception as exc:
        bad(f"فشل اختبار الاتصال: {type(exc).__name__}: {safe_text(exc, 160)}")

    print("-" * 64)
    if problems:
        print(f"❌ النتيجة: فيه {problems} مشكلة أساسية لازم تتصلح قبل التشغيل.")
        return 1
    if warnings:
        print(f"✅ النتيجة: البوت جاهز للتشغيل مع {warnings} تحذير (راجعها فوق).")
    else:
        print("✅ النتيجة: كل الفحوصات ناجحة — البوت جاهز للتشغيل.")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    args = [a.strip().lower() for a in sys.argv[1:]]
    if "--version" in args or "-v" in args:
        print(f"{APP_NAME} v{APP_VERSION}")
        return 0
    setup_logging(verbose=("--verbose" in args or "-d" in args))
    init_db()
    if "--doctor" in args:
        return run_doctor()
    if not BOT_TOKEN:
        print("❌ BOT_TOKEN غير مضبوط. انسخ .env.example إلى .env وضع التوكن من @BotFather، أو شغّل: python \"بوت نقاط شكرا لفودافون.py\" --doctor")
        return 1
    if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", BOT_TOKEN):
        print("❌ شكل BOT_TOKEN غير صحيح. انسخ التوكن كامل من @BotFather.")
        return 1
    try:
        application = (
            ApplicationBuilder()
            .token(BOT_TOKEN)
            .concurrent_updates(True)
            .connect_timeout(20)
            .read_timeout(35)
            .write_timeout(35)
            .pool_timeout(20)
            .post_init(post_init)
            .post_shutdown(post_shutdown)
            .build()
        )
    except Exception as exc:
        print(f"❌ فشل تجهيز التطبيق: {type(exc).__name__}: {safe_text(exc, 200)}")
        return 1
    register_handlers(application)
    print(f"🚀 {APP_NAME} v{APP_VERSION} — بدء التشغيل...")
    print(f"🗄 قاعدة البيانات: {DB_PATH}")
    try:
        application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=env_bool("DROP_PENDING_UPDATES", False),
            poll_interval=0.0,
            timeout=30,
        )
    except Conflict as exc:
        print(f"❌ تعارض تشغيل: فيه نسخة تانية من البوت شغالة بنفس التوكن، أو الويب هوك مفعّل. ({safe_text(exc, 160)})")
        return 1
    except KeyboardInterrupt:
        print("👋 تم إيقاف البوت.")
        return 0
    except Exception as exc:
        logger.exception("[MAIN] fatal error")
        print(f"❌ خطأ غير متوقع أثناء التشغيل: {type(exc).__name__}: {safe_text(exc, 200)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
