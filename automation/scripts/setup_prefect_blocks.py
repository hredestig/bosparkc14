"""Store the automation's credentials as blocks in the active Prefect Cloud workspace.

Reads values from the environment (e.g. via direnv and .envrc) and creates or
overwrites these blocks:

    secret/smtp-credentials      {"server", "port", "user", "token"}  from SMTP_*
    secret/anthropic-api-key     from ANTHROPIC_API_KEY
    aws-credentials/bookings-s3  from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY

A block whose environment variables are missing is skipped. Usage:

    uv run --no-project --with prefect --with prefect-aws \
        python automation/scripts/setup_prefect_blocks.py
"""

import os

from prefect.blocks.system import Secret
from prefect_aws import AwsCredentials

AWS_REGION = "eu-central-1"


def have(*names: str) -> bool:
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"  skipped, missing: {', '.join(missing)}")
    return not missing


def main() -> None:
    print("secret/smtp-credentials")
    if have("SMTP_SERVER", "SMTP_PORT", "SMTP_USER", "SMTP_TOKEN"):
        Secret(value={
            "server": os.environ["SMTP_SERVER"],
            "port": int(os.environ["SMTP_PORT"]),
            "user": os.environ["SMTP_USER"],
            "token": os.environ["SMTP_TOKEN"],
        }).save("smtp-credentials", overwrite=True)
        print("  saved")

    print("secret/anthropic-api-key")
    if have("ANTHROPIC_API_KEY"):
        Secret(value=os.environ["ANTHROPIC_API_KEY"]).save("anthropic-api-key", overwrite=True)
        print("  saved")

    print("aws-credentials/bookings-s3")
    if have("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        AwsCredentials(
            aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
            region_name=AWS_REGION,
        ).save("bookings-s3", overwrite=True)
        print("  saved")


if __name__ == "__main__":
    main()
