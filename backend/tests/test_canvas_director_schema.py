import pytest
from pydantic import ValidationError

from app.modules.canvas.schemas import CanvasGraphPayload, CanvasUpdateRequest


def test_canvas_graph_accepts_director_node_and_export_meta():
    req = CanvasUpdateRequest.model_validate(
        {
            "expectedVersion": 1,
            "graphData": {
                "nodes": [
                    {
                        "id": "director-1",
                        "type": "director",
                        "position": {"x": 120, "y": 80},
                        "data": {
                            "title": "3D 导演台",
                            "directorScene": {
                                "schemaVersion": 1,
                                "aspectRatio": "16:9",
                                "activeCameraId": "cam-1",
                                "previewUrl": "https://image.nodepass.net/framedrama/1/images/shot.png",
                                "environment": {
                                    "skyColor": "#141821",
                                    "panoramaUrl": "https://image.nodepass.net/framedrama/1/images/pano.png",
                                    "panoramaRotationY": 0,
                                    "panoramaRadius": 30,
                                },
                                "characters": [],
                                "props": [],
                                "cameras": [],
                                "shots": [
                                    {
                                        "id": "s1",
                                        "cameraId": "cam-1",
                                        "name": "机位1-截图01",
                                        "previewUrl": "https://image.nodepass.net/framedrama/1/images/s1.png",
                                        "aspectRatio": "16:9",
                                        "createdAt": "2026-12-16T00:00:00Z",
                                    }
                                ],
                            },
                        },
                    },
                    {
                        "id": "vid-1",
                        "type": "video",
                        "position": {"x": 520, "y": 80},
                        "data": {
                            "title": "导演台运镜导出",
                            "media": {
                                "url": "https://image.nodepass.net/framedrama/1/videos/previs.mp4",
                                "name": "previs.mp4",
                            },
                            "directorMeta": {
                                "sourceNodeId": "director-1",
                                "exportKind": "animation",
                                "cameraName": "机位1",
                                "aspectRatio": "16:9",
                                "fov": 50,
                                "motionPreset": "dolly_in",
                                "durationSeconds": 5,
                                "characterNames": ["角色A"],
                            },
                        },
                    },
                ],
                "edges": [{"id": "e1", "source": "director-1", "target": "vid-1"}],
            },
        }
    )
    assert req.graph_data is not None
    assert req.graph_data.nodes[0].type == "director"
    dumped = req.graph_data.model_dump(by_alias=True, exclude_none=True)
    assert dumped["nodes"][0]["data"]["directorScene"]["aspectRatio"] == "16:9"
    assert dumped["nodes"][1]["data"]["directorMeta"]["motionPreset"] == "dolly_in"


@pytest.mark.parametrize(
    "bad_scene",
    [
        {"previewUrl": "data:image/png;base64,abc"},
        {"environment": {"panoramaUrl": "blob:https://example.com/123"}},
        {"shots": [{"previewUrl": "data:image/jpeg;base64,xyz"}]},
        {"padding": "x" * (130 * 1024)},
    ],
)
def test_canvas_director_scene_rejects_temp_urls_and_oversized_payload(bad_scene: dict):
    with pytest.raises(ValidationError):
        CanvasGraphPayload.model_validate(
            {
                "nodes": [
                    {
                        "id": "director-1",
                        "type": "director",
                        "position": {"x": 0, "y": 0},
                        "data": {"directorScene": bad_scene},
                    }
                ],
                "edges": [],
            }
        )


def test_canvas_director_meta_rejects_oversized_payload():
    with pytest.raises(ValidationError):
        CanvasGraphPayload.model_validate(
            {
                "nodes": [
                    {
                        "id": "vid-1",
                        "type": "video",
                        "position": {"x": 0, "y": 0},
                        "data": {"directorMeta": {"note": "x" * 5000}},
                    }
                ],
                "edges": [],
            }
        )
