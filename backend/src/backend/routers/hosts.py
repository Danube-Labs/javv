"""The read routes of the hosts (issue 1461). `query/host_list.py` has the reads of the list, and
`query/host_findings.py` the ones of the findings.

Any signed-in user reads them, as the findings of the images. `cluster_id` is necessary, and the
tenant read path puts it into each query. The answers of hosts and of images count different things
(a source package on a host, and a package in an image), so no route adds them.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.auth.principal import Principal, get_current_principal
from backend.core.identifiers import ClusterId
from backend.query.host_findings import (
    HOST_FILTER_PAIRS,
    HostFilters,
    HostFindings,
    TooManyInWork,
)
from backend.query.host_list import LIST_FILTER_PAIRS, HostList, HostListFilters
from backend.query.hosts import MOST_NAMES
from backend.query.search import (
    MAX_FILTER_VALUES,
    FilterValue64,
    FilterValue128,
    FilterValue256,
    FilterValue512,
    conflicting_filter_pair,
)
from backend.query.trends import EXACT_MAX_SECONDS, EXACT_MIN_SECONDS
from backend.routers.findings import AsOf
from backend.routers.walks import read_walk_page

router = APIRouter(prefix="/api/v1/hosts", tags=["hosts"])

Authenticated = Annotated[Principal, Depends(get_current_principal)]
_Values64 = Annotated[list[FilterValue64] | None, Query(max_length=MAX_FILTER_VALUES)]
_Values128 = Annotated[list[FilterValue128] | None, Query(max_length=MAX_FILTER_VALUES)]
_Values256 = Annotated[list[FilterValue256] | None, Query(max_length=MAX_FILTER_VALUES)]
_Values512 = Annotated[list[FilterValue512] | None, Query(max_length=MAX_FILTER_VALUES)]
_Scanner = Annotated[str | None, Query(max_length=32)]


def _filters(
    severity: _Values64 = None,
    scanner: _Scanner = None,
    cve_id: _Values128 = None,
    host_id: _Values256 = None,
    host_group: _Values256 = None,
    source_package: _Values512 = None,
    package_name: _Values512 = None,
    kev: bool | None = None,
    fixable: bool | None = None,
    q: Annotated[str | None, Query(min_length=2, max_length=128)] = None,
    present: bool = True,
    new_within_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    new_within_seconds: Annotated[
        int | None, Query(ge=EXACT_MIN_SECONDS, le=EXACT_MAX_SECONDS)
    ] = None,
    exclude_severity: _Values64 = None,
    exclude_scanner: _Scanner = None,
    exclude_cve_id: _Values128 = None,
    exclude_host_id: _Values256 = None,
    exclude_host_group: _Values256 = None,
    exclude_source_package: _Values512 = None,
    exclude_package_name: _Values512 = None,
) -> HostFilters:
    filters = HostFilters(
        severity=severity,
        scanner=scanner,
        cve_id=cve_id,
        host_id=host_id,
        host_group=host_group,
        source_package=source_package,
        package_name=package_name,
        kev=kev,
        fixable=fixable,
        q=q,
        present=present,
        new_within_days=new_within_days,
        new_within_seconds=new_within_seconds,
        exclude_severity=exclude_severity,
        exclude_scanner=exclude_scanner,
        exclude_cve_id=exclude_cve_id,
        exclude_host_id=exclude_host_id,
        exclude_host_group=exclude_host_group,
        exclude_source_package=exclude_source_package,
        exclude_package_name=exclude_package_name,
    )
    if (message := conflicting_filter_pair(vars(filters), HOST_FILTER_PAIRS)) is not None:
        raise HTTPException(422, message)
    return filters


def _list_filters(
    host_id: _Values256 = None,
    host_group: _Values256 = None,
    os: _Values256 = None,
    kernel: _Values256 = None,
    state: _Values64 = None,
    scanner: _Scanner = None,
    stale: bool | None = None,
    restart_needed: bool | None = None,
    q: Annotated[str | None, Query(min_length=2, max_length=128)] = None,
    exclude_host_id: _Values256 = None,
    exclude_host_group: _Values256 = None,
    exclude_os: _Values256 = None,
    exclude_kernel: _Values256 = None,
    exclude_state: _Values64 = None,
    exclude_scanner: _Scanner = None,
) -> HostListFilters:
    filters = HostListFilters(
        host_id=host_id,
        host_group=host_group,
        os=os,
        kernel=kernel,
        state=state,
        scanner=scanner,
        stale=stale,
        restart_needed=restart_needed,
        q=q,
        exclude_host_id=exclude_host_id,
        exclude_host_group=exclude_host_group,
        exclude_os=exclude_os,
        exclude_kernel=exclude_kernel,
        exclude_state=exclude_state,
        exclude_scanner=exclude_scanner,
    )
    if (message := conflicting_filter_pair(vars(filters), LIST_FILTER_PAIRS)) is not None:
        raise HTTPException(422, message)
    return filters


Filters = Annotated[HostFilters, Depends(_filters)]
ListFilters = Annotated[HostListFilters, Depends(_list_filters)]


@contextmanager
def _reads[F, R](
    request: Request,
    cluster_id: str,
    filters: F,
    as_of_t: datetime | None,
    of: Callable[[Any, str, F, datetime | None], R] = HostFindings,
) -> Iterator[R]:
    """The reads for one request. An error of a read gets its status code here."""
    try:
        yield of(cast(Any, request.app.state.opensearch), cluster_id, filters, as_of_t)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except TooManyInWork as exc:
        raise HTTPException(503, str(exc), headers={"Retry-After": "5"}) from exc


@router.get("")
async def list_hosts(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: ListFilters,
    as_of_t: AsOf,
    sort: Annotated[str, Query(max_length=32)] = "severity",
    order: Annotated[str, Query(max_length=4)] = "desc",
    size: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0, le=MOST_NAMES)] = 0,
) -> dict[str, Any]:
    with _reads(request, cluster_id, filters, as_of_t, HostList) as reads:
        return await reads.list_page(size=size, offset=offset, sort=sort, order=order)


@router.get("/facets")
async def facet_hosts(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: ListFilters,
    as_of_t: AsOf,
    fields: Annotated[list[str] | None, Query()] = None,
    contains: Annotated[str | None, Query(min_length=2, max_length=128)] = None,
) -> dict[str, Any]:
    with _reads(request, cluster_id, filters, as_of_t, HostList) as reads:
        return await reads.list_facets(fields=fields, contains=contains)


@router.get("/scans")
async def list_host_scans(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    host_id: Annotated[FilterValue256, Query()],
    as_of_t: AsOf,
    scanner: _Scanner = None,
    size: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
) -> dict[str, Any]:
    with _reads(request, cluster_id, HostListFilters(), as_of_t, HostList) as reads:
        return await reads.scans(host_id, scanner=scanner, size=size, cursor=cursor)


@router.get("/findings")
async def search_host_findings(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: Filters,
    as_of_t: AsOf,
    sort: Annotated[str, Query(max_length=32)] = "severity_rank",
    order: Annotated[str, Query(max_length=4)] = "desc",
    size: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: Annotated[str | None, Query(max_length=4096)] = None,
    keep_open: bool = False,
) -> dict[str, Any]:
    page = {"size": size, "sort": sort, "order": order, "cursor": cursor, "keep_open": keep_open}
    with _reads(request, cluster_id, filters, as_of_t) as reads:
        return await read_walk_page(
            principal,
            lambda: reads.page(**page),
            name="host_findings_page",
            cursor=cursor,
            keep_open=keep_open,
        )


@router.get("/findings/facets")
async def facet_host_findings(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: Filters,
    as_of_t: AsOf,
    fields: Annotated[list[str] | None, Query()] = None,
    contains: Annotated[str | None, Query(min_length=2, max_length=128)] = None,
) -> dict[str, Any]:
    with _reads(request, cluster_id, filters, as_of_t) as reads:
        return await reads.facets(fields=fields, contains=contains)


@router.get("/findings/groups")
async def group_host_findings(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: Filters,
    as_of_t: AsOf,
    by: Annotated[str, Query(max_length=32)],
    size: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: Annotated[str | None, Query(max_length=4096)] = None,
) -> dict[str, Any]:
    with _reads(request, cluster_id, filters, as_of_t) as reads:
        return await reads.groups(by=by, size=size, cursor=cursor)


@router.get("/findings/top-hosts")
async def top_hosts_of_findings(
    request: Request,
    principal: Authenticated,
    cluster_id: ClusterId,
    filters: Filters,
    as_of_t: AsOf,
) -> dict[str, Any]:
    with _reads(request, cluster_id, filters, as_of_t) as reads:
        return await reads.top_hosts()
