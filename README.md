# kodosumi-launch-flows

CLI tool to batch-launch all [Kodosumi](https://kodosumi.io) flows simultaneously with predefined test inputs.

## Requirements

- Python 3.11+
- [httpx](https://www.python-httpx.org/)

```bash
pip install httpx
```

## Usage

```bash
python launch_flows.py --password <password>
```

This authenticates with the Kodosumi server, discovers all registered flows, and launches them concurrently with default test inputs.

### Options

| Flag | Description | Default |
|------|-------------|---------|
| `--server URL` | Kodosumi API server URL | `http://localhost:3370` |
| `--username NAME` | Login username | `admin` |
| `--password PASS` | Login password | *(required)* |
| `--image PATH` | Path to a test image for flows that require file uploads | *(none — file-upload flows are skipped)* |
| `--only FLOW [...]` | Launch only flows matching these names or routes (substring match) | *(all)* |
| `--exclude FLOW [...]` | Skip flows matching these names or routes (substring match) | *(none)* |
| `--json` | Output results as JSON | off |
| `--timeout SECS` | HTTP request timeout in seconds | `120` |
| `--list` | List discovered flows and exit | off |

### Examples

**Launch all text-only flows:**

```bash
python launch_flows.py --server http://my-server:3370 --password mypass
```

**Launch all flows including file-upload flows:**

```bash
python launch_flows.py --password mypass --image /path/to/test.png
```

The same image is reused for all flows that require a file upload (mockup, ad-anim, mass-video).

**List available flows:**

```bash
python launch_flows.py --password mypass --list
```

```
  AI Movie Production Agent                /movie-production-agent
  AttentionInsight Analysis Agent           /External-Attention-Insights-Agent
  Mass Video Generator                      /mass-video  [needs --image]
  Meme Creator Agent                        /meme-creator
  ...
```

**Launch a single flow:**

```bash
python launch_flows.py --password mypass --only meme
```

**Exclude specific flows:**

```bash
python launch_flows.py --password mypass --exclude movie media
```

**JSON output (for scripting):**

```bash
python launch_flows.py --password mypass --json
```

```json
{
  "launched": 7,
  "failed": 0,
  "skipped": 3,
  "results": [
    {"flow": "Meme Creator Agent", "status": "ok", "fid": "698746fc..."}
  ],
  "skipped_flows": [
    {"flow": "Mass Video Generator", "reason": "Requires --image"}
  ],
  "unknown_flows": []
}
```

## How it works

1. Authenticates with the Kodosumi server via `POST /api/login`
2. Discovers all registered flows via `GET /flow/`
3. Matches each flow to its predefined test inputs by route
4. For file-upload flows (when `--image` is provided), uploads the image using the chunked upload protocol (`/files/init_batch` → `/files/init` → `/files/chunk`)
5. Launches all matched flows concurrently via the Kodosumi proxy
6. Reports results with flow IDs

## Default test inputs

| Flow | Route | Inputs |
|------|-------|--------|
| Meme Creator | `/meme-creator` | `text` |
| Midesk Agent | `/midesk-agent` | `question` |
| Mass Image Generator | `/mass-image-generator` | `prompt` |
| LLMs.txt Generator | `/llm-txt-generator` | `urls`, `max_urls`, `show_full_text` |
| Attention Insights | `/External-Attention-Insights-Agent` | `input_url`, `study_type`, `content_type` |
| Media Trend Agent | `/media-trend-agent` | `keywords`, `sources`, `analysis_days` |
| AI Movie Production | `/movie-production-agent` | `movie_idea`, `genre`, `target_audience`, `estimated_runtime` |
| Mockup (HITL) | `/mockup` | `screenshot` (image) |
| Ad Visual Animator | `/ad-anim` | `images` (2 copies of image) |
| Mass Video Generator | `/mass-video` | `image` (image) + `prompt` |

To change the default inputs, edit the `TEST_INPUTS` dict in `launch_flows.py`.
