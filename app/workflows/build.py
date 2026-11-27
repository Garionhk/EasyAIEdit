"""The workflows, written as code rather than exported from the ComfyUI canvas.

Every tool needs the same few pieces - the Qwen or Klein loaders, a mask taken
from a brush or from a name, a crop around that mask and a stitch back - and
building them here keeps the pieces identical across all of them. Exporting
from the canvas would give each workflow its own node numbers and its own
slightly different settings, and a fix in one would never reach the others.

``tools/build_workflows.py`` writes the result to ``workflows/<tool>/<engine>.json``
with a ``.manifest.json`` beside it. Those files are what the program runs, so
they can still be opened, read and changed by hand; this module is only how
they were made.

Node ids are words, not numbers ("sampler", "mask_brush"). ComfyUI accepts any
string, and a manifest that says ``"seed": ["sampler", "seed"]`` can be read
without opening the graph.

Settings follow AusBoss's own example workflows and LoRA cards:
Qwen Image 2.1 at 25 steps (8 with Viggle Turbo), FLUX 3 Klein (distilled) at
16 steps (8 for a restore), CFG 1, euler / simple, denoise 1.
"""
from __future__ import annotations

from dataclasses import dataclass, field

QWEN = "qwen"
KLEIN = "klein"

#: The model files, as ComfyUI lists them (subfolder included). They match
#: what EasyAI Setup puts on disk, so a machine with EasyAI's Qwen 2.1 and
#: Klein groups installed needs nothing more for the plain edits.
QWEN_UNET = "QWEN 2.1\\qwen_image_2.1_int8_convrot.safetensors"
QWEN_CLIP = "QWEN 2.1\\qwen3vl_8b_int8_convrot.safetensors"
QWEN_VAE = "QWEN 2.1\\qwen_image_2.1_vae_bf16.safetensors"

KLEIN_UNET = "Flux 3 Klein\\flux3_image_klein_sd_int8_convrot.safetensors"
KLEIN_CLIP = "Flux 3 Klein\\qwen3vl_4b_int8_convrot.safetensors"
KLEIN_VAE = "Flux 3 Klein\\flux2-vae.safetensors"

#: AusBoss's LoRAs and the official Qwen 2.1 Turbo LoRA, installed by Setup.
LORAS = {
    "restore": {QWEN: "EasyAIEdit\\qwen-image-2.1-restore.safetensors",
                KLEIN: "EasyAIEdit\\flux-3-image-klein-restore.safetensors"},
    "consistency": {QWEN: "EasyAIEdit\\qwen-image-2.1-consistency.safetensors",
                    KLEIN: "EasyAIEdit\\flux-3-image-klein-consistency.safetensors"},
    "outfit": {QWEN: "EasyAIEdit\\qwen-image-2.1-outfit-swap.safetensors"},
    #: Comfy-Org's official Turbo LoRA, used with the Turbo template's sampler.
    "turbo": {QWEN: "EasyAIEdit\\qwen_image_2.1_turbo_lora_avg_rank_178_bf16.safetensors"},
    "outpaint": {QWEN: "EasyAIEdit\\qwen-image-2.1-outpaint-v2.safetensors",
                 KLEIN: "EasyAIEdit\\flux-3-image-klein-outpaint.safetensors"},
}

#: The sigmas of Comfy-Org's Qwen Image 2.1 Turbo template: 8 steps.
TURBO_SIGMAS = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"

#: Qwen-Image-2.1-Unlimited: chatrlabs' step90000 finetune and its Omni Turbo LoRA.
UNLIMITED_UNET = "QWEN 2.1\\qwen-image-2.1-step90000-INT8-ConvRot-comfy.safetensors"
UNLIMITED_LORA = "QWEN 2.1\\chatrlabs-omni-turbo-8step-fp32.safetensors"
UNLIMITED_NEGATIVE = (
    "simplified chinese, wrong characters, extra text, watermark, logo, blurry, lowres, "
    "deformed hands, extra fingers, cartoon, illustration, airbrushed skin, big "
    "voluminous hair, wind-swept hair, lingerie, nudity")

#: How many reference pictures Unlimited takes, as in the sample workflow.
UNLIMITED_PICTURES = 10

#: Strength each LoRA is loaded at, where AusBoss's card says other than 1.0.
LORA_STRENGTH = {("outpaint", KLEIN): 1.5}

#: Mask by Name runs SAM 3.1, loaded as an ordinary checkpoint.
SAM3 = "sam3.1_multiplex_fp16.safetensors"

STEPS = {QWEN: 25, KLEIN: 16}


