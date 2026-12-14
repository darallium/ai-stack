# ai-stack

Linux 上で Open WebUI を中心としたローカル AI 環境を動かすための設定集です。`mise bootstrap` が依存パッケージを導入し、各サービスを systemd の user サービスとして登録します。検索、文書抽出、ターミナル API、毎日のバックアップも同じ構成で管理します。

LLM は DGX Spark 上で動かします。GLM と Qwen3.8-Flash-Next は vLLM、Qwen4 は Project Maya が提供します。Spark 以外でも Open WebUI などは起動しますが、この構成だけではチャット用のローカルモデルは使えません。Spark の Caddy は Open WebUI と LLM API を LAN の 8443 番ポートへ公開します。ユーザー別 API キーを使う場合は、VLM ホストの LiteLLM が API を認証します。

## 構成

| サービス | ローカルの接続先 | 役割 |
| --- | --- | --- |
| Open WebUI | `http://127.0.0.1:8080` | チャットと各サービスの利用画面 |
| LLM API（`llm`） | `http://127.0.0.1:8001/v1` | OpenAI 互換の LLM API。選んだモデルを vLLM または Project Maya で動かす。DGX Spark 専用 |
| SearXNG | `http://127.0.0.1:8888` | Open WebUI のウェブ検索 |
| Docling Serve | `http://127.0.0.1:5001` | Open WebUI の文書抽出 |
| Terminal API ブリッジ | `http://127.0.0.1:8000`（別途導入） | 会話専用 VM への転送。未検証の基盤では実行拒否 |
| LiteLLM | VLM ホストの `http://127.0.0.1:4000/v1` | ユーザー別キーの認証と Spark の LLM API への転送 |
| PostgreSQL | VLM ホストの `127.0.0.1:5432` | LiteLLM の仮想キーと利用記録。同じホストからだけ接続 |
| Caddy | `https://<ホストのIP>:8443` | Open WebUI と LLM API の LAN 向け入口 |

Open WebUI のバックアップは、systemd timer が毎日 03:30 に作成します。各サービスの起動定義は [`mise.toml`](mise.toml)、接続と起動引数は [`bin/`](bin/) にあります。

## 導入前の確認

- Linux と systemd の user サービス、`git`、`curl` が必要です。
- mise 2026.11.0 以降と Nix 2.24 以降が必要です。Nix では `nix-command` と `flakes` を有効にしてください。
- リポジトリは `~/workdir/ai-stack` に置きます。`mise.toml` のサービス定義がこのパスを参照します。
- LLM API を使う場合は DGX Spark（aarch64 / GB10）、CUDA 13、`gcc`、`g++`、`cmake`、Python 3.10 以降と `python3-venv` が必要です。空き容量は、ランタイムを含めて選んだモデルごとに見込んでください。目安は Qwen4 で約 190 GiB、Qwen3.8-Flash-Next で約 85 GiB、GLM で約 120 GiB です。

Nix の機能は `nix config show experimental-features` で確認できます。無効な場合は、Nix の設定で `experimental-features = nix-command flakes` を指定してください。

以下の `~/.config/ai-stack` と `~/.local/share/ai-stack` は、XDG の保存先を変更していない場合のパスです。

## セットアップ

mise をまだ入れていない場合は、先にインストールします。

```sh
curl https://mise.run | sh
export PATH="$HOME/.local/bin:$PATH"
```

リポジトリを固定の場所へ clone し、適用内容を確認します。

```sh
git clone git@github.com:darallium/ai-stack.git "$HOME/workdir/ai-stack"
cd "$HOME/workdir/ai-stack"
mise trust
mise bootstrap --dry-run
```

Spark で動かすモデルは、リポジトリ直下の `.miserc.local.toml` の `env` で選びます。`spark` の後にモデル名を 1 つ並べます。モデル名を書かない場合は `qwen4` を使います。

```toml
env = ["spark", "qwen4"]
```

選べるモデル名は `qwen4`、`qwen3.8-flash-next`、`glm` です。`mise bootstrap` は選んだモデルだけを用意します。

準備ができたらセットアップします。

```sh
mise bootstrap
```

`mise bootstrap` は user サービスとバックアップ timer を登録します。また、ログアウト後もサービスを動かすために linger の有効化を試みます。DGX Spark では、続けて選んだモデルのランタイムとモデルを取得します。取得やビルドには時間がかかります。Project Maya のエンジンをビルドする間は、メモリを空けるために `dev.mise.llm` を停止し、最後に再起動します。中断した場合は同じコマンドを再実行できます。LiteLLM の初回導入は下記の「ユーザー別 API キー」を先に設定します。

