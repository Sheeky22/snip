import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import HTTPException


def _settings():
    bucket = os.environ.get("MINIO_BUCKET", "snip-qr-codes")
    endpoint = os.environ.get("MINIO_ENDPOINT", "http://localhost:9000")
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=os.environ.get("MINIO_ACCESS_KEY", "minioadmin"),
        aws_secret_access_key=os.environ.get("MINIO_SECRET_KEY", "minioadmin123"),
        region_name=os.environ.get("MINIO_REGION", "us-east-1"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    return client, bucket


def upload_qr(object_key: str, image_bytes: bytes) -> None:
    client, bucket = _settings()
    try:
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code not in {"404", "NoSuchBucket", "NotFound"}:
                raise
            client.create_bucket(Bucket=bucket)
        client.put_object(Bucket=bucket, Key=object_key, Body=image_bytes, ContentType="image/png")
    except Exception as exc:
        raise HTTPException(502, "Could not store the QR code in object storage.") from exc


def presign_qr(object_key: str, download: bool = False) -> str:
    client, bucket = _settings()
    params = {"Bucket": bucket, "Key": object_key, "ResponseContentType": "image/png"}
    if download:
        params["ResponseContentDisposition"] = f'attachment; filename="{object_key.rsplit("/", 1)[-1]}"'
    try:
        return client.generate_presigned_url("get_object", Params=params, ExpiresIn=300)
    except Exception as exc:
        raise HTTPException(502, "Could not create a temporary QR code URL.") from exc


def delete_qr(object_key: str) -> None:
    client, bucket = _settings()
    client.delete_object(Bucket=bucket, Key=object_key)
