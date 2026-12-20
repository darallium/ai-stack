# ai-stack

ai-stack は、Linux 上で Open WebUI を使うための設定集です。Open WebUI からチャット、ウェブ検索、文書抽出を利用できます。`mise bootstrap` は依存パッケージを導入し、systemd にユーザーサービスと毎日のバックアップ用タイマーを登録します。

チャット用のローカル LLM は DGX Spark で動かします。GLM と Qwen3.8-Flash-Next は vLLM、Qwen4 は Project Maya で実行します。Spark の Caddy は Open WebUI と LLM API を LAN の 8443 番ポートに公開します。ユーザー別 API キーを使う構成では、VLM ホストの LiteLLM がキーを認証します。

## 構成

| サービス              | ローカルの接続先                        | 役割                                                                                    |
| --------------------- | --------------------------------------- | --------------------------------------------------------------------------------------- |
| Open WebUI            | `http://127.0.0.1:8080`                 | チャットと各サービスの利用画面                                                          |
| LLM API（`llm`）      | `http://127.0.0.1:8001/v1`              | OpenAI 互換の LLM API。選んだモデルを vLLM または Project Maya で動かす。DGX Spark 専用 |
| SearXNG               | `http://127.0.0.1:8888`                 | Open WebUI のウェブ検索                                                                 |
| Docling Serve         | `http://127.0.0.1:5001`                 | Open WebUI の文書抽出                                                                   |
| Terminal API ブリッジ | `http://127.0.0.1:8000`（別途導入）     | 会話専用 VM への転送。未検証の基盤では実行拒否                                          |
| LiteLLM               | VLM ホストの `http://127.0.0.1:4000/v1` | ユーザー別キーの認証と Spark の LLM API への転送                                        |
| PostgreSQL            | VLM ホストの `127.0.0.1:5432`           | LiteLLM の仮想キーと利用記録。同じホストからだけ接続                                    |
| Caddy                 | `https://<ホストのIP>:8443`             | Open WebUI と LLM API の LAN 向け入口                                                   |
| Caddy（LiteLLM 用）   | `https://<Spark の IP>:8444`            | LiteLLM の管理画面（`/ui`）と全 API の LAN 向け入口。LiteLLM を使う構成だけ             |

systemd のタイマーは毎日 03:30 に Open WebUI のバックアップを作成します。サービスの起動定義は [`mise.toml`](mise.toml) を起点に確認できます。各サービスの接続設定と起動引数は [`bin/`](bin/) のスクリプトを参照してください。

## 導入前の確認

- Linux と systemd のユーザーサービス、`git`、`curl` が必要です。
- mise 2026.11.0 以降と Nix 2.24 以降が必要です。Nix では `nix-command` と `flakes` を有効にしてください。
- リポジトリは `~/workdir/ai-stack` に置きます。`mise.toml` のサービス定義がこのパスを参照します。
- LLM API を使う場合は DGX Spark（aarch64 / GB10）、CUDA 13、`gcc`、`g++`、`cmake`、Python 3.10 以降と `python3-venv` が必要です。ランタイムを含む空き容量の目安は、Qwen4 が約 190 GiB（会話キャッシュの書き出し用に別途最大 64 GiB）、Qwen3.8-Flash-Next が約 85 GiB、GLM が約 120 GiB です。

`nix config show experimental-features` で Nix の実験的機能を確認します。必要な機能が無効なら、Nix の設定で `experimental-features = nix-command flakes` を指定してください。

以下の `~/.config/ai-stack` と `~/.local/share/ai-stack` は、XDG の保存先を変更していない場合のパスです。

## セットアップ

mise が未導入の場合は、次のコマンドでインストールします。

```sh
curl https://mise.run | sh
export PATH="$HOME/.local/bin:$PATH"
```

リポジトリを `~/workdir/ai-stack` にクローンし、mise の設定を信頼済みにします。

```sh
git clone git@github.com:darallium/ai-stack.git "$HOME/workdir/ai-stack"
cd "$HOME/workdir/ai-stack"
mise trust
```

Spark では、リポジトリ直下の `.miserc.local.toml` の `env` に `spark` を指定します。その後に `qwen4`、`qwen3.8-flash-next`、`glm` のいずれかを追加できます。モデル名を省略すると `qwen4` を使います。

