#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║             VODAFONE EGYPT — SHOKRAN LOYALTY BOT v3.1 (PRO)                  ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  • مصادقة Keycloak OAuth2 PKCE + تخزين مؤقت ذكي للجلسات والتوكن (JWT)       ║
║  • استخراج تلقائي لكود الباقة (serviceClassCode) ونوع الخط من التوكن         ║
║  • فحص متوازي فائق السرعة للمجموعات والحسابات المحفوظة (Async Worker Pool)   ║
║  • شراء قسائم (طلبات / بيم / كل التجار الديناميكيين) + شاشة تأكيد           ║
║  • تحويل النقاط لكاش (PATCH ConvertPointToEMoney - مؤكد 100%)               ║
║  • فحص رصيد الكاش باك / E-Money النشط على المحفظة + خزنة العمليات           ║
║  • صفر مكتبات خارجية إضافية (فقط python-telegram-bot)                        ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import html as html_lib
import http.cookiejar
import json
import logging
import os
import re
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# ═════════════════════════════════════════════════════════════════════════════
#                              CONFIGURATION
# ═════════════════════════════════════════════════════════════════════════════

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "9072203985:AAGkUGACbF1LUhhwlpOvckwj9kl5nj14-z4").strip()
ADMIN_IDS_CONFIG: Any = [1444139300]

MAX_CONCURRENT_CHECKS: int = 5
ACCOUNTS_PER_PAGE: int = 8
ACCOUNTS_FILE: str = "shokran_accounts.json"
HISTORY_FILE: str = "shokran_vouchers_history.json"

# نقاط اتصال فودافون مصر (Endpoints)
WEB_BASE       = "https://web.vodafone.com.eg"
AUTH_URL       = f"{WEB_BASE}/auth/realms/vf-realm/protocol/openid-connect/auth"
TOKEN_URL      = f"{WEB_BASE}/auth/realms/vf-realm/protocol/openid-connect/token"
REDIRECT_URI   = f"{WEB_BASE}/spa/myHome"
CLIENT_ID_AUTH = "website"
API_CLIENT_ID  = "WebsiteConsumer"

POINTS_URL     = f"{WEB_BASE}/services/dxl/loyaltymng/loyaltyProgramMember"
MERCHANTS_URL  = f"{WEB_BASE}/services/dxl/catalog/productOffering"
TIERS_BASE_URL = f"{WEB_BASE}/services/dxl/catalog/productOffering"
REDEEM_URL     = f"{WEB_BASE}/services/dxl/ppv/processPaymentVoucherAPI/v2/processPaymentVoucher/redeem"
PROMO_URL      = f"{WEB_BASE}/services/dxl/promo/promotion"


# ═════════════════════════════════════════════════════════════════════════════
#                              LOGGING SETUP
# ═════════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("ShokranBot")


def parse_admin_ids(raw: Any) -> Set[int]:
    result: Set[int] = set()
    if isinstance(raw, int):
        result.add(raw)
    elif isinstance(raw, (list, tuple, set)):
        for item in raw:
            try:
                result.add(int(str(item).strip()))
            except ValueError:
                pass
    elif isinstance(raw, str):
        for part in re.split(r"[,;\s]+", raw.strip()):
            if part.isdigit():
                result.add(int(part))
    return result


ADMIN_IDS: Set[int] = parse_admin_ids(ADMIN_IDS_CONFIG)


# ═════════════════════════════════════════════════════════════════════════════
#                         FORMATTING & VALIDATION
# ═════════════════════════════════════════════════════════════════════════════

def esc(val: Any) -> str:
    return html_lib.escape(str(val if val is not None else ""))


def fmt_int(n: Any) -> str:
    try:
        return f"{int(float(n)):,}"
    except Exception:
        return str(n)


