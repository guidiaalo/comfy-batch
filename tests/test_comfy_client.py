"""Unit tests that run without a ComfyUI server (no network)."""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from batch import load_prompts  # noqa: E402
from comfy_client import (  # noqa: E402
    find_node_id,
    format_node_errors,
    get_output_images,
    get_positive_prompt_id,
    load_workflow,
    set_prompt,
    set_seed,
)

WORKFLOW_PATH = Path(__file__).resolve().parent / "fixtures" / "workflow_api.json"


@pytest.fixture
def workflow() -> dict:
    return load_workflow(WORKFLOW_PATH)


def test_workflow_is_api_format(workflow):
    assert all("class_type" in node for node in workflow.values())


def test_load_workflow_rejects_ui_format(tmp_path):
    path = tmp_path / "ui.json"
    path.write_text(json.dumps({"nodes": [], "links": []}))
    with pytest.raises(ValueError, match="API format"):
        load_workflow(path)


def test_load_workflow_rejects_invalid_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")
    with pytest.raises(ValueError, match="Invalid JSON"):
        load_workflow(path)


def test_positive_prompt_is_not_negative(workflow):
    ksampler = workflow[find_node_id(workflow, "KSampler")]
    assert get_positive_prompt_id(workflow) == ksampler["inputs"]["positive"][0]
    assert get_positive_prompt_id(workflow) != ksampler["inputs"]["negative"][0]


def test_set_prompt_and_seed(workflow):
    original = copy.deepcopy(workflow)
    set_prompt(workflow, "a cat")
    set_seed(workflow, 7)
    pos_id = get_positive_prompt_id(workflow)
    neg_id = workflow[find_node_id(workflow, "KSampler")]["inputs"]["negative"][0]
    assert workflow[pos_id]["inputs"]["text"] == "a cat"
    assert workflow[neg_id]["inputs"]["text"] == original[neg_id]["inputs"]["text"]
    assert workflow[find_node_id(workflow, "KSampler")]["inputs"]["seed"] == 7


def test_find_node_id_errors(workflow):
    with pytest.raises(ValueError, match="not found"):
        find_node_id(workflow, "DoesNotExist")
    with pytest.raises(ValueError, match="Multiple"):
        find_node_id(workflow, "CLIPTextEncode")


def test_get_output_images_filters_temp():
    job = {
        "outputs": {
            "9": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]},
            "10": {"images": [{"filename": "b.png", "subfolder": "", "type": "temp"}]},
        }
    }
    assert [img["filename"] for img in get_output_images(job)] == ["a.png"]
    with pytest.raises(ValueError):
        get_output_images({"outputs": {}})


def test_format_node_errors():
    body = {
        "node_errors": {
            "58": {
                "class_type": "CheckpointLoaderSimple",
                "errors": [{"message": "Value not in list", "details": "ckpt_name: x"}],
            }
        }
    }
    assert format_node_errors(body) == "node 58 (CheckpointLoaderSimple): ckpt_name: x"
    assert format_node_errors({"error": {"message": "boom"}}) == "boom"


def test_load_prompts(tmp_path):
    path = tmp_path / "p.txt"
    path.write_text("# comment\n\n  a dog  \nb cat\n")
    assert load_prompts(path) == ["a dog", "b cat"]
    path.write_text("# only comments\n")
    with pytest.raises(ValueError):
        load_prompts(path)
