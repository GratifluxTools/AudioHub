# AudioHub

OS の音声基盤（Windows: WASAPI / Linux: PipeWire・PulseAudio）を使い、**出力の音量・バランス・同時出力・EQ、マイクの入力処理とモニター、アプリ別ミキサー、自動切替、ホットキー** を一か所で管理するデスクトップアプリです。ウィンドウを閉じてもトレイに常駐し、設定を保持します。

設計の詳細は `docs/audiohub_markdown.md` を参照してください。構成は [FileHub](https://github.com/GratifluxTools/FileHub) に合わせています。

## 対応状況

| 機能 | Linux（PipeWire） | Linux（PulseAudio） | Windows |
|---|:-:|:-:|:-:|
| 出力の一覧・音量・ミュート | ○ | ○ | ○（全機器） |
| バランス（L/R） | ○ | ○ | ○（全機器） |
| 既定の出力の切替 | ○ | ○ | 未対応 |
| 出力セット（複数台同時出力・遅延補正） | ○ | ○ | 未対応 |
| EQ（10/31バンド・パラメトリック） | ○（設定ファイル） | 未対応 | 未対応 |
| 入力（マイク）のモニター | ○ | ○ | 未対応 |
| 入力の処理（ゲイン・ハイパス・ノイズ抑制・EQ） | ○ | 未対応 | 未対応 |
| アプリ別ミキサー（音量・ミュート） | ○ | ○ | ○（出力先の切替は未対応） |
| 自動切替・ホットキー | ○ | ○ | ○（ホットキーは pynput） |

## 使い方

### 出力セット
「セット」タブで、出力の組み合わせを保存します。
- 出力ごとに **音量・バランス（L/R）・遅延補正（ms）・ミュート** を設定できます。
- 複数台を選ぶと、仮想の出力（`audiohub_set`）から各機器へ同時に送ります。遅れている機器に合わせて、速い機器の遅延を自動で揃えます。
- Bluetooth は **1セットにつき1台まで**（2台目は保存時に警告します）。

### 入力（マイク）
「入力」タブで入力セットを作ります。
- **モニター先**：マイクの音を選んだ出力へ流します（配信者が自分の声を聞く、など）。遅延（バッファ）も変えられます。
- **処理を使う**：ゲイン、ハイパスフィルタ（Hz）、ノイズ抑制（RNNoise）、EQ プリセットを適用し、処理後の音を仮想マイク（`audiohub_in_<番号>_output`）として出します。アプリの入力でこれを選ぶと、処理後の音を使えます。
- 処理を適用すると **PipeWire を再起動** します（すべての音が一時的に途切れます。確認ダイアログが出ます）。

ノイズ抑制には、librnnoise の LADSPA プラグイン（`librnnoise_ladspa.so`）が必要です。入力タブに、見つかったかどうかが表示されます。

### EQ
「EQ」タブで、10バンド・31バンドのグラフィック EQ、またはパラメトリック EQ（周波数・ゲイン・Q を行ごとに設定）を選べます。モードを切り替えても、それまでの設定は変換して引き継がれます。

### ミキサー
アプリごとに音量・ミュート・出力先を変えられます（Linux）。

### 自動化
- **自動切替**：「あるデバイスが接続された（切断された）時、セット（出力・入力）を適用する」ルールを作れます。処理付きの入力は再起動を伴うため、自動では適用しません。
- **ホットキー**：キーの組み合わせに、出力セットの適用・マイクのミュート切替・出力のミュート切替を割り当てます。pynput が必要です（`pip install pynput`）。Linux では X11 の環境で動きます。

### 起動時の復元
設定で有効にすると、前回適用していた出力セットと入力（処理なしのもの）を、起動時に再適用します。

## Linux のセットアップ

音声基盤（`pactl`）が見つからない場合、画面下に案内が出ます。「セットアップ…」を押すと、次の処理を行います。

1. 配布版（Ubuntu / Debian / Fedora / Arch / openSUSE など）を判別します。
2. PipeWire と PulseAudio を比べ、**今動いている方をおすすめ**（★）として上に並べます。どちらも動いていない時は PipeWire を勧めます。
3. 各方式について、**ダウンロード量とインストール後の増加量** を見積もって表示します。
4. 選んだものを、`pkexec`（画面にパスワードの入力が出ます）で導入します。途中の出力をダイアログに表示します。

`pkexec` が無い環境では、実行するコマンドを表示するので、ターミナルで実行してください。インストール後にログアウトが必要な場合があります。

## ビルドとテスト

```bash
pip install -r requirements.txt
python main.py                 # 起動
python -m pytest tests -q      # テスト（実機の音声機器は不要）
python tools/make_icon.py      # アイコン（assets/）を作り直す
```

GitHub Actions（`.github/workflows/build.yml`）が、テストと Windows（x64）・Linux（x64・arm64）のビルドを行い、zip を作ります。Release を公開すると、zip を Release に添付します。

## 設定の保存場所

- Windows：`%APPDATA%\AudioHub`
- Linux：`~/.config/audiohub`

環境変数 `AUDIOHUB_DATA_DIR` で変えられます。Linux の EQ と入力処理は、`~/.config/pipewire/pipewire.conf.d/` に設定ファイル（`audiohub-out-eq.conf`、`audiohub_in_*.conf`）を書き出します。

## 制限事項（正直な状況）

- **実機での確認が未了**：テスト（102件）と GUI のオフスクリーン確認は通っています。ただし、実際の音声機器・PipeWire の再起動・WASAPI・apt などによる導入は、この環境では確認していません。特に次は要確認です。
  - PipeWire の入力処理（`target.object` による機器の指定、RNNoise の LADSPA ポート名 `Input`/`Output`、48kHz）
  - 出力 EQ（ステレオの filter-chain を既定の出力として使うこと）
  - Windows の pycaw（`GetAllDevices` の方向の判定、`GetAllSessions` によるアプリ別ミキサー）
- **EQ はセットに属する**：有効な出力セットの EQ として適用します（EQ タブの「適用」）。セットを適用し直すと、そのセットの EQ になります。EQ を変える時と外す時は PipeWire を再起動します（確認が出ます）。
- **PipeWire の再起動**：設定ファイル（EQ・入力処理）の変更は再起動で反映されます。再起動の間は全体の音が途切れ、この起動中に作った接続も消えるため、アプリが自動で張り直します。
- **入力処理の未実装**：ノイズゲートとコンプレッサーは未実装です。入力の音量メーターも未実装です。
- **出力処理の未実装**：ラウドネス補正、ステレオ拡張、クロスフェード、モノラル化、サンプルレートの切替は未実装です。
- **Windows**：出力・入力の一覧、全機器の音量・ミュート・バランス、マイクの音量・ミュート、既定の出力のミュート切替、アプリ別の音量・ミュートに対応します。既定の出力の切替、複数台の同時出力、遅延補正、EQ、入力の処理、アプリの出力先の切替は未対応です。未対応の操作は画面で無効になり、理由が表示されます。
- **デバイスの変化**：抜き差しは自動で検出し、出力の一覧を更新します。セットと入力のタブは「更新」で反映します（入力中の内容を消さないため）。
- **サイズの見積もり**：パッケージ管理ツールの出力から計算するため、表示は概算です。pacman は依存パッケージを含みません。
- **pactl**：版 16 以上が必要です（`pactl -f json` を使うため）。古い版では案内を出して止まります。
- **ホットキー**：キーを押して登録します（記法を覚える必要はありません）。pynput を使います。Wayland では動きません（X11 で動きます）。

## 構成

```
AudioHub/
├── .github/workflows/build.yml   # テスト・ビルド・Release 添付
├── assets/                       # アイコン（icon.png / icon.ico）
├── docs/audiohub_markdown.md     # 企画・詳細設計書
├── tools/make_icon.py            # アイコン生成
├── audio_backend/                # OS 別の音声制御
│   ├── base.py                   # 共通インターフェース・MemoryBackend（テスト用）
│   ├── linux_pulse.py            # pactl（PulseAudio / PipeWire-pulse）
│   ├── linux_pipewire.py         # EQ・入力処理の設定書き出し、再起動
│   └── windows_wasapi.py         # WASAPI（pycaw）
├── ui/                           # 画面（タブごと）
│   ├── output_tab.py  sets_tab.py  input_tab.py  mixer_tab.py
│   ├── eq_tab.py  automation_tab.py  settings_tab.py
│   ├── setup_dialog.py           # Linux の音声基盤の導入
│   ├── common.py  theme.py
├── tests/                        # core / audio_mock / features / windows_backend / review_fixes
├── tasks.py                      # 重い処理を別スレッドで（run_busy）
├── autostart.py                  # OS 起動時の自動起動
├── automation.py                 # 接続・切断の検出とルール
├── hotkeys.py                    # グローバルホットキー（pynput）
├── linux_setup.py                # 配布版の判別・おすすめ・サイズ見積もり・導入コマンド
├── routing.py                    # セット・入力の適用、遅延補正、復元
├── dsp_engine.py                 # EQ 計算、PipeWire 設定の生成
├── db.py  config.py  i18n.py  presets.py  updater.py  tray.py  single_instance.py
├── main.py                       # 起動・メインウィンドウ
└── requirements.txt  pyproject.toml
```

## ライセンス

未設定です。公開前に LICENSE を追加してください。
