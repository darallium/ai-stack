"""パックを直接書き換えずビューを作るのは、veloGB10 や exllamav3 からもパックをそのまま使えるようにしておくため。

重複テンソルを持つシャードをシンボリックリンクにせず、重複を除いたコピーにするのは、vLLM が index ではなく
ファイル内の全テンソルを読み、index 再生成ツールも重複を拒否するため (HermiHg-MTP 版は MTP ヘッドの
59 テンソルを model-00007 と zz_mtp_head_hermihg の両方に持つ)。
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

SKIP = {"config.json", "model.safetensors.index.json", "REVISION"}
CHUNK = 64 * 1024 * 1024


def read_header(path: Path) -> tuple[int, dict]:
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return n, json.loads(f.read(n))


def write_filtered(src: Path, dst: Path, drop: set[str]) -> None:
    n, header = read_header(src)
    base = 8 + n
    meta = header.pop("__metadata__", None)
    kept = sorted(
        ((k, v) for k, v in header.items() if k not in drop),
        key=lambda kv: kv[1]["data_offsets"][0],
    )
    new: dict = {} if meta is None else {"__metadata__": meta}
    ranges: list[list[int]] = []
    pos = 0
    for name, info in kept:
        begin, end = info["data_offsets"]
        new[name] = {"dtype": info["dtype"], "shape": info["shape"], "data_offsets": [pos, pos + end - begin]}
        if ranges and ranges[-1][0] + ranges[-1][1] == base + begin:
            ranges[-1][1] += end - begin
        else:
            ranges.append([base + begin, end - begin])
        pos += end - begin
    blob = json.dumps(new, separators=(",", ":")).encode()
    blob += b" " * (-len(blob) % 8)
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(struct.pack("<Q", len(blob)))
        fo.write(blob)
        for offset, size in ranges:
            fi.seek(offset)
            while size:
                buf = fi.read(min(CHUNK, size))
                if not buf:
                    raise SystemExit(f"{src}: unexpected end of file")
                fo.write(buf)
                size -= len(buf)
        fo.flush()
        os.fsync(fo.fileno())
    n2, check = read_header(dst)
    check.pop("__metadata__", None)
    if dst.stat().st_size != 8 + n2 + pos or set(check) != {k for k, _ in kept}:
        raise SystemExit(f"{dst}: verification failed")
    print(f"deduplicated {src.name}: dropped {len(drop)} tensor(s) that the index maps to another file")


def alias_lm_head(cfg_path: Path) -> None:
    # lm_head を改名せず別名を足すのは、MTP 側の lm_head が vLLM でも lm_head という名前で引かれるため
    cfg = json.loads(cfg_path.read_text())
    holders = [cfg, cfg.get("text_config") or {}]
    added = 0
    for holder in holders:
        layers = ((holder.get("quantization_config") or {}).get("non_routed_exl3") or {}).get("layers")
        if layers and "lm_head" in layers and "language_model.lm_head" not in layers:
            layers["language_model.lm_head"] = dict(layers["lm_head"])
            added += 1
    if added:
        cfg_path.write_text(json.dumps(cfg, indent=2))
        print(f"lm_head: added language_model.lm_head alias (bits={cfg['quantization_config']['non_routed_exl3']['layers']['lm_head']['bits']})")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pack_dir", type=Path)
    parser.add_argument("view_dir", type=Path)
    parser.add_argument("pack_tools_dir", type=Path, help="vllm-exl3/tools/exl3_pack_tools")
    parser.add_argument("stamp")
    args = parser.parse_args()
    pack, view, tools, stamp = args.pack_dir.resolve(), args.view_dir, args.pack_tools_dir, args.stamp
    if view.resolve() == pack:
        raise SystemExit("view_dir must differ from pack_dir")
    index = json.loads((pack / "model.safetensors.index.json").read_text())["weight_map"]

    tmp = view.with_name(view.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for src in sorted(pack.iterdir()):
        if src.name.startswith(".") or src.name in SKIP or not src.is_file():
            continue
        dst = tmp / src.name
        if src.suffix == ".safetensors":
            _, header = read_header(src)
            drop = {k for k in header if k != "__metadata__" and index.get(k, src.name) != src.name}
            if drop:
                write_filtered(src, dst, drop)
                continue
        dst.symlink_to(src)
    shutil.copyfile(pack / "config.json", tmp / "config.json")

    py = [sys.executable, "-I"]
    subprocess.run([*py, str(tools / "qwen_pack_scan.py"), str(tmp)], check=True)
    subprocess.run([*py, str(tools / "qwen_pack_config.py"), str(tmp)], check=True)
    alias_lm_head(tmp / "config.json")
    subprocess.run([*py, str(tools / "regenerate_safetensors_index.py"), str(tmp)], check=True)
    (tmp / "VIEW").write_text(stamp)

    old = view.with_name(view.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if view.exists():
        view.rename(old)
    tmp.rename(view)
    shutil.rmtree(old, ignore_errors=True)
    print("view ready:", view)


if __name__ == "__main__":
    main()
