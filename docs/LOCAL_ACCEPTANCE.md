# Local acceptance on Windows (research-only)

Do not switch to main, merge or deploy yet. In a new independent folder:
```powershell
git clone --branch quorum-research-foundation https://github.com/rose1408/quorum.git C:\quorum
Set-Location C:\quorum
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[deriv,mt5]"
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m quorum.evals
Copy-Item quorum.public.example.json quorum.local.json
.\.venv\Scripts\python.exe -m quorum.scheduler quorum.local.json --once
```
If the folder or local manifest exists, inspect it rather than overwrite.
The example covers two public feeds only, with **hypothetical** costs. Extend
the manifest for all desired instruments using confirmed provider mappings.
For Windows demo MT5, configure provider/source deriv_mt5 or exness_mt5,
provider_symbol, absolute terminal_path, expected_company and expected_server,
timeframe_s, count, explicit source-specific CSV path, and costs. Keep all
settings local. Open the intended demo terminal first. No account credentials
are required by Quorum. MT5 and Twelve Data credentials must never enter Git.
Broker cost verification must use actual venue fee schedules and observed
spread/slippage/financing. Terminal-calculated tick loss is not fee verification.

Start continuous research:
```powershell
.\.venv\Scripts\python.exe -m quorum.scheduler quorum.local.json
```
In a second terminal:
```powershell
.\.venv\Scripts\python.exe -m quorum.dashboard
```
Open http://127.0.0.1:8766. Stop with Ctrl+C. Do not expose the port.
To check local evidence:
```powershell
.\.venv\Scripts\python.exe -m quorum.readiness quorum.local.json
```
Exit 2 is intentional while release gates remain open. A 10,000-bar screening
threshold is not adequate proof for every market/strategy; inspect calendar
coverage, sample size, quality and actual costs. A prospective candidate must
exist before its evaluation bars occur; importing old data cannot close this gate.
No production claim is made until the independent acceptance review.

All evidence pages except Dashboard have a local read-only search filter over
bounded recent results. Portfolio Intelligence includes aligned return
correlations only when sufficient matching closed bars exist; it is not an
aggregate account. No remote dashboard access is authorized.
