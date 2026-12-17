# comfy-batch

Generate many images with ComfyUI from a simple text file of prompts.

You write one prompt per line. The script sends each one to ComfyUI, waits for the result, and saves the image with a clear file name. If one image fails, the rest keep going. At the end, it saves a report of everything that happened.

## What it does

- Reads your prompts from a text file.
- Uses your own ComfyUI workflow, so the model and settings are yours.
- Gives each image its own seed.
- Saves each run in its own folder, so a new run never overwrites an old one.
- Saves a `manifest.json` with the prompt, seed, files and errors of every image.

## How it works

1. It checks that ComfyUI is running and that the workflow is valid.
2. It loads your workflow and your prompts.
3. For each prompt, it makes a copy of the workflow, sets the prompt text and a seed, and sends it to ComfyUI. The original workflow is never changed.
4. It waits until ComfyUI finishes, then downloads the saved image.
5. It writes the report and prints a summary.

The script finds the nodes it needs by their type (for example, the sampler), not by their number. This means it keeps working if you edit or re-export your workflow and the node numbers change.

## Requirements

- Python 3.10 or newer
- ComfyUI, installed and running on your computer (default address: `http://127.0.0.1:8188`)

## Quick start

1. Install the dependencies:

   ```bash
   python3 -m venv myvenv          # on Windows: python -m venv myvenv
   source myvenv/bin/activate      # on Windows: myvenv\Scripts\activate
   pip install -r requirements.txt
   ```

2. In ComfyUI, build your workflow and export it with **Export (API)** from the Workflow menu. Save it in this folder as `workflow_api.json`. (If you do not see that option, turn on the developer options in the ComfyUI settings.) A file saved with the normal **Save** option will not work, and the script will tell you so.

   The repository does not include a workflow: each user exports their own, with their own model and settings. Your `workflow_api.json` stays on your computer and is not uploaded to git.

   Tip: if you use a Lightning or Turbo model, set the steps, CFG and sampler that the model recommends (for example, 4 to 8 steps and a CFG of 1 to 2) before you export. The usual 20 steps and CFG 8 are slower and give worse images with these models.

3. Copy the example prompts file and write your own prompts in it, one per line. Empty lines and lines starting with `#` are ignored.

   ```bash
   cp prompts.example.txt prompts.txt      # on Windows: copy prompts.example.txt prompts.txt
   ```

   Your `prompts.txt` is not uploaded to git.

4. Start ComfyUI, then run:

   ```bash
   python batch.py
   ```

## Options

| Option | What it does | Default |
|---|---|---|
| `--prompts` | Text file with the prompts | `prompts.txt` |
| `--workflow` | Workflow exported in API format | `workflow_api.json` |
| `--output` | Folder where each run is saved | `outputs` |
| `--seed` | Starting seed, so a run can be repeated | random |
| `--timeout` | Maximum seconds to wait for each image | `120` |

Examples:

```bash
python batch.py --seed 42
python batch.py --prompts my_prompts.txt --timeout 300
```

With the same `--seed` and the same prompts, the script uses the same seeds every time. Together with the same workflow and model, this repeats a result. On some GPUs (for example, Apple Silicon) the images can differ by a few pixels between runs, even with the same seed.

If ComfyUI runs on another address, set the `COMFYUI_URL` environment variable.

On macOS or Linux:

```bash
COMFYUI_URL=http://192.168.1.50:8188 python batch.py
```

On Windows (PowerShell):

```powershell
$env:COMFYUI_URL = "http://192.168.1.50:8188"; python batch.py
```

## What your workflow needs

- Exactly one `KSampler` node.
- The positive prompt connected to the `positive` input of that sampler. The connected node must have a text field, as `CLIP Text Encode` does.
- At least one `Save Image` node. Images from `Preview Image` nodes are temporary, so they are ignored.

## Output

Every run creates a new folder named with the date and time:

```
outputs/
└── 20261203_140500/
    ├── 001_1767584168.png
    ├── 002_3045218890.png
    ├── 003_2468915153.png
    └── manifest.json
```

The first number in each file name is the position of the prompt in your list. The second is the seed.

The `manifest.json` is the report of the run:

```json
{
  "server": "http://127.0.0.1:8188",
  "started_at": "2026-12-03T14:05:00",
  "base_seed": 42,
  "items": [
    {"index": 1, "prompt": "...", "seed": 1767584168, "status": "done", "files": ["001_1767584168.png"]},
    {"index": 2, "prompt": "...", "seed": 3045218890, "status": "failed", "error": "..."}
  ],
  "finished_at": "2026-12-03T14:07:10"
}
```

If you stop the run with Ctrl+C, the images already made are kept, the manifest is saved, and it is marked with `"interrupted": true`.

## Project structure

```
comfy-batch/
├── batch.py            # runs the batch and writes the report
├── comfy_client.py     # talks to ComfyUI (send, wait, download)
├── prompts.example.txt # example prompts, copy it to prompts.txt
├── prompts.txt         # your prompts (not in git)
├── workflow_api.json   # your exported workflow (not in git)
├── requirements.txt
├── requirements-dev.txt
├── tests/              # unit tests, no ComfyUI needed (with a sample workflow)
└── outputs/            # one folder per run (not in git)
```

To run the tests:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Good to know

- Images only for now. Video workflows are not supported yet.
- Pieces are generated one at a time.
- If ComfyUI is not running, the script stops at the start with a clear message instead of failing on every prompt.
- If ComfyUI rejects a workflow (for example, a model name that does not exist), the summary shows which node failed and why.
