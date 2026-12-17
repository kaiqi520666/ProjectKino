from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field
from pydantic_ai import Agent, ImageUrl, PromptedOutput, UserContent
from pydantic_ai.models import Model
from pydantic_ai.usage import RunUsage

from app.modules.llm_engine.schema import Record
from app.modules.llm_engine.script_gen import prompt as dump_prompt
from app.modules.llm_engine.script_gen import skill_instructions
from app.modules.llm_engine.storyboard_gen import (
    _is_http_image_url,
    _run_agent_with_visual_fallback,
)

DirectorAspectRatio = Literal["16:9", "9:16", "21:9", "4:3", "3:4", "1:1"]
DirectorPosePreset = Literal[
    "standing",
    "t_pose",
    "walking",
    "running",
    "sitting",
    "crouching",
    "kneel_one",
    "kneel_both",
    "hands_on_hips",
    "leaning",
    "bowing",
    "thinking",
    "fighting",
    "kicking",
    "throwing",
    "pushing",
    "waving",
    "reaching",
    "arms_crossed",
    "looking_phone",
]
DirectorMotionPreset = Literal[
    "static",
    "dolly_in",
    "dolly_out",
    "orbit",
    "arc",
    "pedestal",
    "truck",
    "spiral_up",
]
DirectorPropShape = Literal["box", "cylinder", "sphere", "plane"]
DirectorStageMode = Literal["edit", "replace"]

MAX_DIRECTOR_CHARACTERS = 16
MAX_DIRECTOR_PROPS = 64
MAX_DIRECTOR_CAMERAS = 8
MAX_REFERENCE_IMAGES = 3
MIN_CHARACTER_SEPARATION = 0.78

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]")
_DEFAULT_CHAR_COLORS = (
    "#5b8def",
    "#ec6f66",
    "#4cc38a",
    "#f0b44b",
    "#a78bfa",
    "#2dd4bf",
    "#f472b6",
    "#fb923c",
)
_OSS_SKIP_QUERY_KEYS = (
    "x-oss-process",
    "OSSAccessKeyId",
    "Signature",
    "x-oss-signature",
    "x-oss-credential",
    "Expires",
)
_OSS_THUMB_PROCESS = "image/resize,w_768,m_lfit/format,jpg/quality,q_82"


class StageVec3(Record):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class StageCharacterOut(Record):
    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=40)
    color: str = Field(default="#5b8def", max_length=16)
    position: StageVec3 = Field(default_factory=StageVec3)
    rotation: StageVec3 = Field(default_factory=StageVec3)
    scale: float = Field(default=1.0, ge=0.3, le=3.0)
    posePreset: DirectorPosePreset = "standing"


class StagePropOut(Record):
    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=40)
    shape: DirectorPropShape = "box"
    position: StageVec3 = Field(default_factory=lambda: StageVec3(x=0.0, y=0.5, z=0.0))
    rotation: StageVec3 = Field(default_factory=StageVec3)
    scale: StageVec3 = Field(default_factory=lambda: StageVec3(x=1.0, y=1.0, z=1.0))
    color: str = Field(default="#6b7280", max_length=16)


class StageCameraMotionOut(Record):
    preset: DirectorMotionPreset = "static"
    durationSeconds: float = Field(default=5.0, ge=3.0, le=15.0)
    intensity: float = Field(default=1.0, ge=0.2, le=2.0)
    direction: Literal[1, -1] = 1
    easing: Literal["linear", "smooth"] = "smooth"


class StageCameraOut(Record):
    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=40)
    position: StageVec3 = Field(default_factory=lambda: StageVec3(x=0.0, y=1.55, z=4.2))
    lookAt: StageVec3 = Field(default_factory=lambda: StageVec3(x=0.0, y=1.15, z=0.0))
    followCharacterId: str | None = None
    fov: float = Field(default=50.0, ge=18.0, le=90.0)
    motion: StageCameraMotionOut = Field(default_factory=StageCameraMotionOut)


class StageEnvironmentOut(Record):
    skyColor: str = Field(default="#141821", max_length=16)
    groundOpacity: float = Field(default=0.45, ge=0.0, le=1.0)
    ambientIntensity: float = Field(default=0.75, ge=0.1, le=2.5)
    keyLightIntensity: float = Field(default=1.35, ge=0.0, le=3.5)
    keyLightAzimuth: float = Field(default=42.0, ge=0.0, le=360.0)
    keyLightElevation: float = Field(default=48.0, ge=10.0, le=85.0)


