"""Will each tool actually run here? Asked once the engine is up.

Three answers per tool and engine, because they call for different things:

* **Missing add-on** - a node type ComfyUI does not know. Fixed by running
  EasyAIEdit Setup (or the add-on offer), then restarting ComfyUI.
* **Missing model** - the Qwen or Klein files themselves. The tool cannot run.
* **Missing LoRA** - AusBoss's LoRAs are switchable, so the tool still runs
  without one, a little less well, and says so.

SAM 3.1 is only needed for Mask by name; without it the brush still works.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.comfy import objectinfo
from app.comfy.client import ComfyClient, PromptRejected
from app.i18n import t
from app.tools import TOOLS
from app.workflows import graph as wf
from app.workflows.build import SAM3

MODEL_FIELDS = objectinfo.MODEL_FIELDS


@dataclass
class Status:
    """One tool on one engine."""
    unknown_nodes: list[str] = field(default_factory=list)
    missing_models: list[str] = field(default_factory=list)
    #: LoRA names ("consistency", "turbo"...) whose file is not there.
    missing_loras: list[str] = field(default_factory=list)
    #: Mask by name needs SAM 3.1.
    can_mask_by_name: bool = True
    #: Files the workflow names that this ComfyUI has under another folder:
    #: workflow value -> the name ComfyUI lists. Swapped in before sending.
    renames: dict = field(default_factory=dict)
    error: str = ""

    @property
    def runnable(self) -> bool:
        return not (self.unknown_nodes or self.missing_models or self.error)

    def summary(self) -> str:
        if self.error:
            return self.error
        if self.unknown_nodes:
            packs = sorted({objectinfo.pack_for(n) or n for n in self.unknown_nodes})
            return t("Needs add-on: {names}. Run EasyAIEdit Setup, then restart ComfyUI.",
                     names=", ".join(packs))
        if self.missing_models:
            return t("Missing model: {files}", files=", ".join(self.missing_models))
        notes = []
        if self.missing_loras:
            notes.append(t("Running without the {names} LoRA - EasyAIEdit Setup can add it.",
                           names=", ".join(self.missing_loras)))
        if not self.can_mask_by_name:
            notes.append(t("Mask by name needs SAM 3.1, which is not installed."))
        return " ".join(notes)


@dataclass
class Survey:
    #: (tool key, engine) -> Status
    statuses: dict = field(default_factory=dict)
    error: str = ""

    def get(self, tool: str, engine: str) -> Status:
        if self.error:
            return Status(error=self.error)
        return self.statuses.get((tool, engine)) or Status(
            error=t("No workflow for this engine."))


def _basename(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _available(caps: objectinfo.Capabilities, class_type: str, name: str,
               value: str) -> str | None:
    """The name ComfyUI knows this file by, or None when it does not have it.

    An exact match first; failing that, the same file name in another folder,
    because EasyAI and people's own downloads sort LoRAs into folders of their
    own and the file is no less there for it.
    """
    options = caps.model_options(class_type, name)
    if options is None:
        return value
    want = value.replace("\\", "/").lower()
    for option in options:
        if option.replace("\\", "/").lower() == want:
            return option
    for option in options:
        if _basename(option) == _basename(value):
            return option
    return None


def check(workflow: wf.Workflow, caps: objectinfo.Capabilities) -> Status:
    status = Status()
    lora_of = {}
    for key, node_id in workflow.switches.items():
        if key.startswith("use_"):
            lora_of[f"lora_{key[4:]}"] = key[4:]
    for node_id, node in workflow.graph.items():
        class_type = node.get("class_type", "")
        if not caps.has_node(class_type):
            status.unknown_nodes.append(class_type)
            continue
        for name, value in (node.get("inputs") or {}).items():
            if name not in MODEL_FIELDS or not isinstance(value, str):
                continue
            found = _available(caps, class_type, name, value)
            if found is not None:
                if found != value:
                    status.renames[value] = found
                continue
            if node_id in lora_of:
                status.missing_loras.append(lora_of[node_id])
            elif value == SAM3:
                status.can_mask_by_name = False
            else:
                status.missing_models.append(value.replace("\\", "/").rsplit("/", 1)[-1])
    # The Mask by Name node itself missing only costs the name option.
    if "AUSBOSS_NODES_MaskByName" in status.unknown_nodes and \
            len(set(status.unknown_nodes)) == 1:
        status.unknown_nodes.clear()
        status.can_mask_by_name = False
    return status


def survey(client: ComfyClient, workflow_dir: Path) -> Survey:
    caps = objectinfo.fetch(client, refresh=True)
    if not caps.available:
        return Survey(error=caps.error or t("ComfyUI is not answering."))
    result = Survey()
    for tool in TOOLS:
        for engine in tool.engines:
            path = wf.find(workflow_dir, tool.key, engine)
            try:
                result.statuses[(tool.key, engine)] = check(wf.load(path), caps)
            except wf.WorkflowError as e:
                result.statuses[(tool.key, engine)] = Status(error=str(e))
    return result


def explain_rejection(error: PromptRejected) -> str:
    if error.missing_nodes:
        return t("ComfyUI does not have: {nodes}. Run EasyAIEdit Setup, then restart ComfyUI.",
                 nodes=", ".join(sorted(set(error.missing_nodes))))
    if error.missing_models:
        return t("ComfyUI cannot find: {files}",
                 files=", ".join(sorted(set(error.missing_models))))
    return str(error)
