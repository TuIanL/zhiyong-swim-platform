"""Scoped request persistence and capture bindings for on-demand Edge media."""
from datetime import timedelta

from sqlalchemy import select

from .api import as_utc, fail
from .models import Device, EdgeNode, MediaSyncRequest, UploadSession, VideoAsset
from .schemas import MediaSyncRequestRead

REQUEST_TTL = timedelta(hours=24)
OPEN_UPLOAD_STATUSES = ("uploading", "completing")


def request_read(sync: MediaSyncRequest) -> MediaSyncRequestRead:
    return MediaSyncRequestRead(
        id=sync.id, tenant_id=sync.tenant_id, site_id=sync.site_id, session_id=sync.session_id,
        capture_id=sync.capture_id, target_edge_node_id=sync.target_edge_node_id,
        target_device_id=sync.target_device_id, requested_by_user_id=sync.requested_by_user_id,
        purpose=sync.purpose, status=sync.status, expected_sha256=sync.expected_sha256,
        expected_size_bytes=sync.expected_size_bytes, asset_id=sync.asset_id,
        upload_session_id=sync.upload_session_id, created_at=as_utc(sync.created_at),
        expires_at=as_utc(sync.expires_at), terminal_at=as_utc(sync.terminal_at),
    )


def target_device(db, session, node_id, device_id, *, require_active=True):
    node_query = select(EdgeNode).where(
        EdgeNode.tenant_id == session.tenant_id, EdgeNode.site_id == session.site_id, EdgeNode.id == node_id,
    ).execution_options(populate_existing=True)
    device_query = select(Device).where(
        Device.tenant_id == session.tenant_id, Device.site_id == session.site_id,
        Device.edge_node_id == node_id, Device.id == device_id,
    ).execution_options(populate_existing=True)
    if db.bind.dialect.name == "postgresql":
        node_query = node_query.with_for_update()
        device_query = device_query.with_for_update()
    node = db.scalar(node_query)
    device = db.scalar(device_query) if node else None
    if not device:
        fail(404, "device_not_found", "目标设备不存在或不属于目标节点")
    if require_active and (node.status != "active" or device.status != "active"):
        fail(409, "state_conflict", "目标节点或设备未启用")
    return device


def locked_sync_request(db, session, *, request_id=None, upload_id=None):
    """The parent Session must be locked before locking a request or its upload."""
    query = select(MediaSyncRequest).where(
        MediaSyncRequest.tenant_id == session.tenant_id, MediaSyncRequest.site_id == session.site_id,
        MediaSyncRequest.session_id == session.id,
    )
    if request_id is not None:
        query = query.where(MediaSyncRequest.id == str(request_id))
    else:
        query = query.where(MediaSyncRequest.upload_session_id == upload_id)
    if db.bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return db.scalar(query.execution_options(populate_existing=True))


def expire_request(sync, now):
    if sync.status == "requested" and as_utc(sync.expires_at) <= now:
        sync.status, sync.terminal_at = "expired", now
        return True
    return False


def capture_assets(sync):
    return select(VideoAsset).where(
        VideoAsset.tenant_id == sync.tenant_id, VideoAsset.site_id == sync.site_id,
        VideoAsset.session_id == sync.session_id, VideoAsset.source_capture_id == sync.capture_id,
        VideoAsset.source_edge_node_id == sync.target_edge_node_id,
        VideoAsset.source_device_id == sync.target_device_id,
    )


def reuse_ready_asset(db, sync, now):
    ready = db.scalar(capture_assets(sync).where(VideoAsset.status == "ready")
                      .order_by(VideoAsset.created_at, VideoAsset.id).limit(1))
    if not ready:
        return False
    sync.asset_id, sync.status, sync.terminal_at = ready.id, "fulfilled", now
    sync.expected_sha256, sync.expected_size_bytes = ready.checksum_sha256, ready.verified_size_bytes
    return True


def capture_open_uploads(db, sync):
    return db.scalars(capture_assets(sync).join(UploadSession, UploadSession.asset_id == VideoAsset.id)
                      .with_only_columns(UploadSession)
                      .where(UploadSession.status.in_(OPEN_UPLOAD_STATUSES))).all()


def transfer_binding_error(sync, upload, asset, now, *, allow_completed=False):
    """Validate the immutable association and declaration before touching storage."""
    if sync is None:
        return "sync_request_required"
    if (
        sync.upload_session_id != upload.id or sync.asset_id != asset.id
        or sync.target_edge_node_id != upload.initiator_edge_node_id
        or sync.target_edge_node_id != asset.source_edge_node_id
        or sync.target_device_id != asset.source_device_id or sync.capture_id != asset.source_capture_id
        or sync.expected_sha256 != upload.expected_sha256 or sync.expected_size_bytes != upload.expected_size_bytes
    ):
        return "sync_request_mismatch"
    if allow_completed and sync.status == "fulfilled" and upload.status == "completed":
        return None
    if sync.status != "requested" or as_utc(sync.expires_at) <= now:
        return "sync_request_inactive"
    return None