def fmt_date(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "غير محدد"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(iso_str)


def fmt_epoch_ms(ms: Any) -> str:
    try:
        dt = datetime.fromtimestamp(float(ms) / 1000.0)
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "غير محدد"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def normalize_phone(raw: str) -> str:
    p = (raw or "").strip().lstrip("+").replace(" ", "").replace("-", "")
    if p.startswith("20") and len(p) == 12:
        return "0" + p[2:]
    if p.startswith("2") and len(p) == 12:
        return "0" + p[1:]
    return p


def validate_phone(phone: str) -> bool:
    return phone.isdigit() and len(phone) == 11 and phone.startswith(("010", "011", "012", "015"))


def generate_reference() -> str:
    return f"{int(time.time() * 10)}o{'0' * 12}"


def decode_jwt_payload(token: str) -> Dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        decoded = base64.urlsafe_b64decode(b64.encode("ascii"))
        data = json.loads(decoded.decode("utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ═════════════════════════════════════════════════════════════════════════════
#                       ATOMIC STORAGE & DATA REPOSITORY
# ═════════════════════════════════════════════════════════════════════════════

def _atomic_write_json(filepath: str, data: Any) -> None:
    tmp_file = f"{filepath}.tmp"
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, filepath)
    except Exception as e:
        logger.error("فشل الكتابة في %s: %s", filepath, e)
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except OSError:
                pass


class AccountStore:
    @staticmethod
    def load_all() -> Dict[str, Dict[str, Any]]:
        if not os.path.exists(ACCOUNTS_FILE):
            return {}
        try:
            with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return {}

            normalized: Dict[str, Dict[str, Any]] = {}
            migrated = False
            for phone, val in raw.items():
                if isinstance(val, str):
                    normalized[phone] = {
                        "password": val,
                        "balance": None,
                        "status": "",
                        "tariff": "",
                        "updated_at": "",
                    }
                    migrated = True
                elif isinstance(val, dict) and "password" in val:
                    normalized[phone] = val

            if migrated:
                _atomic_write_json(ACCOUNTS_FILE, normalized)
            return normalized
        except Exception as e:
            logger.error("خطأ قراءة ملف الحسابات: %s", e)
            return {}

    @classmethod
    def get(cls, phone: str) -> Optional[Dict[str, Any]]:
        return cls.load_all().get(phone)

    @classmethod
    def get_password(cls, phone: str) -> Optional[str]:
        acc = cls.get(phone)
        return acc.get("password") if acc else None

    @classmethod
    def upsert(
        cls,
        phone: str,
        password: Optional[str] = None,
        balance: Optional[float] = None,
        status: Optional[str] = None,
        tariff: Optional[str] = None,
    ) -> None:
        accounts = cls.load_all()
        entry = accounts.get(phone, {
            "password": "",
            "balance": None,
            "status": "",
            "tariff": "",
            "updated_at": "",
        })
        if password is not None:
            entry["password"] = password
        if balance is not None:
            entry["balance"] = int(float(balance))
        if status is not None:
            entry["status"] = status
        if tariff is not None:
            entry["tariff"] = tariff
        entry["updated_at"] = now_str()

        accounts[phone] = entry
        _atomic_write_json(ACCOUNTS_FILE, accounts)

    @classmethod
    def delete(cls, phone: str) -> bool:
        accounts = cls.load_all()
        if phone in accounts:
            del accounts[phone]
            _atomic_write_json(ACCOUNTS_FILE, accounts)
            return True
        return False


class HistoryStore:
    @staticmethod
    def load_all() -> List[Dict[str, Any]]:
        if not os.path.exists(HISTORY_FILE):
            return []
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    @classmethod
    def add_record(cls, record: Dict[str, Any]) -> None:
        records = cls.load_all()
        record["created_at"] = now_str()
        records.insert(0, record)
        _atomic_write_json(HISTORY_FILE, records[:200])


# ═════════════════════════════════════════════════════════════════════════════
#                     RESILIENT HTTP CLIENT (STDLIB ONLY)
# ═════════════════════════════════════════════════════════════════════════════

class _RedirectTracker(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        super().__init__()
        self.visited: List[str] = []

    def reset(self) -> None:
        self.visited = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.visited.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass
class HTTPResponse:
    status_code: int
    headers: Dict[str, str]
    content: bytes
    url: str
    history: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


class HTTPSession:
    DEFAULT_UA = (
        "Mozilla/5.0 (Linux; Android 14; SM-S928B) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Mobile Safari/537.36"
    )

    def __init__(self) -> None:
        self.cookies = http.cookiejar.CookieJar()
        self._tracker = _RedirectTracker()
        ssl_ctx = ssl.create_default_context()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies),
            self._tracker,
            urllib.request.HTTPSHandler(context=ssl_ctx),
        )
        self.base_headers: Dict[str, str] = {
            "User-Agent": self.DEFAULT_UA,
            "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Connection": "keep-alive",
        }

    @staticmethod
    def _decode_body(raw: bytes, headers: Dict[str, str]) -> bytes:
        if not raw:
            return b""
        enc = ""
        for k, v in headers.items():
            if k.lower() == "content-encoding":
                enc = v.lower()
                break
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            try:
                return gzip.decompress(raw)
            except Exception:
                return raw
        return raw

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        json_data: Any = None,
        timeout: int = 30,
        retries: int = 2,
    ) -> HTTPResponse:
        if params:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{urllib.parse.urlencode(params, safe='@$.,')}"

        body: Optional[bytes] = None
        merged = dict(self.base_headers)

        if json_data is not None:
            body = json.dumps(json_data, ensure_ascii=False).encode("utf-8")
            merged["Content-Type"] = "application/json"
        elif data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8")
            merged["Content-Type"] = "application/x-www-form-urlencoded"

        if headers:
            merged.update(headers)

        last_err: Optional[Exception] = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=body, headers=merged, method=method.upper())
            self._tracker.reset()
            try:
                resp = self.opener.open(req, timeout=timeout)
                hdrs = dict(resp.headers.items()) if resp.headers else {}
                raw = self._decode_body(resp.read(), hdrs)
                return HTTPResponse(
                    status_code=resp.status,
                    headers=hdrs,
                    content=raw,
                    url=resp.url,
                    history=list(self._tracker.visited),
                )
            except urllib.error.HTTPError as e:
                hdrs = dict(e.headers.items()) if e.headers else {}
                try:
                    raw = self._decode_body(e.read(), hdrs)
                except Exception:
                    raw = b""
                if e.code in (502, 503, 504) and attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                return HTTPResponse(
                    status_code=e.code,
                    headers=hdrs,
                    content=raw,
                    url=url,
                    history=list(self._tracker.visited),
                )
            except (urllib.error.URLError, TimeoutError, ssl.SSLError) as e:
                last_err = e
                if attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                reason = getattr(e, "reason", str(e))
                raise ConnectionError(f"فشل الاتصال بالسيرفر: {reason}") from e

        raise ConnectionError(f"فشل الاتصال: {last_err}")

    def get(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("POST", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> HTTPResponse:
        return self.request("PATCH", url, **kwargs)


# ═════════════════════════════════════════════════════════════════════════════
#                         KEYCLOAK PKCE AUTHENTICATOR
# ═════════════════════════════════════════════════════════════════════════════

class KeycloakAuthenticator:
    def __init__(self, session: HTTPSession) -> None:
        self.session = session

    @staticmethod
    def _generate_pkce() -> Tuple[str, str]:
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode("ascii")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        return verifier, challenge

    @staticmethod
    def _extract_form_action(html_text: str) -> Optional[str]:
        patterns = (
            r'<form[^>]*id=["\']kc-form-login["\'][^>]*action=["\']([^"\']+)["\']',
            r'<form[^>]*action=["\']([^"\']+)["\'][^>]*id=["\']kc-form-login["\']',
            r'<form[^>]*action=["\']([^"\']*login-actions/authenticate[^"\']*)["\']',
        )
        for pat in patterns:
            match = re.search(pat, html_text, flags=re.IGNORECASE)
            if match:
                return html_lib.unescape(match.group(1))
        return None

    @staticmethod
    def _extract_auth_code(urls: List[str]) -> Optional[str]:
        for u in urls:
            if not u:
                continue
            qs = parse_qs(urlparse(u).query or "")
            if "code" in qs and qs["code"]:
                return qs["code"][0]
        return None

    def authenticate(self, phone: str, password: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        try:
            verifier, challenge = self._generate_pkce()
            state = secrets.token_urlsafe(32)
            nonce = secrets.token_urlsafe(32)

            try:
                self.session.get(WEB_BASE, timeout=15, retries=1)
            except Exception:
                pass

            auth_params = urlencode({
                "client_id": CLIENT_ID_AUTH,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": "openid",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            })
            r1 = self.session.get(f"{AUTH_URL}?{auth_params}", timeout=30)
            if r1.status_code != 200:
                return False, f"تعذر فتح صفحة الدخول (HTTP {r1.status_code})", None

            action_url = self._extract_form_action(r1.text)
            if not action_url:
                return False, "لم يتم العثور على نموذج الدخول (ربما هناك صيانة بالموقع)", None
            if not action_url.startswith("http"):
                action_url = urljoin(r1.url, action_url)

            r2 = self.session.post(
                action_url,
                data={"username": phone, "password": password, "credentialId": ""},
                headers={"Referer": r1.url, "Origin": WEB_BASE},
                timeout=30,
            )

            candidates: List[str] = [r2.url]
            for h in r2.history:
                candidates.extend([h, urljoin(action_url, h)])
            loc = r2.headers.get("Location") or r2.headers.get("location") or ""
            if loc:
                candidates.extend([loc, urljoin(action_url, loc)])

            code = self._extract_auth_code(candidates)
            if not code:
                if "kc-form-login" in r2.text:
                    err_m = re.search(r'id=["\']input-error["\'][^>]*>([^<]+)<', r2.text)
                    err_txt = html_lib.unescape(err_m.group(1).strip()) if err_m else "رقم الهاتف أو كلمة المرور غير صحيحة"
                    return False, err_txt, None
                return False, "فشل الحصول على رمز التفويض (Authorization Code)", None

            r3 = self.session.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "grant_type": "authorization_code",
                    "client_id": CLIENT_ID_AUTH,
                    "redirect_uri": REDIRECT_URI,
                    "code_verifier": verifier,
                },
                headers={"Accept": "application/json", "Origin": WEB_BASE},
                timeout=30,
            )
            if r3.status_code != 200:
                return False, f"فشل استلام التوكن (HTTP {r3.status_code})", None

            token_data = r3.json()
            if not token_data.get("access_token"):
                return False, "استجابة التوكن لا تحتوي على access_token", None

            return True, "OK", token_data

        except ConnectionError as e:
            return False, str(e), None
        except Exception as e:
            logger.exception("خطأ غير متوقع أثناء المصادقة لـ %s", phone)
            return False, f"خطأ غير متوقع: {type(e).__name__}", None


# ═════════════════════════════════════════════════════════════════════════════
#                    VODAFONE LOYALTY API CLIENT & CACHE
# ═════════════════════════════════════════════════════════════════════════════

class VodafoneLoyaltyClient:
    def __init__(self) -> None:
        self.session = HTTPSession()
        self.auth = KeycloakAuthenticator(self.session)
        self.phone: Optional[str] = None
        self.access_token: Optional[str] = None
        self.token_expiry: Optional[datetime] = None
        self.user_info: Dict[str, Any] = {}

    def is_valid(self) -> bool:
        if not self.access_token or not self.token_expiry:
            return False
        return datetime.now() < (self.token_expiry - timedelta(seconds=90))

    def login(self, phone: str, password: str) -> Tuple[bool, str]:
        ok, msg, data = self.auth.authenticate(phone, password)
        if not ok or not data:
            return False, msg

        self.phone = phone
        self.access_token = data["access_token"]
        jwt_claims = decode_jwt_payload(self.access_token)
        self.user_info = jwt_claims.get("userInfo") or {}

        if jwt_claims.get("exp"):
            try:
                self.token_expiry = datetime.fromtimestamp(int(jwt_claims["exp"]))
            except Exception:
                self.token_expiry = datetime.now() + timedelta(seconds=int(data.get("expires_in", 3600)))
        else:
            self.token_expiry = datetime.now() + timedelta(seconds=int(data.get("expires_in", 3600)))

        return True, "OK"

    @property
    def service_class_code(self) -> str:
        code = self.user_info.get("serviceClassCode")
        return str(code) if code is not None else "523"

    @property
    def tariff_name(self) -> str:
        return str(self.user_info.get("serviceClassName") or "")

    @property
    def subscriber_name(self) -> str:
        fn = self.user_info.get("firstName") or ""
        ln = self.user_info.get("lastName") or ""
        return f"{fn} {ln}".strip()

    @property
    def contract_type(self) -> str:
        ct = str(self.user_info.get("contractType") or "prepaid").lower()
        return ct if ct in ("prepaid", "postpaid", "hybrid") else "prepaid"

    def _headers(self, referer_path: str = "/spa/bf/loyaltyPoints") -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Accept-Language": "AR",
            "msisdn": self.phone or "",
            "clientId": API_CLIENT_ID,
            "User-Agent": "vodafoneandroid",
            "Accept": "application/json",
            "channel": "APP_PORTAL",
            "Content-Type": "application/json",
            "Origin": WEB_BASE,
            "X-Requested-With": "com.emeint.android.myservices",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
            "sec-ch-ua": '"Android WebView";v="159", "Not/A)Brand";v="8", "Chromium";v="159"',
            "sec-ch-ua-mobile": "?1",
            "sec-ch-ua-platform": '"Android"',
            "Referer": f"{WEB_BASE}{referer_path}",
        }

    # ─── 1. كشف رصيد النقاط ──────────────────────────────────────────
    def get_points(self) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        if not self.is_valid():
            return False, "انتهت الجلسة", None
        try:
            url = f"{POINTS_URL}/{self.phone}/loyaltyProgramProduct"
            r = self.session.get(
                url,
                headers=self._headers("/spa/bf/loyaltyPoints/loyalty-home/2"),
                params={"@type": "LoyaltyPoint"},
                timeout=30,
            )
            if r.status_code == 401:
                self.access_token = None
                return False, "انتهت صلاحية التوكن (401)", None
            if r.status_code != 200:
                return False, f"خطأ سيرفر (HTTP {r.status_code})", None

            data = r.json()
            if not isinstance(data, list) or not data:
                return True, "OK", {
                    "balance": 0,
                    "status": "N/A",
                    "account_id": None,
                    "segment": "",
                    "tariff": self.tariff_name,
                    "name": self.subscriber_name,
                }

            for item in data:
                acct = item.get("loyaltyAccount") or {}
                bal = (acct.get("loyaltyBalance") or {}).get("quantity", {}).get("balance")
                if bal is not None:
                    status = ""
                    for ch in item.get("characteristics", []):
                        if ch.get("name") == "memberStatus":
                            status = ch.get("value", "")
                            break
                    return True, "OK", {
                        "balance": int(float(bal)),
                        "status": status,
                        "account_id": acct.get("id") or item.get("accountId"),
                        "segment": item.get("productSpecId", ""),
                        "tariff": self.tariff_name,
                        "name": self.subscriber_name,
                    }

            return True, "OK", {
                "balance": 0,
                "status": "",
                "account_id": None,
                "segment": "",
                "tariff": self.tariff_name,
                "name": self.subscriber_name,
            }
        except Exception as e:
            return False, f"{type(e).__name__}: {e}", None

    # ─── 2. جلب كتالوج التجار ─────────────────────────────────────────
    def get_merchants_catalog(self) -> Tuple[bool, str, List[Dict[str, Any]]]:
        if not self.is_valid():
            return False, "انتهت الجلسة", []
        try:
            r = self.session.get(
                MERCHANTS_URL,
                headers=self._headers("/spa/bf/loyaltyPoints"),
                params={"@type": "LoyaltyMerchantsCatalog"},
                timeout=30,
            )
            if r.status_code == 401:
                self.access_token = None
                return False, "انتهت صلاحية التوكن (401)", []
            if r.status_code != 200:
                return False, f"خطأ جلب التجار (HTTP {r.status_code})", []
            data = r.json()
            return True, "OK", data if isinstance(data, list) else []
        except Exception as e:
            return False, f"{type(e).__name__}: {e}", []

    # ─── 3. جلب شرائح التحويل لكاش ────────────────────────────────────
    def get_cash_tiers(self) -> Tuple[bool, str, List[Dict[str, Any]]]:
        if not self.is_valid():
            return False, "انتهت الجلسة", []
        try:
            codes_to_try = [self.service_class_code]
            if "523" not in codes_to_try:
                codes_to_try.append("523")

            last_status = 0
            for code in codes_to_try:
                url = f"{TIERS_BASE_URL}/{code}"
                r = self.session.get(
                    url,
                    headers=self._headers("/spa/bf/loyaltyPoints/loyalty-home/2"),
                    params={
                        "@type": "LoyaltyTiersCatalog",
                        "category.@referredType": self.contract_type,
                    },
                    timeout=30,
                )
                last_status = r.status_code
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list) and data:
                        return True, "OK", data
                elif r.status_code == 401:
                    self.access_token = None
                    return False, "انتهت صلاحية التوكن (401)", []

            return False, f"لم يتم العثور على شرائح كاش (HTTP {last_status})", []
        except Exception as e:
            return False, f"{type(e).__name__}: {e}", []

    # ─── 4. شراء قسيمة تاجر ───────────────────────────────────────────
    def redeem_voucher(self, product_id: str, price_id: str) -> Dict[str, Any]:
        if not self.is_valid():
            return {"success": False, "message": "انتهت الجلسة"}

        ref = generate_reference()
        payload = {
            "ProcessPaymentVoucher": {
                "type": "EMoneyToMerchantVouchers",
                "details": {
                    "serialNumberId": {
                        "value": price_id,
                        "schemeName": "PriceId",
                    },
                },
                "roles": {
                    "redeemer": {
                        "id": [
                            {
                                "value": self.phone,
                                "schemeName": "msisdn",
                            }
                        ],
                    },
                },
                "relatedParty": {
                    "id": [
                        {
                            "value": product_id,
                            "schemeName": "ProductId",
                        }
                    ],
                },
                "parts": {
                    "channel": [
                        {
                            "id": [
                                {"value": "APP_PORTAL"}
                            ]
                        }
                    ],
                    "specification": {
                        "characteristicsValue": [
                            {
                                "characteristicName": "ReferenceNum",
                                "value": ref,
                            }
                        ],
                    },
                },
            },
        }

        try:
            r = self.session.post(
                REDEEM_URL,
                headers=self._headers(f"/spa/bf/loyaltyPoints/flat/voucherOffer/1/{product_id}"),
                json_data=payload,
                timeout=45,
            )
            if r.status_code == 401:
                self.access_token = None
                return {"success": False, "message": "انتهت صلاحية التوكن، أعد المحاولة"}

            try:
                body = r.json()
            except Exception:
                body = {"raw_text": r.text[:500]}

            parsed = self._parse_voucher_response(body)
            parsed["status_code"] = r.status_code
            parsed["reference"] = ref
            return parsed
        except Exception as e:
            return {"success": False, "message": f"{type(e).__name__}: {e}"}

    @staticmethod
    def _parse_voucher_response(body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict):
            return {"success": False, "message": "استجابة غير متوقعة من السيرفر"}

        res: Dict[str, Any] = {
            "success": False,
            "voucher_code": None,
            "valid_from": None,
            "valid_until": None,
            "remaining_emoney": None,
        }

        ids = body.get("id")
        if isinstance(ids, list):
            for item in ids:
                if isinstance(item, dict) and item.get("schemeName") == "Voucher":
                    res["voucher_code"] = item.get("value")
                    res["success"] = True
                    break

        vp = body.get("validityPeriod")
        if isinstance(vp, dict):
            if isinstance(vp.get("fromDate"), dict):
                res["valid_from"] = vp["fromDate"].get("date")
            if isinstance(vp.get("toDate"), dict):
                res["valid_until"] = vp["toDate"].get("date")

        chars = (
            body.get("parts", {})
            .get("specification", {})
            .get("characteristicsValue", [])
        )
        if isinstance(chars, list):
            for c in chars:
                if isinstance(c, dict) and c.get("characteristicName") == "REMAINING_EMONEY":
                    res["remaining_emoney"] = c.get("value")
                    break

        if not res["success"]:
            for key in ("reason", "message", "error", "errorMessage", "details"):
                if body.get(key):
                    res["message"] = str(body[key])
                    break
            else:
                res["message"] = f"رفض السيرفر العملية: {json.dumps(body, ensure_ascii=False)[:250]}"

        return res

    # ─── 5. تحويل النقاط لكاش (PATCH ConvertPointToEMoney — مؤكد 100%) ──
    def convert_to_cash(self, tier_id: str) -> Dict[str, Any]:
        if not self.is_valid():
            return {"success": False, "message": "انتهت الجلسة"}

        url = f"{POINTS_URL}/{self.phone}/loyaltyProgramProduct/{tier_id}"
        try:
            r = self.session.patch(
                url,
                headers=self._headers("/spa/bf/loyaltyPoints/loyalty-home/2"),
                params={"@type": "ConvertPointToEMoney"},
                json_data={},
                timeout=45,
            )
            if r.status_code == 401:
                self.access_token = None
                return {"success": False, "message": "انتهت صلاحية التوكن، أعد المحاولة"}

            if r.status_code == 555 or "Request Rejected" in r.text:
                return {
                    "success": False,
                    "status_code": 555,
                    "message": "تم رفض الطلب من جدار الحماية (WAF 555)",
                }

            # الاستجابة القياسية لنجاح التحويل هي HTTP 204 No Content
            if r.status_code in (200, 201, 202, 204):
                _, _, pts_after = self.get_points()
                _, _, gifts = self.get_cash_gifts()
                return {
                    "success": True,
                    "status_code": r.status_code,
                    "remaining_points": pts_after.get("balance") if pts_after else None,
                    "cash_gifts": gifts,
                }

            try:
                body = r.json()
                err_msg = str(
                    body.get("message")
                    or body.get("reason")
                    or body.get("error")
                    or json.dumps(body, ensure_ascii=False)[:220]
                )
            except Exception:
                err_msg = r.text[:220]

            return {
                "success": False,
                "status_code": r.status_code,
                "message": f"(HTTP {r.status_code}) {err_msg}",
            }
        except Exception as e:
            return {"success": False, "message": f"{type(e).__name__}: {e}"}

    # ─── 6. جلب رصيد الكاش باك / E-Money النشط على المحفظة ────────────
    def get_cash_gifts(self) -> Tuple[bool, str, List[Dict[str, Any]]]:
        if not self.is_valid():
            return False, "انتهت الجلسة", []
        try:
            r = self.session.get(
                PROMO_URL,
                headers=self._headers("/spa/bf/loyaltyPoints/loyalty-home/2"),
                params={
                    "@type": "Cash",
                    "$.context.type": "CashGifts",
                    "@baseType": "EM",
                    "lifecycleStatus": "UNDER_PROCESSING,PARTIALLY_REDEEMED",
                },
                timeout=30,
            )
            if r.status_code == 401:
                self.access_token = None
                return False, "انتهت صلاحية التوكن (401)", []
            if r.status_code != 200:
                return False, f"HTTP {r.status_code}", []
            data = r.json()
            return True, "OK", data if isinstance(data, list) else []
        except Exception as e:
            return False, f"{type(e).__name__}: {e}", []


class SessionManager:
    def __init__(self) -> None:
        self._clients: Dict[str, VodafoneLoyaltyClient] = {}
        self._locks: Dict[str, asyncio.Lock] = {}

    def _get_lock(self, phone: str) -> asyncio.Lock:
        if phone not in self._locks:
            self._locks[phone] = asyncio.Lock()
        return self._locks[phone]

    def invalidate(self, phone: str) -> None:
        self._clients.pop(phone, None)

    async def get_client(
        self, phone: str, password: str, force_refresh: bool = False
    ) -> Tuple[bool, str, Optional[VodafoneLoyaltyClient]]:
        lock = self._get_lock(phone)
        async with lock:
            client = self._clients.get(phone)
            if client and client.is_valid() and not force_refresh:
                return True, "OK", client

            new_client = VodafoneLoyaltyClient()
            ok, msg = await asyncio.to_thread(new_client.login, phone, password)
            if not ok:
                self._clients.pop(phone, None)
                return False, msg, None

            self._clients[phone] = new_client
            return True, "OK", new_client


SESSIONS = SessionManager()


# ═════════════════════════════════════════════════════════════════════════════
#                        CONVERSATION STATES & KEYBOARDS
# ═════════════════════════════════════════════════════════════════════════════

(
    ST_MAIN,
    ST_SINGLE_PHONE,
    ST_SINGLE_PASS,
    ST_MULTI_PHONES,
    ST_MULTI_UNIFIED,
    ST_MULTI_PASS,
    ST_ADD_PHONE,
    ST_ADD_PASS,
    ST_BULK_IMPORT,
) = range(9)


def main_menu_kb() -> InlineKeyboardMarkup:
    acc_count = len(AccountStore.load_all())
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💎 كشف حساب واحد", callback_data="menu:check_single"),
            InlineKeyboardButton("📋 كشف مجموعة", callback_data="menu:check_multi"),
        ],
        [
            InlineKeyboardButton(f"⚡ فحص كل المحفوظ ({acc_count})", callback_data="menu:check_all_saved"),
        ],
        [
            InlineKeyboardButton("🍔 قسيمة طلبات", callback_data="vou:quick:طلبات"),
            InlineKeyboardButton("🛒 قسيمة بيم", callback_data="vou:quick:بيم"),
        ],
        [
            InlineKeyboardButton("🎁 كل تجار القسائم", callback_data="vou:all_merchants"),
            InlineKeyboardButton("💵 تحويل لكاش", callback_data="cash:start"),
        ],
        [
            InlineKeyboardButton("💰 رصيد الكاش باك النشط", callback_data="gifts:start"),
        ],
        [
            InlineKeyboardButton("👥 إدارة الحسابات", callback_data="acc:menu:0"),
            InlineKeyboardButton("📜 سجل العمليات", callback_data="hist:list:0"),
        ],
    ])


