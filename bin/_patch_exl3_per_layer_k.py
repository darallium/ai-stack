"""one-spark の EXL3 ローダーを、層ごとに K が違う pack (MikeRoz 2.51bpw: K=2 と K=3 の層が混在) に対応させる。

ルーティング専門家の trellis を全層 int(bits) で確保していたのを、tensor_storage ledger にある
その層の実際の K で確保するよう変える。推論側は元から trellis の形状から K を取っているので変更しない。
使い方: python _patch_exl3_per_layer_k.py <site-packages>/vllm/model_executor/layers/quantization/exl3.py
"""
import sys
from pathlib import Path

HELPER = r'''
def _exl3_routed_k(quant_config, prefix: str) -> int:
    # Mixed-K packs need each layer's own K; int(bits) only fits uniform packs.
    import re

    default = int(quant_config.bits)
    m = re.search(r"layers\.(\d+)\.", prefix or "")
    ledger = getattr(quant_config, "tensor_storage", None) or {}
    if m is None or not ledger:
        return default
    suffix = f"layers.{m.group(1)}.mlp.experts.0.gate_proj"
    for key, entry in ledger.items():
        if key.endswith(suffix):
            for name, meta in (entry.get("stored_tensors") or {}).items():
                if name.endswith(".trellis"):
                    return int(meta["shape"][-1]) // 16
    return default


'''

EDITS = (
    (
        "            return Exl3MoEMethod(layer.moe_config, self)\n",
        "            return Exl3MoEMethod(layer.moe_config, self, prefix)\n",
    ),
    (
        "    def __init__(self, moe, quant_config: Exl3Config) -> None:\n"
        "        super().__init__(moe)\n"
        "        self.quant_config = quant_config\n"
        "        self.bits = int(quant_config.bits)\n",
        "    def __init__(self, moe, quant_config: Exl3Config, prefix: str = \"\") -> None:\n"
        "        super().__init__(moe)\n"
        "        self.quant_config = quant_config\n"
        "        self.bits = _exl3_routed_k(quant_config, prefix)\n",
    ),
    (
        "class Exl3MoEMethod(FusedMoEMethodBase):\n",
        HELPER.lstrip("\n") + "class Exl3MoEMethod(FusedMoEMethodBase):\n",
    ),
)


def main() -> None:
    path = Path(sys.argv[1])
    text = path.read_text()
    if "def _exl3_routed_k(" in text:
        print("exl3 per-layer K: already patched")
        return
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f"exl3 per-layer K: patch target not found exactly once: {old.splitlines()[0]!r}")
        text = text.replace(old, new)
    compile(text, str(path), "exec")
    path.write_text(text)
    for pyc in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
        pyc.unlink(missing_ok=True)
    print("exl3 per-layer K: patched", path)


if __name__ == "__main__":
    main()
