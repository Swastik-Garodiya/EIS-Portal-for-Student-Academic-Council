"""Supabase Storage operations for portal-owned resource versions."""

import hashlib
import re
from urllib.parse import quote, urlsplit

import httpx

from council_portal.db import transaction


def namespace(config):
    url = urlsplit(config.database_url)
    identity = (
        (url.hostname or "").replace("-pooler.", ".") + url.path
        if config.is_postgres
        else str(config.db_path.resolve())
    )
    return "council-resources/" + hashlib.sha256(identity.encode()).hexdigest()[:20]


def safe_segment(value):
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(value)).strip("._")[:160] or "resource"


def storage_lock(conn):
    # Also taken by reconciliation, so it cannot observe an uncommitted upload.
    if conn.dialect == "postgres":
        conn.execute("SELECT pg_advisory_xact_lock(19484217)")


def _request(config, method, route, **kwargs):
    if not (config.supabase_url.startswith("https://") and config.supabase_key and config.supabase_bucket):
        raise ValueError("Resource storage is not configured.")
    headers = {"apikey": config.supabase_key, **kwargs.pop("headers", {})}
    if config.supabase_key.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + config.supabase_key
    try:
        return httpx.request(
            method,
            config.supabase_url.rstrip("/") + "/storage/v1/" + route,
            headers=headers,
            timeout=30,
            **kwargs,
        )
    except httpx.RequestError as exc:
        raise ValueError("Resource storage is unavailable. Retry the operation.") from exc


def checked(response):
    if not response.is_success:
        raise ValueError(f"Resource storage request failed (HTTP {response.status_code}).")
    return response


def ensure_public_bucket(config, *, create=False):
    route = "bucket/" + quote(config.supabase_bucket, safe="")
    response = _request(config, "GET", route)
    if (
        create
        and response.status_code in (400, 404)
        and (response.status_code == 404 or str(response.json().get("statusCode")) == "404")
    ):
        created = _request(
            config,
            "POST",
            "bucket",
            json={"id": config.supabase_bucket, "name": config.supabase_bucket, "public": True},
        )
        if created.status_code != 409:
            checked(created)
        response = _request(config, "GET", route)
    if checked(response).json().get("public") is not True:
        raise ValueError("Council resources require a public Supabase bucket.")


def reference(config, path):
    return f"supabase://{config.supabase_bucket}/{path}"


def object_path(config, ref):
    prefix = reference(config, namespace(config) + "/")
    if not ref.startswith(prefix) or any(part in ("", ".", "..") for part in ref[len(prefix) :].split("/")):
        raise ValueError("Resource path does not belong to this portal database.")
    return ref[len(reference(config, "")) :]


def upload(config, ref, content, mime_type):
    path = object_path(config, ref)
    ensure_public_bucket(config)
    checked(
        _request(
            config,
            "POST",
            "object/" + quote(config.supabase_bucket + "/" + path),
            headers={"Content-Type": mime_type},
            content=content,
        )
    )


def download(config, ref):
    path = object_path(config, ref)
    ensure_public_bucket(config)
    return checked(
        _request(config, "GET", "object/authenticated/" + quote(config.supabase_bucket + "/" + path))
    ).content


def delete_supabase_storage_objects(config, refs):
    paths = [object_path(config, ref) for ref in refs]
    for i in range(0, len(paths), 100):
        checked(
            _request(
                config,
                "DELETE",
                "object/" + quote(config.supabase_bucket, safe=""),
                json={"prefixes": paths[i : i + 100]},
            )
        )


def list_objects(config):
    pending = [namespace(config)]
    while pending:
        prefix = pending.pop()
        offset = 0
        while True:
            entries = checked(
                _request(
                    config,
                    "POST",
                    "object/list/" + quote(config.supabase_bucket, safe=""),
                    json={
                        "prefix": prefix,
                        "offset": offset,
                        "limit": 100,
                        "sortBy": {"column": "name", "order": "asc"},
                    },
                )
            ).json()
            for entry in entries:
                path = prefix + "/" + entry["name"]
                if entry.get("id") is None:
                    pending.append(path)
                else:
                    yield reference(config, path)
            if len(entries) < 100:
                break
            offset += len(entries)


def cleanup_storage(conn, config):
    with transaction(conn):
        storage_lock(conn)
        ensure_public_bucket(config)
        refs = {
            r["stored_file_path"]
            for r in conn.execute(
                "SELECT stored_file_path FROM resource_item_versions WHERE stored_file_path <> ''"
            ).fetchall()
        }
        objects = set(list_objects(config))
        orphans = sorted(objects - refs)
        delete_supabase_storage_objects(config, orphans)
        return len(orphans)


def public_url(config, ref):
    return (
        config.supabase_url.rstrip("/")
        + "/storage/v1/object/public/"
        + quote(config.supabase_bucket + "/" + object_path(config, ref))
    )


def queue_deletions(conn, refs):
    for ref in refs:
        conn.execute("INSERT INTO pending_storage_deletions VALUES (?) ON CONFLICT DO NOTHING", (ref,))


def flush_deletions(conn, config):
    """Remove committed tombstones. A failed HTTP request leaves the work retryable."""
    with transaction(conn):
        storage_lock(conn)
        refs = [
            r["object_ref"]
            for r in conn.execute(
                "SELECT object_ref FROM pending_storage_deletions ORDER BY object_ref"
            ).fetchall()
        ]
        delete_supabase_storage_objects(config, refs)
        for ref in refs:
            conn.execute("DELETE FROM pending_storage_deletions WHERE object_ref=?", (ref,))


def backfill_public_urls(conn, config):
    if not config.supabase_bucket or not config.supabase_url:
        return
    with transaction(conn):
        storage_lock(conn)
        rows = conn.execute(
            "SELECT version_id,stored_file_path FROM resource_item_versions WHERE external_url='' AND stored_file_path<>''"
        ).fetchall()
        for row in rows:
            if row["stored_file_path"].startswith(reference(config, namespace(config) + "/")):
                conn.execute(
                    "UPDATE resource_item_versions SET external_url=? WHERE version_id=?",
                    (public_url(config, row["stored_file_path"]), row["version_id"]),
                )