def back_home_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")]
    ])


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ إلغاء العملية", callback_data="nav:home")]
    ])


def paginated_accounts_kb(
    action_prefix: str,
    page: int = 0,
    show_balance: bool = True,
) -> InlineKeyboardMarkup:
    accounts = AccountStore.load_all()
    phones = list(accounts.keys())
    total = len(phones)

    if total == 0:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ إضافة حساب الآن", callback_data="acc:add")],
            [InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")],
        ])

    max_page = max(0, (total - 1) // ACCOUNTS_PER_PAGE)
    page = max(0, min(page, max_page))
    start = page * ACCOUNTS_PER_PAGE
    chunk = phones[start : start + ACCOUNTS_PER_PAGE]

    rows: List[List[InlineKeyboardButton]] = []
    for ph in chunk:
        info = accounts[ph]
        bal = info.get("balance")
        bal_tag = f" • {fmt_int(bal)} 💎" if (show_balance and bal is not None) else ""
        rows.append([
            InlineKeyboardButton(f"📱 {ph}{bal_tag}", callback_data=f"{action_prefix}:{ph}")
        ])

    if max_page > 0:
        nav_row: List[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("◀️ السابق", callback_data=f"pg:{action_prefix}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(f"📄 {page + 1}/{max_page + 1}", callback_data="noop"))
        if page < max_page:
            nav_row.append(InlineKeyboardButton("التالي ▶️", callback_data=f"pg:{action_prefix}:{page + 1}"))
        rows.append(nav_row)

    rows.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])
    return InlineKeyboardMarkup(rows)


# ═════════════════════════════════════════════════════════════════════════════
#                            HELPER SENDERS
# ═════════════════════════════════════════════════════════════════════════════

async def safe_edit(query, text: str, reply_markup: Optional[InlineKeyboardMarkup] = None) -> None:
    try:
        await query.edit_message_text(
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
    except BadRequest as e:
        if "Message is not modified" not in str(e):
            logger.warning("safe_edit BadRequest: %s", e)


async def send_chunked_lines(context: ContextTypes.DEFAULT_TYPE, chat_id: int, lines: List[str]) -> None:
    chunk: List[str] = []
    length = 0
    part = 1

    for line in lines:
        add_len = len(line) + 1
        if length + add_len > 3500 and chunk:
            prefix = f"📊 <b>تابع النتائج (جزء {part})</b>\n\n" if part > 1 else ""
            await context.bot.send_message(
                chat_id,
                prefix + "\n".join(chunk),
                parse_mode=ParseMode.HTML,
            )
            chunk = [line]
            length = add_len
            part += 1
        else:
            chunk.append(line)
            length += add_len

    if chunk:
        prefix = f"📊 <b>تابع النتائج (جزء {part})</b>\n\n" if part > 1 else ""
        await context.bot.send_message(
            chat_id,
            prefix + "\n".join(chunk),
            parse_mode=ParseMode.HTML,
        )


def is_admin(user_id: Optional[int]) -> bool:
    return bool(user_id and user_id in ADMIN_IDS)


def _format_cash_gifts_block(gifts: List[Dict[str, Any]]) -> str:
    if not gifts:
        return ""
    parts: List[str] = ["\n💰 <b>رصيد الكاش باك على المحفظة:</b>"]
    for g in gifts:
        desc = g.get("description") or "كاش باك"
        chars = {c.get("name"): c.get("value") for c in (g.get("characteristics") or []) if isinstance(c, dict)}
        rem = chars.get("RemainingAmount") or chars.get("TotalRemainingAmount")
        code = chars.get("redemptionCode")
        exp_str = ""
        patterns = g.get("pattern") or []
        if patterns and isinstance(patterns[0], dict):
            end_ms = (patterns[0].get("validFor") or {}).get("endDateTime")
            if end_ms:
                exp_str = fmt_epoch_ms(end_ms)

        parts.append(f"• {esc(desc)}")
        if rem is not None:
            parts.append(f"  المتبقي: <b>{esc(rem)} جنيه</b>")
        if code:
            parts.append(f"  الكود المرجعي: <code>{esc(code)}</code>")
        if exp_str:
            parts.append(f"  صالح حتى: <code>{esc(exp_str)}</code>")
    return "\n".join(parts)


# ═════════════════════════════════════════════════════════════════════════════
#                         ENTRY & NAVIGATION HANDLERS
# ═════════════════════════════════════════════════════════════════════════════

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    if not user or not is_admin(user.id):
        uid = user.id if user else "Unknown"
        await update.message.reply_text(
            f"⛔ <b>وصول غير مصرح به</b>\n\n"
            f"🆔 معرّف حسابك: <code>{uid}</code>\n"
            f"أضف هذا الرقم في <code>ADMIN_IDS_CONFIG</code> داخل الكود ثم أعد التشغيل.",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    context.user_data.clear()
    acc_total = len(AccountStore.load_all())
    await update.message.reply_text(
        f"💎 <b>نظام إدارة نقاط شكرا فودافون — v3.1</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📂 الحسابات المحفوظة: <b>{acc_total}</b> حساب\n"
        f"⚡ الحالة: <b>متصل وجاهز</b>\n\n"
        f"اختر العملية المطلوبة من لوحة التحكم:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_kb(),
    )
    return ST_MAIN


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    if update.message:
        await update.message.reply_text(
            "✅ تم إلغاء العملية والعودة للقائمة الرئيسية.",
            reply_markup=main_menu_kb(),
        )
    return ST_MAIN


# ═════════════════════════════════════════════════════════════════════════════
#                        CENTRAL CALLBACK ROUTER
# ═════════════════════════════════════════════════════════════════════════════

async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if not query:
        return ST_MAIN

    user = update.effective_user
    if not user or not is_admin(user.id):
        await query.answer("⛔ غير مصرح", show_alert=True)
        return ConversationHandler.END

    data = query.data or ""
    if data == "noop":
        await query.answer()
        return ST_MAIN

    await query.answer()

    # ─── 1. الرئيسية ───────────────────────────────────────────────
    if data == "nav:home":
        context.user_data.clear()
        acc_total = len(AccountStore.load_all())
        await safe_edit(
            query,
            f"💎 <b>القائمة الرئيسية — شكرا فودافون</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📂 الحسابات المحفوظة: <b>{acc_total}</b> حساب\n\n"
            f"اختر من القائمة:",
            reply_markup=main_menu_kb(),
        )
        return ST_MAIN

    # ─── 2. تعدد الصفحات العام ─────────────────────────────────────
    if data.startswith("pg:"):
        parts = data.split(":")
        if len(parts) == 3 and parts[2].isdigit():
            prefix, page = parts[1], int(parts[2])
            await safe_edit(
                query,
                "📱 <b>اختر الحساب المطلوب:</b>",
                reply_markup=paginated_accounts_kb(prefix, page=page),
            )
        return ST_MAIN

    # ─── 3. كشف النقاط ─────────────────────────────────────────────
    if data == "menu:check_single":
        await safe_edit(
            query,
            "👤 <b>كشف نقاط حساب واحد</b>\n\n"
            "أرسل رقم الهاتف المكون من 11 رقماً:\n"
            "مثال: <code>01012345678</code>",
            reply_markup=cancel_kb(),
        )
        return ST_SINGLE_PHONE

    if data == "use_saved_single":
        phone = context.user_data.get("single_phone")
        pwd = AccountStore.get_password(phone) if phone else None
        if not phone or not pwd:
            await safe_edit(query, "❌ لا يوجد باسورد محفوظ لهذا الرقم.", reply_markup=back_home_kb())
            return ST_MAIN
        await safe_edit(query, f"⏳ جاري الاتصال وفحص <code>{esc(phone)}</code>...")
        await _run_single_check_and_reply(query.message, phone, pwd, edit_mode=True)
        context.user_data.clear()
        return ST_MAIN

    if data == "menu:check_multi":
        await safe_edit(
            query,
            "📋 <b>كشف مجموعة حسابات</b>\n\n"
            "أرسل الأرقام (كل رقم في سطر أو مفصولة بمسافة أو فاصلة):",
            reply_markup=cancel_kb(),
        )
        return ST_MULTI_PHONES

    if data == "unified:yes":
        await safe_edit(
            query,
            "🔑 <b>أرسل كلمة المرور الموحدة لجميع الأرقام:</b>",
            reply_markup=cancel_kb(),
        )
        return ST_MULTI_PASS

    if data == "unified:no":
        phones = context.user_data.get("multi_phones") or []
        await _execute_batch_check(query.message, context, phones, unified_pwd=None, edit_msg=query.message)
        context.user_data.clear()
        return ST_MAIN

    if data == "menu:check_all_saved":
        accounts = AccountStore.load_all()
        if not accounts:
            await safe_edit(query, "📭 لا توجد حسابات محفوظة لفحصها.", reply_markup=back_home_kb())
            return ST_MAIN
        phones = list(accounts.keys())
        await _execute_batch_check(query.message, context, phones, unified_pwd=None, edit_msg=query.message)
        return ST_MAIN

    # ─── 4. مسار القسائم (Vouchers) ────────────────────────────────
    if data.startswith("vou:quick:"):
        merchant_q = data.split(":", 2)[2]
        context.user_data["vou_mode"] = "quick"
        context.user_data["vou_query"] = merchant_q
        await safe_edit(
            query,
            f"🎁 <b>شراء قسيمة ({esc(merchant_q)})</b>\n\n"
            f"اختر الحساب المراد الشراء منه:",
            reply_markup=paginated_accounts_kb("vouacc", page=0),
        )
        return ST_MAIN

    if data == "vou:all_merchants":
        context.user_data["vou_mode"] = "browse"
        await safe_edit(
            query,
            "🎁 <b>كتالوج تجار القسائم</b>\n\n"
            "اختر الحساب لعرض جميع التجار والباقات المتاحة له:",
            reply_markup=paginated_accounts_kb("vouacc", page=0),
        )
        return ST_MAIN

    if data.startswith("vouacc:"):
        phone = data.split(":", 1)[1]
        context.user_data["vou_phone"] = phone
        return await _handle_voucher_account_selected(query, context, phone)

    if data.startswith("voumer:"):
        idx_str = data.split(":", 1)[1]
        if not idx_str.isdigit():
            return ST_MAIN
        merchants = context.user_data.get("vou_merchants_list") or []
        idx = int(idx_str)
        if not (0 <= idx < len(merchants)):
            await safe_edit(query, "❌ انتهت صلاحية القائمة، أعد المحاولة.", reply_markup=back_home_kb())
            return ST_MAIN
        return await _show_merchant_prices(query, context, merchants[idx])

    if data.startswith("vouconfirm:"):
        idx_str = data.split(":", 1)[1]
        if idx_str.isdigit():
            return await _show_voucher_confirmation(query, context, int(idx_str))
        return ST_MAIN

    if data.startswith("vouexec:"):
        idx_str = data.split(":", 1)[1]
        if idx_str.isdigit():
            return await _execute_voucher_purchase(query, context, int(idx_str))
        return ST_MAIN

    # ─── 5. مسار التحويل لكاش ─────────────────────────────────────
    if data == "cash:start":
        await safe_edit(
            query,
            "💵 <b>تحويل النقاط إلى كاش</b>\n\n"
            "اختر الحساب:",
            reply_markup=paginated_accounts_kb("cashacc", page=0),
        )
        return ST_MAIN

    if data.startswith("cashacc:"):
        phone = data.split(":", 1)[1]
        context.user_data["cash_phone"] = phone
        return await _handle_cash_account_selected(query, context, phone)

    if data.startswith("cashconfirm:"):
        idx_str = data.split(":", 1)[1]
        if idx_str.isdigit():
            return await _show_cash_confirmation(query, context, int(idx_str))
        return ST_MAIN

    if data.startswith("cashexec:"):
        idx_str = data.split(":", 1)[1]
        if idx_str.isdigit():
            return await _execute_cash_conversion(query, context, int(idx_str))
        return ST_MAIN

    # ─── 6. فحص رصيد الكاش باك النشط ───────────────────────────────
    if data == "gifts:start":
        await safe_edit(
            query,
            "💰 <b>فحص رصيد الكاش باك النشط على المحفظة</b>\n\n"
            "اختر الحساب:",
            reply_markup=paginated_accounts_kb("giftacc", page=0),
        )
        return ST_MAIN

    if data.startswith("giftacc:"):
        phone = data.split(":", 1)[1]
        return await _handle_check_cash_gifts(query, phone)

    # ─── 7. إدارة الحسابات ────────────────────────────────────────
    if data.startswith("acc:menu:"):
        page = int(data.split(":")[2])
        await _render_accounts_manager(query, page)
        return ST_MAIN

    if data == "acc:add":
        await safe_edit(
            query,
            "➕ <b>إضافة حساب جديد</b>\n\n"
            "أرسل رقم الهاتف (11 رقم):",
            reply_markup=cancel_kb(),
        )
        return ST_ADD_PHONE

    if data == "acc:bulk":
        await safe_edit(
            query,
            "📥 <b>إضافة جماعية للحسابات</b>\n\n"
            "أرسل الحسابات بصيغة <code>الرقم:الباسورد</code> (كل حساب في سطر):\n\n"
            "مثال:\n"
            "<code>01011111111:Pass1234\n01022222222:Pass5678</code>",
            reply_markup=cancel_kb(),
        )
        return ST_BULK_IMPORT

    if data.startswith("accdel:"):
        phone = data.split(":", 1)[1]
        AccountStore.delete(phone)
        SESSIONS.invalidate(phone)
        await _render_accounts_manager(query, page=0, notice=f"🗑 تم حذف <code>{esc(phone)}</code>")
        return ST_MAIN

    # ─── 8. سجل العمليات ───────────────────────────────────────────
    if data.startswith("hist:list:"):
        page = int(data.split(":")[2])
        await _render_voucher_history(query, page)
        return ST_MAIN

    return ST_MAIN


# ═════════════════════════════════════════════════════════════════════════════
#                         SINGLE & BATCH CHECK LOGIC
# ═════════════════════════════════════════════════════════════════════════════

async def _check_one_account(phone: str, password: str) -> Tuple[str, bool, str, Optional[Dict[str, Any]]]:
    ok, msg, client = await SESSIONS.get_client(phone, password)
    if not ok or not client:
        return phone, False, msg, None

    ok, msg, pts = await asyncio.to_thread(client.get_points)
    if not ok or not pts:
        SESSIONS.invalidate(phone)
        ok, msg, client = await SESSIONS.get_client(phone, password, force_refresh=True)
        if not ok or not client:
            return phone, False, msg, None
        ok, msg, pts = await asyncio.to_thread(client.get_points)
        if not ok or not pts:
            return phone, False, msg, None

    AccountStore.upsert(
        phone=phone,
        password=password,
        balance=pts["balance"],
        status=pts.get("status", ""),
        tariff=pts.get("tariff", ""),
    )
    return phone, True, "OK", pts


async def _run_single_check_and_reply(target_msg, phone: str, password: str, edit_mode: bool = False) -> None:
    _, ok, err, data = await _check_one_account(phone, password)
    if ok and data:
        name_line = f"👤 <b>الاسم:</b> {esc(data['name'])}\n" if data.get("name") else ""
        tariff_line = f"📦 <b>النظام:</b> <code>{esc(data['tariff'])}</code>\n" if data.get("tariff") else ""
        text = (
            f"✅ <b>نتيجة فحص النقاط</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 <b>الرقم:</b> <code>{esc(phone)}</code>\n"
            f"{name_line}"
            f"{tariff_line}"
            f"💎 <b>الرصيد:</b> <b>{fmt_int(data['balance'])} نقطة</b>\n"
            f"📊 <b>الحالة:</b> <code>{esc(data.get('status') or 'ACTIVE')}</code>\n"
            f"🆔 <b>معرّف الولاء:</b> <code>{esc(data.get('account_id') or 'N/A')}</code>"
        )
    else:
        text = (
            f"❌ <b>تعذر فحص الحساب</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 <code>{esc(phone)}</code>\n"
            f"⚠️ <b>السبب:</b> {esc(err)}"
        )

    if edit_mode:
        await target_msg.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=main_menu_kb())
    else:
        await target_msg.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_menu_kb())


async def single_phone_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = normalize_phone(update.message.text or "")
    if not validate_phone(phone):
        await update.message.reply_text(
            "❌ رقم غير صحيح. يجب أن يتكون من 11 رقماً ويبدأ بـ <code>01</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=cancel_kb(),
        )
        return ST_SINGLE_PHONE

    context.user_data["single_phone"] = phone
    saved_pwd = AccountStore.get_password(phone)
    if saved_pwd:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("⚡ استخدام الباسورد المحفوظ", callback_data="use_saved_single")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="nav:home")],
        ])
        await update.message.reply_text(
            f"💾 يوجد باسورد محفوظ للرقم <code>{esc(phone)}</code>.\n"
            f"اضغط الزر بالأسفل للفحص الفوري، أو أرسل كلمة مرور جديدة:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )
    else:
        await update.message.reply_text(
            f"🔑 أرسل كلمة المرور لحساب <code>{esc(phone)}</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=cancel_kb(),
        )
    return ST_SINGLE_PASS


async def single_pass_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = context.user_data.get("single_phone")
    if not phone:
        return await cmd_cancel(update, context)

    pwd = (update.message.text or "").strip()
    status_msg = await update.message.reply_text(
        f"⏳ جاري تسجيل الدخول وفحص <code>{esc(phone)}</code>...",
        parse_mode=ParseMode.HTML,
    )
    await _run_single_check_and_reply(status_msg, phone, pwd, edit_mode=True)
    context.user_data.clear()
    return ST_MAIN


async def multi_phones_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    tokens = re.split(r"[,\n\s;،]+", update.message.text or "")
    phones: List[str] = []
    invalid_count = 0

    for tok in tokens:
        if not tok.strip():
            continue
        np = normalize_phone(tok)
        if validate_phone(np):
            if np not in phones:
                phones.append(np)
        else:
            invalid_count += 1

    if not phones:
        await update.message.reply_text(
            "❌ لم يتم العثور على أي رقم صحيح. أعد إرسال الأرقام:",
            reply_markup=cancel_kb(),
        )
        return ST_MULTI_PHONES

    context.user_data["multi_phones"] = phones
    saved_accounts = AccountStore.load_all()
    saved_hits = sum(1 for p in phones if p in saved_accounts)

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ نعم، كلمة مرور موحدة", callback_data="unified:yes")],
        [InlineKeyboardButton("💾 لا، استخدم المحفوظ لكل رقم", callback_data="unified:no")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="nav:home")],
    ])
    extra = f"\n⚠️ تم تجاهل {invalid_count} إدخال غير صالح." if invalid_count else ""
    await update.message.reply_text(
        f"📋 <b>تأكيد الفحص الجماعي</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 عدد الأرقام الصحيحة: <b>{len(phones)}</b>\n"
        f"💾 المحفوظ منها مسبقاً: <b>{saved_hits}</b>{extra}\n\n"
        f"هل الحسابات لها كلمة مرور موحدة؟",
        parse_mode=ParseMode.HTML,
        reply_markup=kb,
    )
    return ST_MULTI_UNIFIED


