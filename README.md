# ai-stack

Linux 上で Open WebUI を中心としたローカル AI 環境を動かすための設定集です。`mise bootstrap` が依存パッケージを導入し、各サービスを systemd の user サービスとして登録します。検索、文書抽出、ターミナル API、毎日のバックアップも同じ構成で管理します。

LLM は DGX Spark 上で動かします。GLM は vLLM、Qwen は Project Maya が提供します。Spark 以外でも Open WebUI などは起動しますが、この構成だけではチャット用のローカルモデルは使えません。Spark の Caddy は Open WebUI と LLM API を LAN の 8443 番ポートへ公開します。ユーザー別 API キーを使う場合は、VLM ホストの LiteLLM が API を認証します。

## 構成

| サービス | ローカルの接続先 | 役割 |
| --- | --- | --- |
| Open WebUI | `http://127.0.0.1:8080` | チャットと各サービスの利用画面 |
| vLLM / Project Maya | `http://127.0.0.1:8001/v1` | OpenAI 互換の LLM API。GLM は vLLM、Qwen は Project Maya。DGX Spark 専用 |
| SearXNG | `http://127.0.0.1:8888` | Open WebUI のウェブ検索 |
| Docling Serve | `http://127.0.0.1:5001` | Open WebUI の文書抽出 |
| Terminal API ブリッジ | `http://127.0.0.1:8000`（別途導入） | 会話専用 VM への転送。未検証の基盤では実行拒否 |
| LiteLLM | VLM ホストの `http://127.0.0.1:4000/v1` | ユーザー別キーの認証と Spark の vLLM への転送 |
| PostgreSQL | VLM ホストの `127.0.0.1:5432` | LiteLLM の仮想キーと利用記録。同じホストからだけ接続 |
| Caddy | `https://<ホストのIP>:8443` | Open WebUI と LLM API の LAN 向け入口 |

Open WebUI のバックアップは、systemd timer が毎日 03:30 に作成します。各サービスの起動定義は [`mise.toml`](mise.toml)、接続と起動引数は [`bin/`](bin/) にあります。

## 導入前の確認

- Linux と systemd の user サービス、`git`、`curl` が必要です。
- mise 2026.11.0 以降と Nix 2.24 以降が必要です。Nix では `nix-command` と `flakes` を有効にしてください。
- リポジトリは `~/workdir/ai-stack` に置きます。`mise.toml` のサービス定義がこのパスを参照します。
- vLLM と Project Maya を使う場合は DGX Spark（aarch64 / GB10）、CUDA 13、`gcc`、`g++`、`cmake`、Python 3.10 以降と `python3-venv` が必要です。既定の 2 モデルを両方用意する場合は、作業領域を含めて約 180 GiB の空き容量を見込んでください。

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

Spark で最初は 1 モデルだけ用意したい場合は、`mise bootstrap` の前に `~/.config/ai-stack/vllm.env` を作り、次の行を記入してください。既定の起動モデルは `glm` です。

```dotenv
VLLM_SETUP_PROFILES=glm
```

準備ができたらセットアップします。

```sh
mise bootstrap
```

`mise bootstrap` は user サービスとバックアップ timer を登録します。また、ログアウト後もサービスを動かすために linger の有効化を試みます。DGX Spark では、続けて vLLM と Project Maya のランタイムとモデルを取得します。取得やビルドには時間がかかります。Project Maya のエンジンをビルドする間は、メモリを空けるために `dev.mise.vllm` を停止し、最後に再起動します。中断した場合は同じコマンドを再実行できます。LiteLLM の初回導入は下記の「ユーザー別 API キー」を先に設定します。

Caddy はセットアップ後、全インターフェースの 8443 番ポートで待ち受けます。LAN への公開が不要なら `systemctl --user disable --now dev.mise.caddy` で停止できます。

### 起動を確認する

```sh
cd "$HOME/workdir/ai-stack"
mise run status
curl -fsS 'http://127.0.0.1:8888/search?q=test&format=json'
```

Open WebUI は同じホストの `http://127.0.0.1:8080` で開けます。Spark 以外では `mise run status` に vLLM が停止状態と表示されます。Spark では LLM の起動完了まで数分かかるため、`journalctl --user -u dev.mise.vllm -f` でログを確認してください。Qwen を選んでいる場合、エンジン自体のログは `~/.local/share/ai-stack/maya/maya-qwen4.log` に出ます。API のモデル一覧は次のコマンドで確認できます。

