"""The ingest wire contract — the scanner's schema-v3 envelope, mirrored field-for-field with
`extra="forbid"` (D41 coupling: any drift on either side is a 422, caught by the golden fixture).
v3 adds `effective_config` (D44/FR-25): the tuning flags + scope the cycle actually ran with —
read-only display/audit, persisted on scan-events only, and the tuning shape must match `scanner`.

Security posture (untrusted input): `cluster_id` is shape-validated strictly because it flows into
OpenSearch index names (index-name injection); the counts invariant (total == bucket sum) is an
integrity check; the server RE-derives the canonical severity + rank from the verbatim `severity`
(D16) — the client's `severity_canonical` is accepted on the wire but never trusted.
"""

import unicodedata
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from backend.core.identifiers import ClusterId

# canonical buckets (D16) + the fixed rank order (OE-5). D46 (#274): the canonical vocabulary
# is the FULL words — for every standard scanner word canonical == verbatim-lc, and no released
# artifact ever speaks the historical crit/med shorthand as a VALUE (the short names survive
# only as count COLUMN names on the envelope/scan-events/images, documented physical names).
SEVERITY_RANK: dict[str, int] = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "negligible": 1,
    "unknown": 0,
}

# the count COLUMN of each canonical bucket (the scanner's COUNT_COLUMN mirrors it)
COUNT_COLUMN: dict[str, str] = {
    "critical": "crit",
    "high": "high",
    "medium": "med",
    "low": "low",
    "negligible": "negligible",
    "unknown": "unknown",
}

_CANONICAL = {
    "critical": "critical",
    "crit": "critical",
    "high": "high",
    "medium": "medium",
    "med": "medium",
    "moderate": "medium",
    "low": "low",
    "negligible": "negligible",
    "unknown": "unknown",
}

# cluster_id shape: the ONE shared rule lives in core/identifiers.py (task E / audit M2)

# The paths of a finding (issue 1077, ruling D2), the caps of docs/INGEST-CONTRACT.md: 64 paths in
# one entry, and also on one stored finding after ingest joins its entries (services.ingest).
LOCATIONS_CAP = 64
FINDINGS_CAP = 100_000  # in one push, of an image or of a host
MAX_HOST_ID = 253  # the longest name of a Kubernetes node
HOSTS_CAP = 10_000  # in one scan cycle. Kubernetes supports 5,000 nodes in a cluster
_UNSHOWN = frozenset({"Cc", "Cf", "Zl", "Zp"})


def _shows_as_it_is(path: str) -> str:
    """A path comes from the content of an image, and a screen shows it as text. A control
    character, a line separator or a format character (a bidi override, a zero-width space)
    makes the text read otherwise than its bytes, so ingest refuses it."""
    if any(unicodedata.category(c) in _UNSHOWN for c in path):
        raise ValueError("a path has a control, separator or format character")
    return path


# the pattern holds the ASCII part of the rule in the JSON schema of docs/INGEST-CONTRACT.md
_Path = Annotated[
    str,
    StringConstraints(min_length=1, max_length=1024, pattern=r"^[^\x00-\x1f\x7f]+$"),
    AfterValidator(_shows_as_it_is),
]


def canonical_severity(raw: str) -> str:
    """Defensive normalizer (D16): anything unrecognized is `unknown`, never `crit`."""
    return _CANONICAL.get(raw.strip().lower(), "unknown")


