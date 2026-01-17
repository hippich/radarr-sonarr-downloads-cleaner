# Sonarr/Radarr Downloads Cleaner

Automatically cleans up failed imports from Sonarr and Radarr.

When downloads complete but fail to import (wrong file type, corrupted, etc.), this script:
1. Removes the item from the download client
2. Adds the release to the blocklist
3. Triggers a new search for the episode/movie

## Usage

```bash
# Dry-run: show queue and what would be cleaned
python cleanup.py

# Actually clean failed imports (15+ minutes old)
python cleanup.py clean

# Clean items older than 30 minutes
python cleanup.py clean --min-age 30
```

## Configuration

Set environment variables or pass CLI args:

| Environment Variable | CLI Argument       | Description                                      |
|----------------------|--------------------|--------------------------------------------------|
| `SONARR_URL`         | `--sonarr-url`     | Sonarr base URL (e.g., `http://localhost:8989`)  |
| `SONARR_APIKEY`      | `--sonarr-api-key` | Sonarr API key                                   |
| `RADARR_URL`         | `--radarr-url`     | Radarr base URL (e.g., `http://localhost:7878`)  |
| `RADARR_APIKEY`      | `--radarr-api-key` | Radarr API key                                   |

## Examples

```bash
# Using environment variables
export SONARR_URL=http://localhost:8989
export SONARR_APIKEY=your-api-key
export RADARR_URL=http://localhost:7878
export RADARR_APIKEY=your-api-key
python cleanup.py clean

# Using CLI arguments
python cleanup.py clean --sonarr-url http://localhost:8989 --sonarr-api-key xxx

# One-liner with env vars
SONARR_URL=http://localhost:8989 SONARR_APIKEY=xxx python cleanup.py clean
```

## Cron Setup

Run every 30 minutes:

```cron
*/30 * * * * SONARR_URL=http://localhost:8989 SONARR_APIKEY=xxx RADARR_URL=http://localhost:7878 RADARR_APIKEY=xxx /usr/bin/python3 /path/to/cleanup.py clean >> /var/log/downloads_cleaner.log 2>&1
```

## Requirements

- Python 3.10+
- `requests` library (see `requirements.txt`)