@dataclass
class Graph:
    """An API-format graph being put together, plus what the app may change."""
    nodes: dict = field(default_factory=dict)
    #: binding key -> [node id, input name]
    bindings: dict = field(default_factory=dict)
    #: switch key -> id of a ComfySwitchNode. The app sets it true or false and
    #: the branch not taken is removed before the graph is sent.
    switches: dict = field(default_factory=dict)

    def add(self, node_id: str, class_type: str, title: str = "", **inputs) -> str:
        if node_id in self.nodes:
            raise ValueError(f"duplicate node id {node_id}")
        self.nodes[node_id] = {
            "class_type": class_type,
            "inputs": inputs,
            "_meta": {"title": title or class_type},
        }
        return node_id

    #: picture bindings that may be left empty (see graph.Workflow.optional)
    optional: list = field(default_factory=list)

    def bind(self, key: str, node_id: str, input_name: str) -> None:
        """Bind a key; binding it again sends the same value to both places."""
        target = [node_id, input_name]
        current = self.bindings.get(key)
        if current is None:
            self.bindings[key] = target
        elif isinstance(current[0], str):
            self.bindings[key] = [current, target]
        else:
            current.append(target)

    def switch(self, key: str, node_id: str, on_true, on_false, default: bool,
               title: str = "") -> list:
        """A switch; a second switch with the same key is flipped with it."""
        self.add(node_id, "ComfySwitchNode", title or key,
                 switch=default, on_true=on_true, on_false=on_false)
        current = self.switches.get(key)
        if current is None:
            self.switches[key] = node_id
        elif isinstance(current, str):
            self.switches[key] = [current, node_id]
        else:
            current.append(node_id)
        return out(node_id)

    def manifest(self, tool: str, engine: str) -> dict:
        manifest = {
            "version": 1,
            "tool": tool,
            "engine": engine,
            "bindings": self.bindings,
            "switches": self.switches,
        }
        if self.optional:
            manifest["optional"] = self.optional
        return manifest


def out(node_id: str, slot: int = 0) -> list:
    """A link to one output of another node."""
    return [node_id, slot]


# --- shared pieces ---------------------------------------------------------

def _loaders(g: Graph, engine: str) -> tuple[list, list, list]:
    """The three loaders. Returns (model, clip, vae)."""
    if engine == QWEN:
        g.add("unet", "UNETLoader", "Qwen Image 2.1",
              unet_name=QWEN_UNET, weight_dtype="default")
        g.add("clip", "CLIPLoader", "Qwen text encoder",
              clip_name=QWEN_CLIP, type="qwen_image", device="default")
        g.add("vae", "VAELoader", "Qwen VAE", vae_name=QWEN_VAE)
    else:
        g.add("unet", "UNETLoader", "FLUX 3 Klein",
              unet_name=KLEIN_UNET, weight_dtype="default")
        g.add("clip", "CLIPLoader", "Klein text encoder",
              clip_name=KLEIN_CLIP, type="flux3", device="default")
        g.add("vae", "VAELoader", "Klein VAE", vae_name=KLEIN_VAE)
    g.bind("model", "unet", "unet_name")
    return out("unet"), out("clip"), out("vae")


def _lora(g: Graph, model: list, name: str, engine: str, on: bool = True) -> list:
    """One LoRA that can be switched off - and is removed from the graph when it is.

    Switchable rather than wired in, so a machine that has not downloaded it
    yet can still run the edit without it instead of having the prompt refused.
    """
    node_id = f"lora_{name}"
    g.add(node_id, "LoraLoaderModelOnly", f"LoRA: {name}", model=model,
          lora_name=LORAS[name][engine],
          strength_model=LORA_STRENGTH.get((name, engine), 1.0))
    g.bind(f"lora_{name}_strength", node_id, "strength_model")
    return g.switch(f"use_{name}", f"use_{name}", out(node_id), model, on,
                    title=f"Use {name} LoRA")


def _model(g: Graph, engine: str, model: list, loras: tuple[str, ...],
           turbo: bool = True) -> list:
    """The diffusion model with its LoRAs, ready for the sampler.

    Every Qwen graph gets the official Turbo LoRA last, switched off by
    default: ``use_turbo`` turns it on together with the 8-step sampler that
    _sample builds beside the normal one.
    """
    for name in loras:
        model = _lora(g, model, name, engine)
    if engine == QWEN and turbo and "turbo" not in loras:
        model = _lora(g, model, "turbo", engine, on=False)
    if engine == QWEN:
        # AusBoss puts the cache after the LoRAs: it caches the patched model.
        g.add("cache", "QwenImage21Cache", model=model, device="auto", dtype="default")
        model = out("cache")
    return model


def _image(g: Graph, node_id: str, key: str, title: str) -> list:
    g.add(node_id, "LoadImage", title, image="example.png")
    g.bind(key, node_id, "image")
    return out(node_id)


def _mask(g: Graph, image: list) -> list:
    """The area to change: painted with the brush, or found by name.

    Brush: the app uploads a black-and-white PNG (all white when nothing was
    painted, so "no mask" means "the whole picture"). Name: SAM 3.1 finds it.
    """
    g.add("mask_file", "LoadImage", "Painted mask", image="mask.png")
    g.bind("mask_in", "mask_file", "image")
    g.add("mask_brush", "ImageToMask", "Mask from the brush",
          image=out("mask_file"), channel="red")

    g.add("sam3", "CheckpointLoaderSimple", "SAM 3.1", ckpt_name=SAM3)
    g.add("mask_name", "AUSBOSS_NODES_MaskByName", "Mask by Name",
          image=image, model=out("sam3", 0), clip=out("sam3", 1),
          name="the person", several="all of them", grow=0, soften=0.0,
          if_nothing="stop the run", preview=False, threshold=0.5,
          fill_holes=True, free_vram=True)
    g.bind("mask_text", "mask_name", "name")
    g.bind("mask_several", "mask_name", "several")

    return g.switch("mask_by_name", "mask_source", out("mask_name"),
                    out("mask_brush"), False, title="Brush or name")


