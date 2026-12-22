# GeoAgent

A multimodal LLM agent that looks at a street-level scene, infers where on Earth it is, and grounds that answer as a click on an interactive map. It works with OpenAI, Claude, and Gemini behind one interface and is benchmarked offline on [OpenStreetView-5M](https://huggingface.co/datasets/osv5m/osv5m).

Built as a personal research project on visual geolocation and GUI grounding. Use it only in single-player or custom games, not in ranked or competitive play.

## How it works

```text
street scene (1–4 rotated views)
  └─ locate()      clues → country → region → lat/lon        (structured output)

guess map screenshot
  └─ map_target()  grid overlay + 2–4 landmark anchors
                   └─ Web Mercator least-squares fit → target pixel
                      (falls back to the grid cell if the fit is poor)
  └─ zoom in at the target, take a new screenshot, repeat N times → click
```

- **Scene reasoning:** the model fills a fixed schema in order (clues, reasoning, country, then coordinates), so it commits to evidence before an answer.
- **Map grounding:** LLMs are poor at raw pixel coordinates. The map is sent twice, clean and with a labelled 8×6 grid. The model also names visible cities with known coordinates, and the program fits the map's Mercator scale and offset from those anchors to compute the target pixel. The fit residual is logged; with fewer than two usable anchors, it uses the model's grid answer.
- **Iterative zoom:** each zoom step re-identifies the target on a fresh screenshot. If a zoom loses the target, it scrolls back out once and places on that view.
- **Always guesses:** model confidence is logged but never blocks a guess. The run stops only when a click is impossible: the target is off-map, on a map control, or the mouse was moved by hand.

## Results

All runs use `gpt-6.1-sol` with low reasoning effort.

| Setting | n | Median error | Country | ≤25 km | ≤200 km | ≤750 km | ≤2500 km | Score* |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **In game**: Google Street View, 4 views, final map click | 10 | **37 km** | **90%** | 20% | 90% | 100% | 100% | 4801 |
| OSV-5M, uniform random sample | 100 | 526 km | 60% | 15% | 33% | 55% | 75% | 2874 |
| OSV-5M, one image per country | 50 | 779 km | 34% | 12% | 24% | 46% | 68% | 2529 |

\*Approximate world-map score per round, `5000·e^(−d/1492.7)` (max 5000).

- **In game:** single-player world-map rounds played with `desktop-run --submit`; distances read from the result screen. This is end-to-end, so it includes map placement. The one country miss was a Senegal round placed 93 km away inside The Gambia, which is surrounded by Senegal. Ten rounds is a small sample.
- **OSV-5M:** only the street-scene guess (`locate()`), one 682×512 forward view per image (`scripts/eval_locate.py`, seed 0, about $0.013 per image). The images are crowd-sourced Mapillary photos, so the 360° view and Google Street View camera traits are missing. The uniform sample follows the dataset's distribution, the standard protocol. The per-country sample weights every country equally; 8 of its 50 images are small Caribbean and Pacific islands.

The gap between the rows suggests that much of the in-game accuracy comes from the full panorama and coverage-specific cues, not just general scene understanding. Confidence values are the model's own estimates and are not calibrated.

## Setup

Python 3.11+, Windows for the desktop commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"      # add ,gemini for Gemini
Copy-Item .env.example .env                                # then add your API key
```

| Provider | Key | Model variable (default) |
| --- | --- | --- |
| `openai` (default) | `OPENAI_API_KEY` | `OPENAI_MODEL` (`gpt-4.1`) |
| `anthropic` | `ANTHROPIC_API_KEY` | `ANTHROPIC_MODEL` (`claude-opus-5-5`) |
| `gemini` | `GEMINI_API_KEY` | `GEMINI_MODEL` (`gemini-2.5-pro`) |

Select the provider with `GEOAGENT_PROVIDER` or `--provider`, and override the model with `--model`. Optional settings: `GEOAGENT_MAP_MODEL` uses a faster model for the per-zoom map calls, and `GEOAGENT_SCENE_EFFORT` / `GEOAGENT_MAP_EFFORT` set reasoning effort. See `.env.example` for the full list.

## Usage

Commands run as `.\.venv\Scripts\python.exe -m geoagent <command>`.

| Command | What it does |
| --- | --- |
| `run` | Countdown, capture the screen, guess the location. `--clipboard` uses a Win+Shift+S snip; `--region X Y W H` crops |
| `capture` | Same capture, no API call |
| `analyze a.png [b.png …]` | Guess from saved PNGs (several views of one spot) |
| `desktop-run` | Full loop in your signed-in Chrome: rotate view, guess, expand and zoom the map. Dry-run by default; `--place` clicks the pin, `--submit` also presses Guess |
| `computer-run` | One autonomous OpenAI visual agent chooses scene inspection and map actions, then places a pin. Only `--submit` permits Guess |
| `rotate-test` | Turn the view once and save before/after images to calibrate `drag_px_per_degree` |

Each run writes `runs/<timestamp>/`: screenshots, `location.json`, every raw API response (`*_api.json` with tokens and latency), and `report.json`.

### Desktop layout

`desktop-run` uses fixed screen coordinates measured on a 1917×1198 screen with Chrome maximized. They scale to other screens with the same aspect ratio; otherwise copy `config.example.json` to `config.json` and re-measure `desktop_layout`. Defaults: 4 scene views, 5 zoom steps of 2 wheel notches each. The run aborts if the foreground window title does not contain `GeoGuessr` or if you move the mouse.

### Autonomous computer agent

```powershell
.\.venv\Scripts\python.exe -m geoagent computer-run --delay 5
.\.venv\Scripts\python.exe -m geoagent computer-run --rounds 5
.\.venv\Scripts\python.exe -m geoagent computer-run --rounds 5 --submit
.\.venv\Scripts\python.exe -m geoagent computer-run --model gpt-6.2-sol --max-turns 40
# Explicitly permit submitting the round:
.\.venv\Scripts\python.exe -m geoagent computer-run --submit
```

With `--rounds 2` through `--rounds 5`, start on an unplayed panorama or a World result
screen. The agent advances past any previous result, plays each new round in a fresh
conversation, and stops on the last requested result. It can continue into another free
World game when the previous one ends. With `--submit`, the agent clicks Guess as soon
as it sees its chosen pin and the enabled button. It inspects other panorama directions
and zooms in on street clues before deciding where to place the pin.
Use timed rounds without `--submit`. After a pin,
the runner waits up to four minutes for automatic scoring. Use `--submit` for untimed play.
Keep the game foreground throughout. The top-level report records screen checks, transitions
and observed scores. Each `round_XX/` contains that round's full trace.

Switch to an already-started single-player round during the countdown, then leave the mouse
alone. This mode uses the OpenAI Responses API `computer` tool and `OPENAI_API_KEY`.
Choose a computer-tool-capable model with `computer.model` in config.json; precedence is
`--model`, `GEOAGENT_COMPUTER_MODEL`, config. `--task` customizes the initial round task.
It does not call `locate()` or `map_target()`: the same agent sees the initial screenshot,
chooses ordered action batches and sees the updated screenshot via `previous_response_id`.
It stops when the agent returns no computer calls, a safety check fails, or the configured
turn limit is reached. `agent_stopped` records the agent's conclusion; it is not independent
proof of a correct location or successful pin placement. Inspect the final screenshot.

Screenshots use the scaled `desktop_layout.content_rect`, at original resolution. Pixel
`(0,0)` means its top-left; desktop input adds the rectangle's `(x,y)` offset once. No map
recalibration or fixed zoom sequence is used. The game must remain maximized with the
configured layout and title. Foreground-title and hand-movement checks run between actions
and after API calls. A mouse gesture already in progress finishes before the next check.
Only left-button mouse actions, vertical scrolling, waits and screenshots are accepted;
keyboard actions are rejected. Without `--submit`, presses and drags touching the bottom
Guess band are blocked in code. The band is derived from the configured map bottoms and
Guess position; custom layouts must keep these accurate. Additional `computer.submit_rects`
use **absolute desktop physical pixels**, and must be updated if the screen size changes.

`runs/<timestamp>/report.json` stores each tool action, resolved desktop points, response
chain, relative start time and action/capture/API durations. `initial.png`, `step_*.png`
and `turn_*_api.json` provide ordered screenshots and raw responses for replay/comparison.
Intent is saved before input, including a stopped action and reason if the run aborts.
Recorded traces are for review; replaying them against a changed live game is unsafe.

## Evaluation

```powershell
python scripts/eval_locate.py prepare --n 100                       # free: uniform random sample
python scripts/eval_locate.py run --sample uniform100 --budget 1.50  # paid, capped
python scripts/eval_locate.py report                                # -> eval/osv5m/summary.md
```

`prepare` uses HTTP range requests to fetch only the sampled images from the dataset's multi-GB zip files (about 31 MB for 100 images). `run` is resumable, logs every request, and estimates cost from token usage (`--input-price` / `--output-price` per 1M tokens). Metrics: median error, accuracy within 1/25/200/750/2500 km, country accuracy (via an ISO `country_code` in the schema), and an approximate GeoGuessr score `5000·e^(−d/1492.7)`.

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest -q        # mocked API, no paid calls
.\.venv\Scripts\python.exe -m ruff check .
git config core.hooksPath .githooks            # secret scan on commit and push
```

Browser tests in `test_agent.py` need Chromium: set `PLAYWRIGHT_BROWSERS_PATH=.playwright-browsers` and run `python -m playwright install chromium`. The hooks run `scripts/check_secrets.py`, which rejects private files, API-token patterns, and your local keys in the index and the full history.

| Module | Responsibility |
| --- | --- |
| `vision.py` | Provider clients, prompts, grid overlay, anchor fitting |
| `agent.py` | Desktop zoom/placement loop and the legacy browser flow |
| `screen.py` | Capture, crops, DPI-aware Windows mouse |
| `evaluation.py` | Remote zip reader, sampling, cost and metrics |
| `models.py` | Pydantic schemas and layout validation |
| `cli.py` | Command parsing and output |

Legacy Playwright commands (`browser-run`, `browser-capture`, `login`, `calibrate`, `inspect`, `demo`) are kept but no longer documented.

## Data

Evaluation images: OpenStreetView-5M (Astruc et al., CVPR 2024), CC-BY-SA 4.0, from Mapillary contributors. They are downloaded to `eval/`, which is not committed.
