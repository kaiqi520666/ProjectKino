from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from app.api.v1 import uploads as uploads_api
from app.core.errors import AppError
from app.modules.storage.oss import OssConfig, OssStorage


def _make_storage() -> OssStorage:
    return OssStorage(
        OssConfig(
            endpoint="https://oss-cn-hongkong.aliyuncs.com",
            bucket="youjia-bucket",
            access_key_id="AKID_TEST",
            access_key_secret="SECRET_TEST",
            public_domain="https://image.nodepass.net",
            prefix="framedrama",
        )
    )


def test_extract_key_from_url_strips_process_query_and_rejects_foreign_hosts():
    storage = _make_storage()

    assert (
        storage.extract_key_from_url(
            "https://image.nodepass.net/framedrama/10/images/a.webp?x-oss-process=image/resize,w_320"
        )
        == "framedrama/10/images/a.webp"
    )
    assert (
        storage.extract_key_from_url(
            "https://youjia-bucket.oss-cn-hongkong.aliyuncs.com/framedrama/10/episodes/e1/v.mp4#t=0.1"
        )
        == "framedrama/10/episodes/e1/v.mp4"
    )
    assert storage.extract_key_from_url("https://example.com/framedrama/10/a.mp4") is None
    assert storage.extract_key_from_url("https://image.nodepass.net/other/10/a.mp4") is None
    assert storage.extract_key_from_url("https://image.nodepass.net/framedrama/10/../11/a.mp4") is None


def test_signed_download_url_uses_cname_host_and_encodes_utf8_filename():
    storage = _make_storage()

    signed_url, resolved_name = storage.signed_download_url(
        "framedrama/10/episodes/cab4/video.mp4",
        file_name="雪山攀登-第1集",
    )
    assert resolved_name == "雪山攀登-第1集.mp4"

    parsed = urlsplit(signed_url)
    assert parsed.scheme == "https"
    assert parsed.hostname == "image.nodepass.net"
    assert parsed.path == "/framedrama/10/episodes/cab4/video.mp4"

    qs = parse_qs(parsed.query)
    assert qs["OSSAccessKeyId"] == ["AKID_TEST"]
    assert "Signature" in qs
    assert "Expires" in qs
    disposition = qs["response-content-disposition"][0]
    assert disposition.startswith('attachment; filename="1.mp4"; filename*=UTF-8\'\'')
    assert "%E9%9B%AA%E5%B1%B1%E6%94%80%E7%99%BB" in disposition

    pure_cn_url, pure_cn_name = storage.signed_download_url(
        "framedrama/10/images/hero.webp",
        file_name="主角立绘",
    )
    assert pure_cn_name == "主角立绘.webp"
    pure_cn_qs = parse_qs(urlsplit(pure_cn_url).query)
    assert pure_cn_qs["response-content-disposition"][0].startswith(
        'attachment; filename="download.webp"; filename*=UTF-8\'\''
    )


@pytest.mark.asyncio
async def test_create_oss_download_url_enforces_ownership_and_fallbacks(monkeypatch: pytest.MonkeyPatch):
    storage = _make_storage()

    async def _fake_try_load(_session):
        return storage

    monkeypatch.setattr(uploads_api, "try_load_storage", _fake_try_load)

    user10 = SimpleNamespace(id=10, role="user")
    admin = SimpleNamespace(id=1, role="admin")

    own_res = await uploads_api.create_oss_download_url(
        uploads_api.OssDownloadUrlRequest(
            url="https://image.nodepass.net/framedrama/10/episodes/e1/out.mp4",
            file_name="第一集.mp4",
        ),
        user=user10,
        session=None,
    )
    assert own_res.data is not None
    assert own_res.data.signed is True
    assert own_res.data.file_name == "第一集.mp4"
    assert "response-content-disposition=" in own_res.data.url

    system_res = await uploads_api.create_oss_download_url(
        uploads_api.OssDownloadUrlRequest(
            url="https://image.nodepass.net/framedrama/system/presets/hero.png",
            file_name="模板图",
        ),
        user=user10,
        session=None,
    )
    assert system_res.data is not None
    assert system_res.data.signed is True
    assert system_res.data.file_name == "模板图.png"

    with pytest.raises(AppError) as exc_info:
        await uploads_api.create_oss_download_url(
            uploads_api.OssDownloadUrlRequest(
                url="https://image.nodepass.net/framedrama/99/episodes/e1/secret.mp4",
            ),
            user=user10,
            session=None,
        )
    assert exc_info.value.status_code == 403

    admin_res = await uploads_api.create_oss_download_url(
        uploads_api.OssDownloadUrlRequest(
            url="https://image.nodepass.net/framedrama/99/episodes/e1/secret.mp4",
        ),
        user=admin,
        session=None,
    )
    assert admin_res.data is not None
    assert admin_res.data.signed is True

    foreign_res = await uploads_api.create_oss_download_url(
        uploads_api.OssDownloadUrlRequest(
            url="https://cdn.example.com/public/video.mp4",
            file_name="clip.mp4",
        ),
        user=user10,
        session=None,
    )
    assert foreign_res.data is not None
    assert foreign_res.data.signed is False
    assert foreign_res.data.url == "https://cdn.example.com/public/video.mp4"

