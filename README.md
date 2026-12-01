# ai-stack

SearXNG / Open WebUI / Open Terminal を、sudo なし・mise と Nix だけで構築し、systemd user サービスとして常駐させる。

| サービス | URL | 実体 |
|---|---|---|
| SearXNG | http://127.0.0.1:8888 | Nix (`nixpkgs#searxng`) |
| Open WebUI | http://127.0.0.1:8080 | `uvx open-webui@0.13.5` |
| Open Terminal | http://127.0.0.1:8000 | `uvx open-terminal@0.18.9` |
| Docling Serve | http://127.0.0.1:5001 | `uvx docling-serve@1.41.0` (CPU 版 torch) |
| Caddy | https://\<このマシンのIP\>:8443 | Nix (`nixpkgs#caddy`)。Open WebUI を LAN に公開 |

その他に、毎日 03:30 の Open WebUI バックアップ (systemd timer) を持つ。

Open WebUI のバックエンドの Ollama (`127.0.0.1:11434`) は別途用意しておくこと。

## 前提

- Linux (systemd), `git`, `curl`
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

# 4. 適用 (nix パッケージ導入 → user サービス作成・起動 → linger 有効化)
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
- 公開されるのは Open WebUI のみ。SearXNG / Open Terminal / Docling は 127.0.0.1 のまま。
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

```sh
cat ~/.config/ai-stack/open-terminal.key
```

## 運用

```sh
# フォアグラウンドで試す (サービス停止後に)
mise run searxng
mise run open-webui
mise run open-terminal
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
