from app.core.schemas import CamelModel


class OssUploadPolicyOut(CamelModel):
    host: str
    key: str
    url: str
    fields: dict[str, str]
    expires_at: str


class OssDownloadUrlOut(CamelModel):
    url: str
    file_name: str
    signed: bool
