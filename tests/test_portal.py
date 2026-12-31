"""Contract tests with synthetic replies, including login and session renewal."""

import base64
import hashlib
import json
import unittest
from datetime import UTC, date, datetime
from unittest.mock import patch

from custom_components.szxqwater import api, parse


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def text(self, **kwargs):
        return self.body if isinstance(self.body, str) else json.dumps(self.body)


class Session:
    """Fulfil a prescribed request sequence. No real HTTP calls are possible."""

    def __init__(self, *responses):
        self.calls = []
        self.responses = iter(responses)

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, int):
            return Response(response, None)
        return Response(200, response)


ACCOUNT = [{"CustomerNO": "demo-0056", "CellPhone": "EXCLUDE"}]
PHONE = "1" + "30" + "0" * 8
PROFILE = {
    "S_UserPhone": PHONE,
    "S_UserFlag": "registered-user",
    "S_UserPass": "EXCLUDE",
}
LOGIN = {"Token": "session-EXCLUDE", "ReturnCode": True, "ReturnData": [PROFILE]}
BILL = {
    "S_HM": "EXCLUDE",
    "N_QianFeiJE": 17.25,
    "wT1UL": "216",
    "wT2UL": "300",
    "N_YuCunKJE": 1.1,
    "S_ZhangDanXX": [
        {
            "I_FeeID": "EXCLUDE",
            "I_ZhangWuNY": 202612,
            "DL_KaiZhang": "2026-12-16 12:15:00",
            "I_ShangCiCM": 6,
            "I_BenCiCM": 10,
            "N_JieYu_BenQi": "0",
            "N_JE": 19.0,
            "I_SL": 4,
            "I_XiaoZhang": 0,
        }
    ],
}