Caddy はセットアップ後、全インターフェースの 8443 番ポートで待ち受けます。LAN への公開が不要なら `systemctl --user disable --now dev.mise.caddy` で停止できます。

### 起動を確認する

```sh
cd "$HOME/workdir/ai-stack"
mise run status
curl -fsS 'http://127.0.0.1:8888/search?q=test&format=json'
```

Open WebUI は同じホストの `http://127.0.0.1:8080` で開けます。Spark 以外では `mise run status` に LLM API（`dev.mise.llm`）が停止状態と表示されます。Spark では LLM の起動完了まで数分かかるため、`journalctl --user -u dev.mise.llm -f` でログを確認してください。Qwen4 を選んでいる場合、エンジン自体のログは `~/.local/share/ai-stack/maya/maya-qwen4.log` に出ます。API のモデル一覧は次のコマンドで確認できます。

```sh
KEY=$(cat "$HOME/.config/ai-stack/vllm.key")
curl -fsS http://127.0.0.1:8001/v1/models \
  -H "Authorization: Bearer $KEY"
```

## DGX Spark のモデル

Spark では一度に 1 モデルを起動します。どのモデルも `dev.mise.llm` サービスとして `127.0.0.1:8001` で動き、同じ `vllm.key` で認証します。Spark 以外では準備と起動をスキップします。

| `.miserc.local.toml` の名前 | モデル | ランタイム | 主な既定値 |
| --- | --- | --- | --- |
| `qwen4`（既定） | `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` の `UD-Q8_K_XL` | Project Maya v1.2.16 の `maya-qwen4moe`（GGUF をそのまま読む） | 文脈長 1,048,576、Q8 KV、同時に 4 リクエスト、投機的デコードなし、画像入力あり（画像エンコーダーは CPU で実行） |
| `qwen3.8-flash-next` | `doth4580/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP` | vLLM 0.29.0、exllamav3、vllm-exl3 | 文脈長 131,072、BF16 KV、MTP で投機的デコード |
| `glm` | `MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3` | one-spark の公開イメージから取り出した vLLM | 文脈長 65,536、FP8 KV、投機的デコードなし |

切り替えるときは、Spark のリポジトリ直下にある `.miserc.local.toml` の `env` を書き換え、`mise run llm:setup` を実行します。例えば Qwen3.8-Flash-Next に戻す設定は次のとおりです。

```toml
env = ["spark", "qwen3.8-flash-next"]
```

```sh
cd "$HOME/workdir/ai-stack"
mise run llm:setup
journalctl --user -u dev.mise.llm -f
```

`mise run llm:setup` は、選んだモデルが未準備なら取得とビルドを行い、サービスを再起動します。モデルの選択は `mise.qwen4.toml` などのファイルにある `LLM_ENGINE` で決まります。このファイルが指定する実行ファイル（`bin/maya-qwen4`、`bin/vllm-qwen3.8-flash-next`、`bin/vllm-glm`）を、`bin/llm` が起動します。複数のモデルをまとめて用意する場合は、`LLM_SETUP_ENGINES="maya-qwen4 vllm-glm" mise run llm:setup` のように実行ファイル名を並べます。使わないモデルのファイルとランタイムは自動では削除しません。

GLM と Qwen を切り替えると `/v1/models` の公開名が変わるため、Open WebUI のチャット画面でもモデルを選び直してください。`qwen4` と `qwen3.8-flash-next` は同じ公開名 `Qwen3.8-Flash-Next-Uncensored-EXL3-3bpw` を使います。Qwen4 も、LiteLLM の `SPARK_VLLM_MODEL` を書き換えずに同じモデルとして扱われます。

モデルごとの文脈長やメモリ割り当ては `~/.config/ai-stack/llm.env` に指定します。名前の頭はモデルごとに異なり、`qwen4` は `QWEN4_`、`qwen3.8-flash-next` は `QWEN_`、`glm` は `GLM_` です。例えば `QWEN4_MAX_MODEL_LEN`、`QWEN_GPU_UTIL`、`GLM_MAX_MODEL_LEN` のように指定します。全項目と既定値は各実行ファイルの冒頭を参照してください。以前の `vllm.env` も読み込みます。後から読む `llm.env` の値が優先されます。`VLLM_PROFILE` や `VLLM_MAX_MODEL_LEN` などの共通名は読みません。

