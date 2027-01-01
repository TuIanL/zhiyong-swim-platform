from datetime import UTC, datetime, timedelta

import pytest

from edge_runtime import media_upload
from edge_runtime.db import LedgerError


@pytest.mark.parametrize(("request_seconds", "signature_seconds", "error", "reason"), [
    (1, 10, LedgerError, "media_sync_request_expired"),
    (10, 1, media_upload.UploadRetry, "media_part_url_expired"),
])
def test_part_put_rechecks_expiry_after_connect(monkeypatch, request_seconds, signature_seconds, error, reason):
    start = datetime(2027, 1, 1, tzinfo=UTC)

    class Clock(datetime):
        instant = start

        @classmethod
        def now(cls, tz=None):
            return cls.instant

    calls = []

    class Connection:
        def connect(self):
            calls.append("connect")
            Clock.instant += timedelta(seconds=2)

        def request(self, *args, **kwargs):
            pytest.fail("PUT must not start after either authorization expires")

        def close(self):
            calls.append("close")

    monkeypatch.setattr(media_upload, "datetime", Clock)
    monkeypatch.setattr(media_upload.http.client, "HTTPConnection", lambda *_args, **_kwargs: Connection())
    signed = {
        "url": "http://127.0.0.1:9000/bucket/file?partNumber=1",
        "expires_at": (start + timedelta(seconds=signature_seconds)).isoformat(),
        "required_headers": {},
    }
    with pytest.raises(error, match=reason):
        media_upload.put_part(9000, signed, 1, None, 1, (), start + timedelta(seconds=request_seconds))
    assert calls == ["connect", "close"]
