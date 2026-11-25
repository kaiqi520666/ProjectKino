import httpx


def create_http_client(
    *,
    timeout_seconds: float = 30.0,
    max_connections: int = 100,
    max_keepalive_connections: int = 20,
    keepalive_expiry: float = 30.0,
) -> httpx.AsyncClient:
    """创建进程级复用的 httpx.AsyncClient（显式连接池上限 + 禁用自动重定向）。"""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=15.0,
            read=timeout_seconds,
            write=30.0,
            pool=15.0,
        ),
        limits=httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
            keepalive_expiry=keepalive_expiry,
        ),
        follow_redirects=False,
    )
