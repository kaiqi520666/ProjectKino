import ast
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

APP_ROOT = Path(__file__).resolve().parents[1] / "app"


def _iter_imports(py_file: Path) -> list[tuple[int, str]]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
    return found


def test_api_routers_do_not_cross_import_each_other():
    """架构守卫：api/v1 下各业务路由禁止互相跨路由导入。"""
    api_v1 = APP_ROOT / "api" / "v1"
    violations: list[str] = []
    for py_file in sorted(api_v1.rglob("*.py")):
        rel = py_file.relative_to(api_v1)
        top_group = rel.parts[0].removesuffix(".py")
        for lineno, mod in _iter_imports(py_file):
            if mod.startswith("app.api.v1."):
                target_group = mod.removeprefix("app.api.v1.").split(".", 1)[0]
                if target_group != top_group:
                    violations.append(f"{rel}:{lineno} -> {mod}")
    assert violations == [], f"发现跨路由导入：{violations}"


def test_api_routers_do_not_import_workers_directly():
    """架构守卫：api/v1 路由层必须通过 modules.jobs.dispatch 投递任务，禁止直连 app.workers。"""
    api_v1 = APP_ROOT / "api" / "v1"
    violations: list[str] = []
    for py_file in sorted(api_v1.rglob("*.py")):
        rel = py_file.relative_to(api_v1)
        for lineno, mod in _iter_imports(py_file):
            if mod == "app.workers" or mod.startswith("app.workers."):
                violations.append(f"{rel}:{lineno} -> {mod}")
    assert violations == [], f"路由层直接导入 Worker：{violations}"


def test_core_layer_does_not_depend_on_api_modules_or_workers():
    """架构守卫：app/core 基础设施层不得反向依赖 api / modules / workers。"""
    core_dir = APP_ROOT / "core"
    forbidden = ("app.api", "app.modules", "app.workers")
    violations: list[str] = []
    for py_file in sorted(core_dir.rglob("*.py")):
        rel = py_file.relative_to(core_dir)
        for lineno, mod in _iter_imports(py_file):
            if any(mod == p or mod.startswith(f"{p}.") for p in forbidden):
                violations.append(f"{rel}:{lineno} -> {mod}")
    assert violations == [], f"core 层反向依赖业务/路由层：{violations}"


def test_split_admin_and_projects_routes_registered_cleanly():
    """回归校验：拆分 admin/ 与 projects/ 包后核心路由表与 OpenAPI Schema 完整无丢失。"""
    app = create_app(Settings(environment="test"))
    route_paths = set(app.openapi()["paths"].keys())
    expected_paths = {
        "/api/v1/projects",
        "/api/v1/projects/generate",
        "/api/v1/projects/{project_id}",
        "/api/v1/projects/{project_id}/assets",
        "/api/v1/projects/{project_id}/assets/batch-generate-image",
        "/api/v1/projects/{project_id}/assets/{asset_id}/generate-image",
        "/api/v1/projects/{project_id}/clips/{clip_id}/generate-video",
        "/api/v1/projects/{project_id}/clips/{clip_id}/generate-storyboard-grid",
        "/api/v1/projects/{project_id}/episodes/{episode_number}/compose",
        "/api/v1/admin/overview",
        "/api/v1/admin/users",
        "/api/v1/admin/users/{user_id}/credits",
        "/api/v1/admin/jobs",
        "/api/v1/admin/jobs/{job_id}/rescue-media",
        "/api/v1/admin/providers",
        "/api/v1/admin/models",
        "/api/v1/admin/models/sync",
        "/api/v1/admin/settings",
        "/api/v1/admin/projects",
        "/api/v1/admin/redeem-codes",
        "/api/v1/api-keys",
        "/api/v1/api-keys/tasks",
        "/api/v1/public/api-models",
        "/v1/models",
        "/v1/credits/balance",
        "/v1/images/generations",
        "/v1/images/generations/{task_id}",
        "/v1/images/edits",
        "/v1/images/edits/{task_id}",
        "/v1/videos",
        "/v1/videos/{task_id}",
    }
    missing = expected_paths - route_paths
    assert not missing, f"拆分后缺失路由：{sorted(missing)}"
