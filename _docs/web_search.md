# Web Search via LiteRouter (`gemini-3.5-flash-lite`)

> **Single Straight Answer for Council LLM**  
> Gateway Host: `http://localhost:7766`  
> Model: `gemini-3.5-flash-lite`

---

## 1. The Exact Endpoint and Directive Key

- **HTTP Method & URL:**
  ```text
  POST http://localhost:7766/v1beta/models/gemini-3.5-flash-lite:generateContent
  ```
- **Authentication Header ("Password"):**
  ```text
  Authorization: Bearer your_literouter_api_key_here
  ```
  *(In LiteRouter, the directive `your_literouter_api_key_here` serves as your API key/password. It routes to Google AI Studio v1beta native API and rotates through the active Google key pool).*

---

## 2. The Exact Payload (with Native Google Search Grounding)

Send this JSON body:

```json
{
  "contents": [
    {
      "role": "user",
      "parts": [
        {
          "text": "What are the latest updates on Python 3.14?"
        }
      ]
    }
  ],
  "tools": [
    {
      "google_search": {}
    }
  ]
}
```

---

## 3. Working Python Implementation for Council (`council/tools.py`)

Copy and paste this into `council/tools.py`:

```python
import httpx
from typing import Annotated
from pydantic import Field

LITEROUTER_SEARCH_URL = "http://localhost:7766/v1beta/models/gemini-3.5-flash-lite:generateContent"
LITEROUTER_DIRECTIVE = "your_literouter_api_key_here"

async def gemini_web_search_tool(
    query: Annotated[str, Field(min_length=2, description="Specific query to search on Google")],
) -> str:
    """Executes live web search using Gemini 3.5 Flash Lite via LiteRouter."""
    payload = {
        "contents": [{"parts": [{"text": query}]}],
        "tools": [{"google_search": {}}],
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LITEROUTER_DIRECTIVE}",
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.post(LITEROUTER_SEARCH_URL, json=payload, headers=headers)
        res.raise_for_status()
        data = res.json()

    candidate = data["candidates"][0]
    answer_text = "".join(p.get("text", "") for p in candidate["content"]["parts"])
    
    # Extract source citations if available
    grounding = candidate.get("groundingMetadata", {})
    sources = [
        f"- {chunk['web']['title']}: {chunk['web']['uri']}"
        for chunk in grounding.get("groundingChunks", [])
        if "web" in chunk
    ]
    
    citations = "\n".join(sources)
    if citations:
        return f"{answer_text}\n\nSources:\n{citations}"
    return answer_text
```

---

## 4. Verification `curl` Command

Run this from terminal to verify:

```bash
curl -X POST "http://localhost:7766/v1beta/models/gemini-3.5-flash-lite:generateContent" \
  -H "Authorization: Bearer your_literouter_api_key_here" \
  -H "Content-Type: application/json" \
  -d '{
    "contents": [{"parts": [{"text": "Who won the super bowl in 2026?"}]}],
    "tools": [{"google_search": {}}]
  }'
```
