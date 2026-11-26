"""The tools: what each one asks for, and the prompt it writes.

A tool is data, not a window. The page in app/ui/tool_page.py is built from
these fields, and app/edit.py turns the answers into workflow values, so adding
a tool is one entry here plus its workflow in app/workflows/build.py.

The prompts follow the wording on AusBoss's LoRA cards where one exists - the
LoRAs were trained on those sentences, and a paraphrase works less well.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.i18n import N
from app.workflows.build import KLEIN, QWEN, UNLIMITED_NEGATIVE

ENGINE_LABELS = {QWEN: "Qwen Image 2.1", KLEIN: "FLUX 3 Klein"}

#: How a tool uses a mask.
NO_MASK = "none"
#: Paint or name the area; nothing marked means the whole picture.
OPTIONAL_MASK = "optional"


@dataclass
class Field:
    key: str
    label: str
    #: "text", "line", "choice", "multi", "slider", "switch"
    kind: str
    default: object = ""
    options: tuple = ()
    #: slider only: (minimum, maximum, step)
    limits: tuple = (0.0, 1.0, 0.1)
    hint: str = ""
    #: Only shown for these engines; empty means all.
    engines: tuple = ()
    #: Only shown while another choice field has this value: (key, value).
    show_when: tuple = ()


@dataclass
class Tool:
    key: str
    title: str
    icon: str
    blurb: str
    engines: tuple[str, ...]
    #: (binding key, label) for each picture, in order.
    images: tuple[tuple[str, str], ...]
    fields: tuple[Field, ...]
    prompt: Callable[[dict], str]
    mask: str = NO_MASK
    #: What "Mask by name" starts out as.
    mask_name: str = ""
    #: Extra workflow values worked out from the answers (sizes, switches),
    #: given the answers, the engine and the pictures (binding key -> file).
    extra: Callable[..., dict] = lambda values, engine, images=None: {}
    #: Answers that must not be empty, with the message when one is.
    required: tuple[tuple[str, str], ...] = ()
    #: When set, "Name it" takes the name from this field instead of its own
    #: box - for a tool whose prompt needs the name anyway.
    mask_from_field: str = ""
    #: Starts on "Name it" rather than "Paint it".
    name_first: bool = False
    #: A mask is needed: "nothing painted" may not mean the whole picture.
    mask_required: bool = False
    #: Nothing painted means "nothing extra", not "the whole picture" - for a
    #: tool that finds the area itself and the brush only adds to it.
    unpainted_is_empty: bool = False
    #: Every picture may be left out (Unlimited: references are optional).
    optional_images: bool = False
    #: Offers "Name it" (SAM 3.1) beside the brush.
    allow_name: bool = True
    #: The hint under the brush, when the usual one does not fit.
    paint_hint: str = ""
    #: Further checks on the answers and pictures; returns a problem or "".
    check: Callable[..., str] = lambda values, images: ""


KEEP = "Keep everything else exactly the same."

#: The official Qwen Image 2.1 Turbo switch every Qwen tool has.
TURBO_LABEL = N("Turbo (official, 8 steps)")
TURBO_HINT = N("Comfy-Org's Turbo LoRA with its 8-step sampler: about three times "
               "faster, with a little less detail.")


# --- Restore + Upscale -----------------------------------------------------

RESTORE_PROMPTS = {
    "photo": ("Restore the photo: remove blur, noise and compression artifacts and "
              "recover sharp, natural detail, keeping the same composition, people "
              "and colors."),
    "old": ("Restore the old photo: remove scratches, dust, fading and grain and "
            "recover sharp, natural detail and color, keeping the same composition "
            "and people."),
}


def _restore_extra(values: dict, engine: str, images=None) -> dict:
    extra = {
        "megapixels": float(values.get("megapixels", 4.0)),
        "lora_restore_strength": float(values.get("strength", 1.0)),
    }
    if engine == QWEN:
        turbo = bool(values.get("turbo", True))
        extra["use_turbo"] = turbo
        extra["steps"] = 8 if turbo else 25
    else:
        extra["steps"] = 8
    return extra


RESTORE = Tool(
    key="restore",
    title=N("Restore + Upscale"),
    icon="✨",
    blurb=N("Clean up a blurry, noisy or old photo and enlarge it. Big pictures "
            "are redrawn in tiles, so up to 8 megapixels fits on one card."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Photo")),),
    fields=(
        Field("kind", N("The photo is"), "choice", "photo",
              options=(("photo", N("A recent photo (blur, noise, JPEG)")),
                       ("old", N("An old print (scratches, dust, fading)")))),
        Field("megapixels", N("Finished size (megapixels)"), "slider", 4.0,
              limits=(1.0, 8.0, 0.5)),
        Field("strength", N("Restore strength"), "slider", 1.0, limits=(0.3, 1.2, 0.05),
              hint=N("Lower it for a very blurry photo, or for more of the model's own texture.")),
        Field("turbo", TURBO_LABEL, "switch", True, engines=(QWEN,), hint=TURBO_HINT),
    ),
    prompt=lambda v: RESTORE_PROMPTS.get(v.get("kind", "photo"), RESTORE_PROMPTS["photo"]),
    extra=_restore_extra,
)


# --- Edit one spot ---------------------------------------------------------

def _region_extra(values: dict, engine: str, images=None) -> dict:
    return {"megapixels": float(values.get("megapixels", 1.5))}


REGION_SIZE = Field("megapixels", N("Working size (megapixels)"), "slider", 1.5,
                    limits=(0.5, 2.5, 0.25),
                    hint=N("The marked area is cut out and drawn at this size."))

EDIT_SPOT = Tool(
    key="edit_spot",
    title=N("Edit one spot"),
    icon="\U0001F58C",
    blurb=N("Paint over a part of the picture, or type its name, and say what it "
            "should become. Everything outside it keeps its original pixels."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Photo")),),
    mask=OPTIONAL_MASK,
    mask_name="the cup",
    fields=(
        Field("instruction", N("What should change"), "text", "",
              hint=N("For example: Replace the cup with a glass of orange juice.")),
        REGION_SIZE,
    ),
    prompt=lambda v: f"{v.get('instruction', '').strip()} {KEEP}".strip(),
    extra=_region_extra,
    required=(("instruction", N("Say what should change.")),),
)


# --- Change words ----------------------------------------------------------

def _words_prompt(v: dict) -> str:
    old = v.get("old_text", "").strip()
    new = v.get("new_text", "").strip()
    style = ("Keep the same font, size, color, perspective and lighting as the "
             "original lettering.")
    if old:
        return f'Replace the text "{old}" with "{new}". {style} {KEEP}'
    return f'Change the text to "{new}". {style} {KEEP}'


CHANGE_WORDS = Tool(
    key="change_words",
    title=N("Change words"),
    icon="\U0001F524",
    blurb=N("Rewrite the words on a sign, a poster, a label or a quote, in the "
            "same lettering. Mark the words to be sure only they change."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Picture")),),
    mask=OPTIONAL_MASK,
    mask_name="the text",
    fields=(
        Field("old_text", N("Words there now"), "line", "",
              hint=N("Optional, but it tells the model which words you mean.")),
        Field("new_text", N("New words"), "line", ""),
        REGION_SIZE,
    ),
    prompt=_words_prompt,
    extra=_region_extra,
    required=(("new_text", N("Type the new words.")),),
)


# --- Character sheet -------------------------------------------------------

VIEWS = (("front", N("Front")), ("three-quarter", N("Three-quarter")),
         ("side", N("Side")), ("back", N("Back")))

SHEET_SHAPES = (("16:9", N("Wide 16:9")), ("21:9", N("Very wide 21:9")),
                ("3:2", N("3:2")), ("1:1", N("Square")))

BACKGROUNDS = (("white", N("Plain white")), ("light gray", N("Light gray")),
               ("studio", N("Soft studio backdrop")))


def sheet_size(shape: str, megapixels: float) -> tuple[int, int]:
    """Width and height for a shape and a pixel budget, both on the 32 grid."""
    w, h = (float(x) for x in shape.split(":"))
    area = megapixels * 1024 * 1024
    height = (area * h / w) ** 0.5
    width = height * w / h
    return int(round(width / 32)) * 32, int(round(height / 32)) * 32


def _sheet_prompt(v: dict) -> str:
    names = dict(VIEWS)
    views = [x for x in (v.get("views") or ["front", "side", "back"]) if x in names]
    listed = ", ".join(f"{x} view" for x in views)
    extra = v.get("notes", "").strip()
    text = (f"Create a character turnaround sheet of the person in image 1: "
            f"{len(views)} full-body views side by side, left to right - {listed}. "
            f"Plain {v.get('background', 'white')} background, even lighting, same "
            f"scale and height in every view, evenly spaced, no text or labels. Keep "
            f"exactly the same face, hair, body, outfit and colors as image 1 in every view.")
    return f"{text} {extra}".strip()


def _sheet_extra(values: dict, engine: str, images=None) -> dict:
    width, height = sheet_size(values.get("shape", "16:9"),
                               float(values.get("megapixels", 1.8)))
    return {"width": width, "height": height}


CHARACTER_SHEET = Tool(
    key="character_sheet",
    title=N("Character sheet"),
    icon="\U0001F9CD",
    blurb=N("Turn one photo of a person into a turnaround sheet: front, side and "
            "back views on one plain background."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Character")),),
    fields=(
        Field("views", N("Views"), "multi", ["front", "three-quarter", "side", "back"],
              options=VIEWS),
        Field("background", N("Background"), "choice", "white", options=BACKGROUNDS),
        Field("shape", N("Sheet shape"), "choice", "16:9", options=SHEET_SHAPES),
        Field("megapixels", N("Size (megapixels)"), "slider", 1.8, limits=(1.0, 3.0, 0.1)),
        Field("notes", N("Anything else"), "line", "",
              hint=N("Optional, for example: arms relaxed at the sides.")),
    ),
    prompt=_sheet_prompt,
    extra=_sheet_extra,
)


# --- Outfit swap -----------------------------------------------------------

def _outfit_prompt(v: dict) -> str:
    outfit = v.get("outfit", "").strip() or "outfit"
    return (f"Dress the person in image 1 in the {outfit} shown in image 2. Keep "
            f"their face, hair, pose, body shape and the background exactly the same.")


OUTFIT_SWAP = Tool(
    key="outfit_swap",
    title=N("Outfit swap"),
    icon="\U0001F457",
    blurb=N("Dress the person in the first picture in the clothes from the second. "
            "Uses AusBoss's Outfit Swap LoRA, so the face and the pose stay put."),
    engines=(QWEN,),
    images=(("image_in", N("Person")), ("image_in_2", N("Outfit"))),
    mask=OPTIONAL_MASK,
    mask_name="the clothes",
    fields=(
        Field("outfit", N("The outfit, in a few words"), "line", "",
              hint=N("For example: red leather jacket and black jeans.")),
        REGION_SIZE,
    ),
    prompt=_outfit_prompt,
    extra=_region_extra,
)


# --- Person swap -----------------------------------------------------------

def _person_prompt(v: dict) -> str:
    who = v.get("who", "").strip() or "the person"
    keep = ("Keep the pose, the clothes, the lighting and the background of image 1."
            if v.get("keep_outfit", True) else
            "Keep the pose, the lighting and the background of image 1, and dress them "
            "as in image 2.")
    return (f"Replace {who} in image 1 with the person from image 2, keeping the "
            f"face and identity of image 2 exactly. {keep}")


PERSON_SWAP = Tool(
    key="person_swap",
    title=N("Person swap"),
    icon="\U0001F465",
    blurb=N("Put someone else into a photo. Mark who to replace, or name them, "
            "and the rest of the scene stays as it was."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Scene")), ("image_in_2", N("New person"))),
    mask=OPTIONAL_MASK,
    mask_name="the person",
    fields=(
        Field("who", N("Who to replace"), "line", "",
              hint=N("Optional, for example: the man on the left.")),
        Field("keep_outfit", N("Keep the clothes from the scene"), "switch", True),
        REGION_SIZE,
    ),
    prompt=_person_prompt,
    extra=_region_extra,
)


# --- Outpaint --------------------------------------------------------------

#: The new shape. "zoom" keeps the shape and adds a margin all round.
OUTPAINT_SHAPES = (("16:9", N("Wide 16:9")), ("9:16", N("Tall 9:16")),
                   ("21:9", N("Very wide 21:9")), ("4:3", N("4:3")), ("3:4", N("3:4")),
                   ("3:2", N("3:2")), ("2:3", N("2:3")), ("1:1", N("Square")),
                   ("zoom", N("Same shape, zoomed out")))

POSITIONS = (("center", N("In the middle")), ("left", N("At the left")),
             ("right", N("At the right")), ("top", N("At the top")),
             ("bottom", N("At the bottom")))

OUTPAINT_INSTRUCTION = (
    "Write the text-to-image prompt that would generate this exact picture. One "
    "paragraph of 50 to 90 words. Begin with the medium and style in a few words, "
    "such as \"Photograph\", \"Smartphone photo\", \"Anime illustration\", \"Oil "
    "painting\" or \"3D render\". Then describe the subject, the setting, and what "
    "fills every part of the frame from edge to edge, including the background and "
    "the areas near the borders. Any flat mid-gray parts, such as corners or a "
    "background, are blank space that will be painted to continue the scene: "
    "describe the scene as if it filled the whole frame, and don't describe a "
    "border, frame or vignette around it. Include materials, colours, lighting, "
    "time of day, camera angle and framing. Quote any readable text exactly. Use "
    "plain factual language; do not start with 'The image' or 'This picture' and "
    "do not give opinions. Output only the prompt.")


def outpaint_pads(width: int, height: int, shape: str, position: str,
                  amount: float = 0.5) -> dict:
    """How many pixels to add on each side of a width x height picture."""
    pads = {"left": 0, "top": 0, "right": 0, "bottom": 0}
    if shape == "zoom":
        across, down = round(width * amount), round(height * amount)
        horizontal = vertical = True
    else:
        a, b = (float(x) for x in shape.split(":"))
        across = max(0, round(height * a / b) - width)
        down = max(0, round(width * b / a) - height)
        horizontal, vertical = across > 0, down > 0
        if horizontal and vertical:          # never both: only one side is short
            down = 0
    if across:
        if position == "left":
            pads["right"] = across
        elif position == "right":
            pads["left"] = across
        else:
            pads["left"] = across // 2
            pads["right"] = across - across // 2
    if down:
        if position == "top":
            pads["bottom"] = down
        elif position == "bottom":
            pads["top"] = down
        else:
            pads["top"] = down // 2
            pads["bottom"] = down - down // 2
    return pads


def _picture_size(images) -> tuple[int, int] | None:
    path = (images or {}).get("image_in")
    if not path:
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except OSError:
        return None


def _outpaint_extra(values: dict, engine: str, images=None) -> dict:
    extra = {"megapixels": float(values.get("megapixels", 1.0))}
    size = _picture_size(images)
    if size:
        pads = outpaint_pads(*size, values.get("shape", "16:9"),
                             values.get("position", "center"),
                             float(values.get("amount", 0.5)))
        extra.update({f"pad_{side}": n for side, n in pads.items()})
    return extra


def _outpaint_prompt(v: dict) -> str:
    what = v.get("what", "").strip()
    if what:
        return f"{OUTPAINT_INSTRUCTION} Also include in the prompt: {what}"
    return OUTPAINT_INSTRUCTION


def _outpaint_check(values: dict, images) -> str:
    from app.i18n import t
    size = _picture_size(images)
    if not size:
        return ""
    pads = outpaint_pads(*size, values.get("shape", "16:9"),
                         values.get("position", "center"),
                         float(values.get("amount", 0.5)))
    if not any(pads.values()):
        return t("The picture already has that shape - pick another, or zoom out.")
    return ""


OUTPAINT = Tool(
    key="outpaint",
    title=N("Outpaint"),
    icon="\U0001F5BC",
    blurb=N("Extend a picture on any side - a wallpaper for any screen. The model "
            "describes your picture, paints the new area to match, and your own "
            "pixels go back on top."),
    engines=(QWEN, KLEIN),
    images=(("image_in", N("Picture")),),
    fields=(
        Field("shape", N("New shape"), "choice", "16:9", options=OUTPAINT_SHAPES),
        Field("position", N("Where your picture sits"), "choice", "center",
              options=POSITIONS),
        Field("amount", N("How far to zoom out"), "slider", 0.5, limits=(0.1, 1.0, 0.05),
              hint=N("0.5 adds half the picture's size. Much more than that in one run "
                     "can paint a second scene - run again on the result instead."),
              show_when=("shape", "zoom")),
        Field("what", N("What goes there"), "line", "",
              hint=N("Optional, for example: she wears blue jeans.")),
        Field("megapixels", N("Finished size (megapixels)"), "slider", 1.0,
              limits=(0.5, 2.5, 0.25)),
    ),
    prompt=_outpaint_prompt,
    extra=_outpaint_extra,
    check=_outpaint_check,
)


# --- Cut out + Remove ------------------------------------------------------

def _cutout_prompt(v: dict) -> str:
    thing = v.get("what", "").strip() or "the object"
    leave = v.get("leave", "").strip() or "the background that would be behind"
    return (f"Take {thing} out of the picture completely, along with anything worn, "
            f"held or carried, and the shadow and reflection left behind. No part of "
            f"{thing} may remain. Fill the space with {leave}. Keep everything else "
            f"exactly the same.")


def _cutout_extra(values: dict, engine: str, images=None) -> dict:
    turbo = bool(values.get("turbo", True))
    return {"megapixels": float(values.get("megapixels", 1.5)),
            "use_turbo": turbo, "steps": 8 if turbo else 25}


CUTOUT = Tool(
    key="cutout",
    title=N("Cut out + Remove"),
    icon="✂",
    blurb=N("Name a thing in your picture. You get it as a transparent PNG, and "
            "your picture with it gone - shadow and reflection too. The two line "
            "up, so you can move it or put something else behind it."),
    engines=(QWEN,),
    images=(("image_in", N("Picture")),),
    mask=OPTIONAL_MASK,
    mask_from_field="what",
    name_first=True,
    mask_required=True,
    fields=(
        Field("what", N("What to lift out"), "line", "",
              hint=N("Name it the way you would point at it: the dog, the woman "
                     "on the left.")),
        Field("leave", N("What to leave in its place"), "line", "",
              hint=N("Optional. Leave it empty to just take the thing out.")),
        Field("megapixels", N("Working size (megapixels)"), "slider", 1.5,
              limits=(1.0, 2.5, 0.25)),
        Field("turbo", TURBO_LABEL, "switch", True, engines=(QWEN,), hint=TURBO_HINT),
    ),
    prompt=_cutout_prompt,
    extra=_cutout_extra,
    required=(("what", N("Say what to lift out.")),),
)


# --- Remove watermark ------------------------------------------------------

WATERMARK_PROMPT = (
    "Edit <image1>: remove the watermarks: every semi-transparent or overlaid text, "
    "logo and website address that was added on top of the photo. Restore what is "
    "underneath them. Keep everything else exactly the same.")


def _watermark_prompt(v: dict) -> str:
    extra = v.get("also", "").strip()
    if extra:
        return WATERMARK_PROMPT.replace(
            " Restore what", f" Also remove {extra}. Restore what")
    return WATERMARK_PROMPT


def _watermark_extra(values: dict, engine: str, images=None) -> dict:
    return {"sensitivity": float(values.get("sensitivity", 0.05)),
            "resolution": 1536 if values.get("detail") else 1024,
            "only_painted": bool(values.get("only_painted", False))}


def _watermark_check(values: dict, images) -> str:
    from app.i18n import t
    if values.get("only_painted") and not values.get("_has_mask"):
        return t("\"Only what I paint\" is on - paint over the watermark first.")
    return ""


WATERMARK = Tool(
    key="watermark",
    title=N("Remove watermark"),
    icon="\U0001F9FD",
    blurb=N("Take watermarks, logos and website addresses off a photo. Qwen draws "
            "the photo without them, then only what changed is pasted back onto "
            "your original - every other pixel, and the full size, stay yours."),
    engines=(QWEN,),
    images=(("image_in", N("Photo")),),
    mask=OPTIONAL_MASK,
    unpainted_is_empty=True,
    allow_name=False,
    paint_hint=N("Optional: paint over anything the first run left behind, then run "
                 "again. Painted areas are added to what is found automatically."),
    fields=(
        Field("also", N("Anything else to remove"), "line", "",
              hint=N("Optional, for example: the date stamp in the corner.")),
        Field("sensitivity", N("Sensitivity"), "slider", 0.05, limits=(0.01, 0.2, 0.01),
              hint=N("Lower replaces more. 0.05 catches faint marks on a smooth sky "
                     "and leaves foliage and hair alone.")),
        Field("detail", N("More detail for big photos (about 3x slower)"), "switch", False),
        Field("only_painted", N("Only what I paint"), "switch", False,
              hint=N("Use it when the automatic pass also removes text that belongs "
                     "in the picture, like a print on a T-shirt or a sign.")),
    ),
    prompt=_watermark_prompt,
    extra=_watermark_extra,
    check=_watermark_check,
)


# --- Qwen-Image-2.1-Unlimited ----------------------------------------------

UNLIMITED_SHAPES = (("16:9", N("Wide 16:9")), ("9:16", N("Tall 9:16")),
                    ("21:9", N("Very wide 21:9")), ("3:2", N("3:2")), ("2:3", N("2:3")),
                    ("1:1", N("Square")), ("picture", N("Same as picture 1")))


def _unlimited_extra(values: dict, engine: str, images=None) -> dict:
    shape = values.get("shape", "16:9")
    extra = {"steps": int(round(float(values.get("steps", 25)))),
             "use_omni": bool(values.get("omni", True)),
             "use_canvas": shape != "picture",
             "negative": values.get("negative", "")}
    if shape != "picture":
        extra["width"], extra["height"] = sheet_size(shape, float(values.get("megapixels", 1.5)))
    return extra


def _unlimited_check(values: dict, images) -> str:
    from app.i18n import t
    if values.get("shape") == "picture" and not (images or {}).get("image_in"):
        return t("\"Same as picture 1\" needs a picture 1.")
    return ""


UNLIMITED = Tool(
    key="unlimited",
    title=N("Qwen-Image-2.1-Unlimited"),
    icon="♾",
    blurb=N("Write what you want and give up to ten pictures to work from - a "
            "face, a product, a place. Call them <image 1>, <image 2> and so on in "
            "the prompt. Uses chatrlabs' Qwen Image 2.1 step90000 model."),
    engines=(QWEN,),
    images=tuple(("image_in" if i == 1 else f"image_in_{i}", N("Picture {n}"))
                 for i in range(1, 11)),
    optional_images=True,
    fields=(
        Field("prompt", N("Prompt"), "text", "",
              hint=N("For example: <image 1> as a superhero above a city at night, "
                     "holding the can from <image 2>.")),
        Field("negative", N("Negative prompt"), "text", UNLIMITED_NEGATIVE),
        Field("shape", N("Canvas"), "choice", "16:9", options=UNLIMITED_SHAPES),
        Field("megapixels", N("Size (megapixels)"), "slider", 1.5, limits=(0.5, 3.0, 0.1)),
        Field("steps", N("Steps"), "slider", 25, limits=(8, 40, 1)),
        Field("omni", N("Omni Turbo LoRA"), "switch", True),
    ),
    prompt=lambda v: v.get("prompt", "").strip(),
    extra=_unlimited_extra,
    check=_unlimited_check,
    required=(("prompt", N("Write a prompt.")),),
)


def _with_turbo(tool: Tool) -> Tool:
    """Give every Qwen tool the official Turbo switch, if it has none yet."""
    if QWEN not in tool.engines or any(f.key == "turbo" for f in tool.fields):
        return tool
    tool.fields = tool.fields + (
        Field("turbo", TURBO_LABEL, "switch", False, engines=(QWEN,), hint=TURBO_HINT),)
    return tool


TOOLS: tuple[Tool, ...] = tuple(_with_turbo(t) for t in (
    RESTORE, WATERMARK, EDIT_SPOT, CHANGE_WORDS, CUTOUT, OUTPAINT, CHARACTER_SHEET,
    OUTFIT_SWAP, PERSON_SWAP)) + (UNLIMITED,)
BY_KEY = {tool.key: tool for tool in TOOLS}


def defaults(tool: Tool) -> dict:
    return {f.key: (list(f.default) if isinstance(f.default, list) else f.default)
            for f in tool.fields}