```sh
KEY=$(cat "$HOME/.config/ai-stack/vllm.key")
curl -fsS http://127.0.0.1:8001/v1/models \
  -H "Authorization: Bearer $KEY"
```

## DGX Spark のモデル

Spark では一度に 1 モデルを起動します。`mise bootstrap` は既定では両方を準備し、起動時には `glm` を選びます。どちらのプロファイルも `dev.mise.vllm` サービスとして `127.0.0.1:8001` で動き、同じ `vllm.key` で認証します。Spark 以外では準備と起動をスキップします。

| プロファイル | モデル | ランタイム | 主な既定値 |
| --- | --- | --- | --- |
| `glm` | `MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3` | one-spark の公開イメージから取り出した vLLM | 文脈長 65,536、FP8 KV、投機的デコードなし |
| `qwen` | `SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` の `UD-Q5_K_XL` | Project Maya v1.2.16 の `maya-qwen4moe`（GGUF をそのまま読む） | 文脈長 131,072、Q8 KV、モデル内蔵の MTP ブロックで投機的デコード、画像入力あり（画像エンコーダーは CPU で実行）、同時に 1 リクエストずつ処理 |

切り替えるときは `~/.config/ai-stack/vllm.env` の `VLLM_PROFILE` を編集し、vLLM を再起動します。例えば Qwen を起動する設定は次のとおりです。

```dotenv
VLLM_PROFILE=qwen
```

```sh
systemctl --user restart dev.mise.vllm
journalctl --user -u dev.mise.vllm -f
```

以前の EXL3 版 Qwen のモデル（`~/models/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP` と同名の `.vllm`）とランタイム（`~/.local/share/ai-stack/vllm-qwen-runtime`）は自動では削除しません。不要なら手動で削除してください。

切り替え後は `/v1/models` の公開名が変わります。Open WebUI のチャット画面でもモデルを選び直してください。未準備のプロファイルを選んだ場合やモデル取得を再試行する場合は、Spark 上で `mise run vllm:setup` を実行します。

プロファイルごとの文脈長やメモリ割り当ては、同じ `vllm.env` に `GLM_MAX_MODEL_LEN`、`QWEN_MAX_MODEL_LEN`、`GLM_GPU_UTIL` などを指定します。`VLLM_MAX_MODEL_LEN` のような共通名は、選択中のプロファイルで個別設定より優先されます。全項目と既定値は [`bin/_vllm_env`](bin/_vllm_env) を参照してください。

Qwen の設定は Project Maya がセットアップ時に `~/.local/share/ai-stack/maya/maya-qwen4.json` へ書き込みます。`QWEN_MAX_MODEL_LEN`、`QWEN_DRAFTING`、`QWEN_SERVED_NAME` を変えたら `mise run vllm:setup` を実行してください。`QWEN_DRAFTING` は MTP の使い方で、`mtp`（既定、常に使う）、`measure`（初回起動時に速くなるかを測って決める）、`off`（使わない）から選びます。vLLM 用だった `QWEN_GPU_UTIL`、`QWEN_MAX_NUM_SEQS`、`QWEN_SPEC_CONFIG` は読みません。

Qwen の公開名は、EXL3 版から引き継いだ `Qwen3.8-Flash-Next-Uncensored-EXL3-3bpw` のままです。LiteLLM の `SPARK_VLLM_MODEL` を書き換えずに、同じモデルとして扱わせるためです。Project Maya は `/v1/chat/completions`、`/v1/responses`、`/v1/messages`、`/v1/models` を提供し、`/v1/completions` と `/v1/embeddings` には 404 を返します。

## Open WebUI の接続設定

既存の `~/.open-webui/webui.db` がある場合、管理画面に保存した接続設定が使われることがあります。モデル、検索、文書抽出が使えないときは、次の設定を確認してください。

| 管理画面の項目 | 値 |
| --- | --- |
| 接続 → OpenAI API | LiteLLM 切り替え前は `http://127.0.0.1:8001/v1` と `vllm.key`。切り替え後は Spark の Caddy が提供する `http://127.0.0.1:4002/v1` と `open-webui.key`。公開モデル名は起動中の `glm` または `qwen` |
| 接続 → Ollama API | 無効 |
| ウェブ検索 → SearXNG クエリ URL | `http://127.0.0.1:8888/search?q=<query>` |
| ドキュメント → コンテンツ抽出エンジン | Docling（サーバー URL は `http://127.0.0.1:5001`） |
| ドキュメント → Docling のパラメータと RAG 設定 | [`bin/open-webui`](bin/open-webui) の `DOCLING_PARAMS`、`RAG_*`、`CHUNK_*` と同じ値 |

