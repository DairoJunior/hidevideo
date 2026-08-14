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

    def create_multipart(self, key: str, content_type: str) -> str:
        safe_key = _validate_key(key)
        response = self._client.create_multipart_upload(
            Bucket=self._bucket,
            Key=safe_key,
            ContentType=content_type or "application/octet-stream",
        )
        upload_id = str(response.get("UploadId", "")).strip()
        if not upload_id:
            raise RuntimeError("R2 did not return a multipart upload id")
        return upload_id

    def presign_upload_part(
        self,
        key: str,
        upload_id: str,
        part_number: int,
        expires_sec: int,
    ) -> str:
        safe_key = _validate_key(key)
        if not 1 <= int(part_number) <= 10000:
            raise ValueError("Multipart part number must be between 1 and 10000")
        if not 1 <= int(expires_sec) <= 604800:
            raise ValueError("Presigned URL lifetime must be between 1 and 604800 seconds")
        return self._client.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self._bucket,
                "Key": safe_key,
                "UploadId": upload_id,
                "PartNumber": int(part_number),
            },
            ExpiresIn=int(expires_sec),
        )

    def complete_multipart(self, key: str, upload_id: str, parts: list[dict]) -> ObjectMetadata:
        safe_key = _validate_key(key)
        normalized = []
        seen = set()
        for part in parts:
            number = int(part["part_number"])
            if not 1 <= number <= 10000:
                raise ValueError("Multipart part number must be between 1 and 10000")
            if number in seen:
                raise ValueError("Multipart completion contains a duplicate part number")
            etag = str(part["etag"]).strip().strip('"')
            if not etag:
                raise ValueError("Multipart ETag cannot be empty")
            seen.add(number)
            normalized.append({"PartNumber": number, "ETag": etag})
        if not normalized:
            raise ValueError("Multipart completion requires at least one part")
        normalized.sort(key=lambda item: item["PartNumber"])
        self._client.complete_multipart_upload(
            Bucket=self._bucket,
            Key=safe_key,
            UploadId=upload_id,
            MultipartUpload={"Parts": normalized},
        )
        metadata = self.head(safe_key)
        if metadata is None:
            raise RuntimeError("R2 multipart completed but object metadata is unavailable")
        return metadata

    def abort_multipart(self, key: str, upload_id: str) -> None:
        safe_key = _validate_key(key)
        self._client.abort_multipart_upload(
            Bucket=self._bucket,
            Key=safe_key,
            UploadId=upload_id,
        )

    def list_uploaded_parts(self, key: str, upload_id: str) -> list[dict]:
        safe_key = _validate_key(key)
        marker = None
        parts = []
        while True:
            params = {"Bucket": self._bucket, "Key": safe_key, "UploadId": upload_id}
            if marker is not None:
                params["PartNumberMarker"] = marker
            response = self._client.list_parts(**params)
            for part in response.get("Parts", []):
                parts.append({
                    "part_number": int(part["PartNumber"]),
                    "etag": str(part.get("ETag", "")).strip('"'),
                    "size": int(part.get("Size", 0)),
                })
            if not response.get("IsTruncated"):
                break
            marker = response.get("NextPartNumberMarker")
            if marker is None:
                raise RuntimeError("R2 multipart listing was truncated without a continuation marker")
        return sorted(parts, key=lambda item: item["part_number"])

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
