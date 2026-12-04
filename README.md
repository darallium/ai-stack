# ai-stack

SearXNG / Open WebUI / Open Terminal を、sudo なし・mise と Nix だけで構築し、systemd user サービスとして常駐させる。

| サービス | URL | 実体 |
|---|---|---|
| SearXNG | http://127.0.0.1:8888 | Nix (`nixpkgs#searxng`) |
| Open WebUI | http://127.0.0.1:8080 | `uvx open-webui@0.13.5` |
| Open Terminal | http://127.0.0.1:8000 | `uvx open-terminal@0.18.9` |
| vLLM | http://127.0.0.1:8001/v1 | GLM-5.3-Flash Uncensored EXL3 2.51bpw と Qwen3.8-Flash-Next Uncensored EXL3 3bpw を `vllm.env` で切り替え (どちらもネイティブ実行)。**DGX Spark 専用**。Open WebUI の LLM 基盤 |
| Docling Serve | http://127.0.0.1:5001 | `uvx docling-serve@1.41.0` (CPU 版 torch) |
| Caddy | https://\<このマシンのIP\>:8443 | Nix (`nixpkgs#caddy`)。Open WebUI (`/`) と vLLM API (`/v1/*`) を LAN に公開 |

その他に、毎日 03:30 の Open WebUI バックアップ (systemd timer) を持つ。

Open WebUI の LLM 基盤は vLLM (Ollama は使わない)。

## 前提

- Linux (systemd), `git`, `curl`
- vLLM を使う場合: DGX Spark (aarch64 / GB10) と CUDA 13 ツールキット・gcc / g++ (どちらも DGX OS 標準)、空きディスク約 210 GiB。それ以外のマシンでは vLLM 関連は何もしない (他のサービスは通常どおり動く)。
- Nix 2.24 以上 (`nix-command` と `flakes` が有効)

Nix の experimental features が無効だと `mise bootstrap` が
`experimental Nix feature 'nix-command' is disabled` で失敗する (mise は Nix の設定を変更しない)。
その場合は先に有効化する。

```sh
mkdir -p ~/.config/nix
grep -qs '^experimental-features' ~/.config/nix/nix.conf \
  || echo 'experimental-features = nix-command flakes' >> ~/.config/nix/nix.conf
nix config show experimental-features   # nix-command flakes が出ればOK
```

NixOS / home-manager で `nix.conf` を管理している場合は、そちらの設定に `nix-command flakes` を追加する。

`nixpkgs#searxng` の解決に失敗する場合 (`cannot find flake 'flake:nixpkgs' in the flake registries`、
`cannot parse flake registry ... empty input`) は、グローバル registry が壊れている。
ユーザー registry に nixpkgs を明示登録する。これはリビジョン固定も兼ねる (何度実行しても安全)。

```sh
nix registry add nixpkgs github:NixOS/nixpkgs/7687e73ff4391c39d61e37f5628756e47bfb0cdf
nix eval --raw nixpkgs#searxng.version   # 0-unstable-2026-10-25
```

## セットアップ

```sh
# 0. Nix の experimental features を有効化 (有効なら不要。上記「前提」参照)
mkdir -p ~/.config/nix
grep -qs '^experimental-features' ~/.config/nix/nix.conf \
  || echo 'experimental-features = nix-command flakes' >> ~/.config/nix/nix.conf

# 0'. nixpkgs を固定 (registry が壊れていても解決できる。全マシンで同じ searxng になる)
nix registry add nixpkgs github:NixOS/nixpkgs/7687e73ff4391c39d61e37f5628756e47bfb0cdf

# 1. mise が無ければ入れる
curl https://mise.run | sh
export PATH="$HOME/.local/bin:$PATH"

# 2. clone
git clone <YOUR_REPO_URL> ~/workdir/ai-stack
cd ~/workdir/ai-stack

# 3. 適用内容を確認 (何も変更されない)
mise trust
mise bootstrap --dry-run

# 4. 適用 (nix パッケージ導入 → user サービス作成・起動 → linger 有効化 → DGX Spark なら vLLM の 2 モデル分のランタイムとモデル取得)
mise bootstrap
```

