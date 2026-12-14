# AliyanGPT

A modern, full-stack AI-powered chatbot web application inspired by ChatGPT, built with **FastAPI** (Python) on the backend and **HTML5 / CSS3 / Vanilla JavaScript** on the frontend.

## Features

- **Welcome Screen**: Centered `"Welcome to AliyanGPT"` heading, `"How can I help you?"` subheading, and an `"Ask anything..."` composer with a Send button and icon.
- **Multi-Turn AI Chat**: Real-time SSE streaming (`POST /api/chat/stream`) with full conversation context sent to the AI model API and a smooth typing animation.
- **Loading & Error Handling**: Animated thinking indicator while waiting for the AI, client & server empty-message validation, and inline API error cards with Retry support.
- **Dark Theme & Responsive UI**: Sleek dark interface with centered chat column, collapsible desktop sidebar, and slide-over mobile/tablet navigation drawer.
- **Conversation History**: Persistent SQLite conversation storage with **New Chat**, **Clear Chat**, and per-conversation deletion.
- **Extra Features**: Formatted Markdown & fenced code blocks with one-click copy, **Copy Answer** button on every AI response, and message timestamps.
- **Secure Backend API Keys**: All AI provider keys stay strictly on the server in `.env` and are never exposed to frontend JavaScript.

## Project Structure

```text
AliyanGPT/
├── backend/
│   ├── __init__.py
│   ├── ai_client.py      # Async httpx client for Gemini, OpenAI, Groq, OpenRouter, Ollama
│   ├── config.py         # Environment config & provider resolution
│   ├── database.py       # SQLite conversation & message persistence
│   └── main.py           # FastAPI endpoints & static frontend serving
├── frontend/
│   ├── index.html        # Semantic application layout
│   ├── styles.css        # Modern dark theme & responsive styles
│   └── app.js            # Chat state, SSE streaming, smooth typing, Markdown renderer
├── tests/
│   ├── __init__.py
│   └── test_api.py       # Pytest API & persistence tests
├── .env.example          # Environment variable template
├── requirements.txt      # Python dependencies
└── README.md
```

## How to Run Locally

### 1. Create & Activate a Virtual Environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

*(On macOS/Linux: `source .venv/bin/activate`)*

### 2. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Configure Your AI API Key

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Open `.env` and add **one** of the supported provider keys (for example, Google Gemini or OpenAI):

```env
GEMINI_API_KEY=your_actual_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
```

Supported providers in `.env`:
- **Google Gemini**: `GEMINI_API_KEY` (default model: `gemini-3.5-flash-lite`)
- **OpenAI**: `OPENAI_API_KEY` (default model: `gpt-4o-mini`)
- **Groq**: `GROQ_API_KEY` (default model: `llama-3.3-70b-versatile`)
- **OpenRouter**: `OPENROUTER_API_KEY` (default model: `openai/gpt-4o-mini`)
- **Local Ollama**: `AI_PROVIDER=ollama` (no API key needed; requires Ollama running locally)
- **Custom OpenAI-compatible**: `AI_PROVIDER=custom`, `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`

### 4. Start the Server

```powershell
uvicorn backend.main:app --reload
```

Then open your browser and visit:

```text
http://127.0.0.1:8000
```

## Running Tests

```powershell
pytest -v
```