async def multi_pass_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    pwd = (update.message.text or "").strip()
    phones = context.user_data.get("multi_phones") or []
    await _execute_batch_check(update.message, context, phones, unified_pwd=pwd, edit_msg=None)
    context.user_data.clear()
    return ST_MAIN


async def _execute_batch_check(
    anchor_msg,
    context: ContextTypes.DEFAULT_TYPE,
    phones: List[str],
    unified_pwd: Optional[str],
    edit_msg=None,
) -> None:
    chat_id = anchor_msg.chat_id
    accounts = AccountStore.load_all()

    valid_pairs: List[Tuple[str, str]] = []
    missing_pwd: List[str] = []
    for ph in phones:
        pwd = unified_pwd if unified_pwd else (accounts.get(ph, {}).get("password"))
        if pwd:
            valid_pairs.append((ph, pwd))
        else:
            missing_pwd.append(ph)

    if not valid_pairs:
        txt = "❌ لا توجد كلمات مرور متاحة لفحص الأرقام المحددة."
        if edit_msg:
            await edit_msg.edit_text(txt, reply_markup=main_menu_kb())
        else:
            await context.bot.send_message(chat_id, txt, reply_markup=main_menu_kb())
        return

    total = len(valid_pairs)
    if edit_msg:
        progress_msg = edit_msg
        await progress_msg.edit_text(
            f"⚡ <b>جاري الفحص المتوازي...</b>  <code>0/{total}</code>",
            parse_mode=ParseMode.HTML,
        )
    else:
        progress_msg = await context.bot.send_message(
            chat_id,
            f"⚡ <b>جاري الفحص المتوازي...</b>  <code>0/{total}</code>",
            parse_mode=ParseMode.HTML,
        )

    sem = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)
    completed = 0
    last_ui_update = time.monotonic()
    results_map: Dict[str, Tuple[bool, str, Optional[Dict[str, Any]]]] = {}

    async def worker(ph: str, pw: str) -> None:
        nonlocal completed, last_ui_update
        async with sem:
            _, ok, err, data = await _check_one_account(ph, pw)
            results_map[ph] = (ok, err, data)
            completed += 1
            now = time.monotonic()
            if (now - last_ui_update >= 1.5) or completed == total:
                last_ui_update = now
                pct = int((completed / total) * 100)
                bar = "█" * (pct // 10) + "░" * (10 - (pct // 10))
                try:
                    await progress_msg.edit_text(
                        f"⚡ <b>جاري الفحص المتوازي...</b>\n"
                        f"[{bar}] <b>{pct}%</b> (<code>{completed}/{total}</code>)",
                        parse_mode=ParseMode.HTML,
                    )
                except Exception:
                    pass

    await asyncio.gather(*(worker(ph, pw) for ph, pw in valid_pairs))

    lines: List[str] = [f"📊 <b>تقرير فحص النقاط ({len(phones)} حساب)</b>\n"]
    total_points = 0
    ok_count = 0

    for ph, _ in valid_pairs:
        ok, err, data = results_map[ph]
        if ok and data:
            pts = int(data["balance"])
            total_points += pts
            ok_count += 1
            lines.append(f"✅ <code>{esc(ph)}</code> ➔ <b>{fmt_int(pts)}</b> 💎")
        else:
            lines.append(f"❌ <code>{esc(ph)}</code> ➔ <i>{esc(err[:45])}</i>")

    for ph in missing_pwd:
        lines.append(f"⚠️ <code>{esc(ph)}</code> ➔ <i>لا يوجد باسورد محفوظ</i>")

    lines.extend([
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        f"✅ <b>ناجح:</b> {ok_count}/{len(phones)}",
        f"💎 <b>إجمالي النقاط:</b> <b>{fmt_int(total_points)}</b> نقطة",
    ])

    try:
        await progress_msg.delete()
    except Exception:
        pass

    await send_chunked_lines(context, chat_id, lines)
    await context.bot.send_message(chat_id, "اختر العملية التالية:", reply_markup=main_menu_kb())


# ═════════════════════════════════════════════════════════════════════════════
#                         VOUCHER FLOW (DYNAMIC & SAFE)
# ═════════════════════════════════════════════════════════════════════════════

def _match_merchant(catalog: List[Dict[str, Any]], query: str) -> Optional[Dict[str, Any]]:
    q = query.strip().lower()
    aliases = {
        "بيم": ["bim", "bim egypt", "بيم"],
        "طلبات": ["talabat", "talabat eg", "طلبات"],
    }
    targets = [q] + aliases.get(q, [])
    for target in targets:
        for m in catalog:
            name = (m.get("name") or "").lower()
            if target in name and m.get("productOfferingPrice"):
                return m
    return None


async def _handle_voucher_account_selected(query, context: ContextTypes.DEFAULT_TYPE, phone: str) -> int:
    pwd = AccountStore.get_password(phone)
    if not pwd:
        await safe_edit(query, "❌ لا يوجد باسورد محفوظ لهذا الحساب.", reply_markup=back_home_kb())
        return ST_MAIN

    await safe_edit(query, f"⏳ جاري جلب الرصيد وكتالوج القسائم لحساب <code>{esc(phone)}</code>...")

    ok, msg, client = await SESSIONS.get_client(phone, pwd)
    if not ok or not client:
        await safe_edit(query, f"❌ فشل الدخول: {esc(msg)}", reply_markup=back_home_kb())
        return ST_MAIN

    pts_task = asyncio.to_thread(client.get_points)
    cat_task = asyncio.to_thread(client.get_merchants_catalog)
    (ok_p, _, pts_data), (ok_c, err_c, catalog) = await asyncio.gather(pts_task, cat_task)

    if not ok_c:
        await safe_edit(query, f"❌ فشل جلب الكتالوج: {esc(err_c)}", reply_markup=back_home_kb())
        return ST_MAIN

    balance = int(pts_data["balance"]) if (ok_p and pts_data) else None
    if balance is not None:
        AccountStore.upsert(phone, balance=balance)
    context.user_data["vou_balance"] = balance

    voucher_merchants = [m for m in catalog if m.get("productOfferingPrice")]
    context.user_data["vou_merchants_list"] = voucher_merchants

    mode = context.user_data.get("vou_mode", "browse")
    if mode == "quick":
        target_q = context.user_data.get("vou_query", "طلبات")
        merchant = _match_merchant(voucher_merchants, target_q)
        if merchant:
            return await _show_merchant_prices(query, context, merchant)

    if not voucher_merchants:
        await safe_edit(query, "📭 لا توجد قسائم تجار متاحة حالياً في الكتالوج.", reply_markup=back_home_kb())
        return ST_MAIN

    buttons: List[List[InlineKeyboardButton]] = []
    for i, m in enumerate(voucher_merchants[:24]):
        m_name = m.get("name", "تاجر")
        prices_count = len(m.get("productOfferingPrice") or [])
        buttons.append([
            InlineKeyboardButton(f"🎁 {m_name} ({prices_count} فئات)", callback_data=f"voumer:{i}")
        ])
    buttons.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])

    bal_txt = f"💎 الرصيد الحالي: <b>{fmt_int(balance)} نقطة</b>\n" if balance is not None else ""
    await safe_edit(
        query,
        f"🎁 <b>اختر التاجر لشراء القسيمة</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 الحساب: <code>{esc(phone)}</code>\n"
        f"{bal_txt}\n"
        f"التجار المتاحون للقسائم ({len(voucher_merchants)}):",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ST_MAIN


async def _show_merchant_prices(query, context: ContextTypes.DEFAULT_TYPE, merchant: Dict[str, Any]) -> int:
    phone = context.user_data.get("vou_phone", "")
    balance = context.user_data.get("vou_balance")
    prices = merchant.get("productOfferingPrice") or []

    context.user_data["vou_selected_merchant"] = merchant
    context.user_data["vou_selected_prices"] = prices

    buttons: List[List[InlineKeyboardButton]] = []
    for idx, p in enumerate(prices):
        val = p.get("price", {}).get("taxIncludedAmount", {}).get("value", 0)
        buttons.append([
            InlineKeyboardButton(f"🎫 قسيمة بقيمة {fmt_int(val)} جنيه", callback_data=f"vouconfirm:{idx}")
        ])
    buttons.append([InlineKeyboardButton("🔙 اختيار تاجر آخر", callback_data="vou:all_merchants")])
    buttons.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])

    bal_txt = f"💎 الرصيد المتاح: <b>{fmt_int(balance)} نقطة</b>\n" if balance is not None else ""
    desc = (merchant.get("description") or "").strip()
    desc_txt = f"ℹ️ <i>{esc(desc)}</i>\n\n" if desc else ""

    await safe_edit(
        query,
        f"🎁 <b>{esc(merchant.get('name', 'القسيمة'))}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 الحساب: <code>{esc(phone)}</code>\n"
        f"{bal_txt}"
        f"{desc_txt}"
        f"اختر فئة القسيمة المطلوبة:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ST_MAIN


async def _show_voucher_confirmation(query, context: ContextTypes.DEFAULT_TYPE, idx: int) -> int:
    merchant = context.user_data.get("vou_selected_merchant")
    prices = context.user_data.get("vou_selected_prices") or []
    phone = context.user_data.get("vou_phone")
    balance = context.user_data.get("vou_balance")

    if not merchant or not (0 <= idx < len(prices)) or not phone:
        await safe_edit(query, "❌ انتهت بيانات الجلسة، أعد المحاولة.", reply_markup=back_home_kb())
        return ST_MAIN

    price_obj = prices[idx]
    val = price_obj.get("price", {}).get("taxIncludedAmount", {}).get("value", 0)
    bal_line = f"💎 رصيدك الحالي: <b>{fmt_int(balance)} نقطة</b>\n" if balance is not None else ""

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ نعم، تأكيد الشراء الآن", callback_data=f"vouexec:{idx}")],
        [InlineKeyboardButton("❌ تراجع", callback_data="nav:home")],
    ])
    await safe_edit(
        query,
        f"⚠️ <b>تأكيد عملية شراء القسيمة</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
        f"{bal_line}"
        f"🏪 <b>التاجر:</b> {esc(merchant.get('name'))}\n"
        f"💵 <b>قيمة القسيمة:</b> <b>{fmt_int(val)} جنيه</b>\n\n"
        f"هل أنت متأكد من إتمام عملية الاستبدال؟",
        reply_markup=kb,
    )
    return ST_MAIN


