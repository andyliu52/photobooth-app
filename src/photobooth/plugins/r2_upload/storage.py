import logging

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .photo import Photo
from .settings import R2Settings

CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20

# On debug level these log the signed requests including the key id, and the app logs on debug level by default.
for _name in ("boto3", "botocore", "s3transfer"):
    logging.getLogger(_name).setLevel(logging.WARNING)
# The address contains the account id. Used by other parts of the app also, so only drop these messages.
logging.getLogger("urllib3.connectionpool").addFilter(lambda record: "r2.cloudflarestorage.com" not in record.getMessage())


def describe_error(exc: Exception) -> str:
    """Error for logs and the admin page. The messages of botocore can contain the address of the account, so they are not used."""
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {}).get("Code", "unknown")
        return f"R2 answered with error {error}"
    return type(exc).__name__


class R2Storage:
    """The only access to the bucket. It cannot list, overwrite or delete anything."""

    def __init__(self, settings: R2Settings):
        self._bucket = settings.bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.endpoint,
            region_name="auto",
            aws_access_key_id=settings.access_key_id,
            aws_secret_access_key=settings.secret_access_key,
            config=Config(
                connect_timeout=CONNECT_TIMEOUT,
                read_timeout=READ_TIMEOUT,
                retries={"total_max_attempts": 1},  # the uploader tries again itself
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def get_size(self, object_name: str) -> int | None:
        """Size of the object, None if it does not exist."""
        try:
            return self._client.head_object(Bucket=self._bucket, Key=object_name)["ContentLength"]
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return None
            raise

    def upload(self, object_name: str, photo: Photo) -> None:
        """Never replaces an existing object, R2 answers with an error then."""
        self._client.put_object(Bucket=self._bucket, Key=object_name, Body=photo.data, ContentType=photo.content_type, IfNoneMatch="*")
