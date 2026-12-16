# Vision on the GPU

Optional. Without it everything runs on the CPU (`pip install -r requirements.txt`), only slower.

## Which file

```powershell
nvidia-smi --query-gpu=name,compute_cap --format=csv
```

| Compute capability | Cards | File |
|---|---|---|
| 6.x | GTX 10xx, e.g. **GTX 1050 Ti (6.1)** | `requirements-vision-gpu-pascal.txt` |
| 7.5 or more | GTX 16xx, RTX | `requirements-vision-gpu.txt` |

## Install

After the normal `pip install -r requirements.txt`, in the same environment:

```powershell
# 1. remove the CPU builds (paddlepaddle and paddlepaddle-gpu use the same folder, so it must go first)
pip uninstall -y torch torchvision paddlepaddle paddlepaddle-gpu
# 2. the file for your card
pip install -r requirements-vision-gpu-pascal.txt
# 3. one cuDNN for both (see below)
pip install --no-deps nvidia-cudnn-cu12==9.10.2.21
# 4. check it on YOUR card: real calculations on the GPU, not only "it loads"
python tools/check_gpu.py
```

Needs about 9 GB of free disk. `WinError 1455` while loading: enlarge the Windows page file.
**Running `pip install -r requirements.txt` again later puts the CPU builds back**: repeat steps 1 to 4 after it.
Back to the CPU: step 1, then `pip install -r requirements.txt`.

## Why these versions

| Choice | Reason | Basis |
|---|---|---|
| CUDA 12.6 builds only | torch 2.8 removed Pascal from its CUDA 12.8 / 12.9 builds; from torch 2.15 no CUDA 12 build exists | PyTorch release notes and the notice about 2.15 |
| torch 2.8.0 for Pascal | it ran on a GTX 1050 Ti (9 Dec 2026, driver 582.28) | measured by the team |
| not torch 2.9 to 2.14 for Pascal | the team got "no kernel image is available" on that card, although PyTorch lists Pascal for the CUDA 12.6 builds up to 2.14. Not explained: one may work, check it with `tools/check_gpu.py` before changing the pin | measured by the team, against PyTorch's own list |
| `+cu126` in the version | the same version number on PyPI is a CPU build on Windows | PyPI wheels |
| cuDNN 9.10.2 | the version torch 2.8 asks for; paddlepaddle-gpu asks for 9.5.1. Two different cuDNN in one process stop Windows from loading the second library (`WinError 127`). NVIDIA supports Pascal in 9.10.2 with CUDA 12 | package metadata, NVIDIA's support table, the team's test |
| `--no-deps` in step 3 | pip would refuse or undo it because of Paddle's 9.5.1. A later warning about this from `pip check` is expected | pip |

Import torch before paddle (`nelly_vision/ocr.py` does). With the `yolo` detector, install `ultralytics` with
`--no-deps`, or pip may replace torch.

## Four GB of video memory

The detector and OCR share it. On a CUDA detector they already run one after the other (`NELLY_PARALLEL_VISION`). If
memory still runs out, keep OCR on the CPU by leaving `paddlepaddle` (CPU) installed instead of `paddlepaddle-gpu`; the
detector alone gains the most.