async def _execute_voucher_purchase(query, context: ContextTypes.DEFAULT_TYPE, idx: int) -> int:
    merchant = context.user_data.get("vou_selected_merchant")
    prices = context.user_data.get("vou_selected_prices") or []
    phone = context.user_data.get("vou_phone")

    if not merchant or not (0 <= idx < len(prices)) or not phone:
        await safe_edit(query, "❌ خطأ في بيانات العملية.", reply_markup=back_home_kb())
        return ST_MAIN

    pwd = AccountStore.get_password(phone)
    if not pwd:
        await safe_edit(query, "❌ لا يوجد باسورد محفوظ للحساب.", reply_markup=back_home_kb())
        return ST_MAIN

    price_obj = prices[idx]
    price_val = price_obj.get("price", {}).get("taxIncludedAmount", {}).get("value", 0)
    price_id = str(price_obj.get("id") or "")
    product_id = str(merchant.get("id") or "")
    merchant_name = str(merchant.get("name") or "قسيمة")

    await safe_edit(
        query,
        f"⏳ جاري إصدار قسيمة <b>{esc(merchant_name)}</b> ({fmt_int(price_val)} ج) لحساب <code>{esc(phone)}</code>...",
    )

    ok, msg, client = await SESSIONS.get_client(phone, pwd)
    if not ok or not client:
        await safe_edit(query, f"❌ فشل تسجيل الدخول: {esc(msg)}", reply_markup=back_home_kb())
        return ST_MAIN

    res = await asyncio.to_thread(client.redeem_voucher, product_id, price_id)

    if res.get("success") and res.get("voucher_code"):
        code = res["voucher_code"]
        valid_until = fmt_date(res.get("valid_until"))
        rem_emoney = res.get("remaining_emoney")

        HistoryStore.add_record({
            "phone": phone,
            "merchant": merchant_name,
            "amount": price_val,
            "code": code,
            "valid_until": valid_until,
        })

        rem_line = f"💰 <b>الرصيد المالي المتبقي:</b> {esc(rem_emoney)} جنيه\n" if rem_emoney is not None else ""
        await safe_edit(
            query,
            f"🎉 <b>تم شراء القسيمة بنجاح!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🏪 <b>التاجر:</b> {esc(merchant_name)}\n"
            f"💵 <b>القيمة:</b> <b>{fmt_int(price_val)} جنيه</b>\n"
            f"🎫 <b>كود القسيمة:</b> <code>{esc(code)}</code>\n"
            f"📅 <b>صالحة حتى:</b> <code>{esc(valid_until)}</code>\n"
            f"{rem_line}"
            f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n\n"
            f"💾 <i>تم حفظ الكود تلقائياً في سجل العمليات.</i>",
            reply_markup=back_home_kb(),
        )
    else:
        await safe_edit(
            query,
            f"❌ <b>فشلت عملية شراء القسيمة</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 الحساب: <code>{esc(phone)}</code>\n"
            f"⚠️ السبب: {esc(res.get('message', 'غير معروف'))}",
            reply_markup=back_home_kb(),
        )

    context.user_data.clear()
    return ST_MAIN


