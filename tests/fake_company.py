"""A small fake QuickBooks company for sync tests: company info, preferences,
name lists, a GeneralLedger report built from a list of transactions, the
trial balance, change data capture, and empty answers for other reports."""

from __future__ import annotations

import json
import re
from importlib import resources

import httpx

REALM = "4620816365225841"


def demo_json(name):
    return json.loads(resources.files("yoraito_sync.demo_data").joinpath(name).read_text(encoding="utf-8"))


def empty_report(name: str, start: str = "", end: str = "") -> dict:
    return {"Header": {"ReportName": name, "StartPeriod": start, "EndPeriod": end, "Currency": "USD",
                       "Option": [{"Name": "NoReportData", "Value": "true"}]},
            "Columns": {"Column": []}, "Rows": {}}


GL_COLUMNS = ["tx_date", "txn_type", "doc_num", "is_adj", "cust_name", "vend_name", "emp_name", "memo",
              "account_name", "debt_amt", "credit_amt"]


def gl_report(transactions: list[dict], start: str, end: str) -> dict:
    """``transactions``: {"id", "type", "date", "lines": [(account_id, debit, credit)]}."""
    in_range = [t for t in transactions if start <= t["date"] <= end]
    if not in_range:
        return empty_report("GeneralLedger", start, end)
    by_account: dict[str, list[list[dict]]] = {}
    for t in in_range:
        for account_id, debit, credit in t["lines"]:
            values = {"tx_date": t["date"], "txn_type": {"value": t["type"], "id": t["id"]},
                      "account_name": {"value": account_id, "id": account_id},
                      "debt_amt": debit, "credit_amt": credit}
            row = [values[c] if isinstance(values.get(c), dict) else {"value": values.get(c, "")} for c in GL_COLUMNS]
            by_account.setdefault(account_id, []).append(row)
    blank = [{"value": ""}] * (len(GL_COLUMNS) - 1)
    return {
        "Header": {"ReportName": "GeneralLedger", "StartPeriod": start, "EndPeriod": end, "Currency": "USD",
                   "Option": [{"Name": "NoReportData", "Value": "false"}]},
        "Columns": {"Column": [{"ColTitle": c, "ColType": "Money" if c.endswith("_amt") else "String",
                                "MetaData": [{"Name": "ColKey", "Value": c}]} for c in GL_COLUMNS]},
        "Rows": {"Row": [{"type": "Section", "Header": {"ColData": [{"id": a, "value": a}] + blank},
                          "Rows": {"Row": [{"type": "Data", "ColData": r} for r in rows]}}
                         for a, rows in by_account.items()]},
    }


class FakeCompany:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.transactions = [
            {"id": "120", "type": "Bill", "date": "2026-09-12", "lines": [("7", "500.00", ""), ("33", "", "500.00")]},
            {"id": "130", "type": "Invoice", "date": "2026-10-05", "lines": [("84", "1000.00", ""), ("1", "", "1000.00")]},
        ]
        self.cdc_response: dict = {"CDCResponse": [{"QueryResponse": [{}]}], "time": "2026-11-07T12:00:00Z"}
        self.unbalanced = False

    def gl_requests(self) -> list[tuple[str, str]]:
        return [(r.url.params["start_date"], r.url.params["end_date"]) for r in self.requests
                if r.url.path.endswith("/reports/GeneralLedger")]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path, q = request.url.host, request.url.path, request.url.params
        if host == "oauth.platform.intuit.com":
            return httpx.Response(200, json={"access_token": "acc2", "refresh_token": "ref2", "expires_in": 3600,
                                             "x_refresh_token_expires_in": 8640000})
        if path.endswith(f"/companyinfo/{REALM}"):
            return httpx.Response(200, json={"CompanyInfo": {"CompanyName": "Cobalt Ridge",
                                                             "FiscalYearStartMonth": "April"}})
        if path.endswith("/preferences"):
            return httpx.Response(200, json={"Preferences": {
                "CurrencyPrefs": {"MultiCurrencyEnabled": False, "HomeCurrency": {"value": "USD"}}}})
        if path.endswith("/query"):
            entity = re.match(r"SELECT \* FROM (\w+)", q["query"]).group(1)
            records = demo_json("qbo_accounts.json")["QueryResponse"]["Account"] if entity == "Account" else []
            return httpx.Response(200, json={"QueryResponse": {entity: records}})
        if path.endswith("/cdc"):
            return httpx.Response(200, json=self.cdc_response)
        name = path.rsplit("/", 1)[-1]
        if name == "GeneralLedger":
            report = gl_report(self.transactions, q["start_date"], q["end_date"])
            if self.unbalanced and report["Rows"]:
                report["Rows"]["Row"][0]["Rows"]["Row"][0]["ColData"][-2]["value"] = "1.00"
            return httpx.Response(200, json=report)
        if name == "TrialBalance":
            report = demo_json("qbo_trial_balance.json")
            report["Header"]["EndPeriod"] = q["end_date"]
            return httpx.Response(200, json=report)
        return httpx.Response(200, json=empty_report(name, q.get("start_date", ""), q.get("end_date", "")))
