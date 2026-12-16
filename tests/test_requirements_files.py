"""The vision requirement files say one thing: CPU by default, GPU only on request, no GPU pin that pip could answer with
a CPU build, and the commands in the docs name files and versions that exist."""
import os
import re
import sys
sys.path.insert(0, ".")


def read(name):
    with open(name, encoding="utf-8") as f:
        return f.read()


def pins(name):
    """{package: version} of one file, with the files it includes."""
    out = {}
    for line in read(name).splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("-r "):
            out.update(pins(line[3:].strip()))
        m = re.match(r"([A-Za-z0-9_.\-]+)==([^\s;]+)", line)
        if m:
            assert m.group(1).lower() not in out, f"{m.group(1)} is pinned twice in {name}"
            out[m.group(1).lower()] = m.group(2)
    return out


base, cpu = pins("requirements-vision-base.txt"), pins("requirements-vision.txt")
pascal, newer = pins("requirements-vision-gpu-pascal.txt"), pins("requirements-vision-gpu.txt")
assert not {"torch", "torchvision", "paddlepaddle", "paddlepaddle-gpu"} & set(base)
for p in (cpu, pascal, newer):
    assert {k: p[k] for k in base} == base, "the common packages are the same everywhere"
# the default never pulls a GPU package and never points at a GPU index
assert not any("cu1" in v or "gpu" in k or "nvidia" in k for k, v in pins("requirements.txt").items())
assert "extra-index-url" not in read("requirements.txt") + read("requirements-vision.txt")
assert pins("requirements.txt")["torch"] == cpu["torch"], "requirements.txt installs the CPU set"
# a GPU pin must carry its CUDA version (PyPI has the same number as a CPU build), and have exactly one paddle
for p in (pascal, newer):
    assert p["torch"].endswith("+cu126") and p["torchvision"].endswith("+cu126") and "paddlepaddle" not in p
    assert p["paddlepaddle-gpu"] == cpu["paddlepaddle"]
assert pascal["torch"].startswith("2.8.0"), "the version measured on a GTX 1050 Ti; see docs/VISION_GPU.md before changing"
# documented commands
for doc in ("docs/VISION_GPU.md", "README.md", "requirements-vision.txt", "requirements-vision-gpu.txt",
            "requirements-vision-gpu-pascal.txt", "requirements-browser.txt", "docs/ENVIRONMENT.md"):
    for name in re.findall(r"requirements[\w\-]*\.txt", read(doc)):
        assert os.path.isfile(name), f"{doc} names {name}, which does not exist"
guide = read("docs/VISION_GPU.md")
assert "Python 3.11 to 3.13" in read("README.md") and "Python 3.11 to 3.13" in read("requirements-vision.txt")
assert "torch 2.8.0 for Pascal" in guide and "nvidia-cudnn-cu12==9.10.2.21" in guide and os.path.isfile("tools/check_gpu.py")
print("OK")