class _ScannerFinding(BaseModel):
    """The values that a scanner gives for a finding, in an image or on a host."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    vuln_id: str = Field(min_length=1, max_length=128)
    package_name: str = Field(min_length=1, max_length=512)
    package_version: str = Field(max_length=256)
    severity: str = Field(max_length=64)  # verbatim scanner word, preserved (D16)
    cvss: float | None = Field(default=None, ge=0, le=10)
    fixable: bool = False
    fixed_version: str | None = Field(default=None, max_length=256)
    epss: float | None = Field(default=None, ge=0, le=1)  # grype only
    kev: bool = False  # grype only


class IngestFinding(_ScannerFinding):
    # package type (M8d/B-1, #241): "os" or the scanner's verbatim-lowercase ecosystem string.
    # Absent in v3 envelopes → None (aggregates as "unknown" until the next sweep re-observes,
    # D30). Untrusted input, lands in a keyword facet field — shape-constrained at the edge.
    ptype: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9][a-z0-9+._-]*$")
    severity_canonical: str  # sent by the scanner; NOT trusted — see severity_server
    # the files where the scanner found the package (schema 5, issue 1077). A report row can have
    # more than one (Grype); ingest joins the paths of all the rows of one finding (D1 B).
    locations: list[_Path] = Field(default_factory=list, max_length=LOCATIONS_CAP)

    @property
    def severity_server(self) -> str:
        """Server-derived canonical bucket — the only one ever written to an index."""
        return canonical_severity(self.severity)

    @property
    def severity_rank(self) -> int:
        return SEVERITY_RANK[self.severity_server]


class IngestCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    crit: int = Field(ge=0)
    high: int = Field(ge=0)
    med: int = Field(ge=0)
    low: int = Field(ge=0)
    negligible: int = Field(ge=0)
    unknown: int = Field(ge=0)
    total: int = Field(ge=0)
    fixable: int = Field(ge=0)


class TrivyTuning(BaseModel):
    """Mirror of the scanner's `TrivyConfig` — disjoint from `GrypeTuning`, so the union below
    is unambiguous and a mismatched shape fails validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scanners: str = Field(max_length=128)
    ignore_unfixed: bool
    severities: str | None = Field(default=None, max_length=128)
    pkg_types: str | None = Field(default=None, max_length=128)
    timeout: str | None = Field(default=None, max_length=64)


class GrypeTuning(BaseModel):
    """Mirror of the scanner's `GrypeConfig`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    only_fixed: bool
    scope: str | None = Field(default=None, max_length=64)
    scan_timeout: int = Field(ge=1)


class IngestScope(BaseModel):
    """Mirror of the D43 `ScanScope` the scanner applied this cycle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    include_namespaces: list[str] = Field(default=[], max_length=1024)
    ignore_namespaces: list[str] = Field(default=[], max_length=1024)
    exclude_images: list[str] = Field(default=[], max_length=1024)
    ignore_kinds: list[str] = Field(default=[], max_length=64)


class IngestEffectiveConfig(BaseModel):
    """What the cycle ran with (D44/FR-25) — display/audit only, never a control surface."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tuning: TrivyTuning | GrypeTuning
    scope: IngestScope


class PushEnvelope(BaseModel):
    """What each push of a scanner has: a scan, or the end of a scan cycle of hosts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cluster_id: ClusterId
    scanner: Literal["trivy", "grype"]  # per-scanner is sacred — no other value exists
    scan_run_id: str = Field(min_length=1, max_length=128)
    scan_order: int = Field(ge=0)
    last_seen_at: AwareDatetime  # the contract: every time carries a zone


class ScanEnvelope(PushEnvelope):
    """What each push of a scan has, of an image or of a host."""

    scanner_version: str | None = Field(default=None, max_length=128)
    scanner_db_version: str | None = Field(default=None, max_length=128)
    scanner_db_built: AwareDatetime | None = None


