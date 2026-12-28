"""Each route that takes the filters of the Findings screen takes each filter (issue 1441).

The Top components read could not take the SLA breached filter, and no test sent it. So this test
finds the routes in the app, and a new route is in it with no change here. A new filter with no
value in `VALUES` fails the first test. Only the reads of now: `test_as_of_t_parity.py` has the
filters at a past time. Real OpenSearch.
"""

import uuid
from typing import Any, get_type_hints

import pytest

from backend.main import create_app
from backend.query.search import SearchFilters
from os_env import requires_opensearch
from test_findings_route import _rows, _seed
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
    "cve_id": ("CVE-2024-9000",),
    "image_digest": ("sha256:aa00",),
    "image_repo": ("bench/app",),
    "namespace": ("default",),
    "ptype": ("os",),
    "package_name": ("openssl",),
    "tag": ("1",),
    "q": ("bench",),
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
    "exclude_image_repo": ("bench/other",),
    "exclude_namespace": ("other",),
    "exclude_ptype": ("npm",),
    "exclude_cve_id": ("CVE-2024-1",),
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


def test_each_filter_has_a_value_and_the_routes_are_found() -> None:
    assert set(VALUES) == set(SearchFilters.__dataclass_fields__)
    assert {"/api/v1/findings", "/api/v1/findings/top-components"} <= set(ROUTES)
    assert set(NEEDS) <= set(ROUTES)


@pytest.mark.parametrize("path", ROUTES)
async def test_the_route_takes_each_filter(env, path: str) -> None:
    login, client = env
    cid = f"c-each-{uuid.uuid4().hex[:8]}"
    await _seed(client, cid, _rows(2, package_name="openssl", tag="1", ptype="os"))
    # with no running image, top-images answers before it uses the filters
    await _manifest(client, cluster_id=cid, inventory_run_id="inv-1", inventory_order=1)
    await _image(client, cluster_id=cid, inventory_run_id="inv-1", digest="sha256:aa00", total=1)
    await _refresh(client, cid)
    http = await login()

    needs = NEEDS.get(path, {})
    refused: dict[str, Any] = {}
    for name, values in VALUES.items():
        if name.removeprefix("exclude_") in needs and name not in needs:
            continue  # the route needs `scanner`, and a filter and its exclude_ side get a 422
        for value in values:
            r = await http.get(path, params={"cluster_id": cid, **needs, name: value})
            if r.status_code != 200:
                refused[f"{name}={value}"] = (r.status_code, r.text[:200])
    assert not refused
