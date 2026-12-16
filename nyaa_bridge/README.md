# Nyaa Manga (Real-Debrid) — v0.3.0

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

## Windows PC companion (phone on the same private Wi-Fi)

1. Update the installed manga source in Dartotsu to **0.3.0** using the same repository URL above. It adds private-network addresses and combined chapters.
2. Install Python 3.10+ on Windows from https://www.python.org/downloads/windows/ if needed. Open PowerShell and check `py -3 --version` (use `python --version` if you installed Python without the launcher).
3. Download the companion into your own folder:

   ```powershell
   New-Item -ItemType Directory -Force "$HOME\NyaaManga" | Out-Null
   Set-Location "$HOME\NyaaManga"
   Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/FireEssence/dartotsu-torrentio/main/nyaa_bridge/bridge.py' -OutFile nyaa_bridge.py
   ipconfig
   ```

4. Find the IPv4 address of the PC’s **active Wi-Fi or Ethernet adapter** connected to your trusted home network (e.g. `192.168.1.50`). Launch the companion with that address, substituting your own:

   ```powershell
   py -3 nyaa_bridge.py --listen 192.168.1.50
   ```

5. Enter the private Real-Debrid token on Windows. If Windows Firewall asks to allow Python, allow it only on your trusted Private network, not Public networks. Do not disable your firewall, bind to 0.0.0.0, configure router port forwarding or expose the service to the internet. The companion rejects public IP addresses and binds only to the specific address supplied. Local-network HTTP is not encrypted; use only your trusted home Wi-Fi. A private encrypted VPN is preferable on other networks. The RD token stays on the PC.
6. Connect Android to the same network, stop the old Termux companion, and change the source's **Companion address** to the exact `http://...:8765` address shown in PowerShell. Copy the new **Companion access key** from Windows (do not share it). Keep the PC awake and the PowerShell process running while reading.
7. Use the new **(Combined releases)** search result to merge individually listed chapter numbers. First-time indexing can take a while; retry the same result if it is pending. Individual releases are still available.

If you use Dartotsu on the PC itself, no LAN mode is needed: `py -3 nyaa_bridge.py` binds to loopback and works with the default address. If the phone cannot connect, verify the PC's current IP, same trusted network, companion process and Private network firewall settings. A guest network or VPN may isolate devices. No third-party hosting is needed.

## Supported behavior

- English-translated literature RSS (category `3_1`), seed/latest ordering and Kitsu exact-title aliases. When searching a title, **Combined releases** looks at both seed and newest feeds and up to three title aliases, then checks metadata for up to 36 confidently same-title releases, prioritizing broad chapter ranges and recent releases. It combines unique known chapter labels, prefers separately packaged chapters over unverified packs, and leaves unknown gaps/volume-only releases out rather than fabricating coverage. This is a bounded index, not a guaranteed complete catalog. A title with only volume labels can still be accessed through individual release entries; exact release matching may skip unusual naming. No Real-Debrid transfer occurs during indexing.
- Chapter-first browsing: independently packaged chapters get canonical `Chapter N` names (including explicitly labeled decimal chapters). An archive with an explicit integer chapter range such as `ch01-10` initially exposes ten individual entries without downloading it. The first time a chapter is opened, the companion reads archive paths to verify their chapter boundaries, then serves only that chapter’s pages. Chapters in the same archive reuse the same preparation job and extracted pages during the companion session.
- For volume-only archives without an explicit range, the initial list has a full volume entry. Opening it prepares the archive; refresh the chapter list afterward to see identifiable internal chapters. Explicit chapter-labeled folders or nested archives are supported. Numbered folders are accepted only if they unambiguously cover every chapter in an explicitly declared range with multiple pages each. Flat or ambiguous archives cannot be split reliably. If a chapter has no verified pages, refresh details to access the full archive instead. No equal-page-count guessing. Indexes live in the companion process and are lost on restart.
- Direct Real-Debrid API magnet submission, exact selected-file matching, status polling, and link unrestriction. The user explicitly starts a transfer by opening a reading entry. Real-Debrid may return a wrapping ZIP; nested CBZ or ZIP files and loose images are supported.
- Natural page sorting, authenticated localhost image serving and temporary private extracted pages. No general filesystem extraction of archive member paths, no arbitrary download URLs, no deletion of unrelated Real-Debrid torrents.
- In-memory pending jobs are reused during one companion run. Extracted page sessions expire after two hours (or when the cache contains more than four sessions). Downloads are capped at 384 MiB per reading entry, 32 MiB per page, and 1,200 pages. Larger volumes should be accessed as smaller releases. The helper can prepare up to two entries at the same time.
- RAR/CBR, PDF, EPUB, encrypted ZIPs, ZIP64-scale releases, and non-image formats are not supported in this beta. If RD rejects, cannot access, or does not provide a readable file, the source cannot display it.

## Private configuration

`RD_TOKEN` can be supplied by the process environment instead of using the hidden prompt. `NYAA_COMPANION_KEY` can be set to a locally generated 24–128 character URL-safe secret if you want the same extension key after restarting. Do not publish either secret in GitHub, logs or messages. The helper binds to loopback by default, or to a specific private IPv4 address when explicitly configured with `--listen`. It rejects browser-origin requests and validates the access key. On stop, temporary files are removed; Real-Debrid transfers remain in the account and can be managed directly there. Restarting the helper forgets job IDs, and opening the same chapter can add another transfer.

## Verification and limitations

The extension/index format follows the working Mangayomi JavaScript source in this repository. Current Dartotsu reader source accepts URL/header page entries. Its JavaScript extension HTTP bridge exposes text responses and no general archive or file-writing API; the companion is required for binary downloads, extraction and image serving.

Offline synthetic tests (no copyright-protected manga or live API credentials):

```sh
python3 -m unittest discover -s tests -v
node tests/test_nyaa_extension.js
```

The test suite exercises RSS, torrent file grouping, exact file selection, nested CBZ/ZIP extraction, archive traversal rejection, authenticated image requests, and simulated Real-Debrid workflow. These are local tests, not a live Real-Debrid or Dartotsu/Android installation test. Please test on your own device and account before relying on it. Android may require the companion to stay in the foreground or allow it to run in the background. If Dartotsu cannot contact localhost, report the exact reader/extension error so the integration can be adjusted.
