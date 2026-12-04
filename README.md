# ai-stack

SearXNG / Open WebUI / Open Terminal を、sudo なし・mise と Nix だけで構築し、systemd user サービスとして常駐させる。

| サービス | URL | 実体 |
|---|---|---|
| SearXNG | http://127.0.0.1:8888 | Nix (`nixpkgs#searxng`) |
| Open WebUI | http://127.0.0.1:8080 | `uvx open-webui@0.13.5` |
| Open Terminal | http://127.0.0.1:8000 | `uvx open-terminal@0.18.9` |
| vLLM | http://127.0.0.1:8001/v1 | GLM-5.3-Flash Uncensored EXL3 2.51bpw (one-spark のランタイムをネイティブ実行)。**DGX Spark 専用**。Open WebUI の LLM 基盤 |
| Docling Serve | http://127.0.0.1:5001 | `uvx docling-serve@1.41.0` (CPU 版 torch) |
| Caddy | https://\<このマシンのIP\>:8443 | Nix (`nixpkgs#caddy`)。Open WebUI (`/`) と vLLM API (`/v1/*`) を LAN に公開 |

その他に、毎日 03:30 の Open WebUI バックアップ (systemd timer) を持つ。

Open WebUI の LLM 基盤は vLLM (Ollama は使わない)。

## 前提

- Linux (systemd), `git`, `curl`
- vLLM を使う場合: DGX Spark (aarch64 / GB10) と CUDA 13 ツールキット・gcc (どちらも DGX OS 標準)。それ以外のマシンでは vLLM 関連は何もしない (他のサービスは通常どおり動く)。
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

# 4. 適用 (nix パッケージ導入 → user サービス作成・起動 → linger 有効化 → DGX Spark なら vLLM のイメージとモデル取得)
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

