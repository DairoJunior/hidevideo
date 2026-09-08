#!/usr/bin/env python3
"""Emit signing vectors from botocore, the reference SigV4 implementation.

The Go signer in this package is written against the specification rather than
taken from the AWS SDK, so something has to hold it to the same output. These
vectors are that something: botocore signs, Go must reproduce it byte for byte,
and a divergence shows up here rather than as SignatureDoesNotMatch against a
live bucket.

boto3 is a dependency of the Python app, not of the Go toolchain, so this is
run where that app's dependencies are installed and its output is committed —
the same arrangement as go/internal/authcrypto/testdata.

Regenerate with:

    docker run --rm -v "$PWD:/src" -w /src hidevideo-local-local-web \
        python go/internal/objectstore/testdata/generate.py \
        > go/internal/objectstore/testdata/vectors.json

The credentials are AWS's own documentation examples and address nothing.
Presigned URLs embed the moment they were signed; the Go test reads that back
out of each URL and signs at the same instant, so re-running produces different
(equally valid) vectors. Review by running the Go tests, not by diffing.
"""

from __future__ import annotations

import json
import sys

import boto3
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials

ACCESS_KEY = "AKIAIOSFODNN7EXAMPLE"
SECRET_KEY = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
ENDPOINT = "http://local-object-store:9000"
BUCKET = "hidevideo-local"
REGION = "auto"

# Keys chosen for the encodings that actually break a signer: a space, a plus
# and an ampersand (which a query-string escaper would mangle), the characters
# SigV4 calls unreserved but Go's escaper does not, a literal percent, and
# non-ASCII.
KEYS = [
    "uploads/83da1ef5/source.mp4",
    "uploads/83da1ef5/my video (final).mp4",
    "uploads/83da1ef5/a+b=c&d.png",
    "results/owner/job/attempt-1/output~v2.-_.mp4",
    "uploads/83da1ef5/vídeo-çãõ.mp4",
    "uploads/83da1ef5/100%.mp4",
]


def _client():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        region_name=REGION,
        config=Config(signature_version="s3v4"),
    )


def _header_signed(method: str, url: str, body: bytes, content_type: str) -> dict:
    headers = {"Content-Type": content_type} if content_type else {}
    request = AWSRequest(method=method, url=url, data=body, headers=headers)
    # S3SigV4Auth, not the generic SigV4Auth: the S3 variant is what boto3's s3
    # client uses, and it is the one that adds x-amz-content-sha256 to the
    # signed header set. Signing with the generic class would pin the Go signer
    # to a canonical request S3 never sees.
    S3SigV4Auth(Credentials(ACCESS_KEY, SECRET_KEY), "s3", REGION).add_auth(request)
    return {
        "method": method,
        "url": url,
        "body": body.decode(),
        "content_type": content_type,
        "authorization": request.headers["Authorization"],
        "amz_date": request.headers["X-Amz-Date"],
        "content_sha256": request.headers.get("X-Amz-Content-SHA256", ""),
    }


def main() -> int:
    client = _client()

    presign = []
    for key in KEYS:
        presign.append({
            "operation": "upload_part",
            "key": key,
            "upload_id": "upload-id-abc123",
            "part_number": 3,
            "expires": 900,
            "url": client.generate_presigned_url(
                "upload_part",
                Params={"Bucket": BUCKET, "Key": key,
                        "UploadId": "upload-id-abc123", "PartNumber": 3},
                ExpiresIn=900,
            ),
        })
        presign.append({
            "operation": "get_object",
            "key": key,
            "expires": 3600,
            "url": client.generate_presigned_url(
                "get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=3600
            ),
        })

    base = f"{ENDPOINT}/{BUCKET}"
    complete_body = (
        "<CompleteMultipartUpload><Part><PartNumber>1</PartNumber>"
        "<ETag>d41d8cd98f00b204e9800998ecf8427e</ETag></Part>"
        "</CompleteMultipartUpload>"
    )
    signed = [
        # A body that is hashed, a query the canonical request has to order,
        # and a path with characters that must survive escaping.
        _header_signed("POST", f"{base}/uploads/83da1ef5/source.mp4?uploadId=abc123",
                       complete_body.encode(), "application/xml"),
        _header_signed("POST", f"{base}/uploads/83da1ef5/my%20video%20%28final%29.mp4?uploads=",
                       b"", "video/mp4"),
        _header_signed("GET", f"{base}/uploads/83da1ef5/source.mp4"
                              f"?part-number-marker=2&uploadId=abc123", b"", ""),
        _header_signed("DELETE", f"{base}/uploads/83da1ef5/source.mp4?uploadId=abc123", b"", ""),
        _header_signed("HEAD", f"{base}/results/owner/job/attempt-1/output~v2.-_.mp4", b"", ""),
    ]

    json.dump(
        {
            "_comment": (
                "Signing vectors emitted by go/internal/objectstore/testdata/generate.py "
                "from botocore. Test data only; the credentials are AWS's documentation "
                "examples."
            ),
            "access_key_id": ACCESS_KEY,
            "secret_access_key": SECRET_KEY,
            "endpoint": ENDPOINT,
            "bucket": BUCKET,
            "region": REGION,
            "presign": presign,
            "header_signed": signed,
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
