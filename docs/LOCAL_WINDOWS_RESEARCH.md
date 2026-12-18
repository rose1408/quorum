# Local research on Windows (your data never leaves your computer)

Use this for broker history you export yourself, such as Exness files. The tool is part of Quorum (`quorum/local_research.py`). It makes no network connection, sends no telemetry, uses no AI service, places no orders and writes only to the folder you name. Do not copy the data into Git, a chat, or a cloud folder.

## What you need
- A Windows 10 or 11 computer with about 2 GB free disk space.
- Python 3.12 (free, python.org). Nothing else: Quorum's local engine uses only Python's standard library, so there is nothing to download after installation and it works with the internet unplugged.
- Your own MT5 export (File > Export, or Tools > History Center > Export) and, for Pine tests, your own `.pine` file.

## Folder layout (suggested)
```
C:\quorum                  the unzipped project (program)
D:\data\                  your exports and profile files (private; not inside C:\quorum)
D:\research\xau\          reports and holdout_ledger.sqlite for one market
```
Keep one output folder per market and timeframe, so each has its own holdout memory next to its reports.

## One-time setup (about 10 minutes)
1. Install Python 3.12 from python.org. Tick **Add python.exe to PATH** on the first screen.
2. Download this project as a ZIP from GitHub (green Code button, Download ZIP) and unzip it to `C:\quorum`. Git is not needed.
3. Open **PowerShell** and run:
```powershell
cd C:\quorum
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m unittest tests.test_local_research
```
You should see `OK`. These tests use made-up data only.

### Self test with made-up data (no internet needed)
```powershell
.\.venv\Scripts\python.exe -m quorum.local_research smoke --out D:\research\smoke
```
This writes a made-up file, qualifies it, runs a discovery round and a Pine evaluation, and **blocks all network access inside the program** while doing so. If it finishes and prints `Network blocked: True`, the engine works offline. You can also unplug the network or turn off Wi-Fi before running it. The report is `D:\research\smoke\report_smoke.md`.

## Each time you have a new file
1. Keep your MT5 export where it is, for example `D:\data\XAUUSDm_M15.csv`.
2. Copy `docs\local-profiles\exness_xauusdm_standard.example.json` to `D:\data\xau_profile.json` and edit it: the spread in points you observed, and the closed windows if you know them. `server_utc_offset_seconds` is 0 for Exness MT5 servers (verified for XAUUSDm).
3. Check the file first (no research is run):
```powershell
.\.venv\Scripts\python.exe -m quorum.local_research check --csv D:\data\XAUUSDm_M15.csv --profile D:\data\xau_profile.json --out D:\research\xau
```
4. Read `D:\research\xau\report_check.md`. A gap that is not inside a closed window you declared is shown as **unexplained**; Quorum never fills it. Data qualifies only with at least 1,000 bars after the last unexplained gap.
5. Search for rules (one round, with the same safeguards as the cloud system):
```powershell
.\.venv\Scripts\python.exe -m quorum.local_research discover --csv D:\data\XAUUSDm_M15.csv --profile D:\data\xau_profile.json --out D:\research\xau
```
The holdout memory file is `holdout_ledger.sqlite` in the output folder. Keep it. Deleting it would let the same untouched section be looked at again, which defeats the safeguard.
6. Test your own Pine strategy (training section only, three cost levels):
```powershell
.\.venv\Scripts\python.exe -m quorum.local_research evaluate --csv D:\data\XAUUSDm_M15.csv --profile D:\data\xau_profile.json --pine D:\data\fusion.pine --qty-step 0.01 --out D:\research\xau
```
The report lists `zero_qty_exit_bars`; if it is above 0, partial exits rounded to zero at that quantity step and the result is not meaningful.

7. Run the full bounded Pine round (input optimisation on the training section, bounded logic changes, neighbour robustness, one holdout look per strategy lineage, random-entry control, double-cost stress):
```powershell
.\.venv\Scripts\python.exe -m quorum.local_research research-pine --csv D:\data\XAUUSDm_M15.csv --profile D:\data\xau_profile.json --pine D:\data\fusion.pine --qty-step 0.01 --out D:\research\xau
```

## Holdout memory
`holdout_ledger.sqlite` remembers every holdout that was looked at. The memory does not depend on the file name, the profile label or how many times you import the same file: the key is the symbol and timeframe, and the bars themselves are fingerprinted, so giving the same bars another symbol label is refused. Back this file up with your data; do not delete it. A new look needs at least 200 new bars after the spent one.

## Offline operation
The tool imports no network module (a test checks this), and the commands above only read your files and write the report folder. Keep your own firewall rules if you want extra assurance. Windows itself may still send its own telemetry; that is outside Quorum.

## What the numbers mean
Results are research only and are not evidence of profit. A strategy is eligible only after the holdout look passes; one round does not make it so. Spreads and swap rates you enter are dated observations. The two stress levels multiply the cost by 2 and 3.

## Not included on purpose
No second dashboard exists; reports are plain files. Files from Deriv are not to be processed until Deriv confirms permission.
