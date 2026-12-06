# ai-stack

Linux 上で Open WebUI を中心としたローカル AI 環境を動かすための設定集です。`mise bootstrap` が依存パッケージを導入し、各サービスを systemd の user サービスとして登録します。検索、文書抽出、ターミナル API、毎日のバックアップも同じ構成で管理します。

LLM は DGX Spark 上の vLLM が提供します。Spark 以外でも Open WebUI などは起動しますが、この構成だけではチャット用のローカルモデルは使えません。Caddy は Open WebUI と vLLM API を LAN の 8443 番ポートへ公開します。

## 構成

| サービス | ローカルの接続先 | 役割 |
| --- | --- | --- |
| Open WebUI | `http://127.0.0.1:8080` | チャットと各サービスの利用画面 |
| vLLM | `http://127.0.0.1:8001/v1` | OpenAI 互換の LLM API。DGX Spark 専用 |
| SearXNG | `http://127.0.0.1:8888` | Open WebUI のウェブ検索 |
| Docling Serve | `http://127.0.0.1:5001` | Open WebUI の文書抽出 |
| Terminal API ブリッジ | `http://127.0.0.1:8000`（別途導入） | 会話専用 VM への転送。未検証の基盤では実行拒否 |
| Caddy | `https://<ホストのIP>:8443` | Open WebUI と vLLM API の LAN 向け入口 |

Open WebUI のバックアップは、systemd timer が毎日 03:30 に作成します。各サービスの起動定義は [`mise.toml`](mise.toml)、接続と起動引数は [`bin/`](bin/) にあります。

## 導入前の確認

- Linux と systemd の user サービス、`git`、`curl` が必要です。
- mise 2026.11.0 以降と Nix 2.24 以降が必要です。Nix では `nix-command` と `flakes` を有効にしてください。
- リポジトリは `~/workdir/ai-stack` に置きます。`mise.toml` のサービス定義がこのパスを参照します。
- vLLM を使う場合は DGX Spark（aarch64 / GB10）、CUDA 13、`gcc`、`g++` が必要です。既定の 2 モデルを両方用意する場合は、作業領域を含めて約 210 GiB の空き容量を見込んでください。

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

`mise bootstrap` は user サービスとバックアップ timer を登録します。また、ログアウト後もサービスを動かすために linger の有効化を試みます。DGX Spark では、続けて vLLM のランタイムとモデルを取得します。取得やビルドには時間がかかります。中断した場合は同じコマンドを再実行できます。

Caddy はセットアップ後、全インターフェースの 8443 番ポートで待ち受けます。LAN への公開が不要なら `systemctl --user disable --now dev.mise.caddy` で停止できます。

### 起動を確認する

```sh
cd "$HOME/workdir/ai-stack"
mise run status
curl -fsS 'http://127.0.0.1:8888/search?q=test&format=json'
```

Open WebUI は同じホストの `http://127.0.0.1:8080` で開けます。Spark 以外では `mise run status` に vLLM が停止状態と表示されます。Spark では vLLM の起動完了まで数分かかるため、`journalctl --user -u dev.mise.vllm -f` でログを確認してください。API のモデル一覧は次のコマンドで確認できます。

```sh
KEY=$(cat "$HOME/.config/ai-stack/vllm.key")
curl -fsS http://127.0.0.1:8001/v1/models \
  -H "Authorization: Bearer $KEY"
```

## DGX Spark のモデル

vLLM は一度に 1 モデルを起動します。`mise bootstrap` は既定では両方を準備し、起動時には `glm` を選びます。Spark 以外では vLLM の準備と起動をスキップします。

| プロファイル | モデル | ランタイム | 主な既定値 |
| --- | --- | --- | --- |
| `glm` | `MikeRoz/GLM-5.3-Flash-Uncensored-2.51bpw-h6-exl3` | one-spark の公開イメージから取り出した vLLM | 文脈長 65,536、FP8 KV、投機的デコードなし |
| `qwen` | `doth4580/Lygodactylus-FlashNext-Uncensored-3bpw-HermiHg-MTP` | vLLM 0.29.0、exllamav3、vllm-exl3 | 文脈長 131,072、BF16 KV、MTP で投機的デコード |

