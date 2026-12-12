from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.storage import S3Storage
from tests.test_deployment_readiness import GOOD

IAM_GOOD = {
    **GOOD,
    "object_storage_access_key": None,
    "object_storage_secret_key": None,
    "object_storage_use_iam_role": True,
}


def test_iam_role_production_config_is_accepted_without_keys():
    assert Settings(**IAM_GOOD).object_storage_use_iam_role is True


@pytest.mark.parametrize(
    "override",
    [
        {"object_storage_access_key": "ak"},
        {"object_storage_secret_key": "sk"},
    ],
)
def test_iam_role_mode_rejects_static_keys(override):
    with pytest.raises(ValidationError, match="must not be set"):
        Settings(**{**IAM_GOOD, **override})


def test_keys_still_required_when_iam_role_is_off():
    with pytest.raises(ValidationError, match="OBJECT_STORAGE_ACCESS_KEY"):
        Settings(**{**IAM_GOOD, "object_storage_use_iam_role": False})


def test_s3_client_is_built_without_keys_in_iam_role_mode():
    settings = Settings(**IAM_GOOD)
    with patch("app.core.storage.boto3.client") as client:
        S3Storage(settings)
    kwargs = client.call_args.kwargs
    assert "aws_access_key_id" not in kwargs
    assert "aws_secret_access_key" not in kwargs
    assert kwargs["region_name"] == settings.object_storage_region


def test_s3_client_uses_keys_when_iam_role_is_off():
    settings = Settings(
        **{
            **IAM_GOOD,
            "object_storage_use_iam_role": False,
            "object_storage_access_key": SecretStr("ak"),
            "object_storage_secret_key": SecretStr("sk"),
        }
    )
    with patch("app.core.storage.boto3.client") as client:
        S3Storage(settings)
    assert client.call_args.kwargs["aws_access_key_id"] == "ak"