def _crop(g: Graph, image: list, mask: list) -> tuple[list, list, list]:
    """Cut out the area around the mask, at the size the model works best at.

    Returns (crop, crop mask, stitcher). Values from AusBoss's Qwen 2.1
    Inpaint example.
    """
    g.add("crop", "AUSBOSS_NODES_CropForInpaint", "Crop around the mask",
          image=image, mask=mask, context_factor=1.6, blend_pixels=8,
          output_multiple=32, target_width=0, target_height=0, mask_grow=8,
          mask_blur=0.0, invert_mask=False, context_pixels=0,
          target_megapixels=1.5, rescale_algorithm="bicubic",
          extend_left=0, extend_right=0, extend_up=0, extend_down=0,
          keep_inside=True)
    g.bind("megapixels", "crop", "target_megapixels")
    g.bind("grow", "crop", "mask_grow")
    return out("crop", 0), out("crop", 1), out("crop", 2)


def _encode(g: Graph, engine: str, clip: list, vae: list,
            images: list[list]) -> tuple[list, list, list]:
    """The prompt plus the reference pictures. Returns (positive, negative, latent).

    The latent is the encoder's own, at the first picture's size - the one
    AusBoss's cards say to sample on, because any other size makes the model
    zoom.
    """
    if engine == QWEN:
        refs = {f"images.image_{i + 1}": img for i, img in enumerate(images)}
        g.add("encode", "TextEncodeQwenImage21", "Prompt + pictures",
              clip=clip, prompt="", negative_prompt="", resolution=0, vae=vae, **refs)
        g.bind("prompt", "encode", "prompt")
        return out("encode", 0), out("encode", 1), out("encode", 2)

    g.add("text", "CLIPTextEncode", "Prompt", clip=clip, text="")
    g.bind("prompt", "text", "text")
    g.add("negative", "ConditioningZeroOut", conditioning=out("text"))
    refs = {f"images.image{i}": img for i, img in enumerate(images)}
    g.add("encode", "ReferenceMultiLatent", "Reference pictures",
          positive=out("text"), negative=out("negative"), vae=vae,
          resolution="keep resolution", **refs)
    return out("encode", 0), out("encode", 1), out("encode", 2)


