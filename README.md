# ride-coach
走行ログ（GPS/ロガーCSV）をスマホのブラウザで解析し、ChatGPT でコーチングするためのツール。
- analysis/ — gps-ride-report（解析本体）
- web/ — GitHub Pages 公開ページ（PWA）。追走映像（web/replay.html）は、走行ログから走りを 3D で再現する
- vehicles/ — 車種ごとの設定 JSON
- coaching/ — ChatGPT 用の指示文など
- overlay/ — 動画オーバーレイ（旧メモ。実装は web/video.html、使い方は web/README.md）
- docs/ — 仕様メモ
本物の走行ログ・自宅周辺の座標・メールアドレスは入れない。
