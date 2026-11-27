"""EasyAIEdit - photo edits with Qwen Image 2.1 and FLUX 3 Klein, on EasyAI's ComfyUI."""

__version__ = "1.2.0"
APP_NAME = "EasyAIEdit"
VERSION_LABEL = f"v{__version__}"

#: The ComfyUI the workflows are built for: the one EasyAI installs. Older
#: ones lack TextGenerateV2 (0.44+), which Find objects and Outpaint use.
COMFYUI_VERSION = "0.45.0"


def version_tuple(text: str) -> tuple[int, ...]:
    """"0.45.0" -> (0, 45, 0); anything unreadable -> ()."""
    parts = []
    for piece in str(text).strip().lstrip("v").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)