Qwen4 の設定は、Project Maya がセットアップ時に `~/.local/share/ai-stack/maya/maya-qwen4.json` へ書き込みます。`QWEN4_QUANT`、`QWEN4_MAX_MODEL_LEN`、`QWEN4_MAX_NUM_SEQS`、`QWEN4_DRAFTING`、`QWEN4_SERVED_NAME` を変えたら `mise run llm:setup` を実行してください。

- `QWEN4_MAX_NUM_SEQS`（1〜8）は同時に処理するリクエスト数で、既定は BF16 で 2、その他の量子化で 4 です。リクエストごとに全文脈長ぶんの KV を確保するため、1,048,576 トークン 1 本で状態に約 11 GiB を使います。
- Project Maya は 2 件以上を同時に処理するとき MTP を使いません。このため `QWEN4_DRAFTING` は 1 件ずつ処理する場合だけ選べます。選択肢は `mtp`（常に使う）、`measure`（初回起動時に速くなるかを測って決める）、`off`（使わない）です。
- 1 件だけを速く返したい場合は、`QWEN4_MAX_NUM_SEQS=1` で MTP を使う構成にできます。この場合 `QWEN4_DRAFTING` の既定は `mtp` です。
- `QWEN4_QUANT` の既定は、SC117 が配布する中で最も精度の高い `UD-Q8_K_XL`（約 62 GB）です。ルーティングされるエキスパート、埋め込み、出力層、n-gram 表が Q8_0、それ以外が BF16 です。BF16 と比べた出力分布の差は、英語・日本語・コードで KLD 0.014、最有力トークンの一致率 95.8% でした。容量やメモリが足りない場合は `UD-Q5_K_XL` などを指定できます。
- 量子化していない重みを使う場合は `QWEN4_QUANT=BF16` を指定します。SC117 は BF16 を配布していません。代わりに、同じ abliteration を厳密な rank-2 の LoRA（`Qwen4-35B-A3B-abliterated-P3-LoRA-r2-F16.gguf`）として公開しています。セットアップでは unsloth の BF16（約 113 GB）を取得し、sha256 を確かめます。そのうえで、LoRA を対象の 78 テンソルに足し込みます。合成した 3 ファイルは `~/models/Qwen4-35B-A3B-abliterated-UD-GGUF/BF16/` に置かれます。取得元の `~/models/Qwen4-35B-A3B-GGUF` は、合成し直す場合のために残します。
- BF16 は重みだけで約 72 GB、n-gram 表が約 41 GB あり、既定は 2 並列です。2 並列なら全エキスパートが統合メモリに収まります。4 並列にすると約 3 割を SSD から読むことになり、プロンプトの読み込みが Q8 の 1/30 程度まで落ちます。

Project Maya は `/v1/chat/completions`、`/v1/responses`、`/v1/messages`、`/v1/models` を提供し、`/v1/completions` と `/v1/embeddings` には 404 を返します。

### `dev.mise.vllm` からの移行

このサービスは以前 `dev.mise.vllm` という名前で、`vllm.env` の `VLLM_PROFILE` でモデルを選んでいました。更新後に Spark で `git pull` し、`.miserc.local.toml` にモデルを書いてから `mise run llm:setup` を実行してください。旧ユニットを停止・削除し、`dev.mise.llm` を登録して起動します。旧ユニットが動いている間、`dev.mise.llm` は起動しません。

接続に使う名前は互換のため変えていません。対象は Caddy の `/internal-vllm/v1/*`、`vllm.key`、VLM ホストの `spark-vllm.key`、`litellm.env` の `SPARK_VLLM_*`、LiteLLM の `hosted_vllm/` です。

## Open WebUI の接続設定

既存の `~/.open-webui/webui.db` がある場合、管理画面に保存した接続設定が使われることがあります。モデル、検索、文書抽出が使えないときは、次の設定を確認してください。

| 管理画面の項目 | 値 |
| --- | --- |
| 接続 → OpenAI API | LiteLLM 切り替え前は `http://127.0.0.1:8001/v1` と `vllm.key`。切り替え後は Spark の Caddy が提供する `http://127.0.0.1:4002/v1` と `open-webui.key`。公開モデル名は LiteLLM のエイリアス（`glm` または `qwen`） |
| 接続 → Ollama API | 無効 |
| ウェブ検索 → SearXNG クエリ URL | `http://127.0.0.1:8888/search?q=<query>` |
| ドキュメント → コンテンツ抽出エンジン | Docling（サーバー URL は `http://127.0.0.1:5001`） |
| ドキュメント → Docling のパラメータと RAG 設定 | [`bin/open-webui`](bin/open-webui) の `DOCLING_PARAMS`、`RAG_*`、`CHUNK_*` と同じ値 |

