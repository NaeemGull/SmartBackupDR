import boto3
from pathlib import Path
from botocore.exceptions import BotoCoreError, ClientError


def get_s3_client(endpoint, access_key, secret_key):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",
    )


def ensure_bucket(s3_client, bucket):
    try:
        s3_client.head_bucket(Bucket=bucket)
    except ClientError:
        s3_client.create_bucket(Bucket=bucket)


def upload_backup(s3_client, bucket, local_file: Path, prefix="backups/"):
    key = f"{prefix}{local_file.name}"
    try:
        s3_client.upload_file(str(local_file), bucket, key)
    except (BotoCoreError, ClientError) as error:
        raise RuntimeError(f"S3 upload failed: {error}") from error
    return key


def download_backup(s3_client, bucket, key, destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        s3_client.download_file(bucket, key, str(destination))
    except (BotoCoreError, ClientError) as error:
        raise RuntimeError(f"S3 download failed: {error}") from error
    return destination

def get_bucket_stats(s3_client, bucket, prefix="backups/"):
    """Return (file_count, total_size_bytes) for objects under prefix."""
    total_size = 0
    count = 0
    try:
        paginator = s3_client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                count += 1
                total_size += obj.get("Size", 0)
    except (BotoCoreError, ClientError):
        return 0, 0
    return count, total_size