```toml
env = ["spark", "qwen4"]
```

LiteLLM を導入する場合は、[ユーザー別 API キー](#ユーザー別-api-キーlitellm)の手順に進んでください。基本構成をセットアップする場合は、ドライランで適用内容を確認してから `mise bootstrap` を実行します。

```sh
mise bootstrap --dry-run
mise bootstrap
```

`mise bootstrap` はユーザーサービスとバックアップ用のタイマーを登録します。ログアウト後もサービスを動かせるように、linger の有効化も試みます。Spark では、選択したモデルとそのランタイムを取得します。

モデルの取得やランタイムのビルドには時間がかかります。Project Maya のエンジンをビルドする際は、必要に応じて `dev.mise.llm` を停止してメモリを空けます。セットアップが完了すると、停止した `dev.mise.llm` は再び起動します。処理が中断した場合は、同じコマンドを再実行できます。

Spark の Caddy は、セットアップ後に全インターフェースの 8443 番ポートで待ち受けます。LAN への公開が不要なら `systemctl --user disable --now dev.mise.caddy` で停止できます。

### 起動を確認する

`mise run status` でサービスの状態を確認します。続く `curl` コマンドは、同じホストの SearXNG に検索を送信します。Open WebUI は同じホストの `http://127.0.0.1:8080` で開きます。

```sh
cd "$HOME/workdir/ai-stack"
mise run status
curl -fsS 'http://127.0.0.1:8888/search?q=test&format=json'
```

次のコマンドは、Spark の LLM API からモデル一覧を取得します。Spark ではモデルの起動に数分かかる場合があります。起動中のログは `journalctl --user -u dev.mise.llm -f` で確認できます。Qwen4 のエンジンログは `~/.local/share/ai-stack/maya/maya-qwen4.log` にあります。

```sh
KEY=$(cat "$HOME/.config/ai-stack/vllm.key")
curl -fsS http://127.0.0.1:8001/v1/models \
  -H "Authorization: Bearer $KEY"
```

## DGX Spark のモデル

この構成では、DGX Spark 専用の `dev.mise.llm` サービスが一度に 1 モデルを実行します。LLM API の待ち受け先は `127.0.0.1:8001` です。各モデルの API は共通の `vllm.key` で認証します。

| `.miserc.local.toml` の名前 | モデル                                                        | ランタイム                                                     | 主な既定値                                                                                                      |
| --------------------------- | ------------------------------------------------------------- | -------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `qwen4`（既定）             | `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` の `UD-Q8_K_XL`     | Project Maya v1.2.16 の `maya-qwen4moe`（GGUF をそのまま読む） | 文脈長 1,048,576、Q8 KV、同時に 4 リクエスト、投機的デコードなし、画像入力あり（画像エンコーダーは CPU で実行） |
| `qwen3.8-flash-next`        | `doth4580/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP` | vLLM 0.29.0、exllamav3、vllm-exl3                              | 文脈長 131,072、BF16 KV、MTP で投機的デコード                                                                   |
| `glm`                       | `MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3`            | one-spark の公開イメージから取り出した vLLM                    | 文脈長 65,536、FP8 KV、投機的デコードなし                                                                       |

モデルを切り替えるには、Spark の `.miserc.local.toml` で `env` のモデル名を変更します。以下は Qwen3.8-Flash-Next を選ぶ例です。設定を保存したら、リポジトリで `mise run llm:setup` を実行します。

```toml
env = ["spark", "qwen3.8-flash-next"]
```

```sh
cd "$HOME/workdir/ai-stack"
mise run llm:setup
journalctl --user -u dev.mise.llm -f
```

`mise run llm:setup` は、選択したモデルに必要なファイルを取得します。必要に応じてランタイムもビルドします。準備後は、停止中のサービスを起動します。稼働中のモデルや設定が変わった場合はサービスを再起動します。切り替え後も各モデルのファイルとランタイムはディスクに残ります。

各モデルは `/v1/models` に自身の公開名を返します。`qwen4` の公開名は `Qwen4-35B-A3B-abliterated-<QWEN4_QUANT>` で、既定では `Qwen4-35B-A3B-abliterated-UD-Q8_K_XL` です。`qwen3.8-flash-next` は `Qwen3.8-Flash-Next-Uncensored-EXL3-3bpw`、`glm` は `GLM-5.3-Flash-Uncensored-EXL3-2.51bpw` を返します。LiteLLM はこれらの公開名を `qwen` または `glm` のエイリアスで公開します。LiteLLM 経由の Open WebUI では、GLM と Qwen を切り替えたときだけチャット画面でモデルを選び直してください。LLM API に直接接続する構成では公開名がそのまま見えるため、切り替えのたびに選び直します。

### モデルの詳細設定

文脈長やメモリ割り当ては `~/.config/ai-stack/llm.env` で設定します。表の接頭辞で始まる変数を指定してください。同じ変数が `vllm.env` にもあれば、`llm.env` の値が優先されます。

| モデル               | 設定変数の接頭辞 | 例                    | 既定値の定義                                                 |
| -------------------- | ---------------- | --------------------- | ------------------------------------------------------------ |
| `qwen4`              | `QWEN4_`         | `QWEN4_MAX_MODEL_LEN` | [`bin/maya-qwen4`](bin/maya-qwen4)                           |
| `qwen3.8-flash-next` | `QWEN_`          | `QWEN_GPU_UTIL`       | [`bin/vllm-qwen3.8-flash-next`](bin/vllm-qwen3.8-flash-next) |
| `glm`                | `GLM_`           | `GLM_MAX_MODEL_LEN`   | [`bin/vllm-glm`](bin/vllm-glm)                               |

複数のモデルを準備するには、`LLM_SETUP_ENGINES="maya-qwen4 vllm-glm" mise run llm:setup` のように実行ファイル名を並べます。起動するモデルは `.miserc.local.toml` の `env` で選びます。`mise.qwen4.toml` などのモデル別設定が `LLM_ENGINE` を定義します。`bin/llm` は、その値に対応する実行ファイルを起動します。

### Qwen4 の設定

Project Maya はセットアップ時に `~/.local/share/ai-stack/maya/maya-qwen4.json` へ設定を書き込みます。`QWEN4_QUANT`、`QWEN4_MAX_MODEL_LEN`、`QWEN4_MAX_NUM_SEQS`、`QWEN4_DRAFTING`、`QWEN4_SERVED_NAME` を変更した場合は、`mise run llm:setup` を再実行してください。

- `QWEN4_MAX_NUM_SEQS` は同時に処理するリクエスト数です。指定範囲は 1〜8 です。既定値は BF16 で 2、その他の量子化で 4 です。Project Maya はリクエストごとに全文脈長ぶんの KV キャッシュを確保します。文脈長 1,048,576 では 1 リクエストにつき約 11 GiB を使います。
- `QWEN4_DRAFTING` は MTP による投機的デコードを設定します。`QWEN4_MAX_NUM_SEQS=1` のときは `mtp`（既定）、`measure`（初回起動時に速度を測って決定）、`off`（無効）から選べます。並列数が 2 以上のときは `off` を使います。
- `QWEN4_QUANT` はモデルの量子化形式です。既定の `UD-Q8_K_XL` は約 62 GB です。容量やメモリに合わせて `UD-Q5_K_XL` なども指定できます。
- `QWEN4_QUANT=BF16` を指定すると、セットアップが BF16 のベースモデル（約 113 GB）と LoRA を取得します。合成したモデルは `~/models/Qwen4-35B-A3B-abliterated-UD-GGUF/BF16/` に保存します。ベースモデルは `~/models/Qwen4-35B-A3B-GGUF` に残ります。並列数を増やすと統合メモリを多く使います。メモリに収まらない重みを SSD から読む場合は、プロンプトの処理が遅くなることがあります。

ai-stack は Project Maya に [`patches/maya/`](patches/maya/) のパッチを当ててからビルドします。パッチを変更した場合も `mise run llm:setup` を再実行してください。パッチは、複数リクエストを並列に処理するときのプロンプト処理と会話キャッシュを次のように変更します。

- プロンプトを読む間も、生成中のリクエストは処理時間の 30% を使って生成を続けます（`MAYA_Q4_DECODE_SHARE`）。複数のプロンプトは、残りの短いものから順に読みます（`MAYA_Q4_PREFILL_ORDER=shortest`）。
- 退避した会話の状態を全リクエスト枠で共有します（`MAYA_Q4_SLOT_KEEP`、`MAYA_Q4_SHARED_KEEP`）。会話の続きが届くと、どの枠でもプロンプトを先頭から読み直さずに再開します。RAM には最大 16 会話、合計 8 GiB まで退避します（`MAYA_Q4_SLOT_CAP`、`MAYA_Q4_SLOT_MIB`）。
- 実行中の会話と同じ履歴で始まるリクエストは、その会話の状態を複製してから開始します（`MAYA_Q4_SLOT_COPY`）。
- RAM から外れた 16,384 トークン以上の会話は `~/.local/share/ai-stack/maya/slots/` に書き出します（`MAYA_Q4_SLOT_DIR`、合計 64 GiB まで）。停止時は全会話を書き出すため、再起動後もその続きから再開できます。

これらの値は `~/.config/ai-stack/llm.env` で上書きできます。エンジンログの各リクエストの行末にある `reused from` は、再開に使った状態（`live`、`kept`、`disk`、`copy`、`none`）を示します。

Project Maya が提供する API は `/v1/chat/completions`、`/v1/responses`、`/v1/messages`、`/v1/models` です。`/v1/completions` と `/v1/embeddings` は 404 を返します。

### `dev.mise.vllm` からの移行

`dev.mise.vllm` が登録されている Spark は、`mise run llm:setup` で `dev.mise.llm` に移行できます。実行前に `.miserc.local.toml` の `env` でモデルを選んでください。コマンドは `dev.mise.vllm` を停止・削除した後、`dev.mise.llm` を登録して起動します。

## Open WebUI の接続設定

既存の `~/.open-webui/webui.db` がある場合、管理画面に保存した接続設定が使われることがあります。モデル、検索、文書抽出が使えないときは、次の設定を確認してください。

| 管理画面の項目                                 | 値                                                                                                                                                                                   |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 接続 → OpenAI API                              | LLM API に直接接続する場合は `http://127.0.0.1:8001/v1` と `vllm.key`。LiteLLM を使う場合は `http://127.0.0.1:4002/v1` と `open-webui.key`。LiteLLM のモデル名は `glm` または `qwen` |
| 接続 → Ollama API                              | 無効                                                                                                                                                                                 |
| ウェブ検索 → SearXNG クエリ URL                | `http://127.0.0.1:8888/search?q=<query>`                                                                                                                                             |
| ドキュメント → コンテンツ抽出エンジン          | Docling（サーバー URL は `http://127.0.0.1:5001`）                                                                                                                                   |
| ドキュメント → Docling のパラメータと RAG 設定 | [`bin/open-webui`](bin/open-webui) の `DOCLING_PARAMS`、`RAG_*`、`CHUNK_*` と同じ値                                                                                                  |

Docling Serve は Spark で CUDA 13 版の PyTorch と `DOCLING_DEVICE=cuda` を使います。GPU のないホストでは CPU 版を使います。PDF の解析など、Spark でも一部の処理は CPU で動きます。

設定を反映するには、Spark で `systemctl --user restart dev.mise.docling` を実行します。文書を取り込む間に `nvidia-smi` で GPU の利用状況を確認し、`journalctl --user -u dev.mise.docling -f` でエラーを確認します。LLM API とメモリを共有して CUDA メモリが不足する場合は、Docling のサービス環境に `DOCLING_DEVICE=cpu` を指定して再起動してください。

Terminal API ブリッジは `mise bootstrap` では自動起動しません。利用する場合は、[導入・検証手順](docs/IMPLEMENTATION/terminal-api-operations.md)に従って読取専用照合サービスと VM 基盤を別途用意してください。既存の `dev.mise.open-terminal` が動いている場合は停止してください。

## LAN 公開と認証

Spark の Caddy は Open WebUI を `https://<Spark の IP>:8443/` で公開します。同じポートの `/llm-api/v1/` には、許可した LLM API の経路を公開します。Spark に `open-webui.key` を置くと、Caddy はこの経路を VLM ホストの LiteLLM に転送します。

Spark の `gateway.env` は、LiteLLM から LLM API に接続するための設定です。Caddy は `/internal-vllm/v1/*` への接続を、`gateway.env` に指定した VLM ホストだけに許可します。その他の API 経路、SearXNG、Docling、Open Terminal は非公開です。LiteLLM の管理画面と全 API は、Spark に `open-webui.key` を置いた構成で `https://<Spark の IP>:8444` で公開します（[LiteLLM の管理画面](#litellm-の管理画面)）。

Spark では `mise -E spark bootstrap` が UFW を導入して有効化します。受信は既定で拒否し、SSH の 22/tcp と Caddy の 8443/tcp、8444/tcp を許可します。SSH が別ポートの場合は、実行前に `mise.spark.toml` の `spark-ssh` ルールを変更してください。`mise -E spark bootstrap firewall apply --dry-run` で適用内容を確認できます。登録済みの UFW ルールは保持されます。

OpenAI 互換クライアントには `https://<Spark の IP>:8443/llm-api/v1` をベース URL として設定します。API の認証は転送先が行います。LLM API に直接転送する場合は `vllm.key`、LiteLLM に転送する場合はユーザー別仮想キーを Bearer キーに指定します。

Open WebUI には管理者パスワードを設定してください。利用者の自己登録が不要なら、サインアップを無効にします。シークレットは `~/.config/ai-stack/` に権限 0600 で保存します。

### TLS 証明書

HTTPS の接続先ごとに、信頼する証明書が異なります。Spark の公開 Caddy（`:8443`）は内部 CA が発行した証明書を使います。VLM ホストの Caddy（`:4001`、`:4003`）は `postgres-server.crt` を使います。Spark の `:8444` も、`:8443` と同じ内部 CA の証明書です。この証明書は同じホストの PostgreSQL と兼用です。

| 接続                                                           | 接続元で信頼する証明書                                                                              |
| -------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| LAN クライアント → Spark の Caddy（`:8443`、`:8444`）          | Spark の `~/.local/share/caddy/pki/authorities/local/root.crt`                                      |
| VLM ホストの LiteLLM → Spark の Caddy（`/internal-vllm/v1/*`） | 上記の Spark のルート証明書を VLM ホストの `~/.config/ai-stack/spark-caddy-ca.crt` にコピーしたもの |
| Spark の Caddy → VLM ホストの Caddy（`:4001`、`:4003`）        | VLM ホストの `~/.config/ai-stack/postgres-server.crt` を Spark の同じパスにコピーしたもの           |
| VLM ホストの LiteLLM → 同じホストの PostgreSQL                 | VLM ホストの `~/.config/ai-stack/postgres-server.crt`                                               |

Spark の HTTPS に接続するブラウザや Claude Code には、Spark のルート証明書をコピーして信頼ストアに登録します。`curl` では `--cacert <コピーした Spark の root.crt>` を指定すると証明書を検証できます。VLM ホストの Caddy（`:4001`）の検証には、上の表にある `postgres-server.crt` を指定します。

証明書を更新したら、接続元のコピーも更新します。VLM ホストの `postgres-server.crt` を更新した場合は、Spark のコピーを差し替えて Caddy を再起動してください。Spark の内部 CA を更新した場合は、VLM ホストと LAN クライアントのルート証明書を差し替えます。

## ユーザー別 API キー（LiteLLM）

LiteLLM と PostgreSQL は VLM ホストで動かします。DB の URL、パスワード、LiteLLM の管理キーは VLM ホストに保存します。Spark には LLM API のキー（`vllm.key`）、Open WebUI 専用の仮想キー、VLM Gateway の公開証明書と接続先 IP を置きます。VLM ホストは 4001/tcp を Spark にだけ公開し、PostgreSQL の 5432/tcp はローカル接続に限定します。

1. VLM ホストで `mise -E vlm bootstrap --prompt-vars` を実行します。入力する値は VLM ホストの Gateway 用 LAN IP です。保存済みの IP を変えるには、`mise -E vlm vars ai_stack_vlm_gateway_ip=<新しいIP>` を実行します。

2. Spark で `mise -E spark bootstrap --prompt-vars` を実行します。Gateway 用 LAN IP は、手順 1 と同じ値を指定してください。

   Spark の `~/.config/ai-stack/vllm.key` を VLM ホストの `~/.config/ai-stack/spark-vllm.key` にコピーします。LiteLLM が Spark の HTTPS 証明書を検証できるように、Spark の `~/.local/share/caddy/pki/authorities/local/root.crt` も安全な経路で VLM ホストの `~/.config/ai-stack/spark-caddy-ca.crt` にコピーします。

   Spark の Caddy を再起動して `/internal-vllm/v1/*` を有効にします。`https://<Spark の IP>:8443/internal-vllm/v1/models` が VLM ホストからだけ使えることを確認してください。

3. VLM ホストで `mise -E vlm run litellm:configure` を実行します。接続先には `https://<Spark の IP>:8443/internal-vllm` を指定します。LiteLLM で使うエイリアス（`glm` または `qwen`）も入力します。設定先は `~/.config/ai-stack/litellm.env` です。LiteLLM は起動時に Spark の `/v1/models` から稼働中のモデルの公開名を取得し、エイリアスに対応付けます。入力するモデル名は、LiteLLM の起動時に Spark へ接続できなかった場合に使う予備で、空欄でも構いません。以下は GLM を使う場合の設定例です。

   ```dotenv
   SPARK_VLLM_API_BASE=https://<Spark の IP>:8443/internal-vllm
   SPARK_VLLM_MODEL=GLM-5.3-Flash-Uncensored-EXL3-2.51bpw
   LITELLM_MODEL_ALIAS=glm
   ```

   VLM ホストで `chmod 600 ~/.config/ai-stack/litellm.env ~/.config/ai-stack/spark-vllm.key` を実行します。続けて `mise -E vlm run litellm:setup` を実行すると、LiteLLM を `https://<VLM_LAN_IP>:4001/v1` で利用できます。管理画面は Spark の `https://<Spark の IP>:8444/ui` で開けます。VLM ホストから直接使う場合は、`ssh -L 4000:127.0.0.1:4000 <VLM_SSH_HOST>` を実行し、その端末で `http://127.0.0.1:4000/ui` を開きます。

4. VLM ホストの `~/.config/ai-stack/open-webui.key` と `~/.config/ai-stack/postgres-server.crt` を、Spark の同じディレクトリにコピーします。Spark の Caddy はこの証明書で VLM ホストの Caddy（`:4001`）を検証します。Spark で `systemctl --user restart dev.mise.caddy dev.mise.open-webui` を実行してください。再起動後は、Spark の公開経路 `/llm-api/v1/*` と Open WebUI が LiteLLM に接続します。

LiteLLM を使う構成では、Gateway が停止するとリクエストも失敗します。LLM API に直接接続する構成に戻すには、Spark の `open-webui.key` を別名に移して Caddy と Open WebUI を再起動します。管理画面に接続設定を保存している場合は、接続先を `http://127.0.0.1:8001/v1`、キーを `vllm.key` に戻してください。

### LiteLLM の管理画面

管理画面は `/ui` だけでは動きません。画面が `/key/list` や `/team/list` などルート直下の管理 API も呼ぶためです。Open WebUI のパスと衝突しないよう、Spark の `:8443` ではなく専用の `:8444` に公開します。`:8444` は LiteLLM の全 API をそのまま転送するため、`:8443` の `/llm-api/v1/*` とは別に、`https://<Spark の IP>:8444/v1` でも LLM API を使えます。

Spark の Caddy は `:8444` を VLM ホストの Caddy（`:4003`）へ転送し、`:4003` は LiteLLM（`127.0.0.1:4000`）へ転送します。`:4003` は `:4001` と同じ証明書で待ち受け、経路を絞りません。LiteLLM の管理 API は管理キーまたは仮想キーで認証されます。

### 利用者の仮想キー

VLM ホストの LiteLLM 管理画面で、利用者ごとの仮想キーを作成します。管理キーは `sk-` に VLM ホストの `~/.config/ai-stack/litellm-master.key` の値を続けたものです。仮想キーには `glm` と `qwen` の利用を許可します。OpenAI 互換の LAN クライアントには `https://<Spark の IP>:8443/llm-api/v1` と利用者本人の仮想キーを設定してください。

Claude Code は Anthropic Messages API を使用します。LiteLLM に接続する場合は、`/v1` を含まない公開ベース URL、仮想キー、起動中のモデル名を設定します。例えば、`glm` を使う場合は次のように指定します。

```sh
export ANTHROPIC_BASE_URL="https://<Spark の IP>:8443/llm-api"
export ANTHROPIC_AUTH_TOKEN="<仮想キー>"
export ANTHROPIC_MODEL="glm"
claude
```

Open WebUI は利用者全員で `open-webui.key` を共有します。LiteLLM の集計では、Open WebUI からの利用はこのキーにまとまります。管理画面に接続設定を保存している場合は、接続先を `http://127.0.0.1:4002/v1`、キーを `open-webui.key` の値に更新してください。モデルには、Spark で稼働中のモデルに対応する `glm` または `qwen` を指定します。

Spark でモデルを切り替えた場合は、VLM ホストで `systemctl --user restart dev.mise.litellm` を実行します。LiteLLM は再起動時に新しい公開名を取得します。`qwen4` と `qwen3.8-flash-next` の切り替えや `QWEN4_QUANT` の変更でも公開名が変わるため、再起動が必要です。GLM と Qwen を切り替えた場合は、再起動の前に VLM ホストの `litellm.env` で `LITELLM_MODEL_ALIAS` も更新します。

### 推論の深さ

推論の深さはリクエスト単位で指定します。Open WebUI では、モデルごとに Advanced Params または Model controls で設定します。Qwen3.8-Flash-Next と Qwen4 には同じパラメータを送信できます。Qwen4（Project Maya）は `medium` を `high`、`xhigh` を `max` として扱い、省略時は `high` を使います。

| Open WebUI のモデル別選択肢 | 送信するパラメータと値                                                                                               |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `qwen`: Off                 | `chat_template_kwargs` = `{"enable_thinking":false}`                                                                 |
| `qwen`: Low / Medium / Max  | `reasoning_effort` = `low` / `medium` / `xhigh`                                                                      |
| `glm`: Low / High / Max     | `chat_template_kwargs` = `{"reasoning_effort":"low"}` / `{"reasoning_effort":"high"}` / `{"reasoning_effort":"max"}` |

### PostgreSQL のバックアップ

VLM ホストの PostgreSQL は、毎日 03:45 にカスタム形式のダンプを保存します。保持するのは最新 14 世代です。手動バックアップには `mise -E vlm run postgres:backup` を使います。

復元するには、LiteLLM を停止してから `pg_restore -h ~/.local/share/ai-stack/postgres -d litellm --clean --if-exists /path/to/backup.dump` を実行します。復元する DB とロールには、対応する VLM ホストの `litellm-salt.key` を使用してください。

## 日常の運用とバックアップ

サービスの状態、Open WebUI のログ、バックアップの予定は以下のコマンドで確認できます。Open WebUI の再起動と手動バックアップも同じホストで実行します。

```sh
mise run status
systemctl --user restart dev.mise.open-webui
journalctl --user -u dev.mise.open-webui -f
mise run backup
systemctl --user list-timers dev.mise.backup-open-webui-daily.timer
```

Open WebUI のバックアップ先は `~/.local/share/ai-stack/backups/<日時>/` です。バックアップは最新 14 世代を保持します。`webui.db` の複製には SQLite の backup API を使います。`files.tar.gz` には uploads と vector_db を格納します。サービスの稼働中に作成したファイルのコピーは、同一時点の状態を保証しません。

復元時は先に Open WebUI を停止します。選んだ世代の `webui.db` を `~/.open-webui/` に戻します。続けて `files.tar.gz` を同じディレクトリに展開してください。

サービスの登録を取り消す場合は、先に `mise bootstrap unapply --dry-run` で対象を確認してください。

## 困ったとき

- `experimental Nix feature 'nix-command' is disabled` が出た場合は、Nix の設定で `nix-command` と `flakes` を有効にします。
- `nixpkgs` の registry が見つからない場合は、`nix registry add nixpkgs github:NixOS/nixpkgs/7687e73ff4391c39d61e37f5628756e47bfb0cdf` で、指定したリビジョンをユーザー registry に登録できます。
- Spark でモデルが見えない場合は、`journalctl --user -u dev.mise.llm -f` と `mise run llm:setup` の結果を確認します。Spark 以外では LLM API は起動しません。
- Qwen4 のエンジンのビルドが止まった場合は `~/.local/share/ai-stack/maya/build-engine.log`、起動後の不具合は `~/.local/share/ai-stack/maya/maya-qwen4.log` を確認します。メモリ不足で起動できない場合は、`QWEN4_MAX_NUM_SEQS` か `QWEN4_MAX_MODEL_LEN` を下げて `mise run llm:setup` を実行します。
- Open WebUI の接続先が意図と異なる場合は、管理画面の保存済み設定を確認します。