Docling Serve は DGX Spark では CUDA 13 版 PyTorch と `DOCLING_DEVICE=cuda` を使います。GPU のないホストでは CPU 版を使います。変更を適用するには Spark で `systemctl --user restart dev.mise.docling` を実行し、文書を取り込む間に `nvidia-smi` と `journalctl --user -u dev.mise.docling -f` で利用状況とエラーを確認してください。PDF の解析など GPU に移らない処理もあるため、CPU 使用率がゼロにはなりません。LLM API とメモリを共有して CUDA メモリ不足になる場合は、Docling のサービス環境に `DOCLING_DEVICE=cpu` を指定して再起動できます。

Terminal API ブリッジは `mise bootstrap` では自動起動しません。利用する場合は、[導入・検証手順](docs/IMPLEMENTATION/terminal-api-operations.md)に従って読取専用照合サービスと VM 基盤を別途用意してください。既存の `dev.mise.open-terminal` が動いている場合は停止してください。

## LAN 公開と認証

Caddy は `https://<Spark の IP>:8443/` で Open WebUI を公開します。許可した LLM API 経路は、同じホストの `/llm-api/v1/` 配下に公開します。Spark に Open WebUI のサービスキーを配置すると、Caddy は LLM API を VLM ホストの LiteLLM へ転送します。また、Spark に `gateway.env` を配置すると、Caddy は `/internal-vllm/v1/*` を指定した VLM ホストからの接続に限って LLM API へ転送します。その他の API 経路、SearXNG、Docling、Open Terminal、LiteLLM の管理画面は公開しません。

Spark では `mise -E spark bootstrap` が UFW を導入・有効化し、受信は既定で拒否して SSH の 22/tcp と Caddy の 8443/tcp を許可します。SSH が別ポートの場合は、実行前に `mise.spark.toml` の `spark-ssh` ルールを変更してください。適用内容は `mise -E spark bootstrap firewall apply --dry-run` で確認できます。既存の UFW ルールは保持されます。

OpenAI 互換クライアントには `https://<Spark の IP>:8443/llm-api/v1` を API のベース URL として設定します。Caddy 自体には追加の認証がありません。切り替え前は LLM API の Bearer キー（`vllm.key`）、切り替え後は LiteLLM のユーザー別仮想キーが必要です。Open WebUI には管理者パスワードを設定し、不要ならサインアップを無効にしてください。シークレットは `~/.config/ai-stack/` に権限 0600 で保存します。

### TLS 証明書

HTTPS の接続先ごとに、信頼する証明書が異なります。Spark の公開 Caddy（`:8443`）は内部 CA が発行した証明書を使います。VLM ホストの Caddy（`:4001`）は `postgres-server.crt` を使います。この証明書は同じホストの PostgreSQL と兼用です。

| 接続 | 接続元で信頼する証明書 |
| --- | --- |
| LAN クライアント → Spark の Caddy（`:8443`） | Spark の `~/.local/share/caddy/pki/authorities/local/root.crt` |
| VLM ホストの LiteLLM → Spark の Caddy（`/internal-vllm/v1/*`） | 上記の Spark のルート証明書を VLM ホストの `~/.config/ai-stack/spark-caddy-ca.crt` にコピーしたもの |
| Spark の Caddy → VLM ホストの Caddy（`:4001`） | VLM ホストの `~/.config/ai-stack/postgres-server.crt` を Spark の同じパスにコピーしたもの |
| VLM ホストの LiteLLM → 同じホストの PostgreSQL | VLM ホストの `~/.config/ai-stack/postgres-server.crt` |

ブラウザや Claude Code など、Spark の HTTPS 入口を使う LAN クライアントには、Spark のルート証明書をコピーして信頼ストアに登録します。`curl` では `--cacert <コピーした Spark の root.crt>` を指定して検証できます。VLM ホストの Caddy は Spark と異なり、Caddy の内部 CA を使いません。VLM ホストの `~/.local/share/caddy/pki/authorities/local/root.crt` を Spark にコピーしても、`:4001` の検証には使われません。

