import os
import shutil
import sys
from pathlib import Path

import numpy as np

maya_tools, lora_path, out_dir, prefix = sys.argv[1:5]
parts = [Path(p) for p in sys.argv[5:]]
sys.path.insert(0, maya_tools)
from gguf_reader import GGUFFile  # noqa: E402

CHUNK = 16


def array(path, g, t, dtype, mode):
    return np.memmap(path, dtype=dtype, mode=mode, offset=g.data_start + t.offset, shape=tuple(reversed(t.shape)))


def bf16_to_f32(u16):
    return (u16.astype(np.uint32) << 16).view(np.float32)


def f32_to_bf16(f32):
    u = f32.view(np.uint32)
    return ((u + np.uint32(0x7FFF) + ((u >> 16) & np.uint32(1))) >> 16).astype(np.uint16)


lora = GGUFFile(Path(lora_path))
alpha = float(lora.metadata["adapter.lora.alpha"])
factors = {t.name: t for t in lora.tensors}
pairs = {}
for name, t in factors.items():
    if name.endswith(".lora_a"):
        base = name[: -len(".lora_a")]
        pairs[base] = (t, factors[base + ".lora_b"])
if len(factors) != 2 * len(pairs):
    sys.exit(f"{lora_path}: {len(factors)} tensors are not {len(pairs)} lora_a/lora_b pairs")

done = set()
for i, src in enumerate(parts, 1):
    g = GGUFFile(src)
    out = Path(out_dir) / f"{prefix}-{i:05d}-of-{len(parts):05d}.gguf"
    targets = [t for t in g.tensors if t.name in pairs]
    tmp = out.with_name(out.name + ".partial")
    tmp.unlink(missing_ok=True)
    if not targets:
        try:
            os.link(src, tmp)
        except OSError:
            shutil.copyfile(src, tmp)
        tmp.replace(out)
        print(f"{out.name}: {src.name} unchanged", flush=True)
        continue
    shutil.copyfile(src, tmp)
    for t in targets:
        a, b = pairs[t.name]
        if t.type_name != "BF16":
            sys.exit(f"{src.name}: {t.name} is {t.type_name}, not BF16")
        if a.shape[0] != t.shape[0] or b.shape[1] != t.shape[1] or a.shape[1] != b.shape[0] \
                or a.shape[2:] != t.shape[2:] or b.shape[2:] != t.shape[2:]:
            sys.exit(f"{t.name}: weight {t.shape}, lora_a {a.shape}, lora_b {b.shape} do not fit")
        scale = np.float32(alpha / a.shape[1])
        w_in = array(src, g, t, np.uint16, "r")
        w_out = array(tmp, g, t, np.uint16, "r+")
        fa = array(lora_path, lora, a, np.float16, "r")
        fb = array(lora_path, lora, b, np.float16, "r")
        if len(t.shape) == 2:
            delta = fb.astype(np.float32) @ fa.astype(np.float32)
            w_out[:] = f32_to_bf16(bf16_to_f32(w_in) + scale * delta)
        else:
            for e in range(0, w_in.shape[0], CHUNK):
                delta = fb[e:e + CHUNK].astype(np.float32) @ fa[e:e + CHUNK].astype(np.float32)
                w_out[e:e + CHUNK] = f32_to_bf16(bf16_to_f32(w_in[e:e + CHUNK]) + scale * delta)
        w_out.flush()
        del w_out
        done.add(t.name)
    with tmp.open("rb+") as fh:
        os.fsync(fh.fileno())
    tmp.replace(out)
    print(f"{out.name}: {len(targets)} tensors merged from {src.name}", flush=True)

missing = sorted(set(pairs) - done)
if missing:
    sys.exit(f"{len(missing)} LoRA tensors have no weight in the parts: {', '.join(missing[:5])}")
print(f"merged {len(done)} tensors (alpha {alpha}, rank {next(iter(pairs.values()))[0].shape[1]})")