def new_client(*responses):
    session = Session(*responses)
    client = api.WaterClient(session, PHONE)
    return client, session


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_session_reuse_and_redaction(self):
        client, session = new_client(
            json.dumps(json.dumps(LOGIN)),
            ACCOUNT * 2,
            BILL,
            ACCOUNT,
            BILL,
        )
        await client.async_login_sms("001236")
        self.assertEqual(len(session.calls), 2)
        snapshot = await client.async_fetch()
        refreshed = await client.async_fetch()
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(list(refreshed), list(snapshot))
        self.assertNotIn("EXCLUDE", str(snapshot))
        self.assertNotIn("demo-0056", str(snapshot))
        self.assertNotIn(PHONE, str(snapshot))
        value = next(iter(snapshot.values()))
        self.assertEqual(value["net_due"], 16.15)
        self.assertEqual(value["payment_status"], "unpaid")
        self.assertEqual(value["reading_end"], 10)
        self.assertEqual(value["bill_unit_price"], 4.75)
        self.assertEqual(value["current_balance"], 0)
        self.assertTrue(
            {"session_expires", "tiers", "readings", "latest_reading"}.isdisjoint(value)
        )
        self.assertEqual(
            [url.removeprefix(api._API) for _, url, _ in session.calls],
            [api._LOGIN, api._HOUSEHOLDS, api._BILLS, api._HOUSEHOLDS, api._BILLS],
        )
        method, url, req = session.calls[0]
        self.assertEqual((method, url), ("POST", api._API + api._LOGIN))
        self.assertEqual(
            req["json"],
            {
                "DengLuFangShi": 1,
                "S_UserPhone": PHONE,
                "S_YZM": "001236",
            },
        )
        self.assertNotIn("001236", str(client.session_data))
        self.assertNotIn("username", client.session_data)
        for method, url, req in session.calls[1:]:
            self.assertEqual(method, "GET")
            self.assertFalse(req["allow_redirects"])
            self.assertTrue(url.startswith("https://www.szxqwater.com/"))
            self.assertEqual(req["headers"]["Authorization"], LOGIN["Token"])
        self.assertEqual(
            session.calls[2][2]["params"]["UserNo"], ACCOUNT[0]["CustomerNO"]
        )

    async def test_sms_form(self):
        client, session = new_client({"ReturnCode": True})
        await client.async_send_sms()
        method, url, req = session.calls[0]
        self.assertEqual((method, url), ("POST", api._API + api._SMS))
        payload = json.loads(
            base64.b64decode(base64.b64decode(req["json"]["Secret"])[8:])
        )
        self.assertEqual(payload["Phone"], PHONE)
        rule = payload["Rule"]
        self.assertTrue(rule.isdigit())
        items = ["SHMS", "FaSongYZM", "Post", PHONE, rule]
        text = "|".join(items[int(character) % 5] for character in rule)
        self.assertEqual(
            payload["Token"],
            hashlib.md5(text.encode(), usedforsecurity=False).hexdigest(),
        )
        self.assertEqual(len(session.calls), 1)

    async def test_rejected_sms_never_retried(self):
        for response, exc in [
            ({"ReturnCode": False}, api.SMSRejected),
            (TimeoutError(), api.WaterError),
            (429, api.RateLimited),
        ]:
            client, session = new_client(response)
            with self.assertRaises(exc):
                await client.async_send_sms()
            self.assertEqual(len(session.calls), 1)

    async def test_password_fallback_only_retries_interrupted_read(self):
        client, session = new_client(
            LOGIN,
            ACCOUNT,
            {**LOGIN, "Token": "first"},
            401,
            {**LOGIN, "Token": "fresh"},
            BILL,
        )
        await client.async_login_sms("001236")
        await client.async_enable_fallback("testpass")
        data = next(iter((await client.async_fetch()).values()))
        self.assertEqual(data["reading_end"], 10)
        original, renewal, retry = session.calls[3:]
        self.assertEqual(original[:2], ("GET", api._API + api._BILLS))
        self.assertEqual(retry[:2], original[:2])
        self.assertEqual(retry[2]["params"], original[2]["params"])
        self.assertEqual(original[2]["headers"]["Authorization"], "first")
        self.assertEqual(retry[2]["headers"]["Authorization"], "fresh")
        self.assertEqual(renewal[:2], ("POST", api._API + api._LOGIN))
        self.assertEqual(renewal[2]["headers"]["Authorization"], "")
        self.assertEqual(renewal[2]["json"]["DengLuFangShi"], 3)
        self.assertEqual(renewal[2]["json"]["S_UserFlag"], "registered-user")
        self.assertNotIn("testpass", str(session.calls))
        self.assertEqual(client.session_data["token"], "fresh")
        self.assertNotIn("password", client.session_data)
        self.assertEqual(
            sum(url.endswith(api._HOUSEHOLDS) for _, url, _ in session.calls), 1
        )

    async def test_renewal_followed_by_rate_limit(self):
        client, session = new_client(
            LOGIN, ACCOUNT, LOGIN, 401, {**LOGIN, "Token": "renewed"}, 429
        )
        await client.async_login_sms("001236")
        await client.async_enable_fallback("testpass")
        with self.assertRaises(api.RateLimited):
            await client.async_fetch()
        self.assertEqual(client.session_data["token"], "renewed")
        self.assertEqual(len(session.calls), 6)

    async def test_renewal_cannot_loop(self):
        client, session = new_client(
            LOGIN, ACCOUNT, LOGIN, {"ReturnMessage": "请重新登录"}, LOGIN, 401
        )
        await client.async_login_sms("1234")
        await client.async_enable_fallback("testpass")
        with self.assertRaises(api.InvalidAuth):
            await client.async_fetch()
        self.assertEqual(len(session.calls), 6)

    async def test_sms_only_expiry(self):
        client, session = new_client(LOGIN, ACCOUNT, 401)
        await client.async_login_sms("001236")
        with self.assertRaises(api.InvalidAuth):
            await client.async_fetch()
        self.assertEqual(len(session.calls), 3)

    async def test_reject_account_mismatch(self):
        client, _ = new_client(
            LOGIN,
            ACCOUNT,
            {**LOGIN, "ReturnData": [{**PROFILE, "S_UserPhone": "another"}]},
        )
        await client.async_login_sms("001236")
        with self.assertRaises(api.InvalidAuth):
            await client.async_enable_fallback("testpass")
        self.assertNotIn("login_digest", client.session_data)

    async def test_one_bill_request_per_distinct_household(self):
        accounts = ACCOUNT + [{"CustomerNO": "demo-9999"}] + ACCOUNT
        client, session = new_client(LOGIN, accounts, BILL, {**BILL, "N_QianFeiJE": 99})
        await client.async_login_sms("1234")
        result = await client.async_fetch()
        self.assertEqual(len(result), 2)
        self.assertEqual({x["arrears"] for x in result.values()}, {17.25, 99})
        self.assertEqual(
            [url for _, url, _ in session.calls[2:]], [api._API + api._BILLS] * 2
        )
        self.assertEqual(
            [q["params"]["UserNo"] for _, _, q in session.calls[2:]],
            ["demo-0056", "demo-9999"],
        )

    async def test_malformed_customer_numbers_never_reach_billing(self):
        for number in (True, False, None, "", "  ", "a\nb"):
            with self.subTest(number=number):
                client, session = new_client(LOGIN, [{"CustomerNO": number}])
                with self.assertRaises(api.WaterError):
                    await client.async_login_sms("001236")
                self.assertEqual(len(session.calls), 2)

    async def test_login_errors(self):
        for replies, exc in [
            (({"ReturnCode": False, "ReturnMessage": "登录失败"},), api.InvalidAuth),
            ((LOGIN, []), api.NoHousehold),
            ((LOGIN, [{}]), api.WaterError),
            ((LOGIN, 401), api.InvalidAuth),
            ((LOGIN, ACCOUNT, "查询过于频繁，请一天后再进行查询。"), api.RateLimited),
            ((LOGIN, ACCOUNT, 429), api.RateLimited),
            ((LOGIN, ACCOUNT, {"S_ZhangDanXX": [{}]}), api.WaterError),
            ((302,), api.WaterError),
            (("<html>EXCLUDE</html>",), api.WaterError),
            ((TimeoutError("EXCLUDE"),), api.WaterError),
        ]:
            with self.subTest(exc=exc):
                client, session = new_client(*replies)
                with self.assertRaises(exc) as caught:
                    await client.async_login_sms("1234")
                    await client.async_fetch()
                self.assertNotIn("EXCLUDE", str(caught.exception))
                self.assertEqual(len(session.calls), len(replies))

    async def test_restored_session_has_no_post_or_unrequested_queries(self):
        session = Session(ACCOUNT, BILL)
        client = api.WaterClient(
            session,
            PHONE,
            token="existing",
            session_started=datetime.now(UTC).isoformat(),
        )
        data = next(iter((await client.async_fetch()).values()))
        self.assertEqual(data["bill_amount"], 19)
        self.assertEqual([m for m, _, _ in session.calls], ["GET", "GET"])
        self.assertEqual(client.session_data["token"], "existing")

    async def test_token_without_a_login_timestamp_is_usable(self):
        session = Session(ACCOUNT, BILL)
        client = api.WaterClient(session, PHONE, token="legacy")
        data = next(iter((await client.async_fetch()).values()))
        self.assertEqual(client.session_data, {"token": "legacy"})
        self.assertIsNone(data["session_started"])
        self.assertIsNone(data["session_age_hours"])

    async def test_validation_cache_expires(self):
        client, session = new_client(LOGIN, ACCOUNT, [{"CustomerNO": "new-1234"}], BILL)
        await client.async_login_sms("1234")
        with patch.object(api, "time") as clock:
            clock.monotonic.return_value = float("inf")
            await client.async_fetch()
        self.assertEqual(session.calls[3][2]["params"]["UserNo"], "new-1234")

    async def test_malformed_login_is_not_cached(self):
        for response in (
            {**LOGIN, "Token": "bad\nvalue"},
            {**LOGIN, "ReturnData": []},
            {**LOGIN, "ReturnData": [{"S_UserPhone": "different"}]},
        ):
            client, session = new_client(response)
            with self.assertRaises(api.WaterError):
                await client.async_login_sms("1234")
            self.assertEqual(len(session.calls), 1)
            with self.assertRaises(api.InvalidAuth):
                _ = client.session_data