切り替えるときは `~/.config/ai-stack/vllm.env` の `VLLM_PROFILE` を編集し、vLLM を再起動します。例えば Qwen を起動する設定は次のとおりです。

```dotenv
VLLM_PROFILE=qwen
```

```sh
systemctl --user restart dev.mise.vllm
journalctl --user -u dev.mise.vllm -f
```

切り替え後は `/v1/models` の公開名が変わります。Open WebUI のチャット画面でもモデルを選び直してください。未準備のプロファイルを選んだ場合やモデル取得を再試行する場合は、Spark 上で `mise run vllm:setup` を実行します。

プロファイルごとの文脈長やメモリ割り当ては、同じ `vllm.env` に `GLM_MAX_MODEL_LEN`、`QWEN_MAX_MODEL_LEN`、`GLM_GPU_UTIL`、`QWEN_GPU_UTIL` などを指定します。`VLLM_MAX_MODEL_LEN` のような共通名は、選択中のプロファイルで個別設定より優先されます。全項目と既定値は [`bin/_vllm_env`](bin/_vllm_env) を参照してください。`QWEN_SPEC_CONFIG=none` で Qwen の MTP を無効にできます。

検証状況（2026-12-02 の記録）：GLM は API サーバーの起動まで確認済みです。推論応答と Open WebUI からの利用は未確認です。Qwen はこのモデル構成での Spark 上の起動が未確認です。

## Open WebUI の接続設定

新しい Open WebUI データベースでは、起動スクリプトが vLLM、SearXNG、Docling の接続先を環境変数で渡します。既存の `~/.open-webui/webui.db` がある場合は、保存済みの管理画面設定が優先されることがあります。モデルや検索、文書抽出が使えないときは、次を確認してください。

| 管理画面の項目 | 値 |
| --- | --- |
| 接続 → OpenAI API | `http://127.0.0.1:8001/v1` と `~/.config/ai-stack/vllm.key` の値 |
| 接続 → Ollama API | 無効 |
| ウェブ検索 → SearXNG クエリ URL | `http://127.0.0.1:8888/search?q=<query>` |
| ドキュメント → コンテンツ抽出エンジン | Docling（サーバー URL は `http://127.0.0.1:5001`） |
| ドキュメント → Docling のパラメータと RAG 設定 | [`bin/open-webui`](bin/open-webui) の `DOCLING_PARAMS`、`RAG_*`、`CHUNK_*` と同じ値 |

ホスト上での Open Terminal 実行は無効化しました。既存の `dev.mise.open-terminal` が動いている場合は停止してください。ブリッジは `mise bootstrap` では自動起動しません。[導入・検証手順](docs/IMPLEMENTATION/terminal-api-operations.md)に従い、読取専用照合サービスと VM 基盤を別途用意します。Open WebUI 本体は改修しません。

## LAN 公開と認証

Caddy は `https://<ホストのIP>:8443/` を Open WebUI へ、`/v1/*` を vLLM へ転送します。SearXNG、Docling、Open Terminal は LAN へ転送しません。ホストのファイアウォールで 8443/tcp を許可した範囲からアクセスできます。

Caddy の証明書は内部 CA が発行します。クライアントで証明書を信頼する場合は、ホストの `~/.local/share/caddy/pki/authorities/local/root.crt` をそのクライアントの信頼ストアへ登録してください。OpenAI 互換クライアントには `https://<ホストのIP>:8443/v1` を API のベース URL として設定します。

Caddy 自体には追加の認証がありません。vLLM API には `~/.config/ai-stack/vllm.key` の Bearer キーが必要です。Open WebUI には管理者パスワードを設定し、不要ならサインアップを無効にしてください。SearXNG、vLLM のシークレットは初回起動時に `~/.config/ai-stack/` に権限 0600 で生成されます。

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
- Open WebUI の接続先が意図と異なる場合は、管理画面の保存済み設定を確認します。
