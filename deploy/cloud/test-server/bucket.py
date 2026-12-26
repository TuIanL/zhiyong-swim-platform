"""建立私有、带版本的测试存储桶；重复执行无副作用。凭证来自环境变量。"""
import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

env = os.environ
bucket = env["SWIM_MEDIA_BUCKET"]
s3 = boto3.client(
    "s3", endpoint_url=env["SWIM_MEDIA_ENDPOINT_URL"], region_name=env["SWIM_MEDIA_REGION"],
    aws_access_key_id=env["SWIM_MEDIA_ACCESS_KEY"], aws_secret_access_key=env["SWIM_MEDIA_SECRET_KEY"],
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))
for attempt in range(30):
    try:
        if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
            s3.create_bucket(Bucket=bucket)
        break
    except (BotoCoreError, ClientError):
        if attempt == 29:
            raise
        time.sleep(1)
s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
s3.put_bucket_cors(Bucket=bucket, CORSConfiguration={"CORSRules": [{
    "AllowedOrigins": ["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:5173"],
    "AllowedMethods": ["GET", "PUT", "HEAD"], "AllowedHeaders": ["content-type", "range", "x-amz-*"],
    "ExposeHeaders": ["ETag", "Content-Length", "Content-Range", "Accept-Ranges"], "MaxAgeSeconds": 300}]})
print("存储桶就绪：", bucket)
