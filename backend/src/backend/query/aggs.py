"""Scanner-faceted aggregations (M6 slice 2, FR-12) — pure DSL builders.

Two shapes, both `size:0` (counts come from aggregations, raw findings never ship to the
client — server-side-everything):

- **Facets** — capped `terms` over WHITELISTED bounded-vocabulary keyword/bool fields
  (severity/state/scanner/…). Whitelisting is the "never aggregate on `text`" guard (NFR-1)
  made structural.
- **Groups** — one `composite` source over a whitelisted high-cardinality keyword dim
  (image_repo/namespaces/cve_id/…), paginating via `after_key` behind the same opaque-cursor
  contract as search — every bucket is reachable, none silently capped (DoD).

Every bucket carries a `by_scanner` sub-agg: per-scanner is sacred (the UI can always split;
a cross-scanner merge is never forced). The caller's SearchFilters context applies to every
body, and `tenant_query` (the tenant read path) forces the cluster filter on top at execution.
"""

import base64
import binascii
import json
from dataclasses import replace
from datetime import datetime
from typing import Any

from backend.query.search import (
    SearchFilters,
    build_search_body,
    overdue_clause,
    unassigned_clause,
    untagged_clause,
)

# bounded-vocabulary fields — capped terms cannot truncate these (NFR-1: keyword/bool only) —
# plus two capped-WITH-INTENT rail dims (M9b slice 4): `namespaces`/`assignee` show the top-N
# by count (that is what a facet rail is); their COMPLETE enumeration stays groups territory.
FACET_FIELDS = (
    "severity",
    "state",
    "scanner",
    "fixable",
    "kev",
    "disagree",
    "present",
    "ptype",
    "namespaces",
    "assignee",
    # issue 1317: the Image and Tag lists of the Findings filter list, top 32 like namespaces
    "image_repo",
    "tag",
    "overdue",  # issue 363: a filter agg over the overdue clause, not a terms agg
    "unassigned",  # issue 349 §1: likewise an expression (absence), not a term
    "untagged",  # issue 1294: the same shape, over the tag of the image
)
_FACET_TERMS_SIZE = 32  # ≥ the largest bounded vocabulary; the top-N cap for the rail dims

# pre-M8d findings carry ptype: null until a v4 sweep re-observes them (D30) — the facet shows
# them as an explicit "unknown" bucket rather than silently dropping the rows (the B-1 caveat)
_FACET_MISSING = {"ptype": "unknown"}

# D46/#274: the API keeps `severity` as the facet NAME, but the agg targets the full-word
# canonical query key — bucket keys are `critical`/`medium`/…, never the verbatim scanner word
_FACET_FIELD_ALIAS = {"severity": "severity_canonical"}

# high-cardinality keyword dims — composite/after_key territory, never a capped terms
GROUP_FIELDS = ("image_repo", "image_digest", "namespaces", "cve_id", "assignee", "app", "ptype")

_BY_SCANNER = {"by_scanner": {"terms": {"field": "scanner", "size": 4}}}