証明書を更新した場合は、接続元に置いたコピーも更新してください。VLM ホストの `postgres-server.crt` が変わった場合は、Spark のコピーを更新して Spark の Caddy を再起動します。Spark の内部 CA が変わった場合は、VLM ホストと LAN クライアントに置いたルート証明書を更新します。

## ユーザー別 API キー（LiteLLM）

LiteLLM と PostgreSQL は **両方とも VLM ホスト**で動かします。Spark に DB の URL・パスワード・LiteLLM の管理キーを置きません。Spark には、LLM API の既存キー（`vllm.key`）に加えて、Open WebUI 専用の仮想キー、VLM Gateway の公開証明書と接続先 IP を置きます。VLM ホストの 4001/tcp は Spark からの接続のみ許可し、PostgreSQL の 5432/tcp は LAN に公開しません。

1. VLM ホストで `mise -E vlm bootstrap --prompt-vars` を実行し、そのホストの Gateway 用 LAN IP を入力します。保存済みの回答を変更するときは `mise -E vlm vars ai_stack_vlm_gateway_ip=<新しいIP>` を実行します。PostgreSQL は同じホストからだけ接続できます。

2. Spark で `mise -E spark bootstrap --prompt-vars` を実行し、VLM ホストの Gateway 用 LAN IP を入力します。両ホストで同じ IP を指定してください。

   Spark の `~/.config/ai-stack/vllm.key` を VLM ホストの `~/.config/ai-stack/spark-vllm.key` にコピーします。Spark の `~/.local/share/caddy/pki/authorities/local/root.crt` も、VLM ホストの `~/.config/ai-stack/spark-caddy-ca.crt` に安全な経路でコピーします。これは LiteLLM が Spark の HTTPS 証明書を検証するために必要です。Spark の Caddy を再起動して `/internal-vllm/v1/*` を有効にします。Spark の LAN アドレスで `https://<Spark の IP>:8443/internal-vllm/v1/models` が VLM ホストからだけ使えることを確認します。

3. VLM ホストで `mise -E vlm run litellm:configure` を実行し、Spark の HTTPS 接続先、起動中のモデルの公開名、公開エイリアス（`glm` または `qwen`）を入力します。接続先は `https://<Spark の IP>:8443/internal-vllm` を指定します。設定は `~/.config/ai-stack/litellm.env` に保存されます。

   ```dotenv
   SPARK_VLLM_API_BASE=https://<Spark の IP>:8443/internal-vllm
   SPARK_VLLM_MODEL=GLM-5.3-Flash-Uncensored-EXL3-2.51bpw
   LITELLM_MODEL_ALIAS=glm
   ```

   `chmod 600 ~/.config/ai-stack/litellm.env ~/.config/ai-stack/spark-vllm.key` の後、VLM ホストで `mise -E vlm run litellm:setup` を実行します。LiteLLM は `https://<VLM_LAN_IP>:4001/v1` で利用できます。管理画面を別の端末から開く場合は `ssh -L 4000:127.0.0.1:4000 <VLM_SSH_HOST>` を実行し、その端末のブラウザで `http://127.0.0.1:4000/ui` を開きます。

4. VLM ホストの `~/.config/ai-stack/open-webui.key` と `~/.config/ai-stack/postgres-server.crt` を Spark の同じ設定ディレクトリへコピーします。Spark の Caddy は、この `.crt` で VLM ホストの Caddy（`:4001`）を検証します。Spark で `systemctl --user restart dev.mise.caddy dev.mise.open-webui` を実行します。この時点で Spark の公開 `/llm-api/v1/*` は LiteLLM に切り替わり、Open WebUI も LiteLLM を使います。Gateway が止まっても LLM API へ自動迂回しません。戻す場合は Spark の `open-webui.key` を別名に移して両サービスを再起動し、Open WebUI に保存済みの接続設定も旧 URL とキーへ戻します。

VLM ホストの LiteLLM 管理画面から利用者ごとの仮想キーを作成します。管理キーは `sk-` に同ホストの `~/.config/ai-stack/litellm-master.key` の値を続けたものです。利用者のキーには `glm` と `qwen` を許可します。OpenAI 互換の LAN クライアントには、Spark の公開ベース URL `https://<Spark の IP>:8443/llm-api/v1` と各自の仮想キーを設定します。

Claude Code は Anthropic Messages API を使用します。LiteLLM に接続する場合は、`/v1` を含まない公開ベース URL、仮想キー、起動中のモデル名を設定します。例えば、`glm` を使う場合は次のように指定します。

