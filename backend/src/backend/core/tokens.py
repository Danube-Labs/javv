"""Mint an ingest token (admin CLI, M1-minimal — the API/RBAC path is M5a).

    uv run python -m backend.core.tokens --cluster <cluster_id> --scanner trivy

Prints the RAW token exactly once; only its peppered SHA-256 lands in `system-tokens` (D38/M14).
"""

import argparse
import asyncio
from datetime import UTC, datetime
from typing import Any, get_args

from backend.core.opensearch_client import build_client
from backend.core.security import PUSH_IMAGES, TokenScope, hash_token, mint_token
from backend.core.settings import get_settings


def token_doc(
    raw: str,
    *,
    cluster_id: str,
    scanner: str,
    scope: str,
    created_by: str,
    expiry: str | None = None,
) -> dict[str, Any]:
    """The `system-tokens` document of a new scanner token, for the command and for the API."""
    return {
        "token_hash": hash_token(raw, pepper=get_settings().secret_key),
        "cluster_id": cluster_id,
        "scanner": scanner,
        "scope": scope,
        "created_by": created_by,
        "created_at": datetime.now(UTC).isoformat(),
        "expiry": expiry,
        "disabled": False,
    }


async def mint(cluster_id: str, scanner: str, scope: str = PUSH_IMAGES) -> str:
    token = mint_token()
    doc = token_doc(token, cluster_id=cluster_id, scanner=scanner, scope=scope, created_by="cli")
    client = build_client(get_settings())
    try:
        await client.index(index="system-tokens", body=doc, params={"refresh": "true"})
    finally:
        await client.close()
    return token


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Mint a JAVV ingest token")
    ap.add_argument("--cluster", required=True)
    ap.add_argument("--scanner", required=True, choices=["trivy", "grype"])
    ap.add_argument(
        "--scope",
        choices=get_args(TokenScope),
        default=PUSH_IMAGES,
        help="what the token can push: images (the default), hosts, or the two of them",
    )
    args = ap.parse_args()
    from backend.core.identifiers import validate_cluster_id  # shared shape (task E / audit M2)

    validate_cluster_id(args.cluster)
    raw = asyncio.run(mint(args.cluster, args.scanner, args.scope))
    print(raw)  # shown once — store it in the scanner's Secret; it is not recoverable
