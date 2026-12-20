# web/vendor/

Copies of third-party code the video page runs, kept in the repository so the page works offline and a CDN
cannot change what a phone or PC runs.

| File | What | Version | License |
| --- | --- | --- | --- |
| `mediabunny.min.mjs` | [Mediabunny](https://github.com/Vanilagy/mediabunny) — reads and writes MP4 and drives WebCodecs | 1.66.8 | MPL-2.0 (`LICENSE-mediabunny.txt`) |

`mediabunny.min.mjs` is `dist/bundles/mediabunny.min.mjs` of the npm package `mediabunny@1.66.8`, fetched on
2026-12-20 from `https://cdn.jsdelivr.net/npm/mediabunny@1.66.8/dist/bundles/mediabunny.min.mjs` and not edited.

sha256: `e3792bdb58f6ea8de3d74a30b380057661a7621447a54df21090a0b3c8da8d8b`

To update: download the new release's `dist/bundles/mediabunny.min.mjs` and `LICENSE`, check the hash against the
package on npm, replace both files, and put the new version and hash here (`test_site_build.py` checks the hash).
MPL-2.0 is a file-level licence: the file is unmodified and its licence text sits next to it.
