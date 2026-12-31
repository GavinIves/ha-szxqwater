"""Read-only client for Suzhou New District Water's online service hall."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp

from . import parse

_API = "https://www.szxqwater.com/mxapi/InApi_SZ/api/"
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
    """The portal rejected the supplied credentials."""


class RateLimited(WaterError):
    """The portal has asked the client to wait a day."""


class _Expired(WaterError):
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


class WaterClient:
    """Reuse a session, and allow one session renewal per refresh cycle."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._token = ""
        self._started: datetime | None = None
        self._expires: datetime | None = None
        self._lock = asyncio.Lock()
        self._renewed = False
        self._validated: list[str] | None = None
        self._confirmed: datetime | None = None
        self._previous: dict[str, float] = {}

    async def _request(
        self, path: str, params: dict[str, str] | None = None, body: dict | None = None
    ) -> Any:
        login = path == _LOGIN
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

    async def _login(self) -> None:
        self._token = ""
        # Match the site's password form. This digest is itself a credential.
        digest = hashlib.md5(
            f"{self._username}+{self._password}".encode(), usedforsecurity=False
        ).hexdigest()
        obj = await self._request(
            _LOGIN,
            body={
                "S_UserFlag": self._username,
                "S_ZhuCeFangShi": digest,
                "DengLuFangShi": 3,
            },
        )
        if not isinstance(obj, dict):
            raise WaterError
        if obj.get("ReturnCode") in (False, 0, "0", "false"):
            raise InvalidAuth
        token = obj.get("Token")
        if (
            not isinstance(token, str)
            or not token.strip()
            or "\n" in token
            or "\r" in token
        ):
            raise WaterError
        self._token = token.strip()
        self._started = datetime.now(UTC)
        self._expires = _expiry(self._token)
        self._confirmed = None

    def _record_expiration(self) -> None:
        """Measure the previous session without extra queries or background polling."""
        if self._started and self._confirmed:
            self._previous = {
                "previous_valid_hours": round(
                    (self._confirmed - self._started).total_seconds() / 3600, 2
                ),
                "previous_rejected_hours": round(
                    (datetime.now(UTC) - self._started).total_seconds() / 3600, 2
                ),
            }

    async def _get(self, path: str, **params: str) -> Any:
        try:
            result = await self._request(path, params)
        except _Expired:
            self._record_expiration()
            self._token = ""
            if self._renewed:
                raise WaterError from None
            self._renewed = True
        else:
            self._confirmed = datetime.now(UTC)
            return result
        # Only repeat the interrupted read, never replay the entire billing query.
        await self._login()
        try:
            result = await self._request(path, params)
            self._confirmed = datetime.now(UTC)
            return result
        except _Expired:
            self._token = ""
            raise WaterError from None

    async def _households(self) -> list[str]:
        self._renewed = False
        if not self._token or (
            self._expires and self._expires <= datetime.now(UTC) + timedelta(seconds=60)
        ):
            await self._login()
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

    async def async_validate(self) -> None:
        """Check a new config entry without using the daily bill quota."""
        async with self._lock:
            self._validated = await self._households()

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
        meter = await self._optional(
            _READINGS,
            UserNo=customer,
            starTime=(today - timedelta(days=15)).isoformat(),
            endTime=today.isoformat(),
        )
        result.update(parse.readings(meter))
        detail = None
        if latest:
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
            result = {}
            validated, self._validated = self._validated, None
            for customer in validated or await self._households():
                key = hashlib.sha256(
                    f"{self._username}\0{customer}".encode()
                ).hexdigest()
                result[key] = await self._household(customer, today)
            for household in result.values():
                household.update(
                    session_started=self._started,
                    session_expires=self._expires,
                    session_history=self._previous.copy(),
                )
            return result
