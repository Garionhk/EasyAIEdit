"""Reading a workflow, filling in the user's choices, and trimming what is unused.

A workflow on disk is ``<name>.json`` (API format) beside ``<name>.manifest.json``,
which names the inputs the program may write and the switches it may flip:

    {"bindings": {"prompt": ["encode", "prompt"], "seed": ["sampler", "seed"]},
     "switches": {"mask_by_name": "mask_source"}}

Two rules carried over from EasyAI:

*Node ids are strings.* Never coerce them to numbers.

*A wired input is off limits.* ``"image": ["photo", 0]`` is a link; writing a
literal over it silently cuts the graph, so it is refused.

Switches are resolved here rather than in ComfyUI. ComfyUI would skip the
unused branch when it runs, but it *validates* every node first - so a Mask by
Name branch nobody asked for would still be refused for want of SAM 3.1, and a
LoRA turned off would still have to exist on disk. Resolving the switch and
dropping whatever no longer feeds an output avoids both.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST_SUFFIX = ".manifest.json"

#: Nodes that produce something the user keeps. Everything is kept only if it
#: feeds one of these.
OUTPUT_NODES = {"SaveImage", "PreviewImage", "SaveImageAdvanced", "AUSBOSS_NODES_SaveImage",
                "PreviewAny"}

SWITCH = "ComfySwitchNode"


class WorkflowError(Exception):
    pass


@dataclass
class Workflow:
    path: Path
    graph: dict
    bindings: dict[str, list]
    switches: dict[str, str]
    tool: str = ""
    engine: str = ""

    def has(self, key: str) -> bool:
        return key in self.bindings or key in self.switches


@dataclass
class Report:
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def load(path: Path | str) -> Workflow:
    path = Path(path)
    try:
        graph = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        raise WorkflowError(f"Could not read {path.name}: {e}") from e
    manifest_path = path.with_name(path.stem + MANIFEST_SUFFIX)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        raise WorkflowError(f"Could not read {manifest_path.name}: {e}") from e
    return Workflow(
        path=path,
        graph=graph,
        bindings=dict(manifest.get("bindings") or {}),
        switches=dict(manifest.get("switches") or {}),
        tool=manifest.get("tool", ""),
        engine=manifest.get("engine", ""),
    )


def is_link(value) -> bool:
    return (isinstance(value, list) and len(value) == 2
            and isinstance(value[0], str) and isinstance(value[1], int))


def apply(workflow: Workflow, values: dict) -> tuple[dict, Report]:
    """A ready-to-send copy of the graph with ``values`` written in.

    Keys the workflow does not bind are reported and ignored, so one set of
    values can be handed to either engine's workflow.
    """
    graph = copy.deepcopy(workflow.graph)
    report = Report()
    for key, value in values.items():
        if value is None:
            continue
        if key in workflow.switches:
            node = graph.get(workflow.switches[key])
            if node is None:
                report.skipped.append(key)
                continue
            node["inputs"]["switch"] = bool(value)
            report.applied.append(key)
            continue
        target = workflow.bindings.get(key)
        if not target:
            report.skipped.append(key)
            continue
        node_id, input_name = target
        node = graph.get(node_id)
        if node is None:
            report.skipped.append(key)
            continue
        inputs = node.setdefault("inputs", {})
        if is_link(inputs.get(input_name)):
            report.skipped.append(key)
            continue
        inputs[input_name] = value
        report.applied.append(key)
    resolve_switches(graph)
    prune(graph)
    return graph, report


def resolve_switches(graph: dict) -> None:
    """Replace each switch with the branch it picks."""
    while True:
        switches = {nid: n for nid, n in graph.items()
                    if n.get("class_type") == SWITCH
                    and isinstance(n.get("inputs", {}).get("switch"), bool)}
        if not switches:
            return
        for node_id, node in switches.items():
            inputs = node["inputs"]
            chosen = inputs.get("on_true") if inputs["switch"] else inputs.get("on_false")
            del graph[node_id]
            for other in graph.values():
                for name, value in other.get("inputs", {}).items():
                    if is_link(value) and value[0] == node_id:
                        other["inputs"][name] = copy.deepcopy(chosen)


def prune(graph: dict) -> None:
    """Drop every node that no output depends on."""
    keep: set[str] = set()
    todo = [nid for nid, n in graph.items() if n.get("class_type") in OUTPUT_NODES]
    while todo:
        node_id = todo.pop()
        if node_id in keep or node_id not in graph:
            continue
        keep.add(node_id)
        for value in graph[node_id].get("inputs", {}).values():
            if is_link(value):
                todo.append(value[0])
    for node_id in [nid for nid in graph if nid not in keep]:
        del graph[node_id]


def find(workflow_dir: Path | str, tool: str, engine: str) -> Path:
    """Where the workflow for one tool on one engine lives."""
    return Path(workflow_dir) / tool / f"{engine}.json"
