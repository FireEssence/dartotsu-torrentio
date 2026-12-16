# Nyaa Manga (Real-Debrid) — companion v0.2.0

An independent Mangayomi-compatible manga source for Dartotsu 1.2.2. Use only releases you have the right to access and download. This does not change any Torrentio source or settings.

## Install on Android

1. Add the following **Manga → Mangayomi** repository URL (not the anime repository) in Dartotsu:

   `https://raw.githubusercontent.com/FireEssence/dartotsu-torrentio/refs/heads/main/nyaa_manga_index.json`

2. Refresh extensions and install **Nyaa Manga (Real-Debrid)**.
3. Install Python in Termux on the same phone (Termux from its official distribution or F-Droid). In Termux, run:

   ```sh
   pkg update
   pkg install python curl
   curl -fL https://raw.githubusercontent.com/FireEssence/dartotsu-torrentio/refs/heads/main/nyaa_bridge/bridge.py -o nyaa_bridge.py
   python nyaa_bridge.py
   ```

   Do not run an unknown script without reviewing its source. These commands download the Python source and then launch it. No extra Python packages are needed. The companion asks for your private Real-Debrid API token; obtain it yourself from https://real-debrid.com/apitoken. The token is not displayed, saved to disk, included in page URLs or sent to the extension.
4. Keep Termux running in the background. If Android stops the companion, reopen Termux and run `python nyaa_bridge.py` again. It prints the local address and a random private access key. In Dartotsu, open the extension's native settings:
   - **Companion address** — normally `http://127.0.0.1:8765`.
   - **Companion access key** — paste the key printed by the companion. It changes on each restart unless you use the environment variable described below.
   - **Search order** — `seeds` or `latest`.
   - **Kitsu title fallback** — `yes` or `no`.
5. Search for an authorized manga title. Select a release, then choose an individual chapter where available. Opening the entry starts a Real-Debrid transfer for those files. If it is still preparing, wait and reopen the same entry. Do not repeatedly switch to another release while a transfer is active.

On PC, download `bridge.py`, run it with Python 3.10+ in a terminal, and enter the same local address and key in Dartotsu. No external hosting is required or supported in this release. The local network is not opened to other devices.

## Supported behavior

- English-translated literature RSS (category `3_1`), seed/latest ordering, and Kitsu exact-title alias fallback when the direct search has no results. The browse list is release-oriented, not a unified manga catalog. RSS provides one bounded results set, and covers may be absent.
- Chapter-first browsing: independently packaged chapters get canonical `Chapter N` names (including explicitly labeled decimal chapters). An archive with an explicit integer chapter range such as `ch01-10` initially exposes ten individual entries without downloading it. The first time a chapter is opened, the companion reads archive paths to verify their chapter boundaries, then serves only that chapter’s pages. Chapters in the same archive reuse the same preparation job and extracted pages during the companion session.
- For volume-only archives without an explicit range, the initial list has a full volume entry. Opening it prepares the archive; refresh the chapter list afterward to see identifiable internal chapters. Explicit chapter-labeled folders or nested archives are supported. Numbered folders are accepted only if they unambiguously cover every chapter in an explicitly declared range with multiple pages each. Flat or ambiguous archives cannot be split reliably. If a chapter has no verified pages, refresh details to access the full archive instead. No equal-page-count guessing. Indexes live in the companion process and are lost on restart.
- Direct Real-Debrid API magnet submission, exact selected-file matching, status polling, and link unrestriction. The user explicitly starts a transfer by opening a reading entry. Real-Debrid may return a wrapping ZIP; nested CBZ or ZIP files and loose images are supported.
- Natural page sorting, authenticated localhost image serving and temporary private extracted pages. No general filesystem extraction of archive member paths, no arbitrary download URLs, no deletion of unrelated Real-Debrid torrents.
- In-memory pending jobs are reused during one companion run. Extracted page sessions expire after two hours (or when the cache contains more than four sessions). Downloads are capped at 384 MiB per reading entry, 32 MiB per page, and 1,200 pages. Larger volumes should be accessed as smaller releases. The helper can prepare up to two entries at the same time.
- RAR/CBR, PDF, EPUB, encrypted ZIPs, ZIP64-scale releases, and non-image formats are not supported in this beta. If RD rejects, cannot access, or does not provide a readable file, the source cannot display it.

## Private configuration

`RD_TOKEN` can be supplied by the process environment instead of using the hidden prompt. `NYAA_COMPANION_KEY` can be set to a locally generated 24–128 character URL-safe secret if you want the same extension key after restarting. Do not publish either secret in GitHub, logs or messages. The helper only binds to `127.0.0.1`, rejects browser-origin requests and validates the access key. On stop, temporary files are removed; Real-Debrid transfers remain in the account and can be managed directly there. Restarting the helper forgets job IDs, and opening the same chapter can add another transfer.

## Verification and limitations

The extension/index format follows the working Mangayomi JavaScript source in this repository. Current Dartotsu reader source accepts URL/header page entries. Its JavaScript extension HTTP bridge exposes text responses and no general archive or file-writing API; the companion is required for binary downloads, extraction and image serving.

Offline synthetic tests (no copyright-protected manga or live API credentials):

```sh
python3 -m unittest discover -s tests -v
node tests/test_nyaa_extension.js
```

The test suite exercises RSS, torrent file grouping, exact file selection, nested CBZ/ZIP extraction, archive traversal rejection, authenticated image requests, and simulated Real-Debrid workflow. These are local tests, not a live Real-Debrid or Dartotsu/Android installation test. Please test on your own device and account before relying on it. Android may require the companion to stay in the foreground or allow it to run in the background. If Dartotsu cannot contact localhost, report the exact reader/extension error so the integration can be adjusted.
