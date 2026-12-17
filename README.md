# EasyAIEdit

Photo edits with **Qwen Image 2.1** and **FLUX 3 Klein**, running on the ComfyUI that
[EasyAI](https://github.com/Garionhk/EasyAI) installed. Ten tools, each its own page in the left-hand list:

📺 Video walkthrough: https://youtu.be/dyJ3Jgx1m4E

| Tool | What it does | Engines |
|---|---|---|
| ✨ Restore + Upscale | Cleans up a blurry, noisy or old photo and enlarges it to up to 8 MP, redrawn in tiles | Qwen, Klein |
| 🧽 Remove watermark | Takes watermarks, logos and website addresses off; only what changed is pasted back onto the full-size original | Qwen |
| 🖌 Edit one spot | Paint or name an area and say what it should become; every pixel outside it is the original | Qwen, Klein |
| 🔤 Change words | Rewrites the words on a sign, poster or quote in the same lettering | Qwen, Klein |
| ✂ Cut out + Remove | Name a thing: get it as a transparent PNG, and the picture with it (and its shadow) gone | Qwen |
| 🖼 Outpaint | Extends the picture to a new shape or zooms out; the model writes its own prompt | Qwen, Klein |
| 🧍 Character sheet | One photo of a person → a front / side / back turnaround sheet | Qwen, Klein |
| 👗 Outfit swap | Dresses the person in picture 1 in the clothes from picture 2 | Qwen |
| 👥 Person swap | Puts the person from picture 2 into the scene in picture 1 | Qwen, Klein |
| ♾ Qwen-Image-2.1-Unlimited | A free prompt with up to ten reference pictures (`<image 1>`, `<image 2>` …) on a canvas of the size you choose, using chatrlabs' step90000 model | Qwen (own model) |

**Turbo:** every Qwen tool has an on/off **Turbo** switch. It uses Comfy-Org's
official Qwen Image 2.1 Turbo LoRA with the sampler from their Turbo template
(8 fixed steps, CFG 1), which makes a run about three times faster for a little
less detail. It's on by default for Restore and Cut out, as in AusBoss's
workflows, and off everywhere else.

The workflows follow AusBoss's ComfyUI workflows and LoRA cards from the video
*I threw a ton of edits at Qwen Image 2.1, FLUX 3 Klein and FIBO 2*. They are
rebuilt here from core nodes plus the [ComfyUI-AusBoss](https://github.com/ausboss/ComfyUI-AusBoss)
pack (Crop For Inpaint / Stitch Inpaint, Tiled Upscale, Mask by Name).

## Download

Get the latest from [Releases](https://github.com/Garionhk/EasyAIEdit/releases).

**EasyAIEdit Setup.exe** is the easy way. Run it, point it at your EasyAI folder, and it:
- puts EasyAIEdit.exe beside EasyAI.exe
- installs the AusBoss nodes (release v2.28.1, the version the workflows are tested with) into ComfyUI
- downloads whatever models are missing

The zip holds the same program, ready to run as it is. Neither one needs Python.

You need EasyAI's ComfyUI, an NVIDIA card (16 GB is comfortable), and the
Qwen Image 2.1 models. FLUX 3 Klein is optional and needs a Hugging Face token,
because its files are gated.

**ComfyUI version:** EasyAIEdit is made for **ComfyUI 0.48.2**, the version EasyAI
1.3.0 installs and every Easy* program now shares. Find objects and Outpaint use
ComfyUI's `TextGenerateV2` node, which arrived in 0.44.0; 0.45.0 marks the older
`TextGenerate` deprecated. On an older ComfyUI the engine line shows the version
and says EasyAIEdit is made for 0.48.2, and EasyAIEdit Setup warns. Update
ComfyUI with EasyAI Setup.

## What's new in v1.3.0

- **ComfyUI 0.48.2.** EasyAIEdit now targets the same ComfyUI as EasyAI 1.3.0
  and the rest of the Easy* programs, so one EasyAI Setup run keeps them all in
  step. All 19 of its workflows were checked against 0.48.2; nothing in them
  had to change. The AusBoss nodes stay at v2.28.1.

## Running it from source

```
EasyAIEdit.bat            the program
EasyAIEditSetup.bat       installs the AusBoss nodes and the models
python -m pytest -q       the tests
```

The program finds ComfyUI the way EasyMiniDirector does. On its first run it
reads `comfyui_dir`, `comfyui_launcher` and `comfyui_server` from EasyAI's
`settings.json`. It only reads that file and never writes to it. If ComfyUI is
not already running, the program starts it.

## Masks

Every tool that changes only part of a picture offers two ways to mark it:

- **Paint it.** A brush on the photo itself. Right-click erases, and Ctrl + wheel
  changes the brush size. If nothing is painted, the whole picture is used.
- **Name it.** Type something like *the red jacket*, and SAM 3.1 (AusBoss's
  Mask by Name) finds it.
  - **Find objects** asks the vision model (Qwen3-VL, the text encoder that is
    already loaded for every edit) to list what it sees. Click one to use it, or
    type your own. SAM 3.1 can't do this itself: it finds a thing once it has a
    name, but it doesn't name things.
  - **Show mask** runs SAM 3.1 on its own and puts what it found on the canvas
    as a painted mask, so you can check it and touch it up with the brush before
    the edit.

In both cases the marked area is cut out with some context around it and drawn at
the working size, then stitched back in. Stitch Inpaint puts back every pixel
outside the mask, and you can check this with the before/after divider on the
Result tab.

## Models

EasyAIEdit Setup fills in only what is missing (`setup/catalog.json`):

| Group | Files | Where |
|---|---|---|
| Qwen Image 2.1 | int8 diffusion model, Qwen3-VL 8B encoder, VAE (17 GB) | `diffusion_models/`, `clip/`, `vae/` under `QWEN 2.1/` |
| FLUX 3 Klein | distilled int8 model, Qwen3-VL 4B encoder, VAE (11 GB, gated: needs a Hugging Face token) | under `Flux 3 Klein/` |
| LoRAs | AusBoss Restore / Consistency / Outfit Swap / Outpaint (Qwen), Restore / Consistency / Outpaint (Klein), and the official Qwen 2.1 Turbo LoRA (Comfy-Org) | `loras/EasyAIEdit/` |
| SAM 3.1 | for Mask by name | `checkpoints/` |
| Qwen-Image-2.1-Unlimited (unticked by default) | chatrlabs' [step90000 INT8 model](https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized) (7.3 GB) and [Omni Turbo LoRA](https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1) (671 MB) | `diffusion_models/QWEN 2.1/`, `loras/QWEN 2.1/` |

The LoRAs and SAM 3.1 are optional, and every tool still runs without them:

- If a LoRA is missing, it is switched out of the graph and the page tells you.
- If SAM 3.1 is missing, only the "Name it" option is unavailable.
- If a LoRA is already on disk in a different folder, it is found by its file name
  and used from there.

## How it is built

```
app/workflows/build.py     every workflow, written as code (node ids are words)
tools/build_workflows.py   writes them to workflows/<tool>/<engine>.json + .manifest.json
app/workflows/graph.py     loads a workflow, fills in values, resolves switches, prunes
app/tools.py               the tools: inputs, fields, prompt templates
app/edit.py                one edit, end to end (no Qt) - shared by the window and tools/smoke_edit.py
app/preflight.py           what each tool can do on this ComfyUI
app/ui/                    Studio-style window, tool pages, mask canvas, before/after view
setup/                     the installer: AusBoss nodes and model downloads
```

**Switches.** A manifest's switches (`use_consistency`, `mask_by_name`...) are
resolved before the graph is sent, and nodes that no output uses are dropped.
ComfyUI validates every node it receives. Without this step, a turned-off LoRA,
or a Mask by Name branch that was never used, would get the whole prompt refused
when its file is missing.

**Changing a workflow.** Edit `app/workflows/build.py`, then run
`python tools/build_workflows.py`. If you forget, `tests/test_workflows.py` fails.

**Running one edit from a terminal:**

```
python tools/smoke_edit.py edit_spot qwen photo.jpg --mask mask.png --set "instruction=Put a red balloon here"
python tools/smoke_edit.py character_sheet klein person.jpg --set megapixels=1.6
python tools/smoke_edit.py restore qwen old.jpg --set megapixels=4 --dump
```

Every result is saved with a `.json` beside it. In the window, **Ctrl+O** opens
that file and puts every setting back.
