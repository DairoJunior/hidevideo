"""Private S3-compatible object storage backed by streaming file transfers."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from backend.config import R2Settings, get_r2_settings


@dataclass(frozen=True)
class ObjectMetadata:
    key: str
    size: int
    etag: str


def _validate_key(key: str) -> str:
    if not key or key.startswith("/") or "//" in key:
        raise ValueError("Object key must be a non-empty relative path")
    parts = PurePosixPath(key).parts
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Object key contains an unsafe path segment")
    return key


def _is_not_found(error: Exception) -> bool:
    response = getattr(error, "response", {})
    code = str(response.get("Error", {}).get("Code", ""))
    return code in {"404", "NoSuchKey", "NotFound"}


class ObjectStore:
    def __init__(self, client: Any, bucket: str):
        if not bucket.strip():
            raise ValueError("R2 bucket cannot be empty")
        self._client = client
        self._bucket = bucket

    @classmethod
    def from_environment(cls) -> "ObjectStore":
        settings = get_r2_settings()
        return cls(client=_build_client(settings), bucket=settings.bucket)

    def put_file(self, key: str, path: Path) -> ObjectMetadata:
        safe_key = _validate_key(key)
        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(source)
        self._client.upload_file(str(source), self._bucket, safe_key)
        metadata = self.head(safe_key)
        if metadata is None:
            raise RuntimeError("R2 upload completed but object metadata is unavailable")
        return metadata

    def download_file(self, key: str, destination: Path) -> ObjectMetadata:
        safe_key = _validate_key(key)
        metadata = self.head(safe_key)
        if metadata is None:
            raise FileNotFoundError(safe_key)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._client.download_file(self._bucket, safe_key, str(target))
        return metadata

    def delete(self, key: str) -> bool:
        safe_key = _validate_key(key)
        if self.head(safe_key) is None:
            return False
        self._client.delete_object(Bucket=self._bucket, Key=safe_key)
        return True

    def head(self, key: str) -> Optional[ObjectMetadata]:
        safe_key = _validate_key(key)
        try:
            response = self._client.head_object(Bucket=self._bucket, Key=safe_key)
        except Exception as error:
            if _is_not_found(error):
                return None
            raise
        return ObjectMetadata(
            key=safe_key,
            size=int(response["ContentLength"]),
            etag=str(response.get("ETag", "")).strip('"'),
        )


def _build_client(settings: R2Settings) -> Any:
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=settings.endpoint_url,
        aws_access_key_id=settings.access_key_id,
        aws_secret_access_key=settings.secret_access_key,
        region_name=settings.region,
    )