Docling Serve は DGX Spark では CUDA 13 版 PyTorch と `DOCLING_DEVICE=cuda` を使います。GPU のないホストでは CPU 版を使います。変更を適用するには Spark で `systemctl --user restart dev.mise.docling` を実行し、文書を取り込む間に `nvidia-smi` と `journalctl --user -u dev.mise.docling -f` で利用状況とエラーを確認してください。PDF の解析など GPU に移らない処理もあるため、CPU 使用率がゼロにはなりません。vLLM とメモリを共有して CUDA メモリ不足になる場合は、Docling のサービス環境に `DOCLING_DEVICE=cpu` を指定して再起動できます。

Terminal API ブリッジは `mise bootstrap` では自動起動しません。利用する場合は、[導入・検証手順](docs/IMPLEMENTATION/terminal-api-operations.md)に従って読取専用照合サービスと VM 基盤を別途用意してください。既存の `dev.mise.open-terminal` が動いている場合は停止してください。

## LAN 公開と認証

Caddy は `https://<Spark の IP>:8443/` で Open WebUI を公開します。許可した LLM API 経路は、同じホストの `/llm-api/v1/` 配下に公開します。Spark に Open WebUI のサービスキーを配置すると、Caddy は LLM API を VLM ホストの LiteLLM へ転送します。また、Spark に `gateway.env` を配置すると、Caddy は `/internal-vllm/v1/*` を指定した VLM ホストからの接続に限って vLLM へ転送します。その他の API 経路、SearXNG、Docling、Open Terminal、LiteLLM の管理画面は公開しません。

Spark では `mise -E spark bootstrap` が UFW を導入・有効化し、受信は既定で拒否して SSH の 22/tcp と Caddy の 8443/tcp を許可します。SSH が別ポートの場合は、実行前に `mise.spark.toml` の `spark-ssh` ルールを変更してください。適用内容は `mise -E spark bootstrap firewall apply --dry-run` で確認できます。既存の UFW ルールは保持されます。

OpenAI 互換クライアントには `https://<Spark の IP>:8443/llm-api/v1` を API のベース URL として設定します。Caddy 自体には追加の認証がありません。切り替え前は vLLM の Bearer キー、切り替え後は LiteLLM のユーザー別仮想キーが必要です。Open WebUI には管理者パスワードを設定し、不要ならサインアップを無効にしてください。シークレットは `~/.config/ai-stack/` に権限 0600 で保存します。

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

LiteLLM と PostgreSQL は **両方とも VLM ホスト**で動かします。Spark に DB の URL・パスワード・LiteLLM の管理キーを置きません。Spark には、vLLM の既存キーに加えて、Open WebUI 専用の仮想キー、VLM Gateway の公開証明書と接続先 IP を置きます。VLM ホストの 4001/tcp は Spark からの接続のみ許可し、PostgreSQL の 5432/tcp は LAN に公開しません。

1. VLM ホストで `mise -E vlm bootstrap --prompt-vars` を実行し、そのホストの Gateway 用 LAN IP を入力します。保存済みの回答を変更するときは `mise -E vlm vars ai_stack_vlm_gateway_ip=<新しいIP>` を実行します。PostgreSQL は同じホストからだけ接続できます。

2. Spark で `mise -E spark bootstrap --prompt-vars` を実行し、VLM ホストの Gateway 用 LAN IP を入力します。両ホストで同じ IP を指定してください。

   Spark の `~/.config/ai-stack/vllm.key` を VLM ホストの `~/.config/ai-stack/spark-vllm.key` にコピーします。Spark の `~/.local/share/caddy/pki/authorities/local/root.crt` も、VLM ホストの `~/.config/ai-stack/spark-caddy-ca.crt` に安全な経路でコピーします。これは LiteLLM が Spark の HTTPS 証明書を検証するために必要です。Spark の Caddy を再起動して `/internal-vllm/v1/*` を有効にします。Spark の LAN アドレスで `https://<Spark の IP>:8443/internal-vllm/v1/models` が VLM ホストからだけ使えることを確認します。

