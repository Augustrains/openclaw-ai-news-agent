# `news-agent-plugin`

OpenClaw plugin for fetching RSS news through a local Python script.

## What this plugin does

- Registers a CLI command: `localnews [query]`
- Registers an agent tool: `get_latest_news`
- Calls `news_agent.py`, which delegates to `news_fetcher.py`

## Requirements

- Node.js environment for the plugin runtime
- Python 3.10+ recommended
- Python packages from the repository root:

From the repository root:

```bash
pip install -r requirements.txt
```

- Plugin package dependency install:

```bash
cd plugins/news-agent-plugin
npm install
```

## Configuration

The plugin works with sensible defaults:

- `pythonBin` defaults to `python3`
- `scriptPath` defaults to the plugin-local `news_agent.py`

Example OpenClaw plugin config:

```json
{
  "plugins": {
    "entries": {
      "local-news-tool": {
        "config": {
          "pythonBin": "python3",
          "scriptPath": "./plugins/news-agent-plugin/news_agent.py"
        }
      }
    }
  }
}
```

If `scriptPath` is omitted, the bundled script in this plugin directory is used automatically.

## Notes for GitHub

- Do not commit `node_modules/`
- Do not commit `__pycache__/` or `*.pyc`
- Commit `package-lock.json` if you want reproducible npm installs