class DirectorStagePlanOut(Record):
    aspectRatio: DirectorAspectRatio = "16:9"
    activeCameraId: str = Field(default="", max_length=64)
    environment: StageEnvironmentOut = Field(default_factory=StageEnvironmentOut)
    characters: Annotated[list[StageCharacterOut], Field(max_length=MAX_DIRECTOR_CHARACTERS)] = Field(
        default_factory=list
    )
    props: Annotated[list[StagePropOut], Field(max_length=MAX_DIRECTOR_PROPS)] = Field(
        default_factory=list
    )
    cameras: Annotated[list[StageCameraOut], Field(min_length=1, max_length=MAX_DIRECTOR_CAMERAS)]
    summary: str = Field(min_length=1, max_length=160)


@dataclass(frozen=True)
class GeneratedDirectorStage:
    scene: dict[str, Any]
    summary: str
    used_vision_fallback: bool = False


def _clamp(value: float, min_val: float, max_val: float, fallback: float) -> float:
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return fallback
    return round(max(min_val, min(max_val, float(value))), 3)


def _sanitize_hex(value: str | None, fallback: str) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if _HEX_COLOR_RE.match(cleaned):
            return cleaned.lower()
    return fallback


def _sanitize_id(raw: str | None, prefix: str, index: int, used: set[str]) -> str:
    cleaned = _SAFE_ID_RE.sub("", (raw or "").strip())[:48]
    candidate = cleaned if cleaned else f"{prefix}_{index + 1}"
    if candidate in used:
        suffix = 2
        while f"{candidate}_{suffix}" in used:
            suffix += 1
        candidate = f"{candidate}_{suffix}"
    used.add(candidate)
    return candidate


def _oss_thumb_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not _is_http_image_url(cleaned):
        return cleaned
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if "aliyuncs.com" not in host:
        return cleaned
    query = parsed.query or ""
    if any(key in query for key in _OSS_SKIP_QUERY_KEYS):
        return cleaned
    next_query = (
        f"{query}&x-oss-process={_OSS_THUMB_PROCESS}"
        if query
        else f"x-oss-process={_OSS_THUMB_PROCESS}"
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, next_query, parsed.fragment))


def _compact_scene_for_llm(current_scene: dict[str, Any] | None) -> dict[str, Any] | None:
    """剔除 shots/previewUrl/panoramaUrl 等大字段与无关元数据，仅把核心 3D 舞台状态交给模型。"""
    if not isinstance(current_scene, dict):
        return None
    env_raw = current_scene.get("environment")
    env = env_raw if isinstance(env_raw, dict) else {}
    return {
        "aspectRatio": current_scene.get("aspectRatio", "16:9"),
        "activeCameraId": current_scene.get("activeCameraId", ""),
        "environment": {
            "skyColor": env.get("skyColor", "#141821"),
            "groundOpacity": env.get("groundOpacity", 0.45),
            "ambientIntensity": env.get("ambientIntensity", 0.75),
            "keyLightIntensity": env.get("keyLightIntensity", 1.35),
            "keyLightAzimuth": env.get("keyLightAzimuth", 42),
            "keyLightElevation": env.get("keyLightElevation", 48),
        },
        "characters": [
            {
                "id": c.get("id"),
                "name": c.get("name"),
                "color": c.get("color"),
                "position": c.get("position"),
                "rotation": c.get("rotation"),
                "scale": c.get("scale", 1.0),
                "posePreset": c.get("posePreset", "standing"),
            }
            for c in (current_scene.get("characters") or [])[:MAX_DIRECTOR_CHARACTERS]
            if isinstance(c, dict)
        ],
        "props": [
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "shape": p.get("shape", "box"),
                "position": p.get("position"),
                "rotation": p.get("rotation"),
                "scale": p.get("scale"),
                "color": p.get("color"),
            }
            for p in (current_scene.get("props") or [])[:MAX_DIRECTOR_PROPS]
            if isinstance(p, dict)
        ],
        "cameras": [
            {
                "id": cam.get("id"),
                "name": cam.get("name"),
                "position": cam.get("position"),
                "lookAt": cam.get("lookAt"),
                "followCharacterId": cam.get("followCharacterId"),
                "fov": cam.get("fov", 50),
                "motion": cam.get("motion"),
            }
            for cam in (current_scene.get("cameras") or [])[:MAX_DIRECTOR_CAMERAS]
            if isinstance(cam, dict)
        ],
    }