class ParseTests(unittest.TestCase):
    def test_cross_year(self):
        self.assertEqual(api._window(date(2026, 12, 26)), ("202601", "202701"))
        self.assertEqual(api._window(date(2026, 10, 25)), ("202601", "202610"))
        self.assertEqual(api._window(date(2027, 1, 3)), ("202611", "202701"))
        rows = [
            {"I_ZhangWuNY": p, "I_SL": 4, "N_JE": a}
            for p, a in [(202601, 0.1), (202701, 8), (202612, 0.2)]
        ]
        data = parse.bills({"S_ZhangDanXX": rows}, date(2026, 12, 30))
        self.assertEqual(data["year_amount"], 0.3)
        self.assertEqual(data["year_usage"], 8)
        self.assertEqual(data["bill_count"], 2)
        self.assertEqual(data["bill_period"], "2027-01")
        self.assertEqual(data["previous_amount"], 0.2)
        self.assertIsNone(data["net_due"])

    def test_tier_allowance_balances_and_meter(self):
        today = date(2026, 12, 18)
        data = parse.bills(BILL, today)
        self.assertEqual(data["bill_amount"], 19.0)
        self.assertEqual(data["bill_unit_price"], 4.75)
        self.assertEqual(data["current_balance"], 0)
        self.assertEqual(data["bill_date"], date(2026, 12, 16))
        self.assertEqual(
            data["reading_end"] - data["reading_start"], data["bill_usage"]
        )
        self.assertEqual(data["tier_1_limit"], 216)
        self.assertEqual(data["tier_2_limit"], 300)
        self.assertEqual(data["tier_1_remaining"], 212)
        data = parse.bills({**BILL, "wT1UL": "3"}, today)
        self.assertEqual(data["tier_1_remaining"], 0)

    def test_missing_and_bad_data(self):
        self.assertEqual(parse.number("0.00"), 0)
        for value in [None, "", False, "--", "NaN", "inf"]:
            self.assertIsNone(parse.number(value))
        data = parse.bills(
            {"S_ZhangDanXX": [], "N_QianFeiJE": 0, "N_YuCunKJE": 15}, date.today()
        )
        self.assertEqual(data["net_due"], 0)
        self.assertNotIn("bill_amount", data)
        for data in ({}, {"S_ZhangDanXX": None}, {"S_ZhangDanXX": [{"I_SL": 5}]}):
            with self.assertRaises(ValueError):
                parse.bills(data, date.today())
