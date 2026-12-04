"""Qwen EXL3 パックから、vllm-exl3 で読める「ビュー」ディレクトリを作る (元のパックは変更しない)。

hf download したパックはそのまま残し (veloGB10 や exllamav3 からも使える状態のまま)、ビューには
  - パックの各ファイルへのシンボリックリンク
  - config.json のコピー (vllm-exl3 の qwen_pack_config.py が書き換える)
  - 同じテンソル名を別ファイルにも持つシャードの、重複を除いたコピー
を置き、vllm-exl3 のパック用ツール (scan → config 書き換え → index 再生成) をビューに対して実行する。

HermiHg-MTP 版のパックは MTP ヘッドの 59 テンソルを model-00007 と zz_mtp_head_hermihg の両方に持ち、
元の index で zz_ 側を選ばせている。vLLM は index ではなくファイル内の全テンソルを読み、
index 再生成ツールも重複を拒否するため、元の index が別ファイルに割り当てているテンソルを除いたコピーを作る。

使い方: python -I _qwen_pack_view.py <pack_dir> <view_dir> <vllm-exl3/tools/exl3_pack_tools> <stamp>
"""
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
    """src から drop のテンソルを除いた safetensors を dst に書く (データはバイト単位でそのまま写す)。"""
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
    """lm_head の K を、vLLM 側の名前 language_model.lm_head でも引けるようにする。

    qwen_pack_config.py は dense linear の K をパック内の名前で記録し、model.language_model.* などの
    接頭辞だけを vLLM 側の名前に読み替える。トップレベルの lm_head は読み替えられないので、vLLM の
    language_model.lm_head は既定の K (dense linear で最も多い K) で確保される。turboderp のパックは
    lm_head も既定と同じ K なので問題にならないが、HermiHg-MTP 版は lm_head が K=5 (head_bits 5)、
    既定が K=4 のため `EXL3 linear load shape mismatch ... dest (160, 15520, 64) != loaded (160, 15520, 80)`
    で読み込みが止まる。MTP 側の lm_head は vLLM でも lm_head という名前なので、そのままでよい。
    """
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
    pack, view, tools, stamp = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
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
