"""Read-only client for Suzhou New District Water's online service hall."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import re
import secrets
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp

from . import parse

_API = "https://www.szxqwater.com/mxapi/InApi_SZ/api/"
_SMS = "wangting/UserInfo/FaSongYZM"
_LOGIN = "wangting/UserInfo/Login"
_HOUSEHOLDS = "WaterBill/WaterBill/GetUserList_TuoMin"
_BILLS = "WaterBill/WaterBill/GetWaterBillInfo2024_TuoMin"
_DETAIL = "WaterBill/WaterBill/GetWaterBillDetail"
_READINGS = "WangTing/ChaoBiaoCXFK/GetChaoBiaoInfo"
_TIMEOUT = aiohttp.ClientTimeout(total=30)


class WaterError(Exception):
    """The service is unavailable or returned unexpected content."""


class NoHousehold(WaterError):
    """No water customer number is linked to this login."""


class InvalidAuth(WaterError):
    """The portal rejected the SMS code or the stored session."""


class SMSRejected(WaterError):
    """The portal could not send a text message."""


class NoUsername(WaterError):
    """This mobile login has no registered portal username."""


class RateLimited(WaterError):
    """The portal has asked the client to wait a day."""


class _Expired(InvalidAuth):
    """The current session was rejected."""


def _expiry(token: str) -> datetime | None:
    """Read an optional JWT expiry hint only for scheduling. Never trust it for auth."""
    parts = token.removeprefix("Bearer ").split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "==="))
        return datetime.fromtimestamp(int(payload["exp"]), UTC)
    except (binascii.Error, ValueError, KeyError, TypeError, OSError, OverflowError):
        return None


def _decode(raw: str, login: bool) -> Any:
    """This service returns both JSON and JSON encoded inside a JSON string."""
    value = raw
    for _ in range(2):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value.lstrip("\ufeff"))
        except ValueError:
            break
    message = (
        str(value.get("ReturnMessage") or "")
        if isinstance(value, dict)
        else value
        if isinstance(value, str)
        else ""
    )
    if "频繁" in message or "一天后再" in message:
        raise RateLimited
    if not login and any(
        word in message.lower()
        for word in (
            "未登录",
            "重新登录",
            "登录过期",
            "登录超时",
            "登录失效",
            "token过期",
            "token失效",
        )
    ):
        raise _Expired
    if not isinstance(value, (list, dict)):
        raise WaterError
    return value


def _window(today: date) -> tuple[str, str]:
    """The site includes the next billing period from the 26th onward."""
    end = today.replace(day=1) + timedelta(days=32) if today.day >= 26 else today
    # Include the prior year's final periods while the first bills are pending.
    start = f"{today.year - 1}11" if today.month < 3 else f"{today.year}01"
    return start, end.strftime("%Y%m")


def _sms_body(phone: str) -> dict[str, str]:
    """Serialize the request exactly as the service hall's SMS form does."""
    if not re.fullmatch(r"1[3-9][0-9]{9}", phone):
        raise SMSRejected
    rule = "".join(secrets.choice("0123456789") for _ in range(5))
    rule += str((time.time_ns() // 1_000_000) % 100_000_000)
    fields = ("SHMS", "FaSongYZM", "Post", phone, rule) * 2
    sequence = "|".join(fields[int(index)] for index in rule)
    tag = hashlib.md5(sequence.encode(), usedforsecurity=False).hexdigest()
    payload = json.dumps(
        {"Phone": phone, "Rule": rule, "Token": tag}, separators=(",", ":")
    )
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz1234567890"
    prefix = "".join(secrets.choice(alphabet) for _ in range(8))
    wrapped = prefix.encode() + base64.b64encode(payload.encode())
    return {"Secret": base64.b64encode(wrapped).decode("ascii")}


class WaterClient:
    """Use a persisted portal session. Only the interactive flow may send SMS."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        phone: str,
        *,
        token: str = "",
        session_started: str | None = None,
        username: str | None = None,
        login_digest: str | None = None,
    ) -> None:
        self._session = session
        self._phone = phone
        self._token = token
        self._started = parse.timestamp(session_started)
        self._expires = _expiry(token) if token else None
        self._lock = asyncio.Lock()
        self._validated: list[str] | None = None
        self._username = username
        self._login_digest = login_digest
        self._renewed = False
        self.read_meter = False
        self.read_tiers = False

    @property
    def session_data(self) -> dict[str, str]:
        """Return only the minimum credential and its start time, never the code."""
        if not self._token or not self._started:
            raise InvalidAuth
        data = {"token": self._token, "session_started": self._started.isoformat()}
        if self._username and self._login_digest:
            data.update(username=self._username, login_digest=self._login_digest)
        return data

    async def _request(
        self, path: str, params: dict[str, str] | None = None, body: dict | None = None
    ) -> Any:
        login = path in (_LOGIN, _SMS)
        headers = {
            "Authorization": "" if login else self._token,
            "S_Type": "PC",
            "S_OpenID": "",
            "ContentType": "application/x-www-form-urlencoded",
            "Origin": "https://www.szxqwater.com",
            "Referer": "https://www.szxqwater.com/wangting/",
        }
        try:
            async with self._session.request(
                "POST" if login else "GET",
                _API + path,
                headers=headers,
                params=params,
                json=body,
                timeout=_TIMEOUT,
                allow_redirects=False,
            ) as response:
                if response.status == 401:
                    if login:
                        raise InvalidAuth
                    raise _Expired
                if response.status == 429:
                    raise RateLimited
                if response.status != 200:
                    raise WaterError
                return _decode(await response.text(encoding="utf-8-sig"), login)
        except (aiohttp.ClientError, TimeoutError, UnicodeError, ValueError):
            # aiohttp exceptions and response bodies can include personal identifiers.
            raise WaterError from None

    async def async_send_sms(self) -> None:
        """Send once in response to an explicit form submission. Never retry."""
        obj = await self._request(_SMS, body=_sms_body(self._phone))
        if not isinstance(obj, dict) or obj.get("ReturnCode") not in (
            True,
            1,
            "1",
            "true",
        ):
            raise SMSRejected

    async def async_login_sms(self, code: str) -> None:
        """Exchange a code for the portal session and check linked households."""
        if not code or not code.isascii() or not code.isdigit():
            raise InvalidAuth
        obj = await self._request(
            _LOGIN,
            body={
                "S_UserPhone": self._phone,
                "S_YZM": code,
                "DengLuFangShi": 1,
            },
        )
        self._accept_login(obj, sms=True)
        self._validated = await self._households()

    def _accept_login(self, obj: Any, *, sms: bool) -> None:
        """Bind the session to the verified phone. Do not retain the profile."""
        if not isinstance(obj, dict):
            raise WaterError
        if obj.get("ReturnCode") in (False, 0, "0", "false"):
            raise InvalidAuth
        token = obj.get("Token")
        if not isinstance(token, str) or not token.strip() or not token.isprintable():
            raise WaterError
        rows = obj.get("ReturnData")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise WaterError
        profile = rows[0]
        if str(profile.get("S_UserPhone") or "") != self._phone:
            raise InvalidAuth
        username = profile.get("S_UserFlag")
        if sms:
            self._username = (
                username if isinstance(username, str) and username.strip() else None
            )
            self._login_digest = None
        elif not username or username != self._username:
            raise InvalidAuth
        self._token = token.strip()
        self._started = datetime.now(UTC)
        self._expires = _expiry(self._token)

    async def async_enable_fallback(self, password: str) -> None:
        """Check an explicitly supplied password before enabling background login."""
        if not self._username or not self._token:
            raise NoUsername
        digest = hashlib.md5(
            f"{self._username}+{password}".encode(), usedforsecurity=False
        ).hexdigest()
        await self._password_login(digest)
        self._login_digest = digest

    async def _password_login(self, digest: str) -> None:
        """Use the same password form as the portal. Never request a text here."""
        obj = await self._request(
            _LOGIN,
            body={
                "S_UserFlag": self._username,
                "S_ZhuCeFangShi": digest,
                "DengLuFangShi": 3,
            },
        )
        self._accept_login(obj, sms=False)

    async def _get(self, path: str, **params: str) -> Any:
        if not self._token:
            raise InvalidAuth
        try:
            return await self._request(path, params)
        except _Expired:
            if self._renewed or not self._username or not self._login_digest:
                raise InvalidAuth from None
            self._renewed = True
        await self._password_login(self._login_digest)
        # One attempt per cycle, and only replay the rejected read.
        return await self._request(path, params)

    async def _households(self) -> list[str]:
        rows = await self._get(_HOUSEHOLDS, OpenID="1")
        if not isinstance(rows, list):
            raise WaterError
        if not rows:
            raise NoHousehold
        numbers = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(
                row.get("CustomerNO"), (str, int)
            ):
                raise WaterError
            number = str(row["CustomerNO"]).strip()
            if not number:
                raise WaterError
            if number not in numbers:
                numbers.append(number)
        return numbers

    async def _optional(self, path: str, **params: str) -> Any:
        """Older water meters may have no daily telemetry or tier details."""
        try:
            return await self._get(path, **params)
        except (RateLimited, InvalidAuth):
            raise
        except WaterError:
            if not self._token:
                raise
            return None

    async def _household(self, customer: str, today: date) -> parse.Record:
        start, end = _window(today)
        data = await self._get(_BILLS, UserNo=customer, starTime=start, endTime=end)
        if not isinstance(data, dict):
            raise WaterError
        try:
            result, latest = parse.bills(data, today)
        except ValueError:
            raise WaterError from None
        meter = None
        if self.read_meter:
            meter = await self._optional(
                _READINGS,
                UserNo=customer,
                starTime=(today - timedelta(days=15)).isoformat(),
                endTime=today.isoformat(),
            )
        result.update(parse.readings(meter))
        detail = None
        if latest and self.read_tiers:
            fee_id = latest.get("I_FeeID") or latest.get("I_FEEID")
            if fee_id:
                detail = await self._optional(
                    _DETAIL, FeeID=str(fee_id), YM=str(latest["I_ZhangWuNY"])
                )
        result.update(parse.tiers(detail))
        suffix = customer[-4:] if len(customer) > 4 else ""
        result.update(
            label=f"水费户号 ••••{suffix}",
            last_update=datetime.now(UTC),
        )
        return result

    async def async_fetch(self) -> dict[str, parse.Record]:
        """Return a single, sanitized snapshot for all linked households."""
        async with self._lock:
            today = datetime.now(parse.CHINA).date()
            self._renewed = False
            result = {}
            validated, self._validated = self._validated, None
            for customer in validated or await self._households():
                key = hashlib.sha256(f"{self._phone}\0{customer}".encode()).hexdigest()
                result[key] = await self._household(customer, today)
            for household in result.values():
                household.update(
                    session_started=self._started,
                    session_expires=self._expires,
                    session_age_hours=round(
                        max(0, (datetime.now(UTC) - self._started).total_seconds())
                        / 3600,
                        2,
                    )
                    if self._started
                    else None,
                )
            return result