def _separate_overlapping_characters(characters: list[dict[str, Any]]) -> None:
    """确定性防穿模修正：若两名角色水平距离过近，沿连线轻推至安全间距。"""
    n = len(characters)
    if n < 2:
        return
    for _ in range(3):
        moved = False
        for i in range(n):
            for j in range(i + 1, n):
                p1 = characters[i]["position"]
                p2 = characters[j]["position"]
                if abs(p1["y"] - p2["y"]) > 1.2:
                    continue
                dx = p2["x"] - p1["x"]
                dz = p2["z"] - p1["z"]
                dist = math.hypot(dx, dz)
                if dist >= MIN_CHARACTER_SEPARATION:
                    continue
                if dist < 1e-4:
                    nx, nz = 1.0, 0.0
                else:
                    nx, nz = dx / dist, dz / dist
                push = (MIN_CHARACTER_SEPARATION - dist) * 0.52
                p1["x"] = _clamp(p1["x"] - nx * push, -16.0, 16.0, 0.0)
                p1["z"] = _clamp(p1["z"] - nz * push, -16.0, 16.0, 0.0)
                p2["x"] = _clamp(p2["x"] + nx * push, -16.0, 16.0, 0.0)
                p2["z"] = _clamp(p2["z"] + nz * push, -16.0, 16.0, 0.0)
                moved = True
        if not moved:
            break