# ═════════════════════════════════════════════════════════════════════════════
#                     CASH CONVERSION & CASH GIFTS FLOW
# ═════════════════════════════════════════════════════════════════════════════

async def _handle_cash_account_selected(query, context: ContextTypes.DEFAULT_TYPE, phone: str) -> int:
    pwd = AccountStore.get_password(phone)
    if not pwd:
        await safe_edit(query, "❌ لا يوجد باسورد محفوظ.", reply_markup=back_home_kb())
        return ST_MAIN

    await safe_edit(query, f"⏳ جاري فحص الرصيد وشرائح الكاش لحساب <code>{esc(phone)}</code>...")

    ok, msg, client = await SESSIONS.get_client(phone, pwd)
    if not ok or not client:
        await safe_edit(query, f"❌ فشل الدخول: {esc(msg)}", reply_markup=back_home_kb())
        return ST_MAIN

    (ok_p, err_p, pts_data), (ok_t, err_t, tiers) = await asyncio.gather(
        asyncio.to_thread(client.get_points),
        asyncio.to_thread(client.get_cash_tiers),
    )

    if not ok_p or not pts_data:
        await safe_edit(query, f"❌ تعذر جلب الرصيد: {esc(err_p)}", reply_markup=back_home_kb())
        return ST_MAIN

    balance = int(pts_data["balance"])
    AccountStore.upsert(phone, balance=balance)

    if not ok_t or not tiers:
        await safe_edit(query, f"❌ تعذر جلب شرائح الكاش: {esc(err_t)}", reply_markup=back_home_kb())
        return ST_MAIN

    eligible: List[Dict[str, Any]] = []
    for t in tiers:
        for pop in t.get("productOfferingPrice", []):
            price_val = pop.get("price", {}).get("taxIncludedAmount", {}).get("value", 0)
            ranges = pop.get("prodSpecCharValueUse", [])
            for r in ranges:
                mn = int(r.get("minCardinality", 0))
                mx = int(r.get("maxCardinality", 9999999))
                if mn <= balance <= mx:
                    eligible.append({
                        "tier_id": t.get("id", ""),
                        "price": price_val,
                        "min": mn,
                        "max": mx,
                    })
                    break

    if not eligible:
        await safe_edit(
            query,
            f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
            f"💎 <b>الرصيد:</b> <b>{fmt_int(balance)} نقطة</b>\n\n"
            f"⚠️ <b>الرصيد غير مؤهل لأي شريحة كاش حالياً</b>\n"
            f"(الحد الأدنى للتحويل يبدأ من 1,000 نقطة).",
            reply_markup=back_home_kb(),
        )
        return ST_MAIN

    context.user_data["cash_eligible"] = eligible
    context.user_data["cash_balance"] = balance

    buttons: List[List[InlineKeyboardButton]] = []
    for i, item in enumerate(eligible):
        buttons.append([
            InlineKeyboardButton(
                f"💵 تحويل إلى {fmt_int(item['price'])} جنيه ({item['tier_id']})",
                callback_data=f"cashconfirm:{i}",
            )
        ])
    buttons.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])

    await safe_edit(
        query,
        f"💵 <b>شرائح التحويل لكاش المتاحة</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
        f"💎 <b>الرصيد:</b> <b>{fmt_int(balance)} نقطة</b>\n\n"
        f"اختر الشريحة المناسبة:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ST_MAIN


async def _show_cash_confirmation(query, context: ContextTypes.DEFAULT_TYPE, idx: int) -> int:
    eligible = context.user_data.get("cash_eligible") or []
    phone = context.user_data.get("cash_phone")
    if not phone or not (0 <= idx < len(eligible)):
        await safe_edit(query, "❌ بيانات غير صالحة.", reply_markup=back_home_kb())
        return ST_MAIN

    item = eligible[idx]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ تأكيد التحويل لكاش", callback_data=f"cashexec:{idx}")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="nav:home")],
    ])
    await safe_edit(
        query,
        f"⚠️ <b>تأكيد تحويل النقاط لكاش</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
        f"💵 <b>المبلغ:</b> <b>{fmt_int(item['price'])} جنيه</b>\n"
        f"🏷 <b>الشريحة:</b> <code>{esc(item['tier_id'])}</code>\n\n"
        f"هل تريد تنفيذ العملية الآن؟",
        reply_markup=kb,
    )
    return ST_MAIN


