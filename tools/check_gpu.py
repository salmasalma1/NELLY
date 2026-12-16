"""
Does the installed torch + paddle really work on THIS machine's GPU?    python tools/check_gpu.py

"CUDA is available" and "the package imports" prove little: a build without code for an older card loads and then fails
on the first calculation. So this runs the operations NELLY needs, in NELLY's order (torch first, then paddle), both in
one process, and compares the results with the CPU. No model weights, no screen, nothing is downloaded.
Exit code: 0 everything works on the GPU, 1 something failed, 3 there is no GPU build here (the CPU setup).
"""
import sys

rows = []


def check(name, fn):
    try:
        detail = fn()
        rows.append((name, "PASS", detail))
    except Exception as e:                                               # noqa: BLE001
        rows.append((name, "FAIL", f"{type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''}"))
    print(f"  {rows[-1][1]}  {name}: {rows[-1][2]}")
    return rows[-1][1] == "PASS"


def main() -> int:
    import torch
    import torchvision
    print(f"torch {torch.__version__}, torchvision {torchvision.__version__}, built for CUDA {torch.version.cuda}")
    if not torch.cuda.is_available():
        print("No usable GPU build of torch here: vision runs on the CPU. For a GPU see docs/VISION_GPU.md.")
        return 3
    card = torch.cuda.get_device_properties(0)
    need = f"sm_{card.major}{card.minor}"
    print(f"{card.name}, compute capability {card.major}.{card.minor}, {card.total_memory / 2**30:.1f} GB")
    print(f"this torch holds code for: {', '.join(torch.cuda.get_arch_list())}  (your card: {need})")

    def conv():
        torch.manual_seed(0)
        net, x = torch.nn.Conv2d(3, 16, 3, padding=1), torch.rand(1, 3, 320, 320)
        with torch.inference_mode():
            a = net(x)
            b = net.cuda()(x.cuda()).cpu()
        assert torch.allclose(a, b, atol=1e-4), "the GPU result differs from the CPU result"
        return f"cuDNN {torch.backends.cudnn.version()}, same result as the CPU"

    def script():
        with torch.inference_mode():
            m = torch.jit.trace(torch.nn.Sequential(torch.nn.Conv2d(3, 4, 3), torch.nn.SiLU()), torch.rand(1, 3, 64, 64))
            m.cuda()(torch.rand(1, 3, 1280, 1280).cuda()).sum().item()
        return "a TorchScript model at the detector's input size"

    def nms():
        from torchvision.ops import nms as f
        boxes = torch.tensor([[0., 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]]).cuda()
        assert f(boxes, torch.tensor([.9, .8, .7]).cuda(), 0.45).tolist() == [0, 2]
        return "torchvision NMS on the GPU (the detector falls back to the CPU for this step if it fails)"

    ok = check("torch convolution", conv) and check("torch TorchScript", script)
    check("torchvision", nms)

    def paddle_conv():
        import paddle
        if not paddle.device.is_compiled_with_cuda():
            return f"paddle {paddle.__version__} is a CPU build: OCR runs on the CPU (allowed)"
        paddle.set_device("gpu")
        net = paddle.nn.Conv2D(3, 8, 3)
        float(net(paddle.rand([1, 3, 320, 320])).sum())
        return f"paddle {paddle.__version__}, cuDNN {paddle.version.cudnn()}, on the GPU"

    if ok and check("paddle in the same process", paddle_conv):
        check("torch again, after paddle", conv)
    print(f"video memory used by torch at most: {torch.cuda.max_memory_allocated() / 2**20:.0f} MB")
    bad = [n for n, s, _ in rows if s == "FAIL" and n != "torchvision"]
    print("RESULT: " + (f"NOT working: {', '.join(bad)}" if bad else "the GPU stack works for these operations. The real "
                        "models are checked with: python tools/vision_check.py"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
