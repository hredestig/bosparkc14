"""Check the prefect-bookings IAM user can do what the flows need, and no more.

Reads AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY from the environment.
S3_BUCKET (default bosparkc14-bookings) and AWS_REGION (default eu-central-1)
can be overridden. Usage:

    uv run --with boto3 python automation/scripts/s3_smoke_test.py

Leaves bookings/_smoke-test.json in the bucket (the user may not delete);
the booking store ignores keys that don't start with BK-.
"""

import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

BUCKET = os.environ.get("S3_BUCKET", "bosparkc14-bookings")
REGION = os.environ.get("AWS_REGION", "eu-central-1")
KEY = "bookings/_smoke-test.json"


def error_code(exc: ClientError) -> str:
    return exc.response["Error"]["Code"]


def main() -> int:
    s3 = boto3.client("s3", region_name=REGION)
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"{'OK  ' if ok else 'FAIL'} {name}{f' ({detail})' if detail else ''}")
        failures += not ok

    # Write and read back.
    put = s3.put_object(Bucket=BUCKET, Key=KEY, Body=json.dumps({"n": 1}).encode(),
                        ContentType="application/json")
    etag = put["ETag"]
    body = json.loads(s3.get_object(Bucket=BUCKET, Key=KEY)["Body"].read())
    check("write + read in bookings/", body == {"n": 1})

    # List the prefix.
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="bookings/").get("Contents", [])]
    check("list bookings/", KEY in keys)

    # Conditional update with the current ETag succeeds...
    s3.put_object(Bucket=BUCKET, Key=KEY, Body=json.dumps({"n": 2}).encode(), IfMatch=etag)
    check("conditional write with current ETag", True)

    # ...and with the stale ETag is rejected (this is what prevents lost updates).
    try:
        s3.put_object(Bucket=BUCKET, Key=KEY, Body=json.dumps({"n": 3}).encode(), IfMatch=etag)
        check("conditional write with stale ETag is rejected", False, "write went through")
    except ClientError as exc:
        check("conditional write with stale ETag is rejected", error_code(exc) == "PreconditionFailed",
              error_code(exc))

    # Outside bookings/ must be denied.
    try:
        s3.put_object(Bucket=BUCKET, Key="outside-prefix.txt", Body=b"x")
        check("write outside bookings/ is denied", False, "write went through")
    except ClientError as exc:
        check("write outside bookings/ is denied", error_code(exc) == "AccessDenied", error_code(exc))

    # Other buckets must not be listable.
    try:
        s3.list_buckets()
        check("listing all buckets is denied", False, "listing went through")
    except ClientError as exc:
        check("listing all buckets is denied", error_code(exc) == "AccessDenied", error_code(exc))

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
