# Waypoint Browser Agent

Waypoint turns a research goal and a starting URL into a browser run. The dashboard streams page visits and navigation failures as they happen, then shows the answer alongside excerpts from the pages used to verify it.

The built-in supplier sourcing demo looks for a vendor with a minimum order of at most 50 units and a lead time under 10 business days. The first specification link returns HTTP 503. Waypoint keeps the links it already found, opens the alternate ordering guide, and verifies that Cedar Works offers a 40-unit minimum and an eight-business-day lead time. The demo uses synthetic pages and scripted decisions so every run is reproducible.

## Run locally

Prerequisites are Python 3.11 or newer and Chromium installed through Playwright.

```sh
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in PowerShell. On Windows, use `py -3.11` in place of `python` when creating the environment if needed.

```sh
python -m pip install -e .
python -m playwright install chromium
waypoint
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) and select **Run supplier demo**. Use `waypoint --port 8766` if the default port is busy. Set `WAYPOINT_CHROMIUM_PATH` to the absolute path of a compatible system Chromium if you use an existing binary.

For live research, set `OPENAI_API_KEY` in the terminal before running `waypoint`. In PowerShell use `$env:OPENAI_API_KEY = "your-key"`. On macOS or Linux use `export OPENAI_API_KEY="your-key"`. Enter your goal and an HTTPS starting page in the dashboard. You can set `WAYPOINT_MODEL` to override the default `gpt-4.1-mini` with a model that supports structured outputs.

Try the goal **“Identify the purpose of this website and cite the page text that supports your answer”** from `https://example.com/`.

## How it works

```mermaid
flowchart TD
    O["Read page in Chromium"]
    P["Plan from page text and links"]
    V["Verify answer and exact excerpts"]
    R["Return answer with sources"]
    B["Report an incomplete run"]
    O --> P
    P -->|Open another link| O
    P -->|Propose answer| V
    V -->|Evidence accepted| R
    V -->|More evidence needed| P
    P -->|Blocked or page limit| B
    V -->|Verification cannot continue| B
```

- **Observation.** HTTPX fetches bounded HTML. An isolated Chromium context renders the HTML and reads the visible text and anchors. Requests stay on the exact starting hostname, including redirects.
- **Planning and recovery.** LangGraph passes observations and failures to the planner. The planner picks from links the browser has seen. The graph retains alternate links from previously read pages and skips URLs it has already attempted.
- **Verification.** A separate model call checks whether the proposed answer satisfies the goal. The graph matches each quoted excerpt to captured page text before displaying success. If a verdict rejects the answer and the run has remaining pages, the planner can look for more evidence.
- **Run limits.** The dashboard allows 1–16 page visits and the run has a three-minute deadline. Live mode sends the goal and extracted page text to the model API.

The local prototype covers public HTML research such as supplier directories, documentation and public product pages. It uses unauthenticated GET requests and disables page JavaScript. It has no form entry, account access, or transactions. Sites that render their content entirely in JavaScript or split pages across hostnames may require a different starting URL or further integration. The localhost server is intended for single-user use.

## Tests

With dependencies and Chromium installed, run:

```sh
python -m unittest discover -s tests -v
```