def merge_and_sanitize_director_stage(
    plan: DirectorStagePlanOut,
    *,
    mode: DirectorStageMode,
    current_scene: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    将模型输出转换为前端 DirectorSceneState 兼容字典：
    - 强制裁剪数值边界与数量上限；
    - 校验 activeCameraId / followCharacterId 引用合法性；
    - 确定性防止角色坐标完全重合；
    - 严格保留用户原有 environment.panoramaUrl / hideHelpersOnExport、shots、previewUrl、previewKey。
    """
    existing = current_scene if isinstance(current_scene, dict) else {}
    existing_env = existing.get("environment") if isinstance(existing.get("environment"), dict) else {}
    existing_chars_by_id: dict[str, dict[str, Any]] = {}
    if mode == "edit" and isinstance(existing.get("characters"), list):
        for item in existing["characters"]:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                existing_chars_by_id[item["id"]] = item

    used_char_ids: set[str] = set()
    characters: list[dict[str, Any]] = []
    for idx, ch in enumerate(plan.characters[:MAX_DIRECTOR_CHARACTERS]):
        cid = _sanitize_id(ch.id, "char", idx, used_char_ids)
        default_color = _DEFAULT_CHAR_COLORS[idx % len(_DEFAULT_CHAR_COLORS)]
        entry: dict[str, Any] = {
            "id": cid,
            "name": (ch.name or f"角色{idx + 1}").strip()[:40] or f"角色{idx + 1}",
            "color": _sanitize_hex(ch.color, default_color),
            "position": {
                "x": _clamp(ch.position.x, -16.0, 16.0, 0.0),
                "y": _clamp(ch.position.y, -2.0, 8.0, 0.0),
                "z": _clamp(ch.position.z, -16.0, 16.0, 0.0),
            },
            "rotation": {
                "x": _clamp(ch.rotation.x, -math.pi, math.pi, 0.0),
                "y": _clamp(ch.rotation.y, -math.pi * 2, math.pi * 2, 0.0),
                "z": _clamp(ch.rotation.z, -math.pi, math.pi, 0.0),
            },
            "scale": _clamp(ch.scale, 0.3, 3.0, 1.0),
            "posePreset": ch.posePreset,
        }
        prev_char = existing_chars_by_id.get(cid)
        if prev_char is not None:
            if prev_char.get("posePreset") == ch.posePreset and isinstance(
                prev_char.get("poseOverrides"), dict
            ):
                entry["poseOverrides"] = prev_char["poseOverrides"]
            if isinstance(prev_char.get("hiddenParts"), list) and prev_char["hiddenParts"]:
                entry["hiddenParts"] = prev_char["hiddenParts"]
        characters.append(entry)

    _separate_overlapping_characters(characters)
    valid_char_ids = {c["id"] for c in characters}

    used_prop_ids: set[str] = set()
    props: list[dict[str, Any]] = []
    for idx, prop in enumerate(plan.props[:MAX_DIRECTOR_PROPS]):
        pid = _sanitize_id(prop.id, "prop", idx, used_prop_ids)
        props.append(
            {
                "id": pid,
                "name": (prop.name or f"道具{idx + 1}").strip()[:40] or f"道具{idx + 1}",
                "shape": prop.shape,
                "position": {
                    "x": _clamp(prop.position.x, -20.0, 20.0, 0.0),
                    "y": _clamp(prop.position.y, -5.0, 15.0, 0.5),
                    "z": _clamp(prop.position.z, -20.0, 20.0, 0.0),
                },
                "rotation": {
                    "x": _clamp(prop.rotation.x, -math.pi * 2, math.pi * 2, 0.0),
                    "y": _clamp(prop.rotation.y, -math.pi * 2, math.pi * 2, 0.0),
                    "z": _clamp(prop.rotation.z, -math.pi * 2, math.pi * 2, 0.0),
                },
                "scale": {
                    "x": _clamp(prop.scale.x, 0.05, 30.0, 1.0),
                    "y": _clamp(prop.scale.y, 0.05, 30.0, 1.0),
                    "z": _clamp(prop.scale.z, 0.05, 30.0, 1.0),
                },
                "color": _sanitize_hex(prop.color, "#6b7280"),
            }
        )

    used_cam_ids: set[str] = set()
    cameras: list[dict[str, Any]] = []
    for idx, cam in enumerate(plan.cameras[:MAX_DIRECTOR_CAMERAS]):
        cam_id = _sanitize_id(cam.id, "cam", idx, used_cam_ids)
        pos_x = _clamp(cam.position.x, -30.0, 30.0, 0.0)
        pos_y = _clamp(cam.position.y, 0.2, 20.0, 1.55)
        pos_z = _clamp(cam.position.z, -30.0, 30.0, 4.2)
        look_x = _clamp(cam.lookAt.x, -20.0, 20.0, 0.0)
        look_y = _clamp(cam.lookAt.y, -2.0, 12.0, 1.15)
        look_z = _clamp(cam.lookAt.z, -20.0, 20.0, 0.0)
        # 防止 position 与 lookAt 重合导致镜头朝向退化
        if math.dist((pos_x, pos_y, pos_z), (look_x, look_y, look_z)) < 0.25:
            pos_z = _clamp(look_z + 3.5, -30.0, 30.0, 4.2)
        follow_id = (
            cam.followCharacterId
            if isinstance(cam.followCharacterId, str) and cam.followCharacterId in valid_char_ids
            else None
        )
        cameras.append(
            {
                "id": cam_id,
                "name": (cam.name or f"机位{idx + 1}").strip()[:40] or f"机位{idx + 1}",
                "position": {"x": pos_x, "y": pos_y, "z": pos_z},
                "lookAt": {"x": look_x, "y": look_y, "z": look_z},
                "followCharacterId": follow_id,
                "fov": _clamp(cam.fov, 18.0, 90.0, 50.0),
                "motion": {
                    "preset": cam.motion.preset,
                    "durationSeconds": _clamp(cam.motion.durationSeconds, 3.0, 15.0, 5.0),
                    "intensity": _clamp(cam.motion.intensity, 0.2, 2.0, 1.0),
                    "direction": -1 if cam.motion.direction == -1 else 1,
                    "easing": "linear" if cam.motion.easing == "linear" else "smooth",
                },
            }
        )

    if not cameras:
        cameras.append(
            {
                "id": "cam_1",
                "name": "机位1",
                "position": {"x": 0.0, "y": 1.55, "z": 4.2},
                "lookAt": {"x": 0.0, "y": 1.15, "z": 0.0},
                "followCharacterId": None,
                "fov": 50.0,
                "motion": {
                    "preset": "static",
                    "durationSeconds": 5.0,
                    "intensity": 1.0,
                    "direction": 1,
                    "easing": "smooth",
                },
            }
        )

    active_cam_id = (
        plan.activeCameraId
        if any(c["id"] == plan.activeCameraId for c in cameras)
        else cameras[0]["id"]
    )

    environment: dict[str, Any] = {
        "skyColor": _sanitize_hex(plan.environment.skyColor, "#141821"),
        "groundOpacity": _clamp(plan.environment.groundOpacity, 0.0, 1.0, 0.45),
        "ambientIntensity": _clamp(plan.environment.ambientIntensity, 0.1, 2.5, 0.75),
        "keyLightIntensity": _clamp(plan.environment.keyLightIntensity, 0.0, 3.5, 1.35),
        "keyLightAzimuth": _clamp(plan.environment.keyLightAzimuth, 0.0, 360.0, 42.0),
        "keyLightElevation": _clamp(plan.environment.keyLightElevation, 10.0, 85.0, 48.0),
        "hideHelpersOnExport": bool(existing_env.get("hideHelpersOnExport", True)),
    }
    if isinstance(existing_env.get("panoramaUrl"), str) and existing_env["panoramaUrl"].strip():
        environment["panoramaUrl"] = existing_env["panoramaUrl"].strip()

    scene: dict[str, Any] = {
        "schemaVersion": 1,
        "aspectRatio": plan.aspectRatio,
        "activeCameraId": active_cam_id,
        "environment": environment,
        "characters": characters,
        "props": props,
        "cameras": cameras,
        "shots": existing["shots"] if isinstance(existing.get("shots"), list) else [],
    }
    if isinstance(existing.get("previewUrl"), str) and existing["previewUrl"].strip():
        scene["previewUrl"] = existing["previewUrl"].strip()
    if isinstance(existing.get("previewKey"), str) and existing["previewKey"].strip():
        scene["previewKey"] = existing["previewKey"].strip()
    return scene


def _build_stage_user_input(
    payload_json: str,
    reference_image_urls: Sequence[str] | None,
) -> tuple[str | list[UserContent], str]:
    valid_urls: list[str] = []
    seen: set[str] = set()
    for raw in reference_image_urls or ():
        url = (raw or "").strip()
        if not _is_http_image_url(url) or url in seen:
            continue
        seen.add(url)
        valid_urls.append(_oss_thumb_url(url))
        if len(valid_urls) >= MAX_REFERENCE_IMAGES:
            break

    if not valid_urls:
        return payload_json, payload_json

    parts: list[UserContent] = [
        payload_json,
        (
            "以下为用户提供的参考图，请参考其景别、机位高低、角色左右站位、"
            "建筑/家具布局与光影基调来构建 3D 舞台："
        ),
    ]
    for idx, url in enumerate(valid_urls, 1):
        parts.append(f"参考图 {idx}：")
        parts.append(ImageUrl(url=url))
    return parts, payload_json


async def generate_director_stage(
    model: Model,
    *,
    prompt: str,
    mode: DirectorStageMode = "edit",
    current_scene: dict[str, Any] | None = None,
    reference_image_urls: Sequence[str] | None = None,
    usage: RunUsage | None = None,
) -> GeneratedDirectorStage:
    agent = Agent(
        model,
        output_type=PromptedOutput(DirectorStagePlanOut),
        instructions=skill_instructions("stage-director-3d"),
        retries=2,
    )

    default_aspect = (
        current_scene.get("aspectRatio")
        if isinstance(current_scene, dict) and isinstance(current_scene.get("aspectRatio"), str)
        else "16:9"
    )
    payload: dict[str, Any] = {
        "mode": mode,
        "userPrompt": prompt.strip(),
        "defaultAspectRatio": default_aspect,
        "currentScene": _compact_scene_for_llm(current_scene) if mode == "edit" else None,
    }
    payload_json = dump_prompt(payload)
    user_input, text_fallback = _build_stage_user_input(payload_json, reference_image_urls)

    result, _used_input, used_fallback = await _run_agent_with_visual_fallback(
        agent,
        user_input,
        text_fallback=text_fallback,
        deps=None,
        usage=usage,
    )
    plan: DirectorStagePlanOut = result.output
    scene = merge_and_sanitize_director_stage(
        plan,
        mode=mode,
        current_scene=current_scene,
    )
    return GeneratedDirectorStage(
        scene=scene,
        summary=plan.summary.strip() or "已完成 3D 舞台搭建",
        used_vision_fallback=used_fallback,
    )
