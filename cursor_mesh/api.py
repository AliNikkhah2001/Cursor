"""Cursor dashboard usage client.

The IDE access token is sent as a WorkOS session cookie to cursor.com and as a
Bearer token to the Connect RPC on api2.cursor.sh. POST calls send
`Origin: https://cursor.com`; without it the dashboard returns 403
"Invalid origin" and the events list stays empty.

Nothing in this module writes a response body to disk. Callers keep the
token and the account email in memory only long enough to compare them.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import quote

from .events import aggregated_rows, filtered_page
from .planmath import cycle_window_ms
from .redact import redact, shape_of

Transport = Callable[[str, str, Optional[bytes], dict[str, str]], tuple[int, Any, Optional[str]]]

DASHBOARD = "https://cursor.com"
CONNECT = "https://api2.cursor.sh"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def jwt_payload(token: str) -> dict[str, Any]:
    import base64

    part = token.split(".")[1]
    pad = "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part + pad))


def session_cookie(token: str) -> str:
    sub = str(jwt_payload(token).get("sub") or "")
    if not sub:
        raise RuntimeError("access token has no sub claim")
    return f"WorkosCursorSessionToken={quote(f'{sub}::{token}', safe='')}"


def _base_headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": UA,
        "Origin": DASHBOARD,
        "Referer": f"{DASHBOARD}/dashboard/usage",
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def urllib_transport(method: str, url: str, body: Optional[bytes], headers: dict[str, str]) -> tuple[int, Any, Optional[str]]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=30) as resp:
            raw = resp.read()
            status = getattr(resp, "status", 200)
            if not raw:
                return status, None, None
            try:
                return status, json.loads(raw.decode("utf-8")), None
            except json.JSONDecodeError:
                return status, None, "non-json response"
    except urllib.error.HTTPError as e:
        snippet = ""
        try:
            snippet = e.read()[:240].decode("utf-8", "replace")
        except Exception:
            snippet = ""
        err = redact(f"HTTP {e.code}: {snippet}") if snippet else f"HTTP {e.code}"
        parsed = None
        if snippet:
            try:
                parsed = json.loads(snippet)
            except json.JSONDecodeError:
                parsed = None
        return e.code, parsed, err
    except urllib.error.HTTPError:
        raise
    except Exception as e:
        return 0, None, redact(f"{type(e).__name__}: {e}")


@dataclass
class EndpointReport:
    name: str
    status: Optional[int]
    shape: str
    error: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "shape": self.shape[:180],
            "error": self.error,
        }


@dataclass
class ProbeResult:
    token_email: Optional[str]
    token_user_id: Optional[int]
    summary: Optional[dict[str, Any]]
    summary_ok: bool
    period: Optional[dict[str, Any]]
    period_ok: bool
    period_source: str
    aggregated: Optional[dict[str, Any]]
    aggregated_ok: bool
    filtered_events: Optional[list[dict[str, Any]]]
    filtered_total: Optional[int]
    filtered_truncated: bool
    filtered_ok: bool
    endpoints: list[EndpointReport] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def public_endpoints(self) -> list[dict[str, Any]]:
        return [e.as_dict() for e in self.endpoints]


def _record(probe_errors: list[str], reports: list[EndpointReport], name: str, status: int, body: Any, error: Optional[str]) -> None:
    shape = shape_of(body) if error is None or body is not None else (error or "error")
    if error and body is None:
        shape = error
    reports.append(EndpointReport(name=name, status=status or None, shape=shape_of(body) if isinstance(body, (dict, list)) else shape, error=error))
    if error:
        probe_errors.append(f"{name}: {error}")
    elif isinstance(body, dict) and body.get("error"):
        msg = redact(str(body.get("error")))
        probe_errors.append(f"{name}: {msg}")
        reports[-1].error = msg


def _call(
    transport: Transport,
    method: str,
    url: str,
    body_obj: Optional[dict[str, Any]],
    headers: dict[str, str],
) -> tuple[int, Any, Optional[str]]:
    data = None if body_obj is None else json.dumps(body_obj).encode("utf-8")
    hdrs = dict(headers)
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    status, parsed, err = transport(method, url, data, hdrs)
    if method == "POST" and status == 403 and err and "csrf" in err.lower() and "cursor.com" in url:
        csrf_status, csrf_body, _csrf_err = transport(
            "GET", f"{DASHBOARD}/api/csrf-token", None, _base_headers() | {"Cookie": hdrs.get("Cookie", "")}
        )
        token = None
        if isinstance(csrf_body, dict):
            token = csrf_body.get("csrfToken") or csrf_body.get("token")
        if csrf_status == 200 and isinstance(token, str) and token:
            hdrs["x-csrf-token"] = token
            cookie = hdrs.get("Cookie", "")
            hdrs["Cookie"] = (cookie + f"; csrf-token={quote(token, safe='')}").strip("; ")
            status, parsed, err = transport(method, url, data, hdrs)
    if err:
        err = redact(err)
    return status, parsed, err


def _cookie_headers(cookie: str) -> dict[str, str]:
    return _base_headers() | {"Cookie": cookie}


def _bearer_headers(token: str) -> dict[str, str]:
    return _base_headers() | {
        "Authorization": f"Bearer {token}",
        "x-cursor-client-type": "ide",
        "Connect-Protocol-Version": "1",
    }


def _period_score(body: Any) -> int:
    if not isinstance(body, dict) or body.get("error"):
        return -1
    block = body.get("planUsage") if isinstance(body.get("planUsage"), dict) else body
    score = 0
    if isinstance(block, dict):
        if block.get("totalPercentUsed") not in (None, 0, 0.0):
            score += 2
        if block.get("includedSpend") not in (None, 0, 0.0) or block.get("totalSpend") not in (None, 0, 0.0):
            score += 2
        if block.get("limit") not in (None,):
            score += 1
    if body.get("billingCycleStart") or body.get("billingCycleEnd"):
        score += 1
    return score


def probe_account(
    token: str,
    *,
    transport: Optional[Transport] = None,
    max_pages: int = 20,
    page_size: int = 100,
) -> ProbeResult:
    transport = transport or urllib_transport
    cookie = session_cookie(token)
    reports: list[EndpointReport] = []
    errors: list[str] = []
    web = _cookie_headers(cookie)
    rpc = _bearer_headers(token)

    status, me, err = _call(transport, "GET", f"{DASHBOARD}/api/auth/me", None, web)
    _record(errors, reports, "auth/me", status, me, err)
    token_email = None
    user_id = None
    if isinstance(me, dict) and not me.get("error") and status == 200:
        if isinstance(me.get("email"), str):
            token_email = me["email"]
        uid = me.get("id")
        if isinstance(uid, int):
            user_id = uid
        elif isinstance(uid, str) and uid.isdigit():
            user_id = int(uid)

    status, summary, err = _call(transport, "GET", f"{DASHBOARD}/api/usage-summary", None, web)
    _record(errors, reports, "usage-summary", status, summary, err)
    summary_ok = status == 200 and isinstance(summary, dict) and not summary.get("error")
    if not summary_ok:
        summary = None

    status, period_web, err = _call(transport, "POST", f"{DASHBOARD}/api/dashboard/get-current-period-usage", {}, web)
    _record(errors, reports, "get-current-period-usage", status, period_web, err)
    web_ok = status == 200 and isinstance(period_web, dict) and not period_web.get("error")

    status, period_rpc, err = _call(
        transport, "POST", f"{CONNECT}/aiserver.v1.DashboardService/GetCurrentPeriodUsage", {}, rpc
    )
    _record(errors, reports, "GetCurrentPeriodUsage", status, period_rpc, err)
    rpc_ok = status == 200 and isinstance(period_rpc, dict) and not period_rpc.get("error")

    period = None
    period_source = "api:current-period"
    period_ok = False
    if web_ok or rpc_ok:
        web_score = _period_score(period_web) if web_ok else -1
        rpc_score = _period_score(period_rpc) if rpc_ok else -1
        if rpc_score > web_score:
            period = period_rpc
            period_source = "api:connect-current-period"
        else:
            period = period_web if web_ok else period_rpc
            period_source = "api:current-period" if web_ok else "api:connect-current-period"
        period_ok = True

    start_ms, end_ms = cycle_window_ms(summary, period)
    agg_body = {
        "teamId": 0,
        "userId": user_id or 0,
        "startDate": start_ms,
        "endDate": end_ms,
    }
    status, aggregated, err = _call(
        transport, "POST", f"{DASHBOARD}/api/dashboard/get-aggregated-usage-events", agg_body, web
    )
    if status != 200 or not isinstance(aggregated, dict) or aggregated.get("error") or aggregated_rows(aggregated) is None:
        alt = dict(agg_body)
        alt["startDate"] = str(start_ms)
        alt["endDate"] = str(end_ms)
        status2, body2, err2 = _call(
            transport, "POST", f"{DASHBOARD}/api/dashboard/get-aggregated-usage-events", alt, web
        )
        # Keep the attempt that actually parsed. Record both outcomes on the one line
        # only when the retry is the one that worked; otherwise keep the first error
        # and append the retry.
        if status2 == 200 and isinstance(body2, dict) and not body2.get("error") and aggregated_rows(body2) is not None:
            status, aggregated, err = status2, body2, err2
        elif err2:
            errors.append(f"get-aggregated-usage-events (string dates): {err2}")
    _record(errors, reports, "get-aggregated-usage-events", status, aggregated, err)
    aggregated_ok = (
        status == 200 and isinstance(aggregated, dict) and not aggregated.get("error") and aggregated_rows(aggregated) is not None
    )
    if not aggregated_ok:
        status_r, agg_rpc, err_r = _call(
            transport,
            "POST",
            f"{CONNECT}/aiserver.v1.DashboardService/GetAggregatedUsageEvents",
            agg_body,
            rpc,
        )
        _record(errors, reports, "GetAggregatedUsageEvents", status_r, agg_rpc, err_r)
        if status_r == 200 and isinstance(agg_rpc, dict) and not agg_rpc.get("error") and aggregated_rows(agg_rpc) is not None:
            aggregated = agg_rpc
            aggregated_ok = True
            status = status_r
    else:
        reports.append(EndpointReport(name="GetAggregatedUsageEvents", status=None, shape="skipped", error=None))

    filtered: list[dict[str, Any]] = []
    filtered_total: Optional[int] = None
    filtered_ok = False
    truncated = False
    page = 1
    while page <= max_pages:
        body = {
            "teamId": 0,
            "userId": user_id or 0,
            "startDate": str(start_ms),
            "endDate": str(end_ms),
            "page": page,
            "pageSize": page_size,
        }
        status_f, page_body, err_f = _call(
            transport, "POST", f"{DASHBOARD}/api/dashboard/get-filtered-usage-events", body, web
        )
        if page == 1:
            _record(errors, reports, "get-filtered-usage-events", status_f, page_body, err_f)
        rows, total = filtered_page(page_body)
        if status_f != 200 or rows is None or (isinstance(page_body, dict) and page_body.get("error")):
            if page == 1:
                # Retry once with numeric dates. The string form is what the dashboard sends;
                # some builds accept only numbers.
                body["startDate"] = start_ms
                body["endDate"] = end_ms
                status_f, page_body, err_f = _call(
                    transport, "POST", f"{DASHBOARD}/api/dashboard/get-filtered-usage-events", body, web
                )
                reports.append(EndpointReport(
                    name="get-filtered-usage-events (numeric dates)",
                    status=status_f or None,
                    shape=shape_of(page_body),
                    error=err_f,
                ))
                if err_f:
                    errors.append(f"get-filtered-usage-events (numeric dates): {err_f}")
                rows, total = filtered_page(page_body)
            if status_f != 200 or rows is None:
                if page > 1:
                    truncated = True
                    errors.append(f"get-filtered-usage-events page {page}: {err_f or 'unusable response'}")
                break
        filtered_ok = True
        if total is not None:
            filtered_total = total
        filtered.extend(rows)
        if not rows or len(rows) < page_size:
            break
        if filtered_total is not None and len(filtered) >= filtered_total:
            break
        page += 1
    else:
        if filtered_total is not None and len(filtered) < filtered_total:
            truncated = True
    if filtered_ok and filtered_total is not None and len(filtered) < filtered_total and page >= max_pages:
        truncated = True

    # Drop exact duplicate rows that overlapping pages sometimes repeat.
    if filtered:
        seen = set()
        uniq = []
        for row in filtered:
            tokens = row.get("tokenUsage") if isinstance(row.get("tokenUsage"), dict) else {}
            sig = (
                str(row.get("timestamp")),
                str(row.get("model")),
                str(row.get("chargedCents")),
                str(tokens.get("inputTokens")),
                str(tokens.get("outputTokens")),
            )
            if sig in seen:
                continue
            seen.add(sig)
            uniq.append(row)
        filtered = uniq

    return ProbeResult(
        token_email=token_email,
        token_user_id=user_id,
        summary=summary,
        summary_ok=summary_ok,
        period=period if period_ok else None,
        period_ok=period_ok,
        period_source=period_source,
        aggregated=aggregated if aggregated_ok else None,
        aggregated_ok=aggregated_ok,
        filtered_events=filtered if filtered_ok else None,
        filtered_total=filtered_total,
        filtered_truncated=truncated,
        filtered_ok=filtered_ok,
        endpoints=reports,
        errors=errors,
    )