```sh
export ANTHROPIC_BASE_URL="https://<Spark の IP>:8443/llm-api"
export ANTHROPIC_AUTH_TOKEN="<仮想キー>"
export ANTHROPIC_MODEL="glm"
claude
```

Open WebUI は共通の専用キーを使うため、WebUI の利用者別利用量は仮想キー集計では分離されません。管理画面に保存済みの Open WebUI 接続設定がある場合は、接続先を `http://127.0.0.1:4002/v1`、キーを `open-webui.key` の値、モデルを起動中の `glm` または `qwen` に変更してください。

Spark で GLM と Qwen を切り替えたときは、VLM ホストの `litellm.env` にある `SPARK_VLLM_MODEL` と `LITELLM_MODEL_ALIAS` も更新します。その後、VLM ホストで `systemctl --user restart dev.mise.litellm` を実行します。`qwen4` と `qwen3.8-flash-next` の切り替えは公開名が同じなので、LiteLLM の変更は要りません。

推論の深さはリクエスト単位で選択します。Qwen は `reasoning_effort` の `low`、`medium`、`xhigh`、または `chat_template_kwargs.enable_thinking=false` を使用します。この値は Qwen3.8-Flash-Next と Qwen4 のどちらでも使えます。Qwen4（Project Maya）は `medium` を `high`、`xhigh` を最大の `max` として扱い、指定がなければ `high` を使います。GLM は `chat_template_kwargs.reasoning_effort` の `low`、`high`、`max` を使用します。Open WebUI のモデルごとに Advanced Params または Model controls で設定します。

| Open WebUI のモデル別選択肢 | 送信するパラメータと値 |
| --- | --- |
| `qwen`: Off | `chat_template_kwargs` = `{"enable_thinking":false}` |
| `qwen`: Low / Medium / Max | `reasoning_effort` = `low` / `medium` / `xhigh` |
| `glm`: Low / High / Max | `chat_template_kwargs` = `{"reasoning_effort":"low"}` / `{"reasoning_effort":"high"}` / `{"reasoning_effort":"max"}` |

VLM ホストの PostgreSQL は毎日 03:45 にカスタム形式のダンプを保存し、最新 14 世代を残します。手動実行は `mise -E vlm run postgres:backup`、復元は LiteLLM を停止してから `pg_restore -h ~/.local/share/ai-stack/postgres -d litellm --clean --if-exists /path/to/backup.dump` です。DB・ロールと **VLM ホスト**の `litellm-salt.key` を対応させてください。

## 日常の運用とバックアップ

```sh
mise run status
systemctl --user restart dev.mise.open-webui
journalctl --user -u dev.mise.open-webui -f
mise run backup
systemctl --user list-timers dev.mise.backup-open-webui-daily.timer
```

バックアップは `~/.local/share/ai-stack/backups/<日時>/` に作成し、最新 14 世代を残します。`webui.db` は SQLite の backup API で複製します。`files.tar.gz` には uploads と vector_db を格納しますが、稼働中のファイルのコピーは一貫したスナップショットではありません。復元するときは Open WebUI を停止し、選んだ世代の `webui.db` を `~/.open-webui/` に戻してから `files.tar.gz` を同じディレクトリに展開します。

サービスの登録を取り消す場合は、先に `mise bootstrap unapply --dry-run` で対象を確認してください。

## 困ったとき

- `experimental Nix feature 'nix-command' is disabled` が出た場合は、Nix の設定で `nix-command` と `flakes` を有効にします。
- `nixpkgs` の registry が見つからない場合は、`nix registry add nixpkgs github:NixOS/nixpkgs/7687e73ff4391c39d61e37f5628756e47bfb0cdf` で、この構成で使用していたリビジョンをユーザー registry に登録できます。
- Spark でモデルが見えない場合は、`journalctl --user -u dev.mise.llm -f` と `mise run llm:setup` の結果を確認します。Spark 以外では LLM API は起動しません。
- Qwen のエンジンのビルドが止まった場合は `~/.local/share/ai-stack/maya/build-engine.log`、起動後の不具合は `~/.local/share/ai-stack/maya/maya-qwen4.log` を確認します。メモリ不足で起動できない場合は、`QWEN4_MAX_NUM_SEQS` か `QWEN4_MAX_MODEL_LEN` を下げて `mise run llm:setup` を実行します。
- Open WebUI の接続先が意図と異なる場合は、管理画面の保存済み設定を確認します。
