"""Each GET route that takes the filters of the Findings screen answers with each filter, and the
filter changes its answer (issue 1441).

The Top components read could not take the SLA breached filter, and no test sent it. So this test
finds the routes in the app, and a new GET route is in it with no change here. A new filter with
no value in `VALUES` fails the first test. Two things are not here: the exact rows of a filter
(`test_findings_route.py`) and a past time (`test_as_of_t_parity.py`). Real OpenSearch.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, get_type_hints

import pytest

from backend.main import create_app
from backend.query.search import SearchFilters
from os_env import requires_opensearch
from test_findings_route import _seed
from test_findings_route import env as env  # the fixture
from test_images_route import _image, _manifest, _refresh
from test_mcp_read_tools import get_routes

pytestmark = requires_opensearch

_BOTH = ("true", "false")
# each filter with the values that the test sends
VALUES: dict[str, tuple[str, ...]] = {
    "severity": ("high",),
    "state": ("open",),
    "scanner": ("trivy",),
    "assignee": ("alice",),
    "kev": _BOTH,
    "fixable": _BOTH,
    "disagree": _BOTH,
    "cve_id": ("CVE-2024-1",),
    "image_digest": ("sha256:one",),
    "image_repo": ("shop/app",),
    "namespace": ("shop",),
    "ptype": ("os",),
    "package_name": ("openssl",),
    "tag": ("1",),
    "q": ("shop",),
    "present": _BOTH,
    "new_within_days": ("7",),
    "new_within_seconds": ("3600",),
    "overdue": _BOTH,
    "unassigned": _BOTH,
    "untagged": _BOTH,
    "exclude_severity": ("low",),
    "exclude_state": ("resolved",),
    "exclude_scanner": ("grype",),
    "exclude_assignee": ("bob",),
    "exclude_image_repo": ("ops/tool",),
    "exclude_namespace": ("ops",),
    "exclude_ptype": ("npm",),
    "exclude_cve_id": ("CVE-2024-2",),
    "exclude_package_name": ("zlib",),
    "exclude_tag": ("2",),
}
# the other parameters that a route needs
NEEDS: dict[str, dict[str, str]] = {
    "/api/v1/findings/groups": {"by": "cve_id"},
    "/api/v1/findings/top-values": {"by": "cve_id"},
    "/api/v1/findings/export.vex": {"scanner": "trivy"},
}
ROUTES = sorted(
    path
    for path, route in get_routes(create_app())
    if SearchFilters in get_type_hints(route).values()
)

# two findings that differ in each field, so each value in VALUES takes one of them out
_ONE = {
    "cve_id": "CVE-2024-1",
    "image_digest": "sha256:one",
    "image_repo": "shop/app",
    "tag": "1",
    "namespaces": ["shop"],
    "ptype": "os",
    "package_name": "openssl",
    "assignee": "alice",
    "severity": "HIGH",
    "kev": True,
    "fixable": True,
    "disagree": True,
}
_TWO = {
    "cve_id": "CVE-2024-2",
    "image_digest": "sha256:two",
    "image_repo": "ops/tool",
    "tag": "2",
    "namespaces": ["ops"],
    "ptype": "npm",
    "package_name": "zlib",
    "assignee": "bob",
    "severity": "LOW",
    "state": "resolved",
}


def _findings() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    late = {"sla_clock_at": (now - timedelta(days=400)).isoformat()}
    old = {"first_seen_at": (now - timedelta(days=20)).isoformat()}
    rows = [
        {**_ONE, **late},
        {**_ONE, **late, "assignee": None, "tag": ""},  # for `unassigned` and `untagged`
        {**_ONE, **late, "present": False},
        {**_TWO, **old},
        {**_TWO, **old, "scanner": "grype"},  # the VEX export always has a scanner filter
    ]
    return [{"finding_key": f"fk-{uuid.uuid4().hex[:10]}", **row} for row in rows]


def test_each_filter_has_a_value_and_each_route_is_found() -> None:
    assert set(VALUES) == set(SearchFilters.__dataclass_fields__)
    assert set(NEEDS) <= set(ROUTES)
    # a route can take the filters in a form that ROUTES does not see. The API schema shows it
    paths = create_app().openapi()["paths"]
    in_schema = {
        path
        for path, methods in paths.items()
        if any(p["name"] == "overdue" for p in methods.get("get", {}).get("parameters", ()))
    }
    assert in_schema == set(ROUTES)
    assert "/api/v1/findings/top-components" in in_schema


@pytest.mark.parametrize("path", ROUTES)
async def test_each_filter_changes_the_answer_of_the_route(env, path: str) -> None:
    login, client = env
    cid = f"c-each-{uuid.uuid4().hex[:8]}"
    await _seed(client, cid, _findings())
    # with no running image, top-images answers before it uses the filters
    await _manifest(client, cluster_id=cid, inventory_run_id="inv-1", inventory_order=1)
    for digest in ("sha256:one", "sha256:two"):
        await _image(client, cluster_id=cid, inventory_run_id="inv-1", digest=digest, total=1)
    await _refresh(client, cid)
    http = await login()
    needs = NEEDS.get(path, {})

    async def answer(**params: str) -> Any:
        r = await http.get(path, params={"cluster_id": cid, **needs, **params})
        assert r.status_code == 200, (r.status_code, r.text[:200])
        if path.endswith(".vex"):  # the rest of the document holds the time of the export
            return r.json()["statements"]
        return r.text

    everything = await answer()
    assert everything == await answer(present="true")  # the default, and equal reads are equal
    faults: dict[str, str] = {}
    for name, values in VALUES.items():
        if name.removeprefix("exclude_") in needs:
            continue  # NEEDS sends it, and a filter and its exclude_ side get a 422
        for value in values:
            if (name, value) == ("present", "true"):
                continue
            try:
                if await answer(**{name: value}) == everything:
                    faults[f"{name}={value}"] = "the filter changes nothing"
            except Exception as exc:  # noqa: BLE001 - the test transport raises a fault of the app
                faults[f"{name}={value}"] = f"{type(exc).__name__}: {exc}"
    assert not faults