async def _execute_cash_conversion(query, context: ContextTypes.DEFAULT_TYPE, idx: int) -> int:
    eligible = context.user_data.get("cash_eligible") or []
    phone = context.user_data.get("cash_phone")
    if not phone or not (0 <= idx < len(eligible)):
        await safe_edit(query, "❌ بيانات غير صالحة.", reply_markup=back_home_kb())
        return ST_MAIN

    pwd = AccountStore.get_password(phone)
    if not pwd:
        await safe_edit(query, "❌ لا يوجد باسورد محفوظ.", reply_markup=back_home_kb())
        return ST_MAIN

    item = eligible[idx]
    await safe_edit(query, f"⏳ جاري تحويل النقاط إلى <b>{fmt_int(item['price'])} جنيه كاش</b>...")

    ok, msg, client = await SESSIONS.get_client(phone, pwd)
    if not ok or not client:
        await safe_edit(query, f"❌ فشل الدخول: {esc(msg)}", reply_markup=back_home_kb())
        return ST_MAIN

    res = await asyncio.to_thread(client.convert_to_cash, item["tier_id"])
    if res.get("success"):
        rem_pts = res.get("remaining_points")
        if rem_pts is not None:
            AccountStore.upsert(phone, balance=rem_pts)

        gifts = res.get("cash_gifts") or []
        redemption_code = item["tier_id"]
        if gifts:
            chars = {c.get("name"): c.get("value") for c in (gifts[0].get("characteristics") or []) if isinstance(c, dict)}
            if chars.get("redemptionCode"):
                redemption_code = str(chars["redemptionCode"])

        HistoryStore.add_record({
            "phone": phone,
            "merchant": "تحويل كاش باك فودافون",
            "amount": item["price"],
            "code": redemption_code,
            "valid_until": "3 أيام",
        })

        rem_pts_line = f"💎 <b>النقاط المتبقية:</b> <b>{fmt_int(rem_pts)} نقطة</b>\n" if rem_pts is not None else ""
        gifts_block = _format_cash_gifts_block(gifts)

        await safe_edit(
            query,
            f"🎉 <b>تم تحويل النقاط لكاش بنجاح!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
            f"💵 <b>المبلغ المحوّل:</b> <b>{fmt_int(item['price'])} جنيه</b>\n"
            f"{rem_pts_line}"
            f"{gifts_block}",
            reply_markup=back_home_kb(),
        )
    else:
        await safe_edit(
            query,
            f"❌ <b>فشلت عملية التحويل لكاش</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 <code>{esc(phone)}</code>\n"
            f"⚠️ التفاصيل: {esc(res.get('message', ''))}",
            reply_markup=back_home_kb(),
        )

    context.user_data.clear()
    return ST_MAIN