| 項目 | 内容 |
|---|---|
| モデル | [`MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3`](https://huggingface.co/MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3) リビジョン `d6eb7f5` (約 98 GiB, MIT)。元は `orcarouter/GLM-5.3-Flash-Uncensored-FP8` (重み自体で検閲を外した版) |
| 形式 | 全層 EXL3 (`codebook=mul1`, 2.51bpw, head 6bit, vision 6bit, MTP 4bit) |
| ランタイム | [Public-Bytes/glm-5.3-one-spark](https://github.com/Public-Bytes/glm-5.3-one-spark) の公開イメージ (general23, arm64, ダイジェスト固定) から、**パッチ適用済みの Python パッケージ一式だけを取り出して** venv から使う。取り出しは Nix の `crane` で行い、Docker デーモンは不要 |
| 実行 | `bin/vllm` が venv の Python 3.12 で vLLM を起動 (起動引数と環境変数は one-spark の `start.sh` / `serve-one-spark.sh` と同じ) |
| 既定設定 | TP=1, FP8 KV, `max-model-len 65536`, `max-num-seqs 4`, `gpu-memory-utilization 0.90`, 投機的デコードなし |

**素の vLLM (`pip install vllm` / `uvx vllm`) では動かない。** GLM-5.3 (Glm5Next) と全層 EXL3 を読める vLLM は、one-spark のビルドにしか無い。そのベースの vLLM はローカルビルドで、公開 wheel もソースのコミットも特定できないため、ソースからは再現できない。そこでイメージ内のファイルをそのまま使っている。

### 前提 (DGX Spark)

- CUDA 13 ツールキット (`/usr/local/cuda`。DGX OS 標準。FlashInfer の JIT コンパイルに `nvcc` を使う)
- `gcc` (Triton の実行時コンパイル。DGX OS 標準)
- 空きディスク約 130 GiB (モデル 98 GiB + 取り出したランタイム 15 GiB + 作業領域)

### セットアップ

`mise bootstrap` に含まれている (bootstrap タスクの最後で `bin/vllm-setup --if-spark` が走る)。単独で実行・再試行する場合:

```sh
cd ~/workdir/ai-stack
mise run vllm:setup
journalctl --user -u dev.mise.vllm -f
```

`vllm:setup` の中身:

1. `crane export` でイメージを取得し、`/usr/local/lib/python3.12/dist-packages` と `/opt/glm53` だけを `~/.local/share/ai-stack/vllm-runtime/rootfs/` に展開 (約 9 GiB の取得。イメージが同じなら飛ばす)
2. uv 管理の Python 3.12 で venv を作り、展開した dist-packages を `.pth` で読み込ませる
3. パッチを当てる
   - イメージ内の `.pth` が `/usr/local/lib/python3.12/dist-packages` を指していれば、展開先のパスに書き換える
   - one-spark がコンテナ起動時に毎回当てていたパッチ (動画プレースホルダ, GB10 の persistent_topk 無効化) を、展開先のパスに書き換えて一度だけ適用
   - `bin/_patch_exl3_per_layer_k.py`: ルーティング専門家の重み領域を、層ごとの実際のビット数 (K) で確保するよう EXL3 ローダーを修正。MikeRoz 2.51bpw は K=2 の層 (22) と K=3 の層 (20) が混在しており、one-spark のローダーは全層を `int(2.51)=2` で確保するため、そのままだと `EXL3 load shape mismatch ... dest (128, 256, 32) != loaded (128, 256, 48)` で読み込みに失敗する。K は pack 同梱の `quantization_config.json` (tensor_storage) から取る。turboderp 2.05bpw (全層 K=2) では動作は変わらない
4. `torch` / `vllm` / `exllamav3_ext` の import と `exl3` の登録を確認
5. モデルを `hf download` (中断しても再実行で再開)
6. サービスを再起動

API が応答するまで約 15 分かかる (Spark での実測: 重みの読み込み 12 分 + KV 確保・カーネルのコンパイル・CUDA グラフ 2 分)。ログに `Application startup complete.` が出たら使える。

### 設定の変更

`~/.config/ai-stack/vllm.env` に書き、`systemctl --user restart dev.mise.vllm`。

| 変数 | 既定 | 内容 |
|---|---|---|
| `VLLM_MAX_MODEL_LEN` | `65536` | 1 リクエストの最大トークン数 |
| `VLLM_MAX_NUM_SEQS` | `4` | 同時に処理するリクエスト数の上限 |
| `VLLM_GPU_UTIL` | `0.90` | 統一メモリのうち vLLM に割り当てる割合 |
| `VLLM_MAX_BATCHED_TOKENS` | `7168` | 1 ステップで処理するトークン数 |
| `GLM53_MIXED_PREFILL_CHUNK` | `skip` | 他のリクエストがデコード中のときの、新しいリクエストの prefill の扱い (下の「同時リクエスト」を参照) |
| `VLLM_MODEL_ID` / `VLLM_MODEL_REVISION` | MikeRoz 2.51bpw | モデルを変える場合 (変更後は `mise run vllm:setup`) |
| `VLLM_IMAGE` | general23 のダイジェスト | ランタイムの取得元を変える場合 (変更後は `mise run vllm:setup`) |

`bin/vllm` が設定する one-spark の環境変数 (`EXL3_*`, `GLM53_*` ほか) も、`vllm.env` に同じ名前で書けば上書きできる。起動時に実際に使う値がジャーナルに 1 行出るので、再起動後に確認する。

```sh
journalctl --user -u dev.mise.vllm --no-pager -o cat | grep -E 'vllm: max_model_len=|non-default args' | tail -2
```

切り分け用の代替: one-spark が実測している構成そのものは `VLLM_MODEL_ID=turboderp/GLM-5.3-Flash-exl3` / `VLLM_MODEL_REVISION=51058cd551c7e570d87bd32a4adee720edce2349` (79 GiB, 検閲あり)。MikeRoz で起動しない場合に、ランタイムとモデルのどちらの問題かを判別できる。

### 動作確認

```sh
KEY=$(cat ~/.config/ai-stack/vllm.key)
curl -s http://127.0.0.1:8001/v1/models -H "Authorization: Bearer $KEY"
curl -s http://127.0.0.1:8001/v1/chat/completions -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"GLM-5.3-Flash-Uncensored-EXL3-2.51bpw","messages":[{"role":"user","content":"Reply with exactly: pong"}],"max_tokens":16,"chat_template_kwargs":{"enable_thinking":false}}'
```

vLLM のログに出る `401 Unauthorized` は、キーなしのリクエストを拒否したもの。Caddy 経由 (LAN) のリクエストも送信元は `127.0.0.1` と記録されるので、ログだけでは送り主を区別できない。Open WebUI でモデルが一覧に出ない場合は、下の「Open WebUI の接続設定」を確認する。

### 注意

- **メモリ** (Spark での実測): 重み 94.5 GiB、ピーク時のアクティベーション 5.1 GiB、KV キャッシュ 13.4 GiB (約 98 万トークン。65536 トークンのリクエストなら 15 本分)。GLM-5.3 はハイブリッド構成で KV が小さいため、既定の `max_model_len 65536` / `max-num-seqs 2` には余裕がある。モデルは最大 1M トークンに対応しているので、長い文脈が必要なら `VLLM_MAX_MODEL_LEN` を上げてよい (起動時に KV が足りなければ vLLM がエラーで止まる)。`VLLM_GPU_UTIL=0.90` で残る約 12 GiB を OS と他のサービス (Open WebUI, Docling, SearXNG, Caddy ほか) が使う。Docling の処理でメモリが逼迫したら、Docling を止めるか `VLLM_GPU_UTIL` を下げる。
- **同時リクエスト**: one-spark のスケジューラーパッチにより、既定の `GLM53_MIXED_PREFILL_CHUNK=skip` では、他のリクエストがデコード中だと新しいリクエストの prefill をそのステップでは行わない (ログの `Deferred`)。デコード中の応答速度は落ちないが、後から来たリクエストは先のリクエストが終わるまで待つので、同時リクエストは実質的に直列になる。ほぼ同時に届いたものだけは一緒に prefill されて並列に走る。複数人で使う場合や並列のスループットを優先する場合は `0` (無効、vLLM 標準の chunked prefill) にする。その場合、他のリクエストの prefill が混ざるステップではデコードが遅くなる。`N` (正の整数) を指定すると、混ぜる prefill を N トークンに制限する (one-spark の計測では長い文脈で 128 でもデコードが約 10 tok/s に落ちる)。
- **prefix caching の単位**: Mamba の状態を合わせるため、キャッシュの単位が 6656 トークンのブロックになっている (ログの `Setting attention block size to 6656 tokens`)。プロンプトの先頭から 6656 トークン単位でしか再利用されないので、それより短いプロンプトは毎回すべて計算し直す。
- **起動時の警告 `exl3 e2 diag degraded ... tier_reason=shared_suh_absent`**: 想定どおりで、対処は不要。MikeRoz の pack は各エキスパートの gate と up で入力側の符号ベクトル (SUH) が異なるため、gate と up を 1 回にまとめて計算する高速カーネルが使えない。そのためプロンプト処理 (prefill) は 1 段下の `sorted` 経路で動く。結果は正しく、トークン生成 (decode) の速度にも影響しない。長いプロンプトの処理が one-spark の公表値より遅くなるだけ。
- **コンテナとの違い**: one-spark はコンテナで `memlock` 無制限・`--ipc=host`・`shm 32g` を指定していた。ネイティブ実行ではホストの既定値になる。ピン留めメモリや共有メモリの不足が出た場合はここを疑う。
- **検証状況** (2026-12-02, DGX Spark): ネイティブ実行 (venv) で、重みの読み込み、KV の確保、CUDA グラフの取得を経て API サーバーの起動まで成功した。層ごとの K のパッチも効いていて、K=3 の 20 層と K=2 の 22 層の両方で融合 MoE カーネル (`exl3_moe`) が使われている。推論の応答 (上の `curl`) と Open WebUI からの利用はまだ確認していない。
- **投機的デコード**: 使わない。one-spark は別モデル DFlash2 (CC BY-NC-ND 4.0, 非商用) を使っているが、ライセンスと追加ダウンロードを避けるため入れていない。MikeRoz の pack 同梱の MTP ヘッド (45 層目) は ledger に記録がなくローダーが扱えないため、MTP も使えない。その分デコードは one-spark の公表値より遅い。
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
