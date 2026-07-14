# Code Review Agent

AI-powered automated code review for GitHub Pull Requests.

## Features
- Fetches PR diffs from any public GitHub repository
- Runs **pylint** and **bandit** static analysis
- Uses **Groq** (free, fast LLM) for deep AI code review
- Beautiful web UI + REST API

## Quick Start (local)

```bash
pip install -r requirements.txt

export GITHUB_TOKEN=your_github_token
export GROQ_API_KEY=your_groq_api_key   # free at https://console.groq.com

# CLI
python main.py psf/requests 6700

# Web UI + API
python run.py
# → open http://localhost:8000
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `GITHUB_TOKEN` | ✅ | GitHub personal access token |
| `GROQ_API_KEY` | ✅ | Groq API key (free at console.groq.com) |
| `GROQ_MODEL` | Optional | Groq model (default: `llama3-70b-8192`) |

## Tech Stack
- **FastAPI** — REST API + serves the web UI
- **PyGithub** — fetches PR diffs
- **pylint + bandit** — static analysis
- **Groq** — free LLM API (llama3-70b)
