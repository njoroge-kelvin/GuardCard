import pytest

from app.services.storage import LocalStorage, S3Storage, StorageError

KEY = "ab" * 16


@pytest.mark.parametrize(
    "bad",
    ["../../etc/passwd", "a/b", "", "AB" * 16, "ab" * 15, "ab" * 17, "..", "/abs"],
)
async def test_local_storage_rejects_non_opaque_keys(tmp_path, bad):
    s = LocalStorage(str(tmp_path))
    for op in (lambda: s.put(bad, b"x"), lambda: s.get(bad), lambda: s.delete(bad)):
        with pytest.raises(StorageError):
            await op()


async def test_local_storage_roundtrip_and_missing(tmp_path):
    s = LocalStorage(str(tmp_path))
    await s.put(KEY, b"blob")
    assert await s.get(KEY) == b"blob"
    await s.put(KEY, b"blob2")  # overwrite is atomic
    assert await s.get(KEY) == b"blob2"
    await s.delete(KEY)
    await s.delete(KEY)  # idempotent
    with pytest.raises(StorageError):
        await s.get(KEY)


async def test_s3_storage_roundtrip(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with moto.mock_aws():
        boto3.client("s3").create_bucket(Bucket="gc-test")
        s = S3Storage("gc-test", "evidence/", None)
        await s.put(KEY, b"blob")
        assert await s.get(KEY) == b"blob"
        head = boto3.client("s3").head_object(Bucket="gc-test", Key=f"evidence/{KEY}")
        assert head["ServerSideEncryption"] == "AES256"
        await s.delete(KEY)
        with pytest.raises(StorageError):
            await s.get(KEY)
        with pytest.raises(StorageError):
            await s.put("../x", b"y")
