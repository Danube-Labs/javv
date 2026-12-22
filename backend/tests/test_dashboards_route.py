"""Saved dashboards (issue 440, slice S4): the `system-dashboards` store and its routes, against
real OpenSearch.

Contract pins: a session for every read, `can_edit_dashboards` for every write; a new dashboard is
private; the owner shares it with everyone or with roles (D2); a user who cannot see a dashboard
gets 404, as if it did not exist (Q3); only the owner or a holder of `can_manage_settings` changes
or removes it (D3); a write with an old `revision` gets 409 (D4); each write is journaled first;
the panel model refuses an unknown field or panel, a height the catalog does not give, a scanner
setting on a panel without scanner data, a place outside the two columns, two panels on one cell,
and more than 24 panels (Q2, Q5 to Q7)."""

import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from opensearchpy import AsyncOpenSearch

from backend.auth.passwords import hash_password
from backend.core.bootstrap import bootstrap
from backend.dashboards.catalog import FILTER_PANELS, PANELS, CatalogPanel
from backend.main import create_app
from backend.query.contributors import TRIAGE_ACTIONS
from backend.query.trends import ScanFilters
from backend.routers.views import ViewPreset
from os_env import OS_URL, requires_opensearch

PASSWORD = "dashboards-route-password"
EDIT = ["can_edit_dashboards"]
ADMIN = ["can_edit_dashboards", "can_manage_settings"]

pytestmark = requires_opensearch


class _User(httpx.AsyncClient):
    """A signed-in client that knows its username."""

    username = ""


