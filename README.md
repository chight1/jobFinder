# jobFinder

A job-search pipeline that collects postings every night, removes the ones a candidate can't take using code
rules and a local language model, scores the rest against a candidate profile, and serves a ranked list as a
local web app.

It is tuned for software roles. `profile.toml` sets the candidate's skills, experience, pay floor and the
cities they can commute to; the domain itself (what counts as a software job, the technology stack, the job
sites) and the candidate's location (Japan) are built into the code.

## How it works

1. **Collect** (nightly): new postings from job boards, recruiter sites and the public APIs of company hiring
   systems. All fetching goes through one module that enforces per-site rate limits, retries and backoff.
2. **Dedupe:** the same job seen on several sites becomes one job with several sightings.
3. **Code rules:** clear mismatches, such as a location outside the candidate's reach, are removed before the
   model reads anything.
4. **Extract:** a local model (gpt-oss:20b in Ollama) reads each remaining posting once and records facts:
   who can apply from where, Japanese requirement, employment type, stack, seniority and pay.
5. **Fact rules:** removes what the facts rule out. Every removal keeps its rule and the quote it was based on,
   and can be undone.
6. **Score:** a fixed formula over pay, location, stack, seniority and working hours sorts every list.
7. **List page:** filters, ratings and statuses for every kept job, and an application packet (resume version,
   cover letter, screening answers, skill gaps) for each job marked to apply.

New company boards are found in the Common Crawl and Wayback Machine URL indexes and checked once before the
nightly run fetches them. Each night 36 sources are collected through six collector types (HTML pages, RSS
feeds, a headless browser, JSON APIs, Hacker News and Lever): 27 job boards, 6 recruiter sites, 2 company career
sites, and Lever's public API, which covers over 1,600 live company boards found so far. Collectors for
Greenhouse, Ashby, Workday, Workable and SmartRecruiters are also built and off by default in `sources.csv`.

The full design is in [jobfinder-pipeline.md](jobfinder-pipeline.md).

## Stack

- **Pipeline:** Python 3.12+, SQLite in WAL mode, httpx, selectolax, feedparser, Playwright (Chromium),
  datasketch (MinHash), Pydantic
- **Model:** any server with the OpenAI-style chat API; Ollama with gpt-oss:20b by default
- **Web:** FastAPI and uvicorn; Vue 3, TypeScript, Vite, Vue Router, openapi-fetch, with the TypeScript types
  generated from the API's OpenAPI schema
- **Quality:** pytest, Vitest, ruff; PR Verify on GitHub Actions

## Setup