def _base(
    filters: SearchFilters,
    sla_cutoffs: dict[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The filter context, agg-shaped: same facets as the grid, no hits, no sort."""
    body = build_search_body(filters, size=0, sla_cutoffs=sla_cutoffs, now=now)
    del body["sort"], body["track_total_hits"]
    return body


# facet name -> the SearchFilters field whose filter that facet leaves out (issue 949, ruling
# 2). These facets list the values a user picks several of, so a pick must not hide the other
# values. Only these lists: the saved-view card count sums the severity facet under the view's
# own filters, so severity, state and scanner keep the full filter context.
OWN_FILTER_FREE_FACETS = {
    "namespaces": "namespace",
    "ptype": "ptype",
    "assignee": "assignee",
    "image_repo": "image_repo",
    "tag": "tag",
}


def without_own_filter(filters: SearchFilters, facet: str) -> SearchFilters:
    """The filters a facet in OWN_FILTER_FREE_FACETS counts under: all but its own field's
    include and exclude."""
    field = OWN_FILTER_FREE_FACETS[facet]
    return replace(filters, **{field: None, f"exclude_{field}": None})


def counting_filters(filters: SearchFilters, facet: str) -> SearchFilters:
    """The filters one facet counts under. A list facet leaves out its own field (issue 949).
    The Unassigned count leaves out the Assignee "is" values (issue 979): a click on Unassigned
    clears them (issue 975), so the count is what the click shows. Assignee "is not" stays,
    because the click keeps it. The "No tag" count leaves out the Tag "is" values by the same
    rule (issue 1294)."""
    own = OWN_FILTER_FREE_FACETS.get(facet)
    if own is not None and (getattr(filters, own) or getattr(filters, f"exclude_{own}")):
        return without_own_filter(filters, facet)
    if facet == "unassigned" and filters.assignee:
        return replace(filters, assignee=None)
    if facet == "untagged" and filters.tag:
        return replace(filters, tag=None)
    return filters


# the lists whose empty value is no value: the ingest writes `""` for an image with no tag, and
# triage writes `""` for a cleared assignee. The No tag and Unassigned flags count those rows, so
# a blank row in the Tag or Assignee list would repeat the flag, and a click on it adds no filter
# (issue 1317)
EMPTY_IS_NO_VALUE_FACETS = ("tag", "assignee")

# the facets a value search works on (issue 1064): the lists with no fixed values, where the
# top 32 can leave out the value a user wants
SEARCHABLE_FACETS = ("namespaces", "ptype", "assignee", "image_repo", "tag")


def contains_pattern(text: str) -> str:
    """A terms `include` pattern for the values that contain `text`, in any case. The fields
    have no lowercase normalizer, so each letter becomes a pair ([pP]). Every other ASCII
    character is escaped: the text cannot add a regex operator."""
    out = []
    for ch in text:
        lo, up = ch.lower(), ch.upper()
        if lo != up and len(lo) == len(up) == 1:
            out.append(f"[{lo}{up}]")
        elif ch.isascii() and not ch.isalnum():
            out.append("\\" + ch)
        else:
            out.append(ch)
    return ".*" + "".join(out) + ".*"


def cap_value_search[T](values: list[T]) -> tuple[list[T], bool]:
    """The values a value search sends, and whether more values match than it sends."""
    return values[:_FACET_TERMS_SIZE], len(values) > _FACET_TERMS_SIZE


def facet_aggregation(agg: dict[str, Any]) -> dict[str, Any]:
    """One facet's aggregation from the response, whether or not the body wrapped it in its
    own filter context (see build_facets_body)."""
    return agg.get("values", agg)


def build_facets_body(
    filters: SearchFilters,
    fields: list[str] | None = None,
    *,
    sla_cutoffs: dict[str, str] | None = None,
    all_filters: bool = False,
    contains: str | None = None,
) -> dict[str, Any]:
    """`all_filters`: every facet counts under every filter, its own field's too. A dashboard
    panel that lists namespaces with "Namespace is not kube-system" must leave that row out
    (issue 999, decision 4); the Findings filter list keeps the default.

    `contains`: a value search on exactly one of SEARCHABLE_FACETS (issue 1064). The facet
    keeps its filter rules and asks for one bucket more than the cap: the caller shows the cap
    and reads the extra one as "more values match"."""
    chosen = fields if fields is not None else list(FACET_FIELDS)
    bad = [f for f in chosen if f not in FACET_FIELDS]
    if bad:
        raise ValueError(f"not facetable (whitelist {FACET_FIELDS}): {bad}")
    if contains is not None and (len(chosen) != 1 or chosen[0] not in SEARCHABLE_FACETS):
        raise ValueError(f"contains needs exactly one field of {SEARCHABLE_FACETS}")
    search = {} if contains is None else {"include": contains_pattern(contains)}
    body = _base(filters, sla_cutoffs)
    body["aggs"] = {
        f: {
            "terms": {
                "field": _FACET_FIELD_ALIAS.get(f, f),
                "size": _FACET_TERMS_SIZE + (1 if search else 0),
                **({"missing": _FACET_MISSING[f]} if f in _FACET_MISSING else {}),
                **({"exclude": [""]} if f in EMPTY_IS_NO_VALUE_FACETS and not search else {}),
                **search,
            },
            "aggs": dict(_BY_SCANNER),
        }
        for f in chosen
        if f not in ("overdue", "unassigned", "untagged")
    }
    if "overdue" in chosen:
        # the rail chip's count (issue 363): overdue is an EXPRESSION over the materialized
        # clock, so its facet is a `filter` agg on the same clause the grid filter uses —
        # count ≡ filtered rows by construction. Cutoffs required, same rule as the search body.
        if sla_cutoffs is None:
            raise ValueError("the overdue facet requires sla_cutoffs (from the live SLA policy)")
        body["aggs"]["overdue"] = {"filter": overdue_clause(sla_cutoffs), "aggs": dict(_BY_SCANNER)}
    if "unassigned" in chosen:
        # the rail flag's count: absence is an expression, so the facet reuses the grid's own
        # clause — count ≡ filtered rows by construction, same contract as overdue
        body["aggs"]["unassigned"] = {"filter": unassigned_clause(), "aggs": dict(_BY_SCANNER)}
    if "untagged" in chosen:
        body["aggs"]["untagged"] = {"filter": untagged_clause(), "aggs": dict(_BY_SCANNER)}
    freed = [] if all_filters else [f for f in chosen if counting_filters(filters, f) != filters]
    if not freed:
        return body
    # disjunctive facets: the top-level query drops the filters that the freed facets leave
    # out, and each facet counts inside a `filter` agg that puts back every filter it counts
    # under. Other facets get the full query back, so their counts do not change.
    top = filters
    for f in freed:
        top = counting_filters(top, f)
    full = body["query"]
    wrapped = _base(top, sla_cutoffs)
    wrapped["aggs"] = {
        name: {
            "filter": (
                _base(counting_filters(filters, name), sla_cutoffs)["query"]
                if name in freed
                else full
            ),
            "aggs": {"values": agg},
        }
        for name, agg in body["aggs"].items()
    }
    return wrapped


# the Overview Top-components board cap — the contributors-leaderboard model (a ≤100-row
# server board the card pages as display slices), not a tunable
TOP_COMPONENTS_SIZE = 100


def build_top_components_body(
    filters: SearchFilters, *, sla_cutoffs: dict[str, str] | None = None
) -> dict[str, Any]:
    """Top components (Overview card): capped `terms` over `package_name` ordered by finding
    rows, each bucket carrying a PER-SCANNER unique-CVE cardinality. There is deliberately no
    cross-scanner cardinality — distinct CVEs across scanners would be a merge (per-scanner is
    sacred); the "all scanners" display adds the per-scanner uniques, same additive grammar as
    every facet."""
    body = _base(filters, sla_cutoffs)
    body["aggs"] = {
        "components": {
            "terms": {"field": "package_name", "size": TOP_COMPONENTS_SIZE},
            "aggs": {
                "by_scanner": {
                    "terms": {"field": "scanner", "size": 4},
                    "aggs": {"unique_cves": {"cardinality": {"field": "cve_id"}}},
                }
            },
        }
    }
    return body


# the fields GET /findings/top-values ranks (issue 1176, decision D5): only the CVE for now; a
# new field needs a decision. The board cap is Top components' TOP_COMPONENTS_SIZE, for the same
# card and pager (docs/CONFIGURATION.md, "Fixed aggregation sizes").
TOP_VALUES_FIELDS = ("cve_id",)


def build_top_values_body(
    filters: SearchFilters,
    by: str,
    *,
    sla_cutoffs: dict[str, str] | None = None,
    exact: bool = True,
) -> dict[str, Any]:
    """The Top CVEs board (issue 1176): capped `terms` over `by`, ranked by the store on the
    findings of each value, ties by the value. Each bucket counts the findings of each scanner
    and their severities; a filter on one scanner ranks by that scanner. With no filter the rank
    is the findings of both, as the "all" of every card adds them. Exact with
    `JAVV_EXACT_RANKING`, as the Riskiest images board."""
    if by not in TOP_VALUES_FIELDS:
        raise ValueError(f"by must be one of {', '.join(TOP_VALUES_FIELDS)}")
    body = _base(filters, sla_cutoffs)
    body["aggs"] = {
        "values": {
            "terms": {
                "field": by,
                "size": TOP_COMPONENTS_SIZE,
                "order": [{"_count": "desc"}, {"_key": "asc"}],
            },
            "aggs": {
                "by_scanner": {
                    "terms": {"field": "scanner", "size": 4},
                    "aggs": {
                        "severity": {
                            "terms": {"field": "severity_canonical", "size": len(SEVERITY_BUCKETS)}
                        }
                    },
                }
            },
        }
    }
    if exact:
        body["terminate_after"] = ONE_PASS_TERMINATE_AFTER
    return body


def top_values_rows(aggregations: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a build_top_values_body response, in the store's order. The findings and
    the severities stay per scanner; `count` is the findings of the scanners in the read."""
    return [
        {
            "value": b["key"],
            "count": b["doc_count"],
            "count_by_scanner": {s["key"]: s["doc_count"] for s in b["by_scanner"]["buckets"]},
            "severity_by_scanner": {
                s["key"]: {v["key"]: v["doc_count"] for v in s["severity"]["buckets"]}
                for s in b["by_scanner"]["buckets"]
            },
        }
        for b in aggregations["values"]["buckets"]
    ]


# the cap of the filtered Riskiest images board (issue 1063): the same server board as Top
# components, which the card shows page by page. Not a tunable.
TOP_IMAGES_SIZE = 100

# the canonical severity -> the bucket name of the images read, so a top-images row has the
# shape of a GET /api/v1/images row (issue 1063)
SEVERITY_BUCKETS = {
    "critical": "crit",
    "high": "high",
    "medium": "med",
    "low": "low",
    "negligible": "negligible",
    "unknown": "unknown",
}
# the rank of the Riskiest images card: critical, then high, medium and low
TOP_IMAGES_RANK = ("crit", "high", "med", "low")

# OpenSearch searches a request with `terminate_after` in one pass per shard, never in segment
# slices (its concurrent segment search docs). This value is Lucene's limit of documents in one
# shard, so the search never stops early: only the one-pass side effect is wanted (issue 1063).
ONE_PASS_TERMINATE_AFTER = 2**31 - 1


def severity_buckets(by_severity: dict[str, int]) -> dict[str, int]:
    """Counts by canonical severity -> the six buckets of an images row, zeros included."""
    return {bucket: by_severity.get(sev, 0) for sev, bucket in SEVERITY_BUCKETS.items()}


def top_images_rank(severity_by_scanner: dict[str, dict[str, int]]) -> tuple[int, ...]:
    """The rank of one image: each key of TOP_IMAGES_RANK, the scanners' counts added, as the
    card's "all" adds them. A filter on one scanner leaves one scanner in the split."""
    return tuple(sum(c[k] for c in severity_by_scanner.values()) for k in TOP_IMAGES_RANK)


def build_top_images_body(
    filters: SearchFilters,
    digests: list[str],
    *,
    sla_cutoffs: dict[str, str] | None = None,
    exact: bool = True,
) -> dict[str, Any]:
    """The filtered Riskiest images board (issue 1063): capped `terms` over `image_digest`,
    limited to `digests` (the running images), ranked by the store on the findings of each
    severity in TOP_IMAGES_RANK. Exact with `JAVV_EXACT_RANKING`: one primary shard (INDEX-MAP),
    searched in one pass. Each bucket counts each
    severity per scanner; with no scanner filter the rank adds the scanners'
    counts, as the card's "all" does. Two scanners are never one count."""
    canonical = {bucket: sev for sev, bucket in SEVERITY_BUCKETS.items()}
    body = _base(filters, sla_cutoffs)
    body["query"]["bool"]["filter"].append({"terms": {"image_digest": digests}})
    body["aggs"] = {
        "images": {
            "terms": {
                "field": "image_digest",
                "size": TOP_IMAGES_SIZE,
                "order": [{key: "desc"} for key in TOP_IMAGES_RANK] + [{"_key": "asc"}],
            },
            "aggs": {
                **{
                    key: {"filter": {"term": {"severity_canonical": canonical[key]}}}
                    for key in TOP_IMAGES_RANK
                },
                "by_scanner": {
                    "terms": {"field": "scanner", "size": 4},
                    "aggs": {
                        "severity": {
                            "terms": {
                                "field": "severity_canonical",
                                "size": len(SEVERITY_BUCKETS),
                            }
                        }
                    },
                },
            },
        }
    }
    if exact:
        # in segment slices each slice keeps only its own top shard_size images, so an image
        # with a few findings in every slice drops out of the 100
        body["terminate_after"] = ONE_PASS_TERMINATE_AFTER
    return body


def top_images_rows(aggregations: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a build_top_images_body response, in the store's order. An image with none
    of the TOP_IMAGES_RANK severities is not a row (the card's rule)."""
    return [
        {
            "image_digest": b["key"],
            "severity_by_scanner": {
                s["key"]: severity_buckets(
                    {v["key"]: v["doc_count"] for v in s["severity"]["buckets"]}
                )
                for s in b["by_scanner"]["buckets"]
            },
        }
        for b in aggregations["images"]["buckets"]
        if any(b[k]["doc_count"] for k in TOP_IMAGES_RANK)
    ]


def build_composite_body(
    filters: SearchFilters,
    *,
    by: str,
    size: int,
    after: dict[str, Any] | None = None,
    sla_cutoffs: dict[str, str] | None = None,
) -> dict[str, Any]:
    if by not in GROUP_FIELDS:
        raise ValueError(f"not groupable (whitelist {GROUP_FIELDS}): {by!r}")
    composite: dict[str, Any] = {
        "sources": [{"key": {"terms": {"field": by}}}],
        "size": size,
    }
    if after is not None:
        composite["after"] = after
    body = _base(filters, sla_cutoffs)
    body["aggs"] = {"groups": {"composite": composite, "aggs": dict(_BY_SCANNER)}}
    return body


def encode_after(after: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(after).encode()).decode()


def decode_after(cursor: str) -> dict[str, Any]:
    try:
        after = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(after, dict):
            raise ValueError("after cursor must decode to an object")
        # a composite `after_key` is {source: scalar}; a nested/non-scalar value would sail past
        # decode and blow up inside the aggregation (500) — reject the tampered shape here (A-m1)
        if not all(v is None or isinstance(v, (str, int, float, bool)) for v in after.values()):
            raise ValueError("after cursor values must be scalars")
        return after
    except (binascii.Error, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValueError("invalid cursor") from exc
