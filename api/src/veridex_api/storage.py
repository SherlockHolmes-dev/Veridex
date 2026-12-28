"""Private object storage backend (local filesystem or Supabase Storage)."""

from __future__ import annotations

import os
import re
from pathlib import Path

import httpx

from veridex_api.config import Settings

_SAFE_SEGMENT = re.compile(r"^[a-zA-Z0-9._-]+$")


def _safe_relpath(owner_id: str, run_id: str, filename: str) -> str:
    clean_name = os.path.basename(filename).replace(" ", "_")
    clean_name = re.sub(r"[^a-zA-Z0-9._-]", "_", clean_name)[:120] or "upload.bin"
    if not _SAFE_SEGMENT.match(owner_id) or not _SAFE_SEGMENT.match(run_id):
        raise ValueError("Invalid storage path segment.")
    return f"{owner_id}/{run_id}/{clean_name}"


class StorageClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.backend = settings.veridex_storage_backend.lower()
        self.root = Path(settings.veridex_local_storage_dir).resolve()

    def put_bytes(self, owner_id: str, run_id: str, filename: str, data: bytes) -> str:
        rel = _safe_relpath(owner_id, run_id, filename)
        if self.backend == "supabase":
            if not self.settings.supabase_url or not self.settings.supabase_service_role_key:
                raise RuntimeError("Supabase storage credentials are not configured.")
            url = (
                f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/"
                f"{self.settings.supabase_storage_bucket}/{rel}"
            )
            resp = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
                    "apikey": self.settings.supabase_service_role_key,
                    "Content-Type": "application/octet-stream",
                    "x-upsert": "true",
                },
                content=data,
                timeout=20.0,
            )
            if resp.status_code not in (200, 201):
                raise RuntimeError(f"Supabase storage upload failed: HTTP {resp.status_code}")
            return rel

        target = (self.root / rel).resolve()
        if self.root not in target.parents:
            raise ValueError("Storage path traversal blocked.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return rel

    def get_bytes(self, storage_path: str) -> bytes:
        if self.backend == "supabase":
            url = (
                f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/"
                f"{self.settings.supabase_storage_bucket}/{storage_path}"
            )
            resp = httpx.get(
                url,
                headers={
                    "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
                    "apikey": self.settings.supabase_service_role_key,
                },
                timeout=20.0,
            )
            if resp.status_code != 200:
                raise FileNotFoundError("Stored upload file not found.")
            return resp.content

        target = (self.root / storage_path).resolve()
        if self.root not in target.parents or not target.is_file():
            raise FileNotFoundError("Stored upload file not found.")
        return target.read_bytes()

    def delete_object(self, storage_path: str | None) -> None:
        if not storage_path:
            return
        if self.backend == "supabase":
            if not self.settings.supabase_url or not self.settings.supabase_service_role_key:
                return
            url = (
                f"{self.settings.supabase_url.rstrip('/')}/storage/v1/object/"
                f"{self.settings.supabase_storage_bucket}/{storage_path}"
            )
            try:
                httpx.delete(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
                        "apikey": self.settings.supabase_service_role_key,
                    },
                    timeout=10.0,
                )
            except httpx.HTTPError:
                pass
            return

        target = (self.root / storage_path).resolve()
        if self.root in target.parents and target.is_file():
            try:
                target.unlink()
            except OSError:
                pass
