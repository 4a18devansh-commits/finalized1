import os
import uuid
from pathlib import Path


class StorageBackend:
    def __init__(self, local_dir: str = "data/screenshots"):
        self.local_dir = Path(local_dir)
        self.local_dir.mkdir(parents=True, exist_ok=True)

        self.bucket = os.environ.get("S3_BUCKET", "").strip()
        self.endpoint = os.environ.get("S3_ENDPOINT_URL", "").strip()
        self.region = os.environ.get("S3_REGION", "auto").strip()
        self.access_key = os.environ.get("S3_ACCESS_KEY_ID", "").strip()
        self.secret_key = os.environ.get("S3_SECRET_ACCESS_KEY", "").strip()
        self._s3 = None

        if self.bucket and self.access_key and self.secret_key:
            import boto3
            kwargs = {
                "service_name": "s3",
                "region_name": self.region,
                "aws_access_key_id": self.access_key,
                "aws_secret_access_key": self.secret_key,
            }
            if self.endpoint:
                kwargs["endpoint_url"] = self.endpoint
            self._s3 = boto3.client(**kwargs)

    def save_bytes(self, data: bytes, ext: str, prefix: str = "shots") -> str:
        key = f"{prefix}/{uuid.uuid4().hex}.{ext.lstrip('.')}"
        if self._s3:
            content_type = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "webp": "image/webp",
            }.get(ext.lower(), "application/octet-stream")
            self._s3.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
            return key

        target = self.local_dir / Path(key).name
        target.write_bytes(data)
        return target.name

    def signed_url(self, key: str, expires_in: int = 300) -> str | None:
        if not self._s3:
            return None
        return self._s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def read_local(self, filename: str) -> bytes | None:
        if not filename or "\x00" in filename or ".." in Path(filename).parts:
            return None
        base = self.local_dir.resolve()
        target = (base / Path(filename).name).resolve()
        if target.parent != base or not target.exists():
            return None
        return target.read_bytes()
