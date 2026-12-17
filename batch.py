"""Batch image generation with ComfyUI.

Reads prompts from a text file (one per line), runs each one through a
ComfyUI workflow exported in API format, and saves the images plus a
manifest.json (prompt, seed, files, errors) so every image can be reproduced.

Usage:
    python batch.py
    python batch.py --prompts prompts.txt --seed 42 --timeout 300
"""

import argparse
import copy
import json
import random
from datetime import datetime
from pathlib import Path

from comfy_client import (
    SERVER_URL,
    check_server,
    download_image,
    get_output_images,
    load_workflow,
    queue_prompt,
    set_prompt,
    set_seed,
    wait_for_result,
)

BASE_DIR = Path(__file__).parent
WORKFLOW_PATH = BASE_DIR / "workflow_api.json"
PROMPTS_PATH = BASE_DIR / "prompts.txt"
OUTPUT_DIR = BASE_DIR / "outputs"
MAX_SEED = 2**32 - 1


def load_prompts(path: Path) -> list[str]:
    """Read prompts from a text file, one per line.

    Blank lines and lines starting with '#' are ignored.

    Args:
        path: Path to the prompts file.

    Raises:
        ValueError: If the file contains no prompts.

    Returns:
        The list of prompts.
    """
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    prompts = [line for line in lines if line and not line.startswith("#")]
    if not prompts:
        raise ValueError(f"No prompts found in {path.name}")
    return prompts


def generate(
    workflow: dict,
    prompt: str,
    seed: int,
    index: int,
    dest_dir: Path,
    timeout: float,
) -> list[Path]:
    """Generate one piece: set prompt and seed, run it in ComfyUI, download the images.

    Args:
        workflow: The base workflow (never modified; a copy is used).
        prompt: The positive prompt text.
        seed: The seed for this piece.
        index: Position of the piece in the batch, used in the file name.
        dest_dir: Directory where the images are saved.
        timeout: Maximum seconds to wait for ComfyUI to finish the job.

    Returns:
        Paths of the downloaded images, named "<index>_<seed>.<ext>".
    """
    wf = copy.deepcopy(workflow)
    set_prompt(wf, prompt)
    set_seed(wf, seed)
    prompt_id = queue_prompt(wf)
    job = wait_for_result(prompt_id, timeout=timeout)
    images = get_output_images(job)

    paths = []
    for n, image in enumerate(images, start=1):
        name = f"{index:03d}_{seed}"
        if len(images) > 1:
            name += f"_{n}"
        paths.append(download_image(image, dest_dir, filename=name))
    return paths


def write_manifest(dest_dir: Path, data: dict) -> Path:
    """Save the run summary as manifest.json in dest_dir.

    Args:
        dest_dir: Directory of the run.
        data: The manifest content.

    Returns:
        Path of the manifest file.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / "manifest.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def run_batch(
    workflow: dict,
    prompts: list[str],
    dest_dir: Path,
    base_seed: int | None = None,
    timeout: float = 120,
) -> dict:
    """Generate one piece per prompt. A failed piece does not stop the batch.

    Args:
        workflow: The base workflow.
        prompts: The prompts to generate.
        dest_dir: Directory where the images and manifest are saved.
        base_seed: If given, seeds are derived from it so the batch is reproducible.
        timeout: Maximum seconds to wait for each piece.

    Returns:
        The manifest dict (also written to dest_dir/manifest.json).
    """
    rng = random.Random(base_seed)
    manifest = {
        "server": SERVER_URL,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "base_seed": base_seed,
        "items": [],
    }
    total = len(prompts)

    try:
        for i, prompt in enumerate(prompts, start=1):
            seed = rng.randint(0, MAX_SEED)
            print(f"[{i}/{total}] seed {seed}: {prompt[:60]}")
            item = {"index": i, "prompt": prompt, "seed": seed}
            try:
                paths = generate(workflow, prompt, seed, i, dest_dir, timeout)
            except (ValueError, TimeoutError) as e:
                item.update(status="failed", error=str(e))
                print(f"[{i}/{total}] FAILED: {e}")
            else:
                item.update(status="done", files=[p.name for p in paths])
            manifest["items"].append(item)
    except KeyboardInterrupt:
        print("\nInterrupted: saving what was generated so far.")
        manifest["interrupted"] = True
    finally:
        manifest["finished_at"] = datetime.now().isoformat(timespec="seconds")
        manifest_path = write_manifest(dest_dir, manifest)

    done = [it for it in manifest["items"] if it["status"] == "done"]
    failed = [it for it in manifest["items"] if it["status"] == "failed"]
    print(f"\nGenerated: {len(done)} | Failed: {len(failed)} | Output: {dest_dir}")
    for it in done:
        print(f"  {it['index']:03d} seed={it['seed']} -> {', '.join(it['files'])}")
    for it in failed:
        print(f"  FAILED {it['index']:03d}: {it['prompt'][:60]} -> {it['error']}")
    print(f"Manifest: {manifest_path}")
    return manifest


def parse_args() -> argparse.Namespace:
    """Parse the command-line arguments."""
    parser = argparse.ArgumentParser(description="Batch image generation with ComfyUI")
    parser.add_argument("--prompts", type=Path, default=PROMPTS_PATH, help="prompts file")
    parser.add_argument("--workflow", type=Path, default=WORKFLOW_PATH, help="API workflow")
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR, help="output folder")
    parser.add_argument("--seed", type=int, default=None, help="base seed (reproducible run)")
    parser.add_argument("--timeout", type=float, default=120, help="seconds per image")
    return parser.parse_args()


def main() -> None:
    """Entry point: validate inputs, then run the batch in a timestamped folder."""
    args = parse_args()
    if not args.workflow.is_file():
        raise SystemExit(
            f"Error: workflow not found: {args.workflow}\n"
            "In ComfyUI use Workflow > Export (API) and save the file there."
        )
    if not args.prompts.is_file():
        raise SystemExit(
            f"Error: prompts file not found: {args.prompts}\n"
            "Copy prompts.example.txt to prompts.txt and write one prompt per line."
        )
    try:
        check_server()
        workflow = load_workflow(args.workflow)
        prompts = load_prompts(args.prompts)
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"Error: {e}")

    run_dir = args.output / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_batch(workflow, prompts, run_dir, base_seed=args.seed, timeout=args.timeout)


if __name__ == "__main__":
    main()