3. VLM ホストで `mise -E vlm run litellm:configure` を実行し、Spark の HTTPS 接続先、現在の vLLM モデル名、公開エイリアス（`glm` または `qwen`）を入力します。接続先は `https://<Spark の IP>:8443/internal-vllm` を指定します。設定は `~/.config/ai-stack/litellm.env` に保存されます。

   ```dotenv
   SPARK_VLLM_API_BASE=https://<Spark の IP>:8443/internal-vllm
   SPARK_VLLM_MODEL=GLM-5.3-Flash-Uncensored-EXL3-2.51bpw
   LITELLM_MODEL_ALIAS=glm
   ```

   `chmod 600 ~/.config/ai-stack/litellm.env ~/.config/ai-stack/spark-vllm.key` の後、VLM ホストで `mise -E vlm run litellm:setup` を実行します。LiteLLM は `https://<VLM_LAN_IP>:4001/v1` で利用できます。管理画面を別の端末から開く場合は `ssh -L 4000:127.0.0.1:4000 <VLM_SSH_HOST>` を実行し、その端末のブラウザで `http://127.0.0.1:4000/ui` を開きます。

4. VLM ホストの `~/.config/ai-stack/open-webui.key` と `~/.config/ai-stack/postgres-server.crt` を Spark の同じ設定ディレクトリへコピーします。Spark の Caddy は、この `.crt` で VLM ホストの Caddy（`:4001`）を検証します。Spark で `systemctl --user restart dev.mise.caddy dev.mise.open-webui` を実行します。この時点で Spark の公開 `/llm-api/v1/*` は LiteLLM に切り替わり、Open WebUI も LiteLLM を使います。Gateway が止まっても vLLM へ自動迂回しません。戻す場合は Spark の `open-webui.key` を別名に移して両サービスを再起動し、Open WebUI に保存済みの接続設定も旧 URL とキーへ戻します。

VLM ホストの LiteLLM 管理画面から利用者ごとの仮想キーを作成します。管理キーは `sk-` に同ホストの `~/.config/ai-stack/litellm-master.key` の値を続けたものです。利用者のキーには `glm` と `qwen` を許可します。OpenAI 互換の LAN クライアントには、Spark の公開ベース URL `https://<Spark の IP>:8443/llm-api/v1` と各自の仮想キーを設定します。

Claude Code は Anthropic Messages API を使用します。LiteLLM に接続する場合は、`/v1` を含まない公開ベース URL、仮想キー、起動中のモデル名を設定します。例えば、`glm` を使う場合は次のように指定します。

```sh
export ANTHROPIC_BASE_URL="https://<Spark の IP>:8443/llm-api"
export ANTHROPIC_AUTH_TOKEN="<仮想キー>"
export ANTHROPIC_MODEL="glm"
claude
```

Open WebUI は共通の専用キーを使うため、WebUI の利用者別利用量は仮想キー集計では分離されません。管理画面に保存済みの Open WebUI 接続設定がある場合は、接続先を `http://127.0.0.1:4002/v1`、キーを `open-webui.key` の値、モデルを起動中の `glm` または `qwen` に変更してください。

Spark の `VLLM_PROFILE` を切り替えたときは VLM ホストの `litellm.env` にある `SPARK_VLLM_MODEL` と `LITELLM_MODEL_ALIAS` も更新し、VLM ホストで `systemctl --user restart dev.mise.litellm` を実行します。

推論の深さはリクエスト単位で選択します。Qwen は `reasoning_effort` の `low`、`high`、`xhigh`、または `chat_template_kwargs.enable_thinking=false` を使用します。Project Maya は `medium` を `high`、`xhigh` を最大の `max` として扱い、指定がなければ `high` を使います。GLM は `chat_template_kwargs.reasoning_effort` の `low`、`high`、`max` を使用します。Open WebUI のモデルごとに Advanced Params または Model controls で設定します。

| Open WebUI のモデル別選択肢 | 送信するパラメータと値 |
| --- | --- |
| `qwen`: Off | `chat_template_kwargs` = `{"enable_thinking":false}` |
| `qwen`: Low / High / Max | `reasoning_effort` = `low` / `high` / `xhigh` |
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
- Spark でモデルが見えない場合は、`journalctl --user -u dev.mise.vllm -f` と `mise run vllm:setup` の結果を確認します。Spark 以外では vLLM は起動しません。
- Qwen のエンジンのビルドが止まった場合は `~/.local/share/ai-stack/maya/build-engine.log`、起動後の不具合は `~/.local/share/ai-stack/maya/maya-qwen4.log` を確認します。メモリ不足で起動できない場合は、`QWEN_MAX_MODEL_LEN` を下げて `mise run vllm:setup` を実行します。
- Open WebUI の接続先が意図と異なる場合は、管理画面の保存済み設定を確認します。
