import json
import os
import time
from pathlib import Path

import requests

# Override with the COMFYUI_URL environment variable (e.g. a remote GPU box).
SERVER_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")


def load_workflow(path: Path) -> dict:
    """Load a workflow from a JSON file.

    Args:
        path: Path to the JSON file.

    Raises:
        ValueError: If the file is not valid JSON.

    Returns:
        The workflow dictionary.
    """
    try:
        workflow = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in {path.name}: {e}") from e

    # The UI export ("Save") has "nodes"/"links"; the API needs "Export (API)".
    if not isinstance(workflow, dict) or "nodes" in workflow:
        raise ValueError(
            f"{path.name} is not in API format. In ComfyUI use Workflow > Export (API)."
        )
    return workflow


def find_node_id(workflow: dict, class_type: str) -> str:
    """Find the ID of the only node of a given class type in a workflow.

    Args:
        workflow: The workflow dictionary.
        class_type: The class type of the node to find.

    Raises:
        ValueError: If no node, or more than one node, of that type is found.

    Returns:
        The node ID.
    """
    ids = [
        node_id
        for node_id, node in workflow.items()
        if isinstance(node, dict) and node.get("class_type") == class_type
    ]
    if len(ids) == 0:
        raise ValueError(f"Node of type {class_type} not found")
    if len(ids) > 1:
        raise ValueError(f"Multiple nodes of type {class_type} found: {ids}")
    return ids[0]


def get_positive_prompt_id(workflow: dict) -> str:
    """Get the ID of the node that feeds the KSampler's positive input.

    Args:
        workflow: The workflow dictionary.

    Returns:
        The ID of the positive prompt node.
    """
    ksampler_id = find_node_id(workflow, "KSampler")
    link = workflow[ksampler_id]["inputs"]["positive"]
    return link[0]


def format_node_errors(body: dict) -> str:
    """Build a short, readable message from a ComfyUI error response.

    Args:
        body: The JSON response from ComfyUI.

    Returns:
        A one-line error message.
    """
    node_errors = body.get("node_errors", {})
    if not node_errors:
        error = body.get("error", "unknown error")
        return error.get("message", "unknown error") if isinstance(error, dict) else str(error)

    lines = []
    for node_id, node in node_errors.items():
        details = "; ".join(
            err.get("details") or err.get("message", "") for err in node.get("errors", [])
        )
        lines.append(f"node {node_id} ({node.get('class_type', '?')}): {details}")
    return " | ".join(lines)


def queue_prompt(workflow: dict, server: str = SERVER_URL) -> str:
    """Queue a workflow in ComfyUI and return its prompt ID.

    Args:
        workflow: The workflow dictionary.
        server: The ComfyUI server URL.

    Raises:
        ValueError: If the server is unreachable or rejects the workflow.

    Returns:
        The ID of the queued prompt.
    """
    try:
        response = requests.post(f"{server}/prompt", json={"prompt": workflow}, timeout=10)
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Failed to connect to server: {e}") from e

    if response.status_code != 200:
        try:
            reason = format_node_errors(response.json())
        except ValueError:  # the response was not JSON
            reason = response.text
        raise ValueError(f"Failed to queue prompt: {reason}")

    return response.json()["prompt_id"]


def wait_for_result(prompt_id: str, server: str = SERVER_URL, timeout: float = 120) -> dict:
    """Wait until a ComfyUI job finishes and return its result.

    Args:
        prompt_id: The ID of the prompt to wait for.
        server: The ComfyUI server URL.
        timeout: Maximum seconds to wait.

    Raises:
        ValueError: If the job fails or the server is unreachable.
        TimeoutError: If the job does not finish within the timeout.

    Returns:
        The job data (outputs, status, ...).
    """
    start_time = time.monotonic()
    while True:
        try:
            response = requests.get(f"{server}/history/{prompt_id}", timeout=10)
            response.raise_for_status()
            result = response.json()
        except requests.exceptions.RequestException as e:
            raise ValueError(f"Failed to connect to server: {e}") from e

        if prompt_id in result:
            status = result[prompt_id]["status"]
            if status["status_str"] == "success":
                return result[prompt_id]
            raise ValueError(f"Prompt failed: {status['status_str']} - {status['messages']}")

        if time.monotonic() - start_time > timeout:
            raise TimeoutError(f"Timeout waiting for prompt result after {timeout} seconds")
        time.sleep(2)


def get_output_images(job: dict) -> list[dict]:
    """Extract the saved images (type "output") from a ComfyUI job.

    Args:
        job: The job data returned by wait_for_result.

    Raises:
        ValueError: If the job has no images of type "output".

    Returns:
        A list of image dicts with "filename", "subfolder" and "type".
    """
    images = []
    for node_output in job["outputs"].values():
        for image in node_output.get("images", []):
            if image.get("type") == "output":
                images.append(image)
    if not images:
        raise ValueError(f"No output images found. Node IDs in outputs: {list(job['outputs'])}")
    return images


def download_image(
    image: dict,
    dest_dir: Path,
    filename: str | None = None,
    server: str = SERVER_URL,
) -> Path:
    """Download an image generated by ComfyUI and save it in dest_dir.

    Args:
        image: Image dict with "filename", "subfolder" and "type".
        dest_dir: Directory where the image will be saved.
        filename: Optional name without extension. The original extension is kept.
            If omitted, the ComfyUI filename is used.
        server: The ComfyUI server URL.

    Raises:
        ValueError: If the download fails.

    Returns:
        Path of the saved image.
    """
    params = {
        "filename": image["filename"],
        "subfolder": image["subfolder"],
        "type": image["type"],
    }
    try:
        response = requests.get(f"{server}/view", params=params, timeout=30)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Failed to download image {image['filename']}: {e}") from e

    name = image["filename"]
    if filename:
        name = f"{filename}{Path(name).suffix}"

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / name
    dest_path.write_bytes(response.content)
    return dest_path


def set_seed(workflow: dict, seed: int) -> None:
    """Set the seed of the KSampler node in the workflow.

    Args:
        workflow: The workflow dictionary (modified in place).
        seed: The seed value to set.
    """
    ksampler_id = find_node_id(workflow, "KSampler")
    workflow[ksampler_id]["inputs"]["seed"] = seed


def set_prompt(workflow: dict, text: str) -> None:
    """Set the text of the positive prompt node in the workflow.

    Args:
        workflow: The workflow dictionary (modified in place).
        text: The prompt text to set.
    """
    positive_prompt_id = get_positive_prompt_id(workflow)
    inputs = workflow[positive_prompt_id]["inputs"]
    if "text" not in inputs:
        raise ValueError(
            f"Node {positive_prompt_id} ({workflow[positive_prompt_id]['class_type']}) "
            "feeds the KSampler positive input but has no 'text' field"
        )
    inputs["text"] = text


def check_server(server: str = SERVER_URL) -> None:
    """Raise ValueError if the ComfyUI server does not respond.

    Args:
        server: The ComfyUI server URL.

    Raises:
        ValueError: If the server is unreachable.
    """
    try:
        requests.get(f"{server}/system_stats", timeout=3).raise_for_status()
    except requests.exceptions.RequestException as e:
        raise ValueError(f"ComfyUI is not responding at {server}. Is it running?") from e
