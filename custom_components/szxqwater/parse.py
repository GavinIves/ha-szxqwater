"""Normalize the portal responses. Only export explicitly selected fields."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

CHINA = timezone(timedelta(hours=8))
type Record = dict[str, Any]


def number(value: Any) -> float | None:
    """Keep unknown values distinct from an actual zero."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        return None
    if not parsed.is_finite() or parsed.copy_abs() >= Decimal("1e15"):
        return None
    return float(parsed)


def timestamp(value: Any) -> datetime | None:
    """Dates without a zone in the Chinese portal are local civil time."""
    if not isinstance(value, str):
        return None
    raw = value.strip().replace("/", "-")
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(.*)", raw)
    if match:
        y, m, d, tail = match.groups()
        raw = f"{y}-{m.zfill(2)}-{d.zfill(2)}{tail}"
    try:
        ts = datetime.fromisoformat(raw)
        return ts.astimezone(CHINA) if ts.tzinfo else ts.replace(tzinfo=CHINA)
    except (ValueError, OverflowError):
        return None


def period(value: Any) -> str | None:
    """Convert YYYYMM and YYYY-MM representations to the same sortable key."""
    match = re.fullmatch(r"(\d{4})[-/]?(0?[1-9]|1[0-2])", str(value).strip())
    return f"{match[1]}-{match[2].zfill(2)}" if match else None


def _sum(rows: list[Record], field: str) -> float | None:
    values = [row[field] for row in rows]
    if None in values:
        return None
    return float(sum(Decimal(str(v)) for v in values))


def _bill(row: Record) -> Record:
    read_at = timestamp(row.get("DL_KaiZhang"))
    invoice_code = number(row.get("I_KPZT"))
    return {
        "period": period(row.get("I_ZhangWuNY")),
        "date": read_at.date().isoformat() if read_at else None,
        "amount": number(row.get("N_JE")),
        "usage": number(row.get("I_SL")),
        "reading_start": number(row.get("I_ShangCiCM")),
        "reading_end": number(row.get("I_BenCiCM")),
        "previous_balance": number(row.get("N_JieYu_ShangQi")),
        "current_balance": number(row.get("N_JieYu_BenQi")),
        # The portal shows the invoice action unless this code is -1.
        "invoice_action_available": invoice_code != -1
        if invoice_code is not None
        else None,
        "payment_status": {"0": "unpaid", "1": "settled", "3": "settled"}.get(
            str(row.get("I_XiaoZhang"))
        ),
    }


def bills(payload: Record, today: date) -> tuple[Record, Record | None]:
    """Separate a next-year bill issued in December from the current-year totals."""
    rows = payload.get("S_ZhangDanXX")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid bill list")
    ordered = sorted(
        rows,
        key=lambda r: (period(r.get("I_ZhangWuNY")) or "", str(r.get("DL_KaiZhang"))),
        reverse=True,
    )
    history = [_bill(row) for row in ordered]
    if any(
        not item["period"] or (item["amount"] is None and item["usage"] is None)
        for item in history
    ):
        raise ValueError("Unrecognized bill data")
    yearly = [row for row in history if row["period"].startswith(f"{today.year}-")]
    prepaid = number(payload.get("N_YuCunKJE"))
    arrears = number(payload.get("N_QianFeiJE"))
    net = None
    if arrears is not None and prepaid is not None:
        net = max(0.0, round(arrears - prepaid, 2))
    result: Record = {
        "arrears": arrears,
        "prepaid": prepaid,
        "net_due": net,
        "bills": history,
        "year_amount": _sum(yearly, "amount"),
        "year_usage": _sum(yearly, "usage"),
        "bill_count": len(yearly),
    }
    if history:
        latest = history[0]
        result.update(
            bill_period=latest["period"],
            bill_date=date.fromisoformat(latest["date"]) if latest["date"] else None,
            bill_amount=latest["amount"],
            bill_usage=latest["usage"],
            reading_start=latest["reading_start"],
            reading_end=latest["reading_end"],
            previous_balance=latest["previous_balance"],
            current_balance=latest["current_balance"],
            payment_status=latest["payment_status"],
        )
        if latest["usage"] and latest["usage"] > 0 and latest["amount"] is not None:
            result["bill_unit_price"] = round(latest["amount"] / latest["usage"], 4)
        if len(history) > 1:
            result.update(
                previous_amount=history[1]["amount"], previous_usage=history[1]["usage"]
            )
    result["tier_1_limit"] = number(payload.get("wT1UL"))
    result["tier_2_limit"] = number(payload.get("wT2UL"))
    if result["tier_1_limit"] and result["year_usage"] is not None:
        result["tier_1_remaining"] = max(
            0.0, round(result["tier_1_limit"] - result["year_usage"], 6)
        )
    return result, ordered[0] if ordered else None


def tiers(rows: Any) -> Record:
    """Attach all fee bands while exposing known residential tiers individually."""
    result: Record = {"tiers": []}
    if not isinstance(rows, list):
        return result
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("S_JieTiMC") or "")
        fields = {
            "price": number(row.get("N_DJ")),
            "usage": number(row.get("I_SL")),
            "amount": number(row.get("N_JieTiJE")),
        }
        if all(v is None for v in fields.values()):
            continue
        index = re.search(r"[一二三123]", name)
        level = (
            {"一": 1, "二": 2, "三": 3, "1": 1, "2": 2, "3": 3}.get(index[0])
            if index
            else None
        )
        result["tiers"].append({"level": level, **fields})
        if level is not None:
            result.update({f"tier_{level}_{k}": v for k, v in fields.items()})
    return result


def readings(payload: Any) -> Record:
    """Keep readings for a single meter. Never subtract across gaps or replacements."""
    result: Record = {"readings": []}
    rows = payload.get("S_ZhangDanXX") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return result
    samples = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        at = timestamp(row.get("S_CollectDate"))
        value = number(row.get("S_CollectNum"))
        if at and value is not None and value >= 0:
            samples.append((at, value, str(row.get("S_BSH") or "")))
    if not samples:
        return result
    samples.sort(key=lambda item: item[0], reverse=True)
    at, value, meter = samples[0]
    result.update(reading_time=at, latest_reading=value)
    by_day: dict[date, float] = {}
    for time, reading, serial in samples:
        if serial == meter:
            by_day.setdefault(time.date(), reading)
    result["readings"] = [
        {"date": day.isoformat(), "reading": val} for day, val in by_day.items()
    ][:16]
    previous = by_day.get(at.date() - timedelta(days=1))
    if previous is not None and previous <= value:
        result.update(daily_usage=round(value - previous, 6), reading_day=at.date())
    return result