clone と適用を 1 コマンドで行うこともできる (clone 先は固定)。

```sh
mise bootstrap --from <YOUR_REPO_URL> --from-dir ~/workdir/ai-stack
```

## 確認

```sh
cd ~/workdir/ai-stack
mise run status
curl -s 'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200
curl -s http://127.0.0.1:8000/health
```

## vLLM (DGX Spark 専用)

Open WebUI の LLM 基盤。他のサービスと同じく、systemd user サービス `dev.mise.vllm` がネイティブのプロセスとして起動する (Docker は使わない)。**DGX Spark (aarch64 / GB10, 統一メモリ 128GB) でのみ動く**。それ以外のマシンでは `bin/vllm` と `bin/vllm-setup --if-spark` が何もせず終了するので、同じ `mise bootstrap` を全マシンで使える。

`mise bootstrap` が 2 つのモデル (プロファイル) のランタイムと重みを両方用意する。どちらで起動するかは `~/.config/ai-stack/vllm.env` の `VLLM_PROFILE` で選び、サービスを再起動すると切り替わる。統一メモリに載るのは一度に 1 つだけ。

| | `glm` (既定) | `qwen` |
|---|---|---|
| モデル | [`MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3`](https://huggingface.co/MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3) `d6eb7f5` (約 98 GiB, MIT) | [`doth4580/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP`](https://huggingface.co/doth4580/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP) `efdfd76` (約 68 GiB, Qwen Community License 1.0。MTP ヘッドは HermiHg 作で Apache-2.0) |
| 中身 | GLM-5.3-Flash の検閲除去版、全層 EXL3 2.51bpw (K=2 と K=3 の層が混在) | Qwen3.8-Flash-Next (`qwen4_exp`) の検閲除去版、EXL3 3.05bpw (n-gram 表 K=3) + HermiHg の MTP ドラフトヘッド |
| ランタイム | [Public-Bytes/glm-5.3-one-spark](https://github.com/Public-Bytes/glm-5.3-one-spark) の公開イメージから取り出したパッチ済み vLLM | PyPI の vLLM 0.29.0 + [exllamav3](https://github.com/turboderp-org/exllamav3) 1.4.7 (ソースからビルド) + [vllm-exl3](https://github.com/vcruz305/vllm-exl3) (AGPL-3.0) |
| 起動構成の出典 | one-spark の `start.sh` / `serve-one-spark.sh` | [vcruz305/Qwen3.8-Flash-Next-EXL3-DGX-Spark-recipe](https://github.com/vcruz305/Qwen3.8-Flash-Next-EXL3-DGX-Spark-recipe) の `vllm-plugin/serve.sh` |
| 既定設定 | `max-model-len 65536`, `max-num-seqs 4`, `gpu-memory-utilization 0.90`, FP8 KV, 投機的デコードなし | `max-model-len 131072`, `max-num-seqs 4`, `gpu-memory-utilization 0.80`, BF16 KV, MTP k=3 |
| 公開名 (`/v1/models`) | `GLM-5.3-Flash-Uncensored-EXL3-2.51bpw` | `Qwen3.8-Flash-Next-Uncensored-EXL3-3bpw` |

**どちらも素の vLLM (`pip install vllm` / `uvx vllm`) だけでは動かない。** 本家の vLLM は EXL3 形式を読めない。GLM-5.3 (Glm5Next) の EXL3 を読める vLLM は one-spark のビルドにしか無く、そのベースはローカルビルドでソースから再現できないため、イメージ内のファイルをそのまま使っている。Qwen は vLLM 0.29.0 に `Qwen4ExpForConditionalGeneration` が入っているので、EXL3 を vllm-exl3 プラグインで足す。

### 切り替え

```sh
f=~/.config/ai-stack/vllm.env
touch "$f" && sed -i '/^VLLM_PROFILE=/d' "$f" && echo 'VLLM_PROFILE=qwen' >> "$f"   # GLM に戻すときは glm
systemctl --user restart dev.mise.vllm
journalctl --user -u dev.mise.vllm -f   # "Application startup complete." まで待つ
```

起動までの時間は GLM が約 15 分 (Spark での実測)、Qwen が約 10 分 (レシピの計測で 9.5 分)。切り替えると `/v1/models` の名前が変わるので、Open WebUI ではチャット画面でモデルを選び直す。

### 前提 (DGX Spark)

- CUDA 13 ツールキット (`/usr/local/cuda`。DGX OS 標準)。GLM では FlashInfer の JIT、Qwen では exllamav3 の CUDA 拡張のビルドに `nvcc` を使う
- `gcc` / `g++` (DGX OS 標準)
- 空きディスク約 210 GiB: GLM (モデル 98 GiB + ランタイム 15 GiB) と Qwen (モデル 68 GiB + vLLM 用ビュー 4 GiB + ランタイム十数 GiB) と作業領域

### セットアップ

`mise bootstrap` に含まれている (bootstrap タスクの最後で `bin/vllm-setup --if-spark` が走る)。単独で実行・再試行する場合:

```sh
cd ~/workdir/ai-stack
mise run vllm:setup
```

済んだ段階は飛ばすので、何度実行してもよい。サービスを再起動するのは、起動中のプロファイルの中身を用意し直したときと、サービスが止まっているときだけ (片方を追加しても、動いている方は止めない)。用意するプロファイルを絞るなら `VLLM_SETUP_PROFILES=qwen` のように指定する (既定は `glm qwen`)。

`glm` の手順:

1. `crane export` でイメージを取得し、`/usr/local/lib/python3.12/dist-packages` と `/opt/glm53` だけを `~/.local/share/ai-stack/vllm-runtime/rootfs/` に展開 (約 9 GiB の取得。イメージが同じなら飛ばす)
2. uv 管理の Python 3.12 で venv を作り、展開した dist-packages を `.pth` で読み込ませる
3. パッチを当てる
   - イメージ内の `.pth` が `/usr/local/lib/python3.12/dist-packages` を指していれば、展開先のパスに書き換える
   - one-spark がコンテナ起動時に毎回当てていたパッチ (動画プレースホルダ, GB10 の persistent_topk 無効化) を、展開先のパスに書き換えて一度だけ適用
   - `bin/_patch_exl3_per_layer_k.py`: ルーティング専門家の重み領域を、層ごとの実際のビット数 (K) で確保するよう EXL3 ローダーを修正。MikeRoz 2.51bpw は K=2 の層 (22) と K=3 の層 (20) が混在しており、one-spark のローダーは全層を `int(2.51)=2` で確保するため、そのままだと `EXL3 load shape mismatch ... dest (128, 256, 32) != loaded (128, 256, 48)` で読み込みに失敗する。K は pack 同梱の `quantization_config.json` (tensor_storage) から取る
4. `torch` / `vllm` / `exllamav3_ext` の import と `exl3` の登録を確認
5. モデルを `hf download` (中断しても再実行で再開。完了済みなら飛ばす)

`qwen` の手順 (ランタイムは `~/.local/share/ai-stack/vllm-qwen-runtime/`):

1. uv 管理の Python 3.12 で venv を作り、`vllm==0.29.0` を入れる (PyPI の aarch64 wheel。torch 2.13.0 / CUDA 13)
2. exllamav3 v1.4.7 と vllm-exl3 (コミット `94c29ba`, Spark で計測された版) のソースを GitHub から取得
3. exllamav3 に aarch64 用パッチ (vllm-exl3 同梱。x86 専用の命令を除く) を当て、CUDA 拡張を sm_121 向けにビルド。vLLM が動いている間はメモリを空けるため並列数を 2 に絞る (`MAX_JOBS` で変更可)。数十分かかる
4. vllm-exl3 を入れる
5. vLLM に Qwen4Exp 用のパッチを 3 件当てる (n-gram 表と lm_head に量子化設定を渡す、ビジョンの qkv、MTP の lm_head)。vllm-exl3 同梱で、再適用しても安全
6. import と `exl3` / `Qwen4ExpForConditionalGeneration` の登録、torch の CUDA 13 を確認
7. モデルを `hf download` (約 68 GiB。再開可)
8. `bin/_qwen_pack_view.py` で vLLM 用のビュー `~/models/<モデル名>.vllm/` を作る (下記)

**ビューを作る理由**: vllm-exl3 はパックの `config.json` と `model.safetensors.index.json` を書き換えて読む前提だが、ダウンロードしたパックはそのまま残したい (再ダウンロードの検証や、veloGB10 / exllamav3 からも使えるように)。そこでビューにはパックへのシンボリックリンクと設定のコピーを置き、vllm-exl3 のツール (パックの走査 → `quantization_config` の書き換え → index の再生成) をビューに対して実行する。加えてこのパックは MTP ヘッドの 59 テンソルを `model-00007` と `zz_mtp_head_hermihg.safetensors` の両方に持ち、元の index で後者を選ばせている。vLLM は index ではなくファイル内の全テンソルを読み、index 再生成ツールも重複を拒否するので、`model-00007` だけは重複分を除いたコピー (3.7 GiB) をビューに作る。もう 1 点、vllm-exl3 のツールは lm_head のビット数をパック内の名前 `lm_head` でしか記録しないため、vLLM 側の名前 `language_model.lm_head` では既定のビット数 (このパックでは 4) で確保されてしまう。このパックの lm_head は 5 ビットなので、ビューの設定に `language_model.lm_head` の行を足している (足さないと `EXL3 linear load shape mismatch ... dest (160, 15520, 64) != loaded (160, 15520, 80)` で読み込みが止まる)。

### 設定の変更

`~/.config/ai-stack/vllm.env` に書き、`systemctl --user restart dev.mise.vllm`。プロファイルごとの値は `GLM_*` / `QWEN_*` に書くと、切り替えても互いに影響しない。`VLLM_*` の形 (例: `VLLM_MAX_MODEL_LEN`) で書くと、起動中のプロファイルにだけ効き、`GLM_*` / `QWEN_*` より優先される。

| 変数 | 既定 (glm / qwen) | 内容 |
|---|---|---|
| `VLLM_PROFILE` | `glm` | 起動するモデル (`glm` / `qwen`) |
| `GLM_MAX_MODEL_LEN` / `QWEN_MAX_MODEL_LEN` | `65536` / `131072` | 1 リクエストの最大トークン数 |
| `GLM_MAX_NUM_SEQS` / `QWEN_MAX_NUM_SEQS` | `4` / `4` | 同時に処理するリクエスト数の上限 |
| `GLM_GPU_UTIL` / `QWEN_GPU_UTIL` | `0.90` / `0.80` | 統一メモリのうち vLLM に割り当てる割合 |
| `GLM_MAX_BATCHED_TOKENS` / `QWEN_MAX_BATCHED_TOKENS` | `7168` / 空 (vLLM の既定) | 1 ステップで処理するトークン数 |
| `QWEN_SPEC_CONFIG` | `{"method":"mtp","num_speculative_tokens":3}` | MTP の投機的デコード。`none` で無効 |
| `GLM_SERVED_NAME` / `QWEN_SERVED_NAME` | 上の表の公開名 | `/v1/models` に出る名前 |
| `GLM_MODEL_ID` / `GLM_MODEL_REVISION` | MikeRoz 2.51bpw | GLM のモデルを変える場合 (変更後は `mise run vllm:setup`) |
| `QWEN_MODEL_ID` / `QWEN_MODEL_REVISION` | doth4580 HermiHg-MTP | Qwen のモデルを変える場合 (同上) |
| `GLM_IMAGE` | general23 のダイジェスト | GLM ランタイムの取得元 (同上) |
| `VLLM_SETUP_PROFILES` | `glm qwen` | `vllm:setup` / bootstrap で用意するプロファイル |
| `GLM53_MIXED_PREFILL_CHUNK` | `skip` (glm のみ) | 他のリクエストがデコード中のときの、新しいリクエストの prefill の扱い (下の「同時リクエスト」を参照) |

`bin/vllm` が設定する環境変数 (glm: one-spark の `EXL3_*`, `GLM53_*` ほか、qwen: `PYTORCH_CUDA_ALLOC_CONF`, `VLLM_EXL3_NGRAM_KERNEL`) も、`vllm.env` に同じ名前で書けば上書きできる。`vllm.env` に書いた変数はどちらのプロファイルの起動時にも環境に入る点に注意。起動時に実際に使う値がジャーナルに 1 行出るので、再起動後に確認する。

```sh
journalctl --user -u dev.mise.vllm --no-pager -o cat | grep -E 'vllm: profile=|non-default args' | tail -2
```

GLM の切り分け用の代替: one-spark が実測している構成そのものは `GLM_MODEL_ID=turboderp/GLM-5.3-Flash-exl3` / `GLM_MODEL_REVISION=51058cd551c7e570d87bd32a4adee720edce2349` (79 GiB, 検閲あり)。MikeRoz で起動しない場合に、ランタイムとモデルのどちらの問題かを判別できる。

### 動作確認

```sh
KEY=$(cat ~/.config/ai-stack/vllm.key)
curl -s http://127.0.0.1:8001/v1/models -H "Authorization: Bearer $KEY"
MODEL=$(curl -s http://127.0.0.1:8001/v1/models -H "Authorization: Bearer $KEY" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
curl -s http://127.0.0.1:8001/v1/chat/completions -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"'"$MODEL"'","messages":[{"role":"user","content":"Reply with exactly: pong"}],"max_tokens":16,"chat_template_kwargs":{"enable_thinking":false}}'
```

vLLM のログに出る `401 Unauthorized` は、キーなしのリクエストを拒否したもの。Caddy 経由 (LAN) のリクエストも送信元は `127.0.0.1` と記録されるので、ログだけでは送り主を区別できない。Open WebUI でモデルが一覧に出ない場合は、下の「Open WebUI の接続設定」を確認する。

### 性能を比べるとき

- プロンプト・`max_tokens`・thinking の有無 (`chat_template_kwargs.enable_thinking`)・温度を揃える。生成速度は (出力トークン数 − 1) / (全体時間 − 最初のトークンまでの時間) で測ると、プロンプト処理の時間を含まない
- Qwen は MTP で投機的デコードをしていて、GLM はしていない。モデルそのものの速度を比べるなら `QWEN_SPEC_CONFIG=none` でも測る。ドラフトの受理率は `/metrics` の `spec_decode_num_accepted_tokens_total` / `spec_decode_num_draft_tokens_total` で分かる
- 2 つの vLLM は別物 (GLM は one-spark の改造版、Qwen は 0.29.0 + プラグイン) なので、差にはエンジンの差も含まれる
- `vllm bench serve` では `--served-model-name` を起動中のプロファイルの公開名にする。違う名前だと全リクエストが `Not Found` (404) で失敗する。ベンチの前に `curl` で `/v1/models` の `id` と `root` を見て、どちらが動いているか確かめる
- 並列で比べるときは、同時に処理する数の上限 (`*_MAX_NUM_SEQS`、既定はどちらも 4) と、GLM の `GLM53_MIXED_PREFILL_CHUNK=skip` (同時リクエストが実質直列になる) に注意する
- 参考値 (別のパックでの公表値): Qwen は turboderp の 3.05bpw パックを同じ構成の vLLM で 1 本あたり 50〜53 tok/s、プロンプト処理約 1,100 tok/s。このパックの作者は veloGB10 (別エンジン) で約 81 tok/s と公表している

### 注意

- **GLM のメモリ** (Spark での実測): 重み 94.5 GiB、ピーク時のアクティベーション 5.1 GiB、KV キャッシュ 13.4 GiB (約 98 万トークン。65536 トークンのリクエストなら 15 本分)。GLM-5.3 はハイブリッド構成で KV が小さいため、既定の `max_model_len 65536` / `max-num-seqs 4` には余裕がある (2 並列・32K 入力でも KV の使用率は最大 7.4%)。モデルは最大 1M トークンに対応しているので、長い文脈が必要なら `GLM_MAX_MODEL_LEN` を上げてよい (起動時に KV が足りなければ vLLM がエラーで止まる)。`0.90` で残る約 12 GiB を OS と他のサービス (Open WebUI, Docling, SearXNG, Caddy ほか) が使う。Docling の処理でメモリが逼迫したら、Docling を止めるか `GLM_GPU_UTIL` を下げる。
- **GLM の起動時の警告 `exl3 e2 diag degraded ... tier_reason=shared_suh_absent`**: 想定どおりで、対処は不要。MikeRoz の pack は各エキスパートの gate と up で入力側の符号ベクトル (SUH) が異なるため、gate と up を 1 回にまとめて計算する高速カーネルが使えない。そのためプロンプト処理 (prefill) は 1 段下の `sorted` 経路で動く。結果は正しく、トークン生成 (decode) の速度にも影響しない。長いプロンプトの処理が one-spark の公表値より遅くなるだけ。
- **GLM の同時リクエスト**: one-spark のスケジューラーパッチにより、既定の `GLM53_MIXED_PREFILL_CHUNK=skip` では、他のリクエストがデコード中だと新しいリクエストの prefill をそのステップでは行わない (ログの `Deferred`)。デコード中の応答速度は落ちないが、後から来たリクエストは先のリクエストが終わるまで待つので、同時リクエストは実質的に直列になる。ほぼ同時に届いたものだけは一緒に prefill されて並列に走る。複数人で使う場合や並列のスループットを優先する場合は `0` (無効、vLLM 標準の chunked prefill) にする。その場合、他のリクエストの prefill が混ざるステップではデコードが遅くなる。`N` (正の整数) を指定すると、混ぜる prefill を N トークンに制限する (one-spark の計測では長い文脈で 128 でもデコードが約 10 tok/s に落ちる)。
- **GLM の prefix caching の単位**: Mamba の状態を合わせるため、キャッシュの単位が 6656 トークンのブロックになっている (ログの `Setting attention block size to 6656 tokens`)。プロンプトの先頭から 6656 トークン単位でしか再利用されないので、それより短いプロンプトは毎回すべて計算し直す。
- **GLM の投機的デコード**: 使わない。one-spark は別モデル DFlash2 (CC BY-NC-ND 4.0, 非商用) を使っているが、ライセンスと追加ダウンロードを避けるため入れていない。MikeRoz の pack 同梱の MTP ヘッド (45 層目) は ledger に記録がなくローダーが扱えないため、MTP も使えない。その分デコードは one-spark の公表値より遅い。
- **Qwen のメモリ**: レシピは別パック (重み 79 GiB) で `0.80` を計測し、`0.85` 超は不安定としている。このパックは n-gram 表が K=3 で小さく (約 18 GiB)、重みもディスク上で約 67 GiB なので、その分 KV に余裕がある。KV は BF16 のみ (`--kv-cache-dtype fp8` は QSA が受け付けない)。
- **Qwen の MTP の限界**: プロンプトが 163,840 トークンを超えるとドラフトがすべて棄却され、MTP は約 21% の損になる (レシピの計測。原因は未解明)。既定の `max-model-len 131072` はその手前。もっと長い文脈を使うなら `QWEN_SPEC_CONFIG=none` にする。
- **Qwen の検証状況**: 2026-12-04 に Spark で起動を試し、ランタイムのビルド、ビューの作成、アーキテクチャの解決 (`Qwen4ExpForConditionalGeneration` / `Qwen4ExpMTP`) までは通った。重みの読み込みで lm_head のビット数の不一致 (上記) で止まったため、ビューの作り方を直した (`view2`)。その先 (読み込みの完了、MTP ヘッド、推論) はまだ確認していない。ランタイムの部品 (vLLM 0.29.0 + exllamav3 1.4.7 + vllm-exl3 `94c29ba` + パッチ 3 件) はレシピが Spark で計測した組み合わせで、パッチ 3 件が vLLM 0.29.0 のソースに当たること、aarch64 パッチが exllamav3 1.4.7 に当たること、ビューの生成がこのパックの全シャードのヘッダーで通ることは確認済み。一方、レシピが検証したのは turboderp のパックで、このパック固有の点 (n-gram 表 K=3、HermiHg ヘッドの K=8 / K=6 の層) は未検証。MTP ヘッドの読み込みで失敗する場合は、まず `QWEN_SPEC_CONFIG=none` で本体だけ起動できるか確かめる。
- **Qwen のパックは veloGB10 向け**: 作者は主に [veloGB10](https://github.com/sf-stav/veloGB10) (別の推論エンジン) で試験・計測している。vLLM での計測値は公表されていない。
- **ライセンス**: vllm-exl3 は AGPL-3.0。ここでは改変せずに使っている (vLLM 本体へのパッチはプラグイン同梱のもの)。改変してネットワーク越しに提供する場合はソース公開の義務が生じる。
- **コンテナとの違い (GLM)**: one-spark はコンテナで `memlock` 無制限・`--ipc=host`・`shm 32g` を指定していた。ネイティブ実行ではホストの既定値になる。ピン留めメモリや共有メモリの不足が出た場合はここを疑う。
- **GLM の検証状況** (2026-12-02, DGX Spark): ネイティブ実行 (venv) で、重みの読み込み、KV の確保、CUDA グラフの取得を経て API サーバーの起動まで成功した。層ごとの K のパッチも効いていて、K=3 の 20 層と K=2 の 22 層の両方で融合 MoE カーネル (`exl3_moe`) が使われている。推論の応答 (上の `curl`) と Open WebUI からの利用はまだ確認していない。
- **Open WebUI の接続設定**は永続設定のため、既存の `~/.open-webui/webui.db` がある場合は DB の値が優先される。管理画面 → 設定 → 接続 で、OpenAI API に `http://127.0.0.1:8001/v1` と `vllm.key` の値を設定し、Ollama API を無効にすること。DB の値を無視して常に環境変数を使いたい場合は `bin/open-webui` に `export ENABLE_PERSISTENT_CONFIG=false` を追加する (管理画面での設定変更は再起動で失われる)。
- **以前の構成の残骸**: 以前の `vllm:setup` を実行した Spark には `~/venvs/glm53-exl3-local` と `~/.local/share/ai-stack/recipe` が残っている。もう使わないので削除してよい。

## LAN への公開 (Caddy)

Caddy が `:8443` (全インターフェース) で待ち受け、Open WebUI (`127.0.0.1:8080`) へ中継する。
証明書は Caddy の内部CAが接続先 IP / ホスト名ごとに発行する (自己署名のためブラウザに警告が出る)。
80/443 は別のサーバーが使用中で sudo なしでは使えないため、8443 にしている。

```sh
# 他のマシンからアクセス
#   https://<このマシンのIP>:8443

# 警告を消したい場合: ルートCA証明書を取り出して、各クライアントの信頼ストアに追加する
cat ~/.local/share/caddy/pki/authorities/local/root.crt
```

- ホストのファイアウォールで 8443/tcp を LAN に対して許可する必要がある (ufw なら `sudo ufw allow from <LAN> to any port 8443 proto tcp`)。
- 公開されるのは Open WebUI (`/`) と vLLM の OpenAI 互換 API (`/v1/*`) のみ。SearXNG / Open Terminal / Docling は 127.0.0.1 のまま。vLLM の `/metrics` や `/docs` など `/v1` 以外は公開されない。

### vLLM API を LAN から使う

```sh
KEY=$(cat ~/.config/ai-stack/vllm.key)   # このマシン上で取得してクライアントに渡す

# ルートCAを信頼する場合 (root.crt はこのマシンから取得して配布)
curl --cacert root.crt https://<このマシンのIP>:8443/v1/models -H "Authorization: Bearer $KEY"

# 警告を無視する場合
curl -k https://<このマシンのIP>:8443/v1/chat/completions \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"GLM-5.3-Flash-Uncensored-EXL3-2.51bpw","messages":[{"role":"user","content":"hi"}]}'
```

OpenAI 互換クライアントには `base_url=https://<IP>:8443/v1`、`api_key=<vllm.key の値>` を渡す。
- 認証は vLLM の API キーだけが担う (Caddy 側に認証はない)。キーが漏れたら `~/.config/ai-stack/vllm.key` を削除し、`systemctl --user restart dev.mise.vllm dev.mise.open-webui` で再生成して反映する。
- ストリーミング (SSE) が遅延しないよう、`/v1` では Caddy の圧縮を無効にし即時フラッシュしている。
- 外部から到達できる状態になるため、Open WebUI の管理者パスワードを強いものにし、不要ならサインアップを無効にする (管理画面 → 設定 → 一般)。

## バックアップ

systemd timer (`dev.mise.backup-open-webui-daily.timer`) が毎日 03:30 に実行する。電源オフ中に過ぎた分は起動後に実行される。

| 項目 | 内容 |
|---|---|
| 保存先 | `~/.local/share/ai-stack/backups/<日時>/` |
| 内容 | `webui.db` (SQLite backup API で整合性確保) と `files.tar.gz` (uploads, vector_db) |
| 世代 | 最新14世代 |

```sh
mise run backup                      # 今すぐ取る
systemctl --user list-timers         # 次回実行を確認
# 復元: サービスを止めて webui.db を ~/.open-webui/ に戻し、files.tar.gz を同ディレクトリで展開する
```

## Docling

PDF / Office 文書の抽出に使う。Open WebUI には環境変数 `CONTENT_EXTRACTION_ENGINE=docling` と `DOCLING_SERVER_URL` で渡している。
初回の文書処理時にモデルを Hugging Face から取得するため、時間とディスクを使う。
Open WebUI 側の設定は永続設定なので、既存の `~/.open-webui/webui.db` がある場合は管理画面 → 設定 → ドキュメントの「コンテンツ抽出エンジン」が Docling になっているか確認すること。

## シークレット

初回起動時に自動生成される (パーミッション 0600)。

| ファイル | 用途 |
|---|---|
| `~/.config/ai-stack/searxng.secret` | SearXNG の `secret_key` |
| `~/.config/ai-stack/open-terminal.key` | Open Terminal の API キー (Open WebUI の接続設定に貼る) |
| `~/.config/ai-stack/vllm.key` | vLLM の API キー (Open WebUI にも自動で渡される) |

```sh
cat ~/.config/ai-stack/open-terminal.key
```

## 運用

```sh
# フォアグラウンドで試す (サービス停止後に)
mise run searxng
mise run open-webui
mise run open-terminal
mise run vllm
mise run docling
mise run caddy

# ログ
journalctl --user -u dev.mise.searxng -f

# 再起動
systemctl --user restart dev.mise.open-webui

# 削除 (まず --dry-run で内容を確認)
mise bootstrap unapply --dry-run
```

## 注意

- systemd unit にはテンプレートが展開されないため、`mise.toml` のサービスは `~/workdir/ai-stack/bin/...` を直接参照している。clone 先は必ず `~/workdir/ai-stack` にすること (別の場所に置くなら `mise.toml` の `command` を書き換える)。

- Open Terminal は任意コマンドを実行できる API。127.0.0.1 にのみバインドしているので、外部公開や `--host 0.0.0.0` への変更はしないこと。
- Open WebUI の検索設定 (`WEB_SEARCH_ENGINE` など) は永続設定のため、既存の `~/.open-webui/webui.db` がある場合は DB の値が優先される。管理画面の「ウェブ検索」で SearXNG のクエリ URL (`http://127.0.0.1:8888/search?q=<query>`) を確認すること。
- バージョンは `bin/open-webui`, `bin/open-terminal`, `mise.toml` で固定している。更新時はそこを書き換える。
