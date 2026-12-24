from botocore.exceptions import ClientError

from linkStorage import _settings


def upload_report(object_key: str, data: bytes, content_type: str) -> None:
    client, bucket = _settings()
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in {"404", "NoSuchBucket", "NotFound"}:
            raise
        client.create_bucket(Bucket=bucket)
    client.put_object(Bucket=bucket, Key=object_key, Body=data, ContentType=content_type)


def presign_report(object_key: str, expires_in: int = 7 * 24 * 60 * 60) -> str:
    client, bucket = _settings()
    return client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": bucket,
            "Key": object_key,
            "ResponseContentDisposition": f'attachment; filename="{object_key.rsplit("/", 1)[-1]}"',
        },
        ExpiresIn=expires_in,
    )
