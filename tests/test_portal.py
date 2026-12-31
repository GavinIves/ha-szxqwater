"""Contract tests with synthetic replies, including login and session renewal."""

import base64
import hashlib
import json
import unittest
from datetime import UTC, date, datetime, timedelta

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
LOGIN = {"Token": "session-EXCLUDE", "ReturnCode": True}
BILL = {
    "S_HM": "EXCLUDE",
    "N_QianFeiJE": 17.25,
    "N_YuCunKJE": 1.1,
    "S_ZhangDanXX": [
        {
            "I_FeeID": "EXCLUDE",
            "I_ZhangWuNY": 202612,
            "N_JE": 19.0,
            "I_SL": 4,
            "I_XiaoZhang": 0,
        }
    ],
}
METER = {
    "S_ZhangDanXX": [
        {
            "S_BSH": "EXCLUDE",
            "S_CollectDate": "2026-12-17 10:00:00",
            "S_CollectNum": "5.23",
        }
    ]
}
TIERS = [{"S_JieTiMC": "第一阶梯", "N_DJ": 4.75, "I_SL": 4, "N_JieTiJE": 19.0}]


def new_client(*responses):
    session = Session(*responses)
    return api.WaterClient(session, "testuser", "testpass"), session


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_session_reuse_and_redaction(self):
        client, session = new_client(
            json.dumps(json.dumps(LOGIN)),
            ACCOUNT * 2,
            BILL,
            METER,
            TIERS,
            ACCOUNT,
            BILL,
            METER,
            TIERS,
        )
        await client.async_validate()
        self.assertEqual(len(session.calls), 2)
        snapshot = await client.async_fetch()
        refreshed = await client.async_fetch()
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(list(refreshed), list(snapshot))
        self.assertNotIn("EXCLUDE", str(snapshot))
        self.assertNotIn("demo-0056", str(snapshot))
        self.assertNotIn("testuser", str(snapshot))
        value = next(iter(snapshot.values()))
        self.assertEqual(value["net_due"], 16.15)
        self.assertEqual(value["payment_status"], "unpaid")
        self.assertEqual(value["tier_1_price"], 4.75)
        self.assertEqual(value["latest_reading"], 5.23)
        self.assertIsNone(value["session_expires"])
        self.assertEqual(len(session.calls), 9)
        method, url, req = session.calls[0]
        self.assertEqual((method, url), ("POST", api._API + api._LOGIN))
        self.assertEqual(
            req["json"],
            {
                "DengLuFangShi": 3,
                "S_UserFlag": "testuser",
                "S_ZhuCeFangShi": hashlib.md5(
                    b"testuser+testpass", usedforsecurity=False
                ).hexdigest(),
            },
        )
        self.assertNotIn("testpass", str(session.calls))
        for method, url, req in session.calls[1:]:
            self.assertEqual(method, "GET")
            self.assertFalse(req["allow_redirects"])
            self.assertTrue(url.startswith("https://www.szxqwater.com/"))
            self.assertEqual(req["headers"]["Authorization"], LOGIN["Token"])
        self.assertEqual(
            session.calls[4][2]["params"], {"FeeID": "EXCLUDE", "YM": "202612"}
        )

    async def test_401_renews_only_failed_call(self):
        client, session = new_client(
            LOGIN, ACCOUNT, BILL, 401, {"Token": "fresh"}, METER, TIERS
        )
        data = next(iter((await client.async_fetch()).values()))
        self.assertEqual(data["latest_reading"], 5.23)
        self.assertIn("previous_rejected_hours", data["session_history"])
        self.assertEqual(session.calls[5][2]["headers"]["Authorization"], "fresh")
        self.assertEqual(session.calls[4][2]["headers"]["Authorization"], "")
        self.assertEqual(
            sum(url.endswith(api._BILLS) for _, url, _ in session.calls), 1
        )

    async def test_renewal_cannot_loop(self):
        client, session = new_client(LOGIN, {"ReturnMessage": "请重新登录"}, LOGIN, 401)
        with self.assertRaises(api.WaterError):
            await client.async_fetch()
        self.assertEqual(len(session.calls), 4)

    async def test_optional_data_absent(self):
        client, _ = new_client(LOGIN, ACCOUNT, BILL, 500, TimeoutError())
        result = next(iter((await client.async_fetch()).values()))
        self.assertEqual(result["bill_amount"], 19)
        self.assertNotIn("latest_reading", result)
        self.assertEqual(result["tiers"], [])

    async def test_login_errors(self):
        for replies, exc in [
            (({"ReturnCode": False, "ReturnMessage": "登录失败"},), api.InvalidAuth),
            ((LOGIN, []), api.NoHousehold),
            ((LOGIN, [{}]), api.WaterError),
            ((LOGIN, 401, {"ReturnCode": "0"}), api.InvalidAuth),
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
                    await client.async_fetch()
                self.assertNotIn("EXCLUDE", str(caught.exception))
                self.assertEqual(len(session.calls), len(replies))

    async def test_expired_hint_before_query(self):
        client, session = new_client(LOGIN, ACCOUNT, LOGIN, ACCOUNT, BILL, METER, TIERS)
        await client.async_validate()
        client._validated = None
        client._expires = datetime.now(UTC) - timedelta(days=1)
        await client.async_fetch()
        self.assertEqual(session.calls[2][0], "POST")

    def test_expiry(self):
        ts = 1900000000
        encoded = (
            base64.urlsafe_b64encode(json.dumps({"exp": ts}).encode())
            .decode()
            .rstrip("=")
        )
        self.assertEqual(
            api._expiry(f"Bearer header.{encoded}.sig"), datetime.fromtimestamp(ts, UTC)
        )
        for token in ("", "opaque", "a.%%%.$", "h.e30.s"):
            self.assertIsNone(api._expiry(token))


class ParseTests(unittest.TestCase):
    def test_cross_year(self):
        self.assertEqual(api._window(date(2026, 12, 26)), ("202601", "202701"))
        self.assertEqual(api._window(date(2026, 10, 25)), ("202601", "202610"))
        self.assertEqual(api._window(date(2027, 1, 3)), ("202611", "202701"))
        rows = [
            {"I_ZhangWuNY": p, "I_SL": 4, "N_JE": a}
            for p, a in [(202601, 0.1), (202701, 8), (202612, 0.2)]
        ]
        data, _ = parse.bills({"S_ZhangDanXX": rows}, date(2026, 12, 30))
        self.assertEqual(data["year_amount"], 0.3)
        self.assertEqual(data["year_usage"], 8)
        self.assertEqual(data["bill_count"], 2)
        self.assertEqual(data["bill_period"], "2027-01")
        self.assertEqual(data["previous_amount"], 0.2)
        self.assertIsNone(data["net_due"])

    def test_meter_reset_gaps_and_duplicates(self):
        def row(day, amount, meter="a"):
            return {"S_BSH": meter, "S_CollectDate": day, "S_CollectNum": amount}

        now = row("2026-01-03", 12.3)
        for prior in (
            row("2026-01-02", 82),
            row("2026-01-01", 3),
            row("2026-01-02", 3, "b"),
        ):
            self.assertNotIn("daily_usage", parse.readings([prior, now]))
        data = parse.readings(
            [row("2026/1/2 10:00:00", 8), now, row("2026-01-02 18:00:00", 12.1)]
        )
        self.assertEqual(data["daily_usage"], 0.2)
        self.assertEqual(len(data["readings"]), 2)

    def test_missing_and_bad_data(self):
        self.assertEqual(parse.number("0.00"), 0)
        for value in [None, "", False, "--", "NaN", "inf"]:
            self.assertIsNone(parse.number(value))
        data, _ = parse.bills(
            {"S_ZhangDanXX": [], "N_QianFeiJE": 0, "N_YuCunKJE": 15}, date.today()
        )
        self.assertEqual(data["net_due"], 0)
        self.assertNotIn("bill_amount", data)
        for data in ({}, {"S_ZhangDanXX": None}, {"S_ZhangDanXX": [{"I_SL": 5}]}):
            with self.assertRaises(ValueError):
                parse.bills(data, date.today())