@pytest.fixture
async def env():
    client = AsyncOpenSearch(hosts=[OS_URL])
    await bootstrap(client)
    opened: list[_User] = []

    async def user(capabilities: list[str], *, role: str = "custom") -> _User:
        app = create_app()
        app.state.opensearch = client
        http = _User(transport=httpx.ASGITransport(app=app), base_url="https://t")
        opened.append(http)
        username = f"u-{uuid.uuid4().hex[:12]}"
        await client.index(
            index="system-users",
            id=username,
            body={
                "username": username,
                "password_hash": hash_password(PASSWORD),
                "role": role,
                "capabilities": capabilities,
                "must_change": False,
                "disabled": False,
                "auth_source": "local",
                "external_id": None,
                "created_at": "2026-10-25T00:00:00+00:00",
            },
            params={"refresh": "true"},
        )
        r = await http.post("/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200
        http.username = username
        return http

    yield user, client
    for http in opened:
        await http.aclose()
    await client.close()


def _panel(panel: str = "findings-summary", **over: Any) -> dict[str, Any]:
    return {"panel": panel, "x": 0, "y": 0, "w": 2, "h": "short", **over}


async def _create(http: httpx.AsyncClient, **over: Any) -> dict[str, Any]:
    body = {"name": f"d-{uuid.uuid4().hex[:8]}", "panels": [_panel()], **over}
    r = await http.post("/api/v1/dashboards", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _audit_rows(client: AsyncOpenSearch, dashboard_id: str) -> list[dict[str, Any]]:
    await client.indices.refresh(index="system-audit-log-*")
    resp = await client.search(
        index="system-audit-log-*",
        body={"query": {"term": {"entity_id": dashboard_id}}, "sort": [{"@timestamp": "asc"}]},
    )
    return [h["_source"] for h in resp["hits"]["hits"]]


# --- access -------------------------------------------------------------------------------


async def test_reads_need_a_session_and_writes_need_the_permission(env) -> None:
    user, client = env
    app = create_app()
    app.state.opensearch = client
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://t") as c:
        assert (await c.get("/api/v1/dashboards")).status_code == 401
        assert (await c.get("/api/v1/dashboards/x")).status_code == 401

    viewer = await user([], role="viewer")
    assert (await viewer.get("/api/v1/dashboards")).status_code == 200
    r = await viewer.post("/api/v1/dashboards", json={"name": "x", "panels": []})
    assert r.status_code == 403


async def test_a_new_dashboard_is_private_with_its_owner_and_revision(env) -> None:
    user, client = env
    owner = await user(EDIT)
    made = await _create(owner)
    me = owner.username

    assert made["sharing"] == "private" and made["roles"] == []
    assert made["owner"] == me and made["created_by"] == me and made["updated_by"] == me
    assert made["revision"] == 1 and made["scanner"] == "all"
    # a panel with scanner data follows the dashboard switch unless its owner pins one (Q7)
    assert made["panels"][0]["scanner"] == "dashboard"
    assert (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).status_code == 200
    listed = (await owner.get("/api/v1/dashboards")).json()["dashboards"]
    assert made["dashboard_id"] in {d["dashboard_id"] for d in listed}

    rows = await _audit_rows(client, made["dashboard_id"])
    assert [r["action"] for r in rows] == ["dashboard_create"]
    assert rows[0]["entity_type"] == "dashboard" and rows[0]["actor"] == me


async def test_a_private_dashboard_is_404_for_another_user_and_seen_by_an_admin(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    made = await _create(owner)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"

    other = await user(EDIT, role="triager")
    assert (await other.get(path)).status_code == 404
    assert made["dashboard_id"] not in {
        d["dashboard_id"] for d in (await other.get("/api/v1/dashboards")).json()["dashboards"]
    }
    assert (await other.patch(path, json={"revision": 1, "name": "x"})).status_code == 404
    assert (await other.delete(path, params={"revision": 1})).status_code == 404

    admin = await user(ADMIN)
    assert (await admin.get(path)).status_code == 200
    listed = (await admin.get("/api/v1/dashboards")).json()["dashboards"]
    assert made["dashboard_id"] in {d["dashboard_id"] for d in listed}


async def test_the_owner_shares_with_everyone_or_with_roles(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    for_all = await _create(owner, sharing="everyone")
    for_leads = await _create(owner, sharing="roles", roles=["security_lead"])

    viewer = await user([], role="viewer")
    lead = await user([], role="security_lead")

    def ids(r: httpx.Response) -> set[str]:
        return {d["dashboard_id"] for d in r.json()["dashboards"]}

    assert for_all["dashboard_id"] in ids(await viewer.get("/api/v1/dashboards"))
    assert for_leads["dashboard_id"] not in ids(await viewer.get("/api/v1/dashboards"))
    assert (await viewer.get(f"/api/v1/dashboards/{for_leads['dashboard_id']}")).status_code == 404
    assert for_leads["dashboard_id"] in ids(await lead.get("/api/v1/dashboards"))
    assert (await lead.get(f"/api/v1/dashboards/{for_leads['dashboard_id']}")).status_code == 200


async def test_an_owner_reads_the_role_names_and_no_capabilities(env) -> None:
    """The sharing dialog lists the seeded roles for an owner who is not an admin (ruling of
    2026-10-26): the names only, while the bundles stay behind `can_manage_users`."""
    user, client = env
    triager = await user(EDIT, role="triager")
    r = await triager.get("/api/v1/dashboards/roles")
    assert r.status_code == 200
    assert set(r.json()) == {"roles"}
    seeded = await client.search(
        index="system-roles", body={"size": 100, "_source": False, "query": {"match_all": {}}}
    )
    assert r.json()["roles"] == sorted(h["_id"] for h in seeded["hits"]["hits"])
    assert {"viewer", "triager", "security_lead", "admin"} <= set(r.json()["roles"])

    viewer = await user([], role="viewer")
    assert (await viewer.get("/api/v1/dashboards/roles")).status_code == 403
    assert (await viewer.get("/api/v1/admin/roles")).status_code == 403
    app = create_app()
    app.state.opensearch = client
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://t") as c:
        assert (await c.get("/api/v1/dashboards/roles")).status_code == 401


# --- change and remove --------------------------------------------------------------------


async def test_the_owner_changes_it_and_an_old_revision_gets_409(env) -> None:
    user, client = env
    owner = await user(EDIT)
    made = await _create(owner)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"

    r = await owner.patch(path, json={"revision": 1, "name": "renamed", "scanner": "trivy"})
    assert r.status_code == 200, r.text
    changed = r.json()
    assert changed["name"] == "renamed" and changed["scanner"] == "trivy"
    assert changed["revision"] == 2 and changed["created_at"] == made["created_at"]
    assert changed["panels"] == made["panels"]  # a field the change leaves out keeps its value

    stale = await owner.patch(path, json={"revision": 1, "name": "lost update"})
    assert stale.status_code == 409
    assert (await owner.get(path)).json()["name"] == "renamed"
    assert (await owner.delete(path, params={"revision": 1})).status_code == 409

    rows = await _audit_rows(client, made["dashboard_id"])
    assert [r["action"] for r in rows] == ["dashboard_create", "dashboard_update"]


async def test_the_owner_saves_the_cluster_it_opens_with(env) -> None:
    """Issue 1409: the cluster a dashboard opens with. It is optional, a change sets or clears
    it, and the field has the shape of a cluster_id. The store does not check that the cluster
    exists: the page opens a cluster that is gone on the cluster of the top bar."""
    user, _client = env
    owner = await user(EDIT)
    made = await _create(owner)
    assert made["cluster_id"] is None and made["schema_version"] == 2
    path = f"/api/v1/dashboards/{made['dashboard_id']}"

    r = await owner.patch(path, json={"revision": 1, "cluster_id": "c-alpha-0001"})
    assert r.status_code == 200, r.text
    assert r.json()["cluster_id"] == "c-alpha-0001"
    # a change of another field keeps the saved cluster
    r = await owner.patch(path, json={"revision": 2, "name": "renamed"})
    assert r.json()["cluster_id"] == "c-alpha-0001"
    # an explicit null clears it
    r = await owner.patch(path, json={"revision": 3, "cluster_id": None})
    assert r.status_code == 200 and r.json()["cluster_id"] is None

    with_one = await _create(owner, cluster_id="c-beta-00002")
    assert with_one["cluster_id"] == "c-beta-00002"
    for bad in ("UPPER-CASE-ID", "short", "x" * 65, "a b c d e f g h"):
        r = await owner.post("/api/v1/dashboards", json={"name": "n", "cluster_id": bad})
        assert r.status_code == 422, bad
        assert bad not in r.text  # the place and the reason, never the value (issue 842)


async def test_a_dashboard_stored_before_the_saved_cluster_still_changes(env) -> None:
    """A dashboard of schema 1 has no cluster_id in the store. A change of its name works, and
    it keeps no cluster."""
    user, client = env
    owner = await user(EDIT)
    made = await _create(owner)
    old = {k: v for k, v in made.items() if k != "cluster_id"} | {"schema_version": 1}
    await client.index(
        index="system-dashboards", id=made["dashboard_id"], body=old, params={"refresh": "true"}
    )
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    assert "cluster_id" not in (await owner.get(path)).json()
    r = await owner.patch(path, json={"revision": 1, "name": "renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "renamed" and r.json()["cluster_id"] is None
    assert r.json()["schema_version"] == 2  # the change wrote the fields of schema 2


async def test_only_the_owner_or_an_admin_changes_or_removes_it(env) -> None:
    user, client = env
    owner = await user(EDIT)
    made = await _create(owner, sharing="everyone")
    path = f"/api/v1/dashboards/{made['dashboard_id']}"

    other = await user(EDIT)  # sees it, may make dashboards, but is not the owner
    assert (await other.patch(path, json={"revision": 1, "name": "x"})).status_code == 403
    assert (await other.delete(path, params={"revision": 1})).status_code == 403

    admin = await user(ADMIN)
    r = await admin.patch(path, json={"revision": 1, "name": "by the admin"})
    assert r.status_code == 200
    assert r.json()["owner"] == owner.username  # the owner stays
    assert r.json()["updated_by"] == admin.username

    assert (await admin.delete(path, params={"revision": 2})).status_code == 204
    assert (await owner.get(path)).status_code == 404
    rows = await _audit_rows(client, made["dashboard_id"])
    assert [r["action"] for r in rows][-1] == "dashboard_delete"


async def test_a_change_cannot_name_another_owner(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    made = await _create(owner)
    r = await owner.patch(
        f"/api/v1/dashboards/{made['dashboard_id']}", json={"revision": 1, "owner": "someone"}
    )
    assert r.status_code == 422


# --- the panel model ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"panels": [_panel(color="red")]}, id="unknown field on a panel"),
        pytest.param({"panels": [_panel("not-a-panel")]}, id="unknown panel"),
        pytest.param({"panels": [_panel(h="tall")]}, id="a height the catalog does not give"),
        pytest.param({"panels": [_panel(h="medium")]}, id="an unknown height"),
        pytest.param(
            {"panels": [_panel("failed-ingests", w=1, scanner="trivy")]},
            id="a scanner setting on a panel without scanner data",
        ),
        pytest.param({"panels": [_panel(x=1, w=2)]}, id="outside the two columns"),
        pytest.param({"panels": [_panel(x=2, w=1)]}, id="a third column"),
        pytest.param({"panels": [_panel(y=-1)]}, id="above the top"),
        pytest.param(
            {"panels": [_panel(), _panel("package-type", w=1, y=0)]},
            id="a Half panel on the first row of a Full one",
        ),
        pytest.param(
            {
                "panels": [
                    _panel("package-type", w=1, x=1, y=4),
                    _panel("scan-ingest", x=1, y=4, w=1),
                ]
            },
            id="two panels that start on one cell",
        ),
        pytest.param(
            {"panels": [_panel("scan-ingest", y=5 * i) for i in range(25)]},
            id="25 panels",
        ),
        pytest.param(
            {"panels": [_panel("failed-ingests", w=1, filters={"kev": True})]},
            id="filters on a panel that reads no findings counts",
        ),
        pytest.param(
            {"panels": [_panel("findings-over-time", filters={"kev": True})]},
            id="filters on Vulnerabilities over time, whose trend read takes none",
        ),
        pytest.param({"panels": [_panel(filters={"scanner": "trivy"})]}, id="a scanner filter"),
        pytest.param(
            {"panels": [_panel(filters={"exclude_scanner": "grype"})]}, id="a scanner exclude"
        ),
        pytest.param(
            {"panels": [_panel("triage-progress", w=1, filters={"state": ["open"]})]},
            id="a state filter on Triage progress",
        ),
        pytest.param(
            {"panels": [_panel("triage-progress", w=1, filters={"exclude_state": ["open"]})]},
            id="a state exclude on Triage progress",
        ),
        pytest.param(
            {"panels": [_panel("new-findings", filters={"new_within_days": 30})]},
            id="New in range on New findings, which counts the new findings itself",
        ),
        pytest.param(
            {"panels": [_panel("new-findings", filters={"new_within_seconds": 3600})]},
            id="the exact New in range on New findings (issue 1291)",
        ),
        pytest.param(
            {"panels": [_panel(filters={"severity": ["High"]})]},
            id="a filter value a saved view refuses",
        ),
        pytest.param(
            {"panels": [_panel(filters={"assignee": ["lead"], "unassigned": True})]},
            id="a filter pair the API refuses",
        ),
        pytest.param({"panels": [_panel(filters={"color": "red"})]}, id="an unknown filter"),
        pytest.param(
            {"panels": [_panel(audit_filters={"action": ["risk_accept"]})]},
            id="audit filters on a panel that reads no audit log",
        ),
        pytest.param(
            {"panels": [_panel("triage-activity", audit_filters={"entity_type": ["user"]})]},
            id="an Entity filter on Triage activity",
        ),
        pytest.param(
            {
                "panels": [
                    _panel(
                        "triage-activity",
                        audit_filters={"action": ["resolve"], "exclude_action": ["note"]},
                    )
                ]
            },
            id="an audit field included and excluded",
        ),
        pytest.param(
            {
                "panels": [
                    _panel(
                        "triage-activity",
                        audit_filters={"actor": ["alice"], "exclude_actor": ["bot"]},
                    )
                ]
            },
            id="the audit user included and excluded",
        ),
        pytest.param(
            {"panels": [_panel("triage-activity", audit_filters={"action": ["login"]})]},
            id="an audit action that is not a triage action",
        ),
        pytest.param(
            {"panels": [_panel("triage-activity", audit_filters={"exclude_action": ["RESOLVE"]})]},
            id="a triage action in capitals, which the audit log does not store",
        ),
        pytest.param(
            {
                "panels": [
                    _panel(
                        "triage-activity",
                        filters={"kev": True},
                        audit_filters={"action": ["resolve"]},
                    )
                ]
            },
            id="findings filters and audit filters on Triage activity",
        ),
        pytest.param(
            {"panels": [_panel("triage-activity", audit_filters={"actor": ["a"] * 33})]},
            id="more audit values than a filter takes",
        ),
        pytest.param(
            {"panels": [_panel("triage-activity", audit_filters={"actor": ["a" * 129]})]},
            id="an audit value longer than the route takes",
        ),
        pytest.param({"sharing": "roles", "roles": []}, id="shared with no role"),
        pytest.param(
            {"sharing": "everyone", "roles": ["triager"]}, id="roles without role sharing"
        ),
        pytest.param({"scanner": "dashboard"}, id="an unknown dashboard scanner"),
        pytest.param({"name": ""}, id="an empty name"),
        pytest.param({"owner": "someone"}, id="an owner in the body"),
    ],
)
async def test_the_model_refuses(env, body: dict[str, Any]) -> None:
    user, _ = env
    owner = await user(EDIT)
    r = await owner.post("/api/v1/dashboards", json={"name": "d", "panels": [], **body})
    assert r.status_code == 422, r.text


async def test_the_panels_that_read_findings_counts_keep_their_filters(env) -> None:
    """Issue 999: the five panels of decision 1 store the filters of /findings, in the shape of
    a saved view, and Riskiest images does too (issue 1063). Decision 4: a panel takes a filter
    on the field it lists, so Findings by namespace keeps "Namespace is not kube-system". A
    change replaces the filters."""
    user, _ = env
    owner = await user(EDIT)
    panels = [
        _panel(filters={"severity": ["critical", "high"], "kev": True}),
        _panel("package-type", w=1, y=1, filters={"exclude_ptype": ["os"]}),
        _panel(
            "findings-by-namespace", x=1, w=1, y=1, filters={"exclude_namespace": "kube-system"}
        ),
        _panel("top-components", w=1, y=2, filters={"fixable": True}),
        _panel("triage-progress", x=1, w=1, y=2, filters={"namespace": ["payments"]}),
        _panel("riskiest-images", w=1, y=3, filters={"namespace": "payments", "fixable": True}),
        _panel("scan-ingest", y=4),
    ]
    made = await _create(owner, panels=panels)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    stored = (await owner.get(path)).json()["panels"]
    filters = {p["panel"]: p.get("filters") for p in stored}
    assert filters["findings-summary"] == {
        "severity": ["critical", "high"],
        "kev": True,
        "present": True,
    }
    # one value is stored as a list, as in a saved view (issue 949)
    assert filters["findings-by-namespace"]["exclude_namespace"] == ["kube-system"]
    assert filters["package-type"]["exclude_ptype"] == ["os"]
    assert filters["triage-progress"]["namespace"] == ["payments"]
    assert filters["riskiest-images"] == {
        "namespace": ["payments"],
        "fixable": True,
        "present": True,
    }
    assert filters["scan-ingest"] is None

    changed = [
        {**p, "filters": {"state": ["open"]}} if p["panel"] == "top-components" else p
        for p in stored
    ]
    r = await owner.patch(path, json={"revision": 1, "panels": changed})
    assert r.status_code == 200, r.text
    after = {p["panel"]: p.get("filters") for p in r.json()["panels"]}
    assert after["top-components"] == {"state": ["open"], "present": True}
    assert after["findings-summary"] == filters["findings-summary"]


async def test_a_findings_panel_keeps_the_tag_filters(env) -> None:
    """Issue 1294, Q2 ruled A: a panel takes the filters of /findings (issue 999), so the Tag
    filter, its exclude side and "No tag" are stored as in a saved view. A pair still fails."""
    user, _ = env
    owner = await user(EDIT)
    panels = [
        _panel(filters={"image_repo": "app", "tag": "1.4.2"}),
        _panel("riskiest-images", w=1, y=1, filters={"exclude_tag": ["1.4.1"]}),
        _panel("top-cves", x=1, w=1, y=1, filters={"untagged": True}),
    ]
    made = await _create(owner, panels=panels)
    stored = (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).json()["panels"]
    assert [p["filters"] for p in stored] == [
        {"image_repo": ["app"], "tag": ["1.4.2"], "present": True},
        {"exclude_tag": ["1.4.1"], "present": True},
        {"untagged": True, "present": True},
    ]
    r = await owner.post(
        "/api/v1/dashboards",
        json={"name": "d", "panels": [_panel(filters={"tag": ["1.4.2"], "untagged": False})]},
    )
    assert r.status_code == 422, r.text


async def test_vulnerabilities_over_time_keeps_its_scanner(env) -> None:
    """Issue 1176: the Overview trend is a panel with scanner data, so it takes the scanner
    setting of a panel, as a Full or a Half panel."""
    user, _ = env
    owner = await user(EDIT)
    panels = [
        _panel("findings-over-time"),
        _panel("findings-over-time", w=1, y=1, scanner="grype"),
    ]
    made = await _create(owner, panels=panels)
    stored = (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).json()["panels"]
    assert [(p["panel"], p["w"], p.get("scanner")) for p in stored] == [
        ("findings-over-time", 2, "dashboard"),
        ("findings-over-time", 1, "grype"),
    ]


async def test_top_cves_keeps_its_filters_scanner_and_height(env) -> None:
    """Issue 1176: Top CVEs reads findings counts through /findings/top-values, so it takes the
    filters of /findings, the scanner setting of a panel and both heights."""
    user, _ = env
    owner = await user(EDIT)
    panels = [
        _panel("top-cves", w=1, h="tall", scanner="trivy", filters={"fixable": True}),
        _panel("top-cves", x=1, w=1),
    ]
    made = await _create(owner, panels=panels)
    stored = (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).json()["panels"]
    assert [(p["h"], p.get("scanner"), p.get("filters")) for p in stored] == [
        ("tall", "trivy", {"fixable": True, "present": True}),
        ("short", "dashboard", None),
    ]


async def test_new_findings_keeps_its_filters_and_scanner(env) -> None:
    """Issue 1292, D3 B: the New findings strip is a panel. It takes the filters of /findings and
    the scanner setting of a panel, as Top CVEs does, and only the short height."""
    user, _ = env
    owner = await user(EDIT)
    panels = [
        _panel("new-findings", scanner="grype", filters={"exclude_namespace": "kube-system"}),
        _panel("new-findings", y=1),
    ]
    made = await _create(owner, panels=panels)
    stored = (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).json()["panels"]
    assert [(p["w"], p["h"], p.get("scanner"), p.get("filters")) for p in stored] == [
        (2, "short", "grype", {"exclude_namespace": ["kube-system"], "present": True}),
        (2, "short", "dashboard", None),
    ]
    r = await owner.post(
        "/api/v1/dashboards", json={"name": "d", "panels": [_panel("new-findings", h="tall")]}
    )
    assert r.status_code == 422, r.text
    # the panel takes filters, and refuses only "New in range": the strip counts new findings
    r = await owner.post(
        "/api/v1/dashboards",
        json={"name": "d", "panels": [_panel("new-findings", filters={"new_within_days": 30})]},
    )
    assert r.status_code == 422, r.text
    assert "takes no new_within_days filter" in r.text


# the filters of /findings that a scan record does not hold, each with one value it takes
_NOT_SCAN_FILTERS: dict[str, Any] = {
    "q": "openssl",
    "severity": ["critical"],
    "state": ["open"],
    "assignee": ["lead"],
    "kev": True,
    "fixable": True,
    "disagree": True,
    "overdue": True,
    "unassigned": True,
    "new_within_days": 30,
    "new_within_seconds": 3600,
    "ptype": ["os"],
    "cve_id": ["CVE-2024-0001"],
    "package_name": ["openssl"],
}


async def test_scan_ingest_keeps_the_scan_filters(env) -> None:
    """Issue 1293: the Scan ingest panel takes the filters that a scan record holds, with their
    exclude sides, as the strip above a table does."""
    user, _ = env
    owner = await user(EDIT)
    scan = {
        "namespace": ["shop"],
        "exclude_image_repo": ["docker.io/library/busybox"],
        "tag": ["1.2"],
        "image_digest": "sha256:" + "a" * 64,
    }
    panels = [
        _panel("scan-ingest", filters=scan),
        _panel(
            "scan-ingest", y=1, filters={"untagged": True, "exclude_namespace": ["kube-system"]}
        ),
        _panel("scan-ingest", y=2, filters={"exclude_tag": ["latest"], "image_repo": ["shop/api"]}),
    ]
    panels[1]["scanner"] = "trivy"
    made = await _create(owner, panels=panels)
    stored = (await owner.get(f"/api/v1/dashboards/{made['dashboard_id']}")).json()["panels"]
    # Q1 A: the panel has the scanner setting of the other panels, `dashboard` by default
    assert [p["scanner"] for p in stored] == ["dashboard", "trivy", "dashboard"]
    assert [p["filters"] for p in stored] == [
        {**scan, "present": True},
        {"untagged": True, "exclude_namespace": ["kube-system"], "present": True},
        {"exclude_tag": ["latest"], "image_repo": ["shop/api"], "present": True},
    ]


def test_scan_ingest_refuses_each_filter_that_trends_scans_does_not_take() -> None:
    """A new filter of /findings, or a new exclude side, must be a scan filter or a refused one on
    Scan ingest, so the panel never stores a filter that its read drops. `present` is not a
    filter of the strip: the panel refuses `present: false` on its own."""
    scan = {f.name for f in dataclasses.fields(ScanFilters)}
    refused = set(FILTER_PANELS["scan-ingest"])
    for name in ViewPreset.model_fields:
        base = name.removeprefix("exclude_")
        assert name in scan or name == "present" or base in refused, name
    other = {
        name
        for name in ViewPreset.model_fields
        if name not in scan and name != "present" and not name.startswith("exclude_")
    }
    assert refused == other
    assert set(_NOT_SCAN_FILTERS) == other


async def test_scan_ingest_refuses_present_false(env) -> None:
    """Issue 1293, Q2 A: a scan record has no `present` field, so the panel cannot apply
    `present: false`. The other panels take it, and Scan ingest takes the default."""
    user, _ = env
    owner = await user(EDIT)
    r = await owner.post(
        "/api/v1/dashboards",
        json={"name": "d", "panels": [_panel("scan-ingest", filters={"present": False})]},
    )
    assert r.status_code == 422, r.text
    assert "the panel scan-ingest takes no present filter" in r.text
    made = await _create(
        owner,
        panels=[
            _panel("scan-ingest", filters={"present": True, "namespace": ["shop"]}),
            _panel("findings-summary", y=1, filters={"present": False}),
        ],
    )
    assert len(made["panels"]) == 2


@pytest.mark.parametrize("field", sorted(_NOT_SCAN_FILTERS))
async def test_scan_ingest_refuses_a_filter_a_scan_record_does_not_hold(env, field: str) -> None:
    """Issue 1293: /trends/scans takes none of these, so the panel stores none of them, also not
    as an exclude."""
    user, _ = env
    owner = await user(EDIT)
    sides = [field] + ([f"exclude_{field}"] if isinstance(_NOT_SCAN_FILTERS[field], list) else [])
    for name in sides:
        r = await owner.post(
            "/api/v1/dashboards",
            json={
                "name": "d",
                "panels": [_panel("scan-ingest", filters={name: _NOT_SCAN_FILTERS[field]})],
            },
        )
        assert r.status_code == 422, (name, r.text)
        assert f"the panel scan-ingest takes no {field} filter" in r.text, (name, r.text)


async def test_triage_activity_keeps_its_audit_filters(env) -> None:
    """Issue 1063, decision D2 A: Triage activity stores the Action and User filters of the
    Audit log in `audit_filters`, apart from the findings filters. A change replaces them, and
    a panel without them stores none."""
    user, _ = env
    owner = await user(EDIT)
    audit = {"action": ["risk_accept", "not_affected"], "exclude_actor": ["bot"]}
    panels = [
        _panel("triage-activity", audit_filters=audit),
        _panel("handled-findings", y=1),
    ]
    made = await _create(owner, panels=panels)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    stored = (await owner.get(path)).json()["panels"]
    kept = {p["panel"]: p.get("audit_filters") for p in stored}
    assert kept["triage-activity"] == audit
    assert kept["handled-findings"] is None
    assert "filters" not in stored[0]

    changed = [
        {**p, "audit_filters": {"actor": ["alice"]}} if p["panel"] == "triage-activity" else p
        for p in stored
    ]
    r = await owner.patch(path, json={"revision": 1, "panels": changed})
    assert r.status_code == 200, r.text
    after = {p["panel"]: p.get("audit_filters") for p in r.json()["panels"]}
    assert after["triage-activity"] == {"actor": ["alice"]}


async def test_triage_activity_takes_each_triage_action(env) -> None:
    """The Action list of the panel settings offers the triage actions, so each one stores."""
    user, _ = env
    owner = await user(EDIT)
    audit = {"exclude_action": sorted(TRIAGE_ACTIONS)}
    made = await _create(owner, panels=[_panel("triage-activity", audit_filters=audit)])
    assert made["panels"][0]["audit_filters"] == audit


async def test_a_role_that_no_bundle_has_is_refused_on_create_and_on_change(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    ghost = "ghost-role-do-not-echo"
    name = f"d-{uuid.uuid4().hex[:8]}"
    shared = {"sharing": "roles", "roles": ["triager", ghost]}
    r = await owner.post("/api/v1/dashboards", json={"name": name, "panels": [], **shared})
    assert r.status_code == 422, r.text
    assert "unknown_role" in r.text and "('body', 'roles', 1)" in r.text
    assert ghost not in r.text  # the place and the reason, never the name (issue 842)
    listed = (await owner.get("/api/v1/dashboards")).json()["dashboards"]
    assert name not in {d["name"] for d in listed}

    made = await _create(owner)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    r = await owner.patch(path, json={"revision": 1, **shared})
    assert r.status_code == 422, r.text
    assert ghost not in r.text
    assert (await owner.get(path)).json()["revision"] == 1

    r = await owner.patch(path, json={"revision": 1, "sharing": "roles", "roles": ["triager"]})
    assert r.status_code == 200, r.text


async def test_a_change_without_roles_keeps_the_stored_roles_unchecked(env) -> None:
    """As with the panels: a change of the name must not be refused for a role it did not send."""
    user, client = env
    owner = await user(EDIT)
    made = await _create(owner, sharing="roles", roles=["triager"])
    await client.update(
        index="system-dashboards",
        id=made["dashboard_id"],
        body={"doc": {"roles": ["gone-role"]}},
        params={"refresh": "true"},
    )
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    r = await owner.patch(path, json={"revision": 1, "name": "renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["gone-role"]


async def test_the_model_takes_panels_side_by_side_and_one_under_another(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    made = await _create(
        owner,
        panels=[
            _panel(),  # rows 0 to 6, both columns
            _panel("package-type", x=0, y=7, w=1),  # rows 7 to 18, the left column
            _panel("findings-by-namespace", x=1, y=7, w=1, h="tall", scanner="grype"),
            _panel("failed-ingests", x=0, y=31, w=2),  # under the tall panel (7 + 24 rows)
        ],
    )
    assert [p["panel"] for p in made["panels"]] == [
        "findings-summary",
        "package-type",
        "findings-by-namespace",
        "failed-ingests",
    ]
    assert made["panels"][2]["scanner"] == "grype" and "scanner" not in made["panels"][3]


async def test_a_change_of_panels_goes_through_the_same_checks(env) -> None:
    user, _ = env
    owner = await user(EDIT)
    made = await _create(owner)
    r = await owner.patch(
        f"/api/v1/dashboards/{made['dashboard_id']}",
        json={"revision": 1, "panels": [_panel(), _panel("package-type", w=1, y=0)]},
    )
    assert r.status_code == 422


async def test_a_panel_holds_only_its_first_row(env) -> None:
    """In edit mode each panel is as tall as its content, so the rows of the catalog are not the
    rows a panel fills (issue 1045). A panel with no data is short, and the panel under it moves
    up into the catalog rows: the backend accepts that layout."""
    user, _ = env
    owner = await user(EDIT)
    made = await _create(
        owner,
        panels=[
            _panel(),  # the catalog gives 7 rows
            _panel("package-type", x=0, y=3, w=1),
            _panel("top-components", x=1, y=3, w=1),
            _panel("scan-ingest", x=0, y=5, w=2),  # 2 rows under the Half panels' first row
        ],
    )
    assert [(p["x"], p["y"]) for p in made["panels"]] == [(0, 0), (0, 3), (1, 3), (0, 5)]


async def test_a_new_height_does_not_stop_a_change(env, monkeypatch) -> None:
    """A panel stores its height name, so a new measurement of the rows changes no saved dashboard
    (ruling of 2026-10-25): the rows take no part in the check, with or without panels."""
    user, _ = env
    owner = await user(EDIT)
    panels = [_panel(), _panel("scan-ingest", y=7)]
    made = await _create(owner, panels=panels)
    path = f"/api/v1/dashboards/{made['dashboard_id']}"
    monkeypatch.setitem(PANELS, "findings-summary", CatalogPanel({"short": 8}, uses_scanner=True))

    r = await owner.patch(path, json={"revision": 1, "name": "renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["panels"] == made["panels"]

    r = await owner.patch(path, json={"revision": 2, "panels": panels})
    assert r.status_code == 200, r.text


async def test_only_a_settings_admin_reads_the_audit_rows_of_dashboards(env) -> None:
    """An audit row carries the whole dashboard, a private one too. Only `can_manage_settings`,
    who sees every dashboard, reads those rows: in the list, the facets and the CSV alike
    (ruling of 2026-10-25). Without the rule, a viewer reads a private dashboard here."""
    user, _ = env
    owner = await user([*EDIT, "can_export"], role="triager")
    made = await _create(owner)
    params = {
        "cluster_id": f"c-dash-{uuid.uuid4().hex[:8]}",
        "actor": owner.username,
        "entity_type": "dashboard",
    }

    async def seen(http: httpx.AsyncClient) -> tuple[list[str], set[str], int]:
        responses = [
            await http.get(f"/api/v1/audit{path}", params=params)
            for path in ("", "/facets", "/export.csv")
        ]
        assert [r.status_code for r in responses] == [200, 200, 200]
        rows, facets, csv = responses
        return (
            [r["entity_id"] for r in rows.json()["data"]],
            {b["key"] for b in facets.json()["facets"]["entity_type"]},
            len(csv.text.strip().splitlines()) - 1,  # minus the header
        )

    nobody: tuple[list[str], set[str], int] = ([], set(), 0)
    assert await seen(await user(["can_export"], role="viewer")) == nobody
    assert await seen(owner) == nobody
    # the account rule is a different one: managing users does not open the dashboard rows
    assert await seen(await user(["can_manage_users", "can_export"])) == nobody
    admin = await user([*ADMIN, "can_export"])
    assert await seen(admin) == ([made["dashboard_id"]], {"dashboard"}, 1)