class IngestEnvelope(ScanEnvelope):
    # v3 + v4 + v5 acceptance (M8d/B-1, #241; issue 1077 D4) — the deliberate departure from the
    # current-envelope-only rule (D25/D35; v3 itself was a flag day, D44): scanner images are
    # operator-swapped (D41), so a new field must not brick un-swapped scanners. v3 findings have
    # no ptype (→ null), v3 and v4 findings no paths (→ null: not reported, issue 1077).
    schema_version: Literal[3, 4, 5]
    image_digest: str = Field(pattern=r"^sha256:[a-fA-F0-9]{6,64}$", max_length=128)
    image_ref: str = Field(max_length=512)
    namespaces: list[str] = Field(max_length=1024)
    replicas: int = Field(ge=0)
    effective_config: IngestEffectiveConfig  # required in v3 (D44) — no silent omission
    counts: IngestCounts
    findings: list[IngestFinding] = Field(max_length=FINDINGS_CAP)

    @model_validator(mode="after")
    def _counts_invariant(self) -> "IngestEnvelope":
        c = self.counts
        buckets = c.crit + c.high + c.med + c.low + c.negligible + c.unknown
        if c.total != buckets or c.total != len(self.findings):
            raise ValueError("counts invariant violated: total != bucket sum != len(findings)")
        return self

    @model_validator(mode="after")
    def _paths_need_schema_5(self) -> "IngestEnvelope":
        # JAVV stores null paths for schema 3 and 4 (not reported), so it cannot keep a few
        if self.schema_version < 5 and any(f.locations for f in self.findings):
            raise ValueError("locations need schema_version 5")
        return self

    @model_validator(mode="after")
    def _tuning_matches_scanner(self) -> "IngestEnvelope":
        # a trivy envelope carrying grype tuning (or vice versa) is a lying client (D44)
        expected = TrivyTuning if self.scanner == "trivy" else GrypeTuning
        if not isinstance(self.effective_config.tuning, expected):
            raise ValueError(f"effective_config.tuning shape does not match scanner {self.scanner}")
        return self


# The name of the node. The shape keeps a separator or a control character out of an `_id`, a log
# line and the text of an error
_HostId = Annotated[str, Field(max_length=MAX_HOST_ID, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
_HostGroup = Annotated[str, Field(min_length=1, max_length=256)]
_SystemName = Annotated[str, Field(max_length=256)]


class HostFinding(_ScannerFinding):
    # A part of the key of the row, so it must not change: the name of the package when the scanner
    # gives no source (`snapshots/host_rows.py`)
    source_package: str = Field(min_length=1, max_length=512)


# The scan of one host by one scanner (issue 1458). It has no counts: JAVV makes one row from the
# packages of a source, so only JAVV can count the rows. A comment, because a docstring goes into
# the published schema
class HostEnvelope(ScanEnvelope):
    schema_version: Literal[1]
    host_id: _HostId
    host_group: _HostGroup | None = None
    os: _SystemName | None = None
    kernel: _SystemName | None = None
    restart_needed: bool | None = None  # null: the scanner cannot tell
    left_out: int = Field(
        default=0, ge=0, le=10_000_000
    )  # the findings of the kernels that do not run
    findings: list[HostFinding] = Field(max_length=FINDINGS_CAP)


HostState = Literal["scanned", "not_scanned", "not_supported"]
PUSH_MISSING = "push_missing"  # the reason that JAVV gives, so a scanner cannot send it


class RunHost(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    host_id: _HostId
    state: HostState
    # a code and not a text: a screen can filter by it and give it words of its own
    reason: str | None = Field(default=None, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    host_group: _HostGroup | None = None
    os: _SystemName | None = None
    kernel: _SystemName | None = None

    @model_validator(mode="after")
    def _reason_goes_with_the_state(self) -> "RunHost":
        if (self.reason is None) != (self.state == "scanned"):
            raise ValueError(
                "a host that is not scanned needs a reason, and a scanned one has none"
            )
        if self.reason == PUSH_MISSING:
            raise ValueError("only JAVV gives the reason push_missing")
        return self


# The end of a scan cycle: each host of the cluster, also the ones that nobody scanned (issue 1458).
# If not, such a host looks like one that does not exist. A comment, as for `HostEnvelope`
class HostRun(PushEnvelope):
    schema_version: Literal[1]
    # an empty list tells that the cluster has no host. It can only come from an error
    hosts: list[RunHost] = Field(min_length=1, max_length=HOSTS_CAP)

    @model_validator(mode="after")
    def _each_host_one_time(self) -> "HostRun":
        if len({host.host_id for host in self.hosts}) != len(self.hosts):
            raise ValueError("a host is in the list two times")
        return self