def _sample(g: Graph, engine: str, model: list, positive: list, negative: list,
            latent: list, steps: int | None = None) -> list:
    g.add("sampler", "KSampler", "Sampler", model=model, positive=positive,
          negative=negative, latent_image=latent, seed=1, steps=steps or STEPS[engine],
          cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    g.bind("seed", "sampler", "seed")
    g.bind("steps", "sampler", "steps")
    if "lora_turbo" not in g.nodes:
        return out("sampler")

    # The official Turbo template's sampler: eight fixed sigmas, CFG 1. It
    # sits beside the normal sampler; "use_turbo" picks one and turns the
    # Turbo LoRA on with it, and the other path is pruned before sending.
    g.add("turbo_noise", "RandomNoise", "Turbo noise", noise_seed=1)
    g.bind("seed", "turbo_noise", "noise_seed")
    g.add("turbo_select", "KSamplerSelect", sampler_name="euler")
    g.add("turbo_sigmas", "ManualSigmas", "Turbo: 8 steps", sigmas=TURBO_SIGMAS)
    g.add("turbo_guider", "CFGGuider", model=model, positive=positive,
          negative=negative, cfg=1.0)
    g.add("turbo_sampler", "SamplerCustomAdvanced", "Turbo sampler",
          noise=out("turbo_noise"), guider=out("turbo_guider"),
          sampler=out("turbo_select"), sigmas=out("turbo_sigmas"), latent_image=latent)
    return g.switch("use_turbo", "turbo_path", out("turbo_sampler"), out("sampler"),
                    False, title="Turbo or normal sampler")


def _decode(g: Graph, engine: str, samples: list, vae: list) -> list:
    g.add("decode", "VAEDecode", samples=samples, vae=vae)
    if engine == QWEN:
        # The Qwen 2.1 VAE decodes RGBA; everything downstream wants RGB.
        g.add("rgb", "SplitImageWithAlpha", "Drop the alpha", image=out("decode"))
        return out("rgb")
    return out("decode")


def _save(g: Graph, image: list, tool: str) -> None:
    g.add("save", "SaveImage", "Save", images=image,
          filename_prefix=f"EasyAIEdit/{tool}")
    g.bind("output", "save", "filename_prefix")


# --- the tools -------------------------------------------------------------

def region_edit(tool: str, engine: str, refs: tuple[str, ...] = (),
                loras: tuple[str, ...] = ("consistency",)) -> Graph:
    """Change one area and put back every pixel outside it.

    Used by Edit one spot, Change words, Outfit swap and Person swap: they
    differ only in how many extra pictures they take and how the prompt reads.
    ``refs`` names the extra pictures, in order (image 2, image 3...).
    """
    g = Graph()
    model, clip, vae = _loaders(g, engine)
    model = _model(g, engine, model, loras)
    photo = _image(g, "photo", "image_in", "Photo")
    mask = _mask(g, photo)
    crop, crop_mask, stitcher = _crop(g, photo, mask)

    pictures = [crop]
    for i, label in enumerate(refs, start=2):
        pictures.append(_image(g, f"ref_{i}", f"image_in_{i}", label))

    positive, negative, latent = _encode(g, engine, clip, vae, pictures)
    if engine == QWEN:
        # AusBoss's Qwen inpaint: noise only inside the mask.
        g.add("encode_crop", "VAEEncode", "Crop to latent", pixels=crop, vae=vae)
        g.add("noise_mask", "SetLatentNoiseMask", "Only inside the mask",
              samples=out("encode_crop"), mask=crop_mask)
        latent = out("noise_mask")
    # Klein ignores the edit under a noise mask and redraws what was there, so
    # it draws the whole crop on its own latent; the stitch below still puts
    # back every pixel outside the mask.
    samples = _sample(g, engine, model, positive, negative, latent)
    edited = _decode(g, engine, samples, vae)

    g.add("stitch", "AUSBOSS_NODES_StitchInpaint", "Put the original back",
          stitcher=stitcher, inpainted=edited, fix_edge_halo=True,
          color_match=0.0, seam="classic")
    _save(g, out("stitch"), tool)
    return g


def restore(engine: str) -> Graph:
    """Enlarge in tiles and redraw each one with the Restore LoRA."""
    g = Graph()
    model, clip, vae = _loaders(g, engine)
    loras = ("restore", "turbo") if engine == QWEN else ("restore",)
    model = _model(g, engine, model, loras)
    photo = _image(g, "photo", "image_in", "Photo")

    g.add("tiles", "AUSBOSS_NODES_TiledUpscale", "Cut into tiles",
          image=photo, megapixels=4.0, tile_megapixels=2.0, overlap=128,
          multiple=32, max_growth=8.0)
    g.bind("megapixels", "tiles", "megapixels")

    positive, negative, latent = _encode(g, engine, clip, vae, [out("tiles")])
    samples = _sample(g, engine, model, positive, negative, latent, steps=8)
    redrawn = _decode(g, engine, samples, vae)

    g.add("join", "AUSBOSS_NODES_TiledUpscaleStitch", "Join the tiles",
          tiles=redrawn, stitcher=out("tiles", 1), keep_colors=1.0)
    g.bind("keep_colors", "join", "keep_colors")
    _save(g, out("join"), "restore")
    return g


def character_sheet(engine: str) -> Graph:
    """A new, wider picture drawn from one photo of the character."""
    g = Graph()
    model, clip, vae = _loaders(g, engine)
    model = _model(g, engine, model, ())
    photo = _image(g, "photo", "image_in", "Character")
    positive, negative, _ = _encode(g, engine, clip, vae, [photo])

    empty = "EmptyLatentImage" if engine == QWEN else "EmptyFlux2LatentImage"
    g.add("canvas", empty, "Sheet size", width=1824, height=1024, batch_size=1)
    g.bind("width", "canvas", "width")
    g.bind("height", "canvas", "height")

    samples = _sample(g, engine, model, positive, negative, out("canvas"))
    _save(g, _decode(g, engine, samples, vae), "character_sheet")
    return g


def mask_preview() -> Graph:
    """Just the mask, so a name can be checked before a full edit is spent on it."""
    g = Graph()
    photo = _image(g, "photo", "image_in", "Photo")
    mask = _mask(g, photo)
    g.add("show", "MaskToImage", "Mask as a picture", mask=mask)
    _save(g, out("show"), "mask_preview")
    return g


def _caption_clip(g: Graph, engine: str) -> list:
    """The vision-language model that reads a picture and writes about it.

    Qwen 2.1's text encoder is Qwen3-VL 8B and talks as it is. Klein's is
    Qwen3-VL 4B, which AusBoss loads a second time as "krea2" to make it
    generate text - the flux3 loader only encodes.
    """
    if engine == QWEN:
        if "clip" not in g.nodes:
            g.add("clip", "CLIPLoader", "Qwen text encoder",
                  clip_name=QWEN_CLIP, type="qwen_image", device="default")
        return out("clip")
    g.add("caption_clip", "CLIPLoader", "Caption model",
          clip_name=KLEIN_CLIP, type="krea2", device="default")
    return out("caption_clip")


def _generate(g: Graph, node_id: str, clip: list, image: list, max_length: int,
              temperature: float) -> list:
    """The vision model reading a picture. TextGenerateV2 (ComfyUI 0.44+):
    0.45.0 marks the original TextGenerate deprecated, and the new one takes
    its pictures through an autogrow group instead of a single "image"."""
    g.add(node_id, "TextGenerateV2", "Read the picture", clip=clip,
          **{"images.image1": image},
          prompt="", max_length=max_length, sampling_mode="on",
          **{"sampling_mode.temperature": temperature, "sampling_mode.top_k": 64,
             "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05,
             "sampling_mode.repetition_penalty": 1.05, "sampling_mode.seed": 20260925,
             "sampling_mode.presence_penalty": 0.0},
          thinking=False, use_default_template=True, mtp="auto")
    return out(node_id)


def find_objects(engine: str) -> Graph:
    """Ask the vision model what is in the picture, one name per line.

    SAM 3.1 cannot do this - it finds a thing once it has a name, it does not
    name things - so the list comes from the model that already reads every
    prompt, and SAM takes over once one is picked.
    """
    g = Graph()
    photo = _image(g, "photo", "image_in", "Photo")
    g.add("small", "AUSBOSS_NODES_ImageResize", "About 1 megapixel", image=photo,
          target_mode="megapixels", width=0, height=0, edge_length=1024,
          megapixels=1.0, scale_factor=0.5, keep_proportion="fit",
          fill_color="#000000", divisible_by=16, interpolation="lanczos")
    text = _generate(g, "list", _caption_clip(g, engine), out("small"), 400, 0.2)
    g.bind("prompt", "list", "prompt")
    g.add("show", "PreviewAny", "The list", source=text)
    return g


def outpaint(engine: str) -> Graph:
    """Extend the picture on any side; the model paints only the new area.

    AusBoss's Outpaint | Auto Prompt: the canvas is padded with flat #808080
    (the edge his outpaint LoRAs learned), the vision model describes the
    original so the prompt fits it, and Stitch Inpaint puts the original
    pixels back on top.
    """
    g = Graph()
    model, clip, vae = _loaders(g, engine)
    model = _model(g, engine, model, ("outpaint",))
    g.add("canvas", "AUSBOSS_NODES_ImageCropRotatePad", "Pad the picture",
          image="example.png", rotation_degrees=0.0, crop_aspect_ratio="free",
          crop_x=0, crop_y=0, crop_width=0, crop_height=0,
          pad_left=0, pad_top=0, pad_right=0, pad_bottom=0,
          feather=12 if engine == QWEN else 0, canvas_multiple=1,
          fill_color="#808080", resize_to_megapixels=True, megapixels=1.0,
          resize_method="lanczos", resolution_steps=32,
          stitch_blend=0 if engine == QWEN else 32, stitch_grow=0,
          painted_area="fill")
    g.bind("image_in", "canvas", "image")
    for side in ("left", "top", "right", "bottom"):
        g.bind(f"pad_{side}", "canvas", f"pad_{side}")
    g.bind("megapixels", "canvas", "megapixels")

    # Describe only the original: crop the canvas to the unpainted part.
    g.add("original", "AUSBOSS_NODES_CropForInpaint", "Just the original",
          image=out("canvas", 6), mask=out("canvas", 1), context_factor=1.0,
          blend_pixels=0, output_multiple=1, target_width=0, target_height=0,
          mask_grow=0, mask_blur=0.0, invert_mask=True, context_pixels=0,
          target_megapixels=0.0, rescale_algorithm="bilinear", extend_left=0,
          extend_right=0, extend_up=0, extend_down=0, keep_inside=True)
    scene = _generate(g, "describe", _caption_clip(g, engine), out("original"), 300, 0.3)
    g.bind("prompt", "describe", "prompt")
    g.add("full_prompt", "StringConcatenate", "Outpaint instruction + description",
          string_a=("Outpaint the image: replace the solid gray areas with a seamless "
                    "continuation of the scene, keeping the existing picture unchanged."),
          string_b=scene, delimiter=" Scene: ")
    g.add("show", "PreviewAny", "Prompt used", source=out("full_prompt"))

    canvas = out("canvas", 0)
    if engine == QWEN:
        g.add("encode", "TextEncodeQwenImage21", "Prompt + canvas", clip=clip,
              prompt=out("full_prompt"), negative_prompt="", resolution=0, vae=vae,
              **{"images.image_1": canvas})
    else:
        g.add("text", "CLIPTextEncode", "Prompt", clip=clip, text=out("full_prompt"))
        g.add("negative", "ConditioningZeroOut", conditioning=out("text"))
        g.add("encode", "ReferenceMultiLatent", "The canvas as reference",
              positive=out("text"), negative=out("negative"), vae=vae,
              resolution="keep resolution", **{"images.image0": canvas})
    samples = _sample(g, engine, model, out("encode", 0), out("encode", 1), out("encode", 2))
    painted = _decode(g, engine, samples, vae)
    g.add("stitch", "AUSBOSS_NODES_StitchInpaint", "Put the original back",
          stitcher=out("canvas", 2), inpainted=painted, fix_edge_halo=False,
          color_match=1.0, seam="blend in" if engine == QWEN else "classic")
    _save(g, out("stitch"), "outpaint")
    return g


def cutout() -> Graph:
    """AusBoss's Cut Out + Remove: the thing as a transparent PNG, and the
    picture with it gone, from one name (or a painted mask).

    Qwen takes the thing out together with its shadow and reflection; then only
    the thing, a band around it and whatever visibly changed are taken from
    Qwen's picture. Every other pixel is the original.
    """
    g = Graph()
    model, clip, vae = _loaders(g, QWEN)
    model = _model(g, QWEN, model, ("consistency", "turbo"))
    photo = _image(g, "photo", "image_in", "Photo")

    resize = dict(target_mode="megapixels", width=0, height=0, edge_length=1024,
                  megapixels=1.5, scale_factor=0.5, keep_proportion="fit",
                  fill_color="#000000", divisible_by=32, interpolation="lanczos")
    g.add("sized", "AUSBOSS_NODES_ImageResize", "Working size", image=photo, **resize)
    g.bind("megapixels", "sized", "megapixels")
    sized = out("sized")

    # Where it is: the painted mask at the working size, or SAM 3.1 by name.
    g.add("mask_file", "LoadImage", "Painted mask", image="mask.png")
    g.bind("mask_in", "mask_file", "image")
    g.add("mask_brush", "ImageToMask", image=out("mask_file"), channel="red")
    g.add("sized_brush", "AUSBOSS_NODES_ImageResize", "Mask at working size",
          image=photo, mask=out("mask_brush"), **resize)
    g.add("sam3", "CheckpointLoaderSimple", "SAM 3.1", ckpt_name=SAM3)
    g.add("sam_text", "CLIPTextEncode", "The name, for SAM 3", clip=out("sam3", 1),
          text="the person")
    g.bind("mask_text", "sam_text", "text")
    g.add("detect", "SAM3_Detect", "Find the thing", model=out("sam3", 0), image=sized,
          conditioning=out("sam_text"), threshold=0.5, refine_iterations=2,
          individual_masks=False)
    where = g.switch("mask_by_name", "mask_source", out("detect", 0),
                     out("sized_brush", 1), True, title="Brush or name")

    refine = dict(black_point=0.0, white_point=1.0, edge_refine="off", preview=False,
                  max_hole_size=0.0)
    g.add("edge", "AUSBOSS_NODES_RefineMask", "Close holes, clean the edge",
          mask=where, expand=0, blur=1.0, fill_holes=True, smooth=3, **refine)
    g.add("past_edge", "AUSBOSS_NODES_RefineMask", "A little past the edge",
          mask=where, expand=8, blur=0.0, fill_holes=True, smooth=3, **refine)
    g.add("black", "EmptyImage", width=64, height=64, batch_size=1, color=0)
    g.add("blanked", "ImageCompositeMasked", "Blank everything outside",
          destination=sized, source=out("black"), x=0, y=0, resize_source=True,
          mask=out("past_edge", 1))
    g.add("cut_out", "JoinImageWithAlpha", "The cut-out", image=out("blanked"),
          alpha=out("edge", 1))
    g.add("save_cutout", "SaveImage", "Save the cut-out", images=out("cut_out"),
          filename_prefix="EasyAIEdit/cutout_object")

    # Take it out with Qwen.
    g.add("encode", "TextEncodeQwenImage21", "Picture + request", clip=clip,
          prompt="", negative_prompt="", resolution=0, vae=vae,
          **{"images.image_1": sized})
    g.bind("prompt", "encode", "prompt")
    samples = _sample(g, QWEN, model, out("encode", 0), out("encode", 1), out("encode", 2))
    qwen = _decode(g, QWEN, samples, vae)

    # Keep the rest: only the thing, a band round it, and what changed.
    g.add("blur_mine", "ImageBlur", image=sized, blur_radius=15, sigma=5.0)
    g.add("blur_qwen", "ImageBlur", image=qwen, blur_radius=15, sigma=5.0)
    g.add("darker", "ImageBlend", image1=out("blur_mine"), image2=out("blur_qwen"),
          blend_factor=1.0, blend_mode="difference")
    g.add("lighter", "ImageBlend", image1=out("blur_qwen"), image2=out("blur_mine"),
          blend_factor=1.0, blend_mode="difference")
    g.add("changed", "ImageBlend", image1=out("darker"), image2=out("lighter"),
          blend_factor=1.0, blend_mode="screen")
    g.add("strength", "ImageRGBToYUV", image=out("changed"))
    g.add("change_mask", "ImageToMask", image=out("strength", 0), channel="red")
    g.add("changed_3pc", "ThresholdMask", mask=out("change_mask"), value=0.03)
    g.add("changed_grown", "AUSBOSS_NODES_RefineMask", "What changed, grown",
          mask=out("changed_3pc"), expand=24, blur=12.0, fill_holes=True, smooth=0,
          **refine)
    g.add("band", "AUSBOSS_NODES_RefineMask", "The thing and a band around it",
          mask=where, expand=40, blur=16.0, fill_holes=True, smooth=0, **refine)
    g.add("both", "MaskComposite", destination=out("changed_grown"),
          source=out("band"), x=0, y=0, operation="add")
    g.add("without", "ImageCompositeMasked", "Paste only those areas",
          destination=sized, source=qwen, x=0, y=0, resize_source=False,
          mask=out("both"))
    g.add("save", "SaveImage", "Save the picture without it", images=out("without"),
          filename_prefix="EasyAIEdit/cutout_removed")
    return g


def watermark() -> Graph:
    """GarionHK's Watermark Removal: Qwen redraws the photo without watermarks,
    then only what really changed is pasted back onto the original.

    No LoRA, on purpose: a turbo LoRA shifts the picture by ~15 px and breaks
    the paste-back. The change mask compares blurred copies of the photo and
    the edit, then subtracts the edit's own fine texture, so foliage or hair
    the model merely redrew does not count as a change while a faint
    watermark on a smooth sky does. A painted mask is added to it, or with
    "only my painted mask" replaces it.
    """
    g = Graph()
    model, clip, vae = _loaders(g, QWEN)
    model = _model(g, QWEN, model, ())
    photo = _image(g, "photo", "image_in", "Photo")

    g.add("encode", "TextEncodeQwenImage21", "Edit instruction", clip=clip,
          prompt="", negative_prompt="", resolution=1024, vae=vae,
          **{"images.image_1": photo})
    g.bind("prompt", "encode", "prompt")
    g.bind("resolution", "encode", "resolution")
    samples = _sample(g, QWEN, model, out("encode", 0), out("encode", 1),
                      out("encode", 2), steps=12)
    edit = _decode(g, QWEN, samples, vae)

    g.add("edit_size", "GetImageSize", "Edit size", image=edit)
    g.add("photo_size", "GetImageSize", "Photo size", image=photo)
    g.add("photo_small", "ImageScale", "Photo at edit size", image=photo,
          upscale_method="area", width=out("edit_size", 0),
          height=out("edit_size", 1), crop="disabled")

    # What changed, beyond the texture the model redraws anyway.
    g.add("smooth_photo", "ImageBlur", image=out("photo_small"), blur_radius=4, sigma=0.5)
    g.add("smooth_edit", "ImageBlur", image=edit, blur_radius=4, sigma=0.5)
    g.add("lighter", "ImageBlend", image1=out("smooth_photo"), image2=out("smooth_edit"),
          blend_factor=1.0, blend_mode="difference")
    g.add("darker", "ImageBlend", image1=out("smooth_edit"), image2=out("smooth_photo"),
          blend_factor=1.0, blend_mode="difference")
    g.add("change", "ImageBlend", image1=out("lighter"), image2=out("darker"),
          blend_factor=1.0, blend_mode="screen")
    g.add("above", "ImageBlend", image1=edit, image2=out("smooth_edit"),
          blend_factor=1.0, blend_mode="difference")
    g.add("below", "ImageBlend", image1=out("smooth_edit"), image2=edit,
          blend_factor=1.0, blend_mode="difference")
    g.add("texture", "ImageBlend", image1=out("above"), image2=out("below"),
          blend_factor=1.0, blend_mode="screen")
    g.add("local_texture", "ImageBlur", image=out("texture"), blur_radius=4, sigma=0.5)
    g.add("real_change", "ImageBlend", "Change beyond texture", image1=out("change"),
          image2=out("local_texture"), blend_factor=1.0, blend_mode="difference")
    for channel in ("red", "green", "blue"):
        g.add(f"change_{channel}", "ImageToMask", image=out("real_change"), channel=channel)
    g.add("red_green", "MaskComposite", destination=out("change_red"),
          source=out("change_green"), x=0, y=0, operation="add")
    g.add("rgb_change", "MaskComposite", destination=out("red_green"),
          source=out("change_blue"), x=0, y=0, operation="add")
    g.add("sensitivity", "ThresholdMask", "Sensitivity (lower = replace more)",
          mask=out("rgb_change"), value=0.05)
    g.bind("sensitivity", "sensitivity", "value")
    g.add("auto", "GrowMask", "Grow", mask=out("sensitivity"), expand=6,
          tapered_corners=True)

    # The painted mask, at the edit's size.
    g.add("mask_file", "LoadImage", "Painted mask", image="mask.png")
    g.bind("mask_in", "mask_file", "image")
    g.add("painted_small", "ImageScale", "Painted at edit size", image=out("mask_file"),
          upscale_method="bilinear", width=out("edit_size", 0),
          height=out("edit_size", 1), crop="disabled")
    g.add("painted", "ImageToMask", image=out("painted_small"), channel="red")
    g.add("painted_grown", "GrowMask", "Grow painted", mask=out("painted"), expand=4,
          tapered_corners=True)
    g.add("auto_and_painted", "MaskComposite", destination=out("auto"),
          source=out("painted_grown"), x=0, y=0, operation="add")
    where = g.switch("only_painted", "only_painted", out("painted_grown"),
                     out("auto_and_painted"), False, title="Only my painted mask")

    g.add("mask_image", "MaskToImage", mask=where)
    g.add("soft_image", "ImageBlur", "Soften mask edges", image=out("mask_image"),
          blur_radius=6, sigma=0.5)
    g.add("replace", "ImageToMask", "Replaced areas", image=out("soft_image"), channel="red")

    # Paste back, colour-matched, at the photo's own size.
    g.add("first_pass", "ImageCompositeMasked", "Colour reference",
          destination=out("photo_small"), source=edit, x=0, y=0, resize_source=False,
          mask=out("replace"))
    g.add("matched", "ColorTransfer", "Match edit colours", image_target=edit,
          image_ref=out("first_pass"), method="histogram", source_stats="per_frame",
          strength=1.0)
    g.add("edit_full", "ImageScale", "Edit at photo size", image=out("matched"),
          upscale_method="lanczos", width=out("photo_size", 0),
          height=out("photo_size", 1), crop="disabled")
    g.add("mask_full", "ImageScale", "Mask at photo size", image=out("soft_image"),
          upscale_method="bilinear", width=out("photo_size", 0),
          height=out("photo_size", 1), crop="disabled")
    g.add("replace_full", "ImageToMask", image=out("mask_full"), channel="red")
    g.add("clean", "ImageCompositeMasked", "Clean photo", destination=photo,
          source=out("edit_full"), x=0, y=0, resize_source=False,
          mask=out("replace_full"))
    _save(g, out("clean"), "watermark")
    return g


def unlimited() -> Graph:
    """Qwen-Image-2.1-Unlimited: a free prompt and up to ten reference pictures.

    GarionHK's Qwen_image_2.1_00081 workflow: chatrlabs' step90000 finetune
    with its Omni Turbo LoRA, 25 steps at CFG 1. Pictures are called
    <image 1>... in the prompt; any slot left empty is removed. The canvas is
    either a chosen size or, with "use_canvas" off, picture 1's own shape.
    """
    g = Graph()
    g.add("unet", "UNETLoader", "Qwen-Image-2.1-Unlimited",
          unet_name=UNLIMITED_UNET, weight_dtype="default")
    g.bind("model", "unet", "unet_name")
    g.add("clip", "CLIPLoader", "Qwen text encoder",
          clip_name=QWEN_CLIP, type="qwen_image", device="default")
    g.add("vae", "VAELoader", "Qwen VAE", vae_name=QWEN_VAE)
    g.add("lora_omni", "LoraLoaderModelOnly", "LoRA: Omni Turbo", model=out("unet"),
          lora_name=UNLIMITED_LORA, strength_model=1.0)
    g.bind("lora_omni_strength", "lora_omni", "strength_model")
    model = g.switch("use_omni", "use_omni", out("lora_omni"), out("unet"), True,
                     title="Use Omni Turbo LoRA")
    g.add("cache", "QwenImage21Cache", model=model, device="auto", dtype="default")

    refs = {}
    for i in range(1, UNLIMITED_PICTURES + 1):
        key = "image_in" if i == 1 else f"image_in_{i}"
        refs[f"images.image_{i}"] = _image(g, f"picture_{i}", key, f"Picture {i}")
        g.optional.append(key)
    g.add("encode", "TextEncodeQwenImage21", "Prompt + pictures", clip=out("clip"),
          prompt="", negative_prompt=UNLIMITED_NEGATIVE, resolution=0, vae=out("vae"),
          **refs)
    g.bind("prompt", "encode", "prompt")
    g.bind("negative", "encode", "negative_prompt")

    g.add("canvas", "EmptyLatentImage", "Canvas", width=1632, height=928, batch_size=1)
    g.bind("width", "canvas", "width")
    g.bind("height", "canvas", "height")
    latent = g.switch("use_canvas", "use_canvas", out("canvas"), out("encode", 2), True,
                      title="Chosen size or picture 1's")
    g.add("sampler", "KSampler", "Sampler", model=out("cache"), positive=out("encode", 0),
          negative=out("encode", 1), latent_image=latent, seed=1, steps=25, cfg=1.0,
          sampler_name="euler", scheduler="simple", denoise=1.0)
    g.bind("seed", "sampler", "seed")
    g.bind("steps", "sampler", "steps")
    _save(g, _decode(g, QWEN, out("sampler"), out("vae")), "unlimited")
    return g


#: (tool, engine) -> builder. The single list of what exists.
WORKFLOWS = {
    ("edit_spot", QWEN): lambda: region_edit("edit_spot", QWEN),
    ("edit_spot", KLEIN): lambda: region_edit("edit_spot", KLEIN),
    ("change_words", QWEN): lambda: region_edit("change_words", QWEN),
    ("change_words", KLEIN): lambda: region_edit("change_words", KLEIN),
    ("restore", QWEN): lambda: restore(QWEN),
    ("restore", KLEIN): lambda: restore(KLEIN),
    ("character_sheet", QWEN): lambda: character_sheet(QWEN),
    ("character_sheet", KLEIN): lambda: character_sheet(KLEIN),
    ("outfit_swap", QWEN): lambda: region_edit(
        "outfit_swap", QWEN, refs=("Outfit",), loras=("outfit",)),
    ("person_swap", QWEN): lambda: region_edit(
        "person_swap", QWEN, refs=("Person",), loras=("consistency",)),
    ("person_swap", KLEIN): lambda: region_edit(
        "person_swap", KLEIN, refs=("Person",), loras=("consistency",)),
    ("outpaint", QWEN): lambda: outpaint(QWEN),
    ("outpaint", KLEIN): lambda: outpaint(KLEIN),
    ("cutout", QWEN): cutout,
    ("watermark", QWEN): watermark,
    ("unlimited", QWEN): unlimited,
    ("mask_preview", "any"): mask_preview,
    ("find_objects", QWEN): lambda: find_objects(QWEN),
    ("find_objects", KLEIN): lambda: find_objects(KLEIN),
}