async def _handle_check_cash_gifts(query, phone: str) -> int:
    pwd = AccountStore.get_password(phone)
    if not pwd:
        await safe_edit(query, "❌ لا يوجد باسورد محفوظ.", reply_markup=back_home_kb())
        return ST_MAIN

    await safe_edit(query, f"⏳ جاري فحص رصيد الكاش باك لحساب <code>{esc(phone)}</code>...")
    ok, msg, client = await SESSIONS.get_client(phone, pwd)
    if not ok or not client:
        await safe_edit(query, f"❌ فشل الدخول: {esc(msg)}", reply_markup=back_home_kb())
        return ST_MAIN

    ok_g, err_g, gifts = await asyncio.to_thread(client.get_cash_gifts)
    if not ok_g:
        await safe_edit(query, f"❌ تعذر جلب البيانات: {esc(err_g)}", reply_markup=back_home_kb())
        return ST_MAIN

    if not gifts:
        await safe_edit(
            query,
            f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n\n"
            f"📭 لا يوجد رصيد كاش باك نشط حالياً على هذا الرقم.",
            reply_markup=back_home_kb(),
        )
        return ST_MAIN

    block = _format_cash_gifts_block(gifts)
    await safe_edit(
        query,
        f"📱 <b>الحساب:</b> <code>{esc(phone)}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━"
        f"{block}",
        reply_markup=back_home_kb(),
    )
    return ST_MAIN


# ═════════════════════════════════════════════════════════════════════════════
#                    ACCOUNTS MANAGER & VOUCHER HISTORY
# ═════════════════════════════════════════════════════════════════════════════

async def _render_accounts_manager(query, page: int = 0, notice: str = "") -> None:
    accounts = AccountStore.load_all()
    phones = list(accounts.keys())
    total = len(phones)

    max_page = max(0, (total - 1) // ACCOUNTS_PER_PAGE)
    page = max(0, min(page, max_page))
    start = page * ACCOUNTS_PER_PAGE
    chunk = phones[start : start + ACCOUNTS_PER_PAGE]

    lines: List[str] = []
    if notice:
        lines.extend([notice, ""])

    lines.append(f"👥 <b>إدارة الحسابات المحفوظة ({total})</b>")
    lines.append("━━━━━━━━━━━━━━━━━━━━")

    buttons: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("➕ إضافة حساب", callback_data="acc:add"),
            InlineKeyboardButton("📥 إضافة جماعية", callback_data="acc:bulk"),
        ]
    ]

    if not chunk:
        lines.append("\n📭 لا توجد حسابات محفوظة بعد.")
    else:
        lines.append("<i>اضغط على علامة الحذف 🗑 بجانب أي رقم لإزالته:</i>\n")
        for ph in chunk:
            info = accounts[ph]
            bal = info.get("balance")
            bal_str = f"{fmt_int(bal)} 💎" if bal is not None else "غير مفحوص"
            lines.append(f"• <code>{esc(ph)}</code> — <b>{bal_str}</b>")
            buttons.append([
                InlineKeyboardButton(f"🗑 حذف {ph}", callback_data=f"accdel:{ph}")
            ])

    if max_page > 0:
        nav_row: List[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("◀️ السابق", callback_data=f"acc:menu:{page - 1}"))
        nav_row.append(InlineKeyboardButton(f"📄 {page + 1}/{max_page + 1}", callback_data="noop"))
        if page < max_page:
            nav_row.append(InlineKeyboardButton("التالي ▶️", callback_data=f"acc:menu:{page + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])
    await safe_edit(query, "\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


async def add_phone_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = normalize_phone(update.message.text or "")
    if not validate_phone(phone):
        await update.message.reply_text(
            "❌ رقم غير صحيح. أرسل 11 رقماً يبدأ بـ <code>01</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=cancel_kb(),
        )
        return ST_ADD_PHONE

    context.user_data["add_phone"] = phone
    await update.message.reply_text(
        f"🔑 أرسل كلمة المرور لحساب <code>{esc(phone)}</code>:",
        parse_mode=ParseMode.HTML,
        reply_markup=cancel_kb(),
    )
    return ST_ADD_PASS


async def add_pass_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = context.user_data.get("add_phone")
    if not phone:
        return await cmd_cancel(update, context)

    pwd = (update.message.text or "").strip()
    AccountStore.upsert(phone, password=pwd)
    SESSIONS.invalidate(phone)
    context.user_data.clear()

    await update.message.reply_text(
        f"✅ <b>تم حفظ الحساب بنجاح</b>\n\n"
        f"📱 <code>{esc(phone)}</code>\n"
        f"📂 إجمالي المحفوظ: <b>{len(AccountStore.load_all())}</b> حساب",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_kb(),
    )
    return ST_MAIN


async def bulk_import_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    raw_lines = (update.message.text or "").splitlines()
    added = 0
    skipped = 0

    for line in raw_lines:
        line = line.strip()
        if not line or ":" not in line:
            if line:
                skipped += 1
            continue
        ph_raw, pwd = line.split(":", 1)
        ph = normalize_phone(ph_raw)
        pwd = pwd.strip()
        if validate_phone(ph) and pwd:
            AccountStore.upsert(ph, password=pwd)
            SESSIONS.invalidate(ph)
            added += 1
        else:
            skipped += 1

    context.user_data.clear()
    await update.message.reply_text(
        f"📥 <b>نتيجة الإضافة الجماعية</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ تم حفظ/تحديث: <b>{added}</b> حساب\n"
        f"⚠️ تم تجاهل: <b>{skipped}</b> سطر غير صالح\n"
        f"📂 الإجمالي الكلي: <b>{len(AccountStore.load_all())}</b> حساب",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_kb(),
    )
    return ST_MAIN


async def _render_voucher_history(query, page: int = 0) -> None:
    records = HistoryStore.load_all()
    total = len(records)
    per_page = 6
    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    chunk = records[page * per_page : (page + 1) * per_page]

    lines = [f"📜 <b>سجل القسائم والتحويلات ({total})</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not chunk:
        lines.append("\n📭 لا توجد عمليات مسجلة بعد.")
    else:
        for r in chunk:
            lines.append(
                f"🎫 <b>{esc(r.get('merchant'))}</b> ({fmt_int(r.get('amount'))} ج)\n"
                f"   الكود: <code>{esc(r.get('code'))}</code>\n"
                f"   📱 {esc(r.get('phone'))} | 🕒 {esc(r.get('created_at'))}"
            )

    buttons: List[List[InlineKeyboardButton]] = []
    if max_page > 0:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"hist:list:{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{max_page + 1}", callback_data="noop"))
        if page < max_page:
            nav.append(InlineKeyboardButton("التالي ▶️", callback_data=f"hist:list:{page + 1}"))
        buttons.append(nav)

    buttons.append([InlineKeyboardButton("🏠 القائمة الرئيسية", callback_data="nav:home")])
    await safe_edit(query, "\n\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


# ═════════════════════════════════════════════════════════════════════════════
#                         APPLICATION & ERROR HANDLER
# ═════════════════════════════════════════════════════════════════════════════

async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, RetryAfter):
        logger.warning("Telegram RetryAfter: %s seconds", context.error.retry_after)
        return
    logger.error("حدث استثناء غير معالج:", exc_info=context.error)


async def post_init(app: Application) -> None:
    try:
        await app.bot.set_my_commands([
            ("start", "🚀 القائمة الرئيسية"),
            ("cancel", "❌ إلغاء العملية الحالية"),
        ])
    except TelegramError:
        pass
    logger.info("البوت جاهز للعمل | عدد الأدمن المصرّح لهم: %d", len(ADMIN_IDS))


def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            CallbackQueryHandler(callback_router),
        ],
        states={
            ST_MAIN: [
                CallbackQueryHandler(callback_router),
            ],
            ST_SINGLE_PHONE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, single_phone_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_SINGLE_PASS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, single_pass_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_MULTI_PHONES: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, multi_phones_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_MULTI_UNIFIED: [
                CallbackQueryHandler(callback_router),
            ],
            ST_MULTI_PASS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, multi_pass_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_ADD_PHONE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_phone_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_ADD_PASS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_pass_input),
                CallbackQueryHandler(callback_router),
            ],
            ST_BULK_IMPORT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, bulk_import_input),
                CallbackQueryHandler(callback_router),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cmd_cancel),
            CommandHandler("start", cmd_start),
            CallbackQueryHandler(callback_router),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_error_handler(global_error_handler)
    app.post_init = post_init
    return app


def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_NEW_BOT_TOKEN_HERE":
        print("❌ يرجى وضع توكن البوت الصحيح في متغير BOT_TOKEN أولاً.")
        sys.exit(1)

    app = build_application()
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n⏹ تم إيقاف البوت.")
