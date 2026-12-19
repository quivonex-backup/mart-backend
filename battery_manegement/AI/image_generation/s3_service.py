import mimetypes
import uuid
from urllib.parse import quote

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings


class S3StorageError(Exception):
    pass


def _client():
    bucket = getattr(settings, "AWS_STORAGE_BUCKET_NAME", None)
    if not bucket:
        raise S3StorageError("AWS_STORAGE_BUCKET_NAME is not configured.")

    return boto3.client(
        "s3",
        aws_access_key_id=getattr(settings, "AWS_ACCESS_KEY_ID", None),
        aws_secret_access_key=getattr(settings, "AWS_SECRET_ACCESS_KEY", None),
        region_name=getattr(settings, "AWS_S3_REGION_NAME", None),
    )


def _bucket():
    return settings.AWS_STORAGE_BUCKET_NAME


def upload_bytes(file_bytes, key, content_type="image/png"):
    try:
        _client().put_object(
            Bucket=_bucket(),
            Key=key,
            Body=file_bytes,
            ContentType=content_type,
        )
        return key
    except (BotoCoreError, ClientError) as exc:
        raise S3StorageError("Unable to upload image to S3.") from exc


def upload_input_file(file_bytes, user_id, content_type, extension):
    extension = (extension or "jpg").lower().lstrip(".")
    key = (
        f"ai/image_generation/users/{user_id}/inputs/"
        f"{uuid.uuid4().hex}.{extension}"
    )
    return upload_bytes(file_bytes, key, content_type or "image/jpeg")


def build_image_key(user_id, generation_id, extension="png"):
    extension = (extension or "png").lower().lstrip(".")
    return (
        f"ai/image_generation/users/{user_id}/generations/"
        f"{generation_id}/{uuid.uuid4().hex}.{extension}"
    )


def get_object_bytes(key):
    try:
        response = _client().get_object(Bucket=_bucket(), Key=key)
        return response["Body"].read()
    except (BotoCoreError, ClientError, KeyError) as exc:
        raise S3StorageError("Unable to retrieve image from S3.") from exc


def delete_object(key):
    if not key:
        return
    try:
        _client().delete_object(Bucket=_bucket(), Key=key)
    except (BotoCoreError, ClientError) as exc:
        raise S3StorageError("Unable to delete image from S3.") from exc


def get_public_image_url(key):
    bucket = settings.AWS_STORAGE_BUCKET_NAME
    region = settings.AWS_S3_REGION_NAME
    return f"https://{bucket}.s3.{region}.amazonaws.com/{quote(key, safe='/')}"


def get_image_url(key, expires_in=3600):
    if not getattr(settings, "AI_IMAGE_USE_PRESIGNED_URLS", False):
        return get_public_image_url(key)

    try:
        return _client().generate_presigned_url(
            "get_object",
            Params={"Bucket": _bucket(), "Key": key},
            ExpiresIn=expires_in,
        )
    except (BotoCoreError, ClientError) as exc:
        raise S3StorageError("Unable to generate image URL.") from exc


def extension_from_mime_type(mime_type):
    return (mimetypes.guess_extension(mime_type or "image/png") or ".png").lstrip(".")