Requirements: Python 3.12 or newer, Node 22.12 or newer on an even-numbered release (22, 24, 26), and
[Ollama](https://ollama.com). It runs daily on Windows; on Linux only the test suite has run so far, in CI. The
code has POSIX branches where it touches the OS, and the two Task Scheduler tasks are the only Windows-specific
setup.

```powershell
git clone https://github.com/chight1/jobFinder.git
cd jobFinder
python -m venv .venv
.venv\Scripts\pip install -e ".[dev,browser]"
.venv\Scripts\playwright install chromium

npm ci --prefix web
npm run build --prefix web

ollama pull gpt-oss:20b
ollama create gpt-oss-jobfinder -f models/gpt-oss-jobfinder.Modelfile  # the same model with an 8k context
```

Create `profile.toml` next to `config.toml`. It holds the candidate's facts and is gitignored:

```toml
years_experience = 4
pay_floor_usd = 65000
commutable_cities = ["Nagoya"]  # as GeoNames spells them

[skills]  # 3: strong, 2: working, 1: could pick it up
haskell = 3
elixir = 2
cobol = 1

[packets]
forbidden_names = []  # names that must never appear in an application packet
```

Then create the folders and the database, load `sources.csv` and download the GeoNames place lists:

```powershell
.venv\Scripts\jobfinder init
```

Settings, the schedule and the scoring weights are in `config.toml`.

## Running

| Command                   | What it does                                                                   |
| ------------------------- | ------------------------------------------------------------------------------ |
| `jobfinder serve`         | the web app at http://localhost:8765                                           |
| `jobfinder nightly`       | fetch every due source until 05:00, then score and back up                     |
| `jobfinder process`       | the model worker: works the queue, then checks for more every minute           |
| `jobfinder discover`      | find new company boards in Common Crawl, the Wayback Machine and company lists |
| `jobfinder collect`       | run the collectors now                                                         |
| `jobfinder rescore`       | re-apply the rules and the formula, with no model calls                        |
| `jobfinder packet JOB_ID` | draft one application packet now                                               |

`jobfinder --help` lists the rest.

Four Task Scheduler tasks keep it running:

- **jobfinder nightly**, daily at 01:00, runs `jobfinder nightly`. It wakes the computer, and a missed run starts
  as soon as it can.
- **jobfinder worker**, at logon, runs `jobfinder process` with no console window (`conhost --headless`), with no
  time limit, and is restarted a minute after it stops.
- **jobfinder play on lock**, when the computer is locked, presses Play: the worker starts on the queue.
- **jobfinder stop on unlock**, at unlock and at logon, stops the worker at once and unloads the model
  (`ollama stop`), so the model only runs while nobody is at the computer.

The last two call the web app, so `jobfinder serve` has to be running.

<details>
<summary>Register the tasks (PowerShell, from the repo folder)</summary>

```powershell
$repo = (Get-Location).Path
$jobfinder = "$repo\.venv\Scripts\jobfinder.exe"

Register-ScheduledTask -TaskName "jobfinder nightly" `
  -Action (New-ScheduledTaskAction -Execute $jobfinder -Argument "nightly" -WorkingDirectory $repo) `
  -Trigger (New-ScheduledTaskTrigger -Daily -At 01:00) `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Hours 8) -MultipleInstances IgnoreNew)

Register-ScheduledTask -TaskName "jobfinder worker" `
  -Action (New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless `"$jobfinder`" process" `
    -WorkingDirectory $repo) `
  -Trigger (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME") `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew)

$app = "http://localhost:8765"
$model = "gpt-oss-jobfinder" # [llm] model in config.toml
$user = "$env:USERDOMAIN\$env:USERNAME"
$sessionChange = Get-CimClass -Namespace ROOT\Microsoft\Windows\TaskScheduler `
  -ClassName MSFT_TaskSessionStateChangeTrigger
$onLock = New-CimInstance -CimClass $sessionChange -Property @{ StateChange = 7; UserId = $user } -ClientOnly
$onUnlock = New-CimInstance -CimClass $sessionChange -Property @{ StateChange = 8; UserId = $user } -ClientOnly

Register-ScheduledTask -TaskName "jobfinder play on lock" `
  -Action (New-ScheduledTaskAction -Execute "conhost.exe" `
    -Argument "--headless curl.exe -s --max-time 20 -X POST $app/api/model/play") `
  -Trigger $onLock `
  -Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) `
    -MultipleInstances Parallel)

# The retries cover logon, when the web app may still be starting.
Register-ScheduledTask -TaskName "jobfinder stop on unlock" `
  -Action @(
    (New-ScheduledTaskAction -Execute "conhost.exe" `
      -Argument "--headless curl.exe -s --max-time 20 --retry 6 --retry-delay 5 --retry-connrefused -X POST $app/api/model/stop"),
    (New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless ollama.exe stop $model")) `
  -Trigger $onUnlock, (New-ScheduledTaskTrigger -AtLogOn -User $user) `
  -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances Parallel)
```

</details>

Keep the 01:00 in step with `[schedule] start` in `config.toml`, which records when the nightly run begins.

The Health page pauses, stops and restarts the worker.

## Tests

```powershell
.venv\Scripts\pytest
.venv\Scripts\ruff check .
npm test --prefix web
```

Every pull request runs the PR Verify workflow ([.github/workflows/pr-verify.yml](.github/workflows/pr-verify.yml)).
