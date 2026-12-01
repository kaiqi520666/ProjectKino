"""Scene-agnostic 2x2 multi-view camera-orbit prompt builder (zero LLM)."""

from __future__ import annotations

DEFAULT_SCENE_VIEWS_MODEL_ID = "gpt-image-2.6-sunburst"
DEFAULT_SCENE_VIEWS_TIER = "2k"

SCENE_VIEWS_2X2_UNIVERSAL_PROMPT = (
    "Using Reference Image 1 as the exact visual baseline for location, scale, materials, "
    "lighting, color grading, and art style, generate a borderless 2x2 grid contact sheet "
    "divided only by razor-thin pure black crosshairs into four equal-sized empty-scene panels "
    "showing four distinct camera positions of the exact same physical space. Move only the "
    "virtual camera while keeping the physical environment unchanged. Strictly no people, no "
    "silhouettes, no text, no labels, no watermarks.\n\n"
    "Top-Left Panel (Master View): Exact same camera position, framing, and composition as "
    "Reference Image 1.\n\n"
    "Top-Right Panel (180-Degree Reverse Angle): Physically relocate the virtual camera to the "
    "far end of the space and turn 180 degrees to look back toward where the original camera "
    "stood. What was straight ahead in Reference Image 1 is now directly behind the lens and "
    "completely out of frame. Straight ahead, organically reveal the previously unseen space "
    "behind the original camera's position, seamlessly continuing the same environment, "
    "materials, and lighting. What was on the right side of Reference Image 1 now sits on the "
    "left side of this frame; what was on the left side of Reference Image 1 now sits on the "
    "right side; and the far end of the central foreground subject from Reference Image 1 is "
    "now closest to the camera in the immediate foreground.\n\n"
    "Bottom-Left Panel (90-Degree Lateral Side View): Orbit the camera 90 degrees horizontally "
    "to shoot straight-on at eye level toward the left side of Reference Image 1. What was on "
    "the left side of Reference Image 1 now fills the center background at its true full scale; "
    "what was straight ahead in Reference Image 1 shifts to the far right edge; the central "
    "subject spans horizontally across the foreground.\n\n"
    "Bottom-Right Panel (45-Degree High-Angle Overview): Keep the exact same horizontal heading "
    "as Reference Image 1, elevate the camera high up and slightly back to a 45-degree downward "
    "wide-angle establishing shot. Maintain the exact same left-to-center-to-right spatial order "
    "as Reference Image 1, revealing the full ground layout, central elements, and overall "
    "spatial continuity."
)


def build_scene_views_2x2_prompt() -> str:
    """Return the universal indoor/outdoor 2x2 scene multi-view camera-orbit prompt."""
    return SCENE_VIEWS_2X2_UNIVERSAL_PROMPT
