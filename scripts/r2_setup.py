"""One-time Cloudflare R2 bucket setup: 10-day auto-delete lifecycle rule, abort of stale multipart uploads, and CORS.

Usage (from backend/ with the venv active and the R2_* variables set, e.g. via backend/.env):
    python ../scripts/r2_setup.py --origin https://<your-workspace>--converter.modal.run
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import boto3  # noqa: E402
from botocore.config import Config  # noqa: E402

from app.config import Settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", action="append", default=[], help="Allowed browser origin (repeatable)")
    parser.add_argument("--days", type=int, default=None, help="Retention in days (default: RETENTION_DAYS or 10)")
    args = parser.parse_args()

    settings = Settings.from_env()
    days = args.days or settings.retention_days
    client = boto3.client(
        "s3",
        endpoint_url=settings.r2_endpoint_url,
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )

    client.put_bucket_lifecycle_configuration(
        Bucket=settings.r2_bucket,
        LifecycleConfiguration={
            "Rules": [
                *[
                    {
                        "ID": f"expire-{prefix.rstrip('/')}-after-{days}-days",
                        "Status": "Enabled",
                        "Filter": {"Prefix": prefix},
                        "Expiration": {"Days": days},
                    }
                    for prefix in ("uploads/", "outputs/", "jobs/")
                ],
                {
                    "ID": "abort-incomplete-multipart",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1},
                },
            ]
        },
    )
    print(f"Lifecycle: objects expire after {days} days.")

    if args.origin:
        client.put_bucket_cors(
            Bucket=settings.r2_bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": args.origin,
                        "AllowedMethods": ["GET", "PUT", "HEAD"],
                        "AllowedHeaders": ["*"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 3600,
                    }
                ]
            },
        )
        print(f"CORS: allowed origins {args.origin}")


if __name__ == "__main__":
    main()
