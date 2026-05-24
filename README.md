# Location Finder Server

FastAPI server for the Location Finder project. It serves both the JSON API and the small HTMX browser UI.

## App Structure

```text
app/
├── controllers/        # API controllers, similar to Laravel controllers
│   └── api.py
├── views/              # Browser UI routes and HTML rendering
│   └── location_finder.py
├── services/           # Business workflow and external API calls
├── schemas/            # Pydantic request/response models
├── core/               # Settings and configuration
├── utils/              # Helper functions
└── main.py             # FastAPI app bootstrap and router registration
```

`views` owns the UI routes:

- `GET /`
- `POST /search`

`controllers` owns the JSON/system routes:

- `GET /api/`
- `GET /api/health`
- `POST /api/commands/interpret`
- `POST /api/places/search`

## Requirements

- Python 3.11+
- Ollama running locally
- Google Maps API key with Places API enabled

## Setup

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Update `.env`:

```bash
GOOGLE_MAPS_API_KEY=your_google_maps_key
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1
ALLOWED_ORIGINS=*
REQUEST_TIMEOUT_SECONDS=20
DEFAULT_SEARCH_RADIUS_METERS=5000
COMMAND_MAX_LENGTH=500
MAX_REQUEST_BODY_BYTES=8192
RATE_LIMIT_REQUESTS=30
RATE_LIMIT_WINDOW_SECONDS=60
RATE_LIMIT_PATHS=/api,/search,/ui/search
API_AUTH_ENABLED=false
API_KEY=
OLLAMA_MAX_CONCURRENCY=2
SEARCH_CACHE_TTL_SECONDS=300
```

Make sure the Ollama model exists:

```bash
ollama pull llama3.1
```

## Run

```bash
python -m uvicorn app.main:app --reload
```

Open:

```text
Location Finder UI: http://127.0.0.1:8000/
API docs: http://127.0.0.1:8000/api/docs
Health check: http://127.0.0.1:8000/api/health
```

## API Examples

Interpret a command with Ollama only:

```http
POST /api/commands/interpret
```

```json
{
  "command": "find coffee shops near Canggu",
  "travel_mode": "driving",
  "max_results": 10
}
```

Search places with Ollama and Google Places:

```http
POST /api/places/search
```

```json
{
  "command": "find coffee shops near Canggu",
  "origin": {
    "lat": -8.65,
    "lng": 115.138
  },
  "travel_mode": "driving",
  "max_results": 10
}
```

The response contains interpreted command data, normalized places, `maps_url`, and `directions_url`.

## Flow

```text
Client
  -> controller or view route
  -> place search service
  -> Ollama command parsing
  -> Google Places Text Search
  -> normalized response or rendered HTML
```
