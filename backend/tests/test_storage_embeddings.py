import boto3
import pytest
from moto import mock_aws
from pydantic import SecretStr

from app.core.config import get_settings
from app.core.storage import LocalStorage, S3Storage, StorageError, build_storage
from app.rag.embeddings import EmbeddingError, SentenceTransformerEmbedder, aembed_documents
from tests.fakes import HashingEmbedder, WrongDimensionEmbedder


def s3_settings():
    return get_settings().model_copy(
        update={
            "storage_backend": "s3",
            "object_storage_endpoint": None,
            "object_storage_access_key": SecretStr("test-access"),
            "object_storage_secret_key": SecretStr("test-secret"),
            "object_storage_bucket": "aera-test",
            "object_storage_region": "us-east-1",
        }
    )


@pytest.fixture
def s3_client():
    """moto's decorator cannot wrap async tests (the coroutine would never be awaited), so the
    mock is activated by a fixture instead. The bucket exists in this fixture."""
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="aera-test")
        yield client


@pytest.fixture
def s3_no_bucket():
    with mock_aws():
        yield


async def test_s3_storage_roundtrip(s3_client):
    storage = S3Storage(s3_settings())
    await storage.put("org/ws/doc/original", b"hello bytes", "text/plain")
    assert await storage.get("org/ws/doc/original") == b"hello bytes"
    await storage.delete("org/ws/doc/original")
    with pytest.raises(StorageError):
        await storage.get("org/ws/doc/original")


async def test_s3_objects_are_encrypted_at_rest(s3_client):
    await S3Storage(s3_settings()).put("k", b"data", "text/plain")
    assert s3_client.head_object(Bucket="aera-test", Key="k")["ServerSideEncryption"] == "AES256"


async def test_s3_failure_is_wrapped_without_leaking_details(s3_no_bucket):
    storage = S3Storage(s3_settings())  # bucket was never created
    with pytest.raises(StorageError) as exc:
        await storage.put("k", b"data", "text/plain")
    assert "test-secret" not in str(exc.value)


def test_s3_requires_credentials():
    with pytest.raises(StorageError, match="required"):
        S3Storage(get_settings().model_copy(update={"storage_backend": "s3"}))


def test_local_storage_blocks_path_traversal(tmp_path):
    storage = LocalStorage(str(tmp_path))
    with pytest.raises(StorageError):
        storage._path("../../etc/passwd")


def test_local_storage_is_refused_in_production(tmp_path):
    settings = get_settings().model_copy(update={"environment": "production", "storage_backend": "local"})
    with pytest.raises(StorageError, match="not allowed in production"):
        build_storage(settings)


def test_embedder_reports_missing_ml_dependency_clearly():
    with pytest.raises(EmbeddingError, match="requirements-ml.txt"):
        SentenceTransformerEmbedder("BAAI/bge-small-en-v1.5", 384, 8).embed_documents(["hello"])


async def test_aembed_documents_validates_dimensions():
    vectors = await aembed_documents(HashingEmbedder(), ["a b c", "d e f"])
    assert len(vectors) == 2 and all(len(v) == 384 for v in vectors)
    with pytest.raises(EmbeddingError):
        await aembed_documents(WrongDimensionEmbedder(), ["a b c"])


def test_test_embedder_ranks_related_text_higher():
    e = HashingEmbedder()
    q = e.embed_query("annual leave days")
    related = e.embed_documents(["employees receive annual leave days"])[0]
    unrelated = e.embed_documents(["server deployment rollback procedure"])[0]
    dot = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))  # noqa: E731
    assert dot(q, related) > dot(q, unrelated)
