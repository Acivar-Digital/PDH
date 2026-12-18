# Infrastructure Security & Telegram Ingress Architecture

Following the production security patterns established in `baziforecaster/_docs/MANUAL/infrastructure/31_SECURITY.md`, the Pydantic Telegram Council (PTC) implements defense-in-depth across 4 interconnected layers.

---

## 1. Multi-Layer Defense Overview

```
[ Telegram Cloud ]
       │  (TLS 1.3 encrypted transit)
       ▼
[ Cloudflare Edge (your-domain.example.com) ]
       │  Layer 1: WAF Custom Rules (Scanner killer & Telegram CIDR blocks)
       │  Layer 2: Cloudflare Tunnel (Encrypted QUIC / HTTP/2, zero open inbound ports)
       ▼
[ FastAPI Ingress (/api/webhooks) ]
       │  Layer 3: Constant-time HMAC Secret Verification (X-Telegram-Bot-Api-Secret-Token)
       │  Layer 4: In-Memory LRU Deduplication Buffer (OrderedDict, max 10,000 updates)
       │  Layer 5: Chat ID Whitelist Gate (ALLOWED_CHAT_IDS)
       ▼
[ Council Deliberation DAG Runner ]
```

---

## 2. In-Transit Encryption & Transport Security

1. **Telegram to Cloudflare Edge**:
   - Encrypted over **TLS 1.3** using Telegram Bot API HTTPS POST delivery.
   - Telegram verifies Cloudflare edge SSL/TLS certificates.
2. **Cloudflare Edge to Local Council Server**:
   - Encrypted end-to-end via **Cloudflare Argo Tunnel** (`cloudflared`).
   - Uses authenticated QUIC / HTTP/2 over edge sockets.
   - **No inbound ports** (such as 80 or 443 or 8000) are opened on WSL, router, or host firewall.

---

## 3. Application-Level Security (`api/webhooks.py`)

1. **Constant-Time Secret Token Verification**:
   - Header: `X-Telegram-Bot-Api-Secret-Token`
   - Comparison: `hmac.compare_digest(secret_header, secret)` prevents side-channel timing attacks.
   - Secret Token: High-entropy cryptographically random 32-byte string configured via `TELEGRAM_WEBHOOK_SECRET` in `.env`.
   - Mismatch action: Rejects immediately with HTTP `401 Unauthorized`.
2. **Origin IP Subnet Verification**:
   - Inspects `CF-Connecting-IP` / `X-Forwarded-For`.
   - Rejects any external non-Telegram IP with HTTP `403 Forbidden` (`untrusted origin IP`).
   - Allowed Telegram CIDRs:
     - `149.154.160.0/20`
     - `91.108.4.0/22`
3. **In-Memory LRU Deduplication (Replay Attack Defense)**:
   - Maintains an `OrderedDict` LRU cache of up to 10,000 `update_id`s.
   - Any replayed or duplicate webhook delivery is safely acknowledged with `{"status": "ignored", "reason": "duplicate_update"}` without triggering redundant LLM deliberation.
4. **Chat Whitelist Gate**:
   - Updates originating outside `ALLOWED_CHAT_IDS` (`-1001234567890`, `123456789`) are dropped silently with `200 OK` to prevent Telegram delivery retries while blocking unauthorized users.

---

## 4. Cloudflare Edge WAF Rules (Recommended)

In Cloudflare Dashboard (**Security** $\rightarrow$ **WAF** $\rightarrow$ **Custom rules** for `example.com`), add the following rules:

### Rule 1: Scanner Killer & Path Whitelist (Catch-All)
* **Rule name**: `Block Scanner Noise & Invalid Paths (PDH)`
* **Expression**:
  ```text
  (http.host eq "your-domain.example.com" and not http.request.uri.path in {"/api/webhooks" "/health"})
  ```
* **Action**: `Block`
* **Effect**: Instantly blocks all vulnerability scanners (`/.env`, `/.git`, WordPress probes) at the Cloudflare edge before reaching the tunnel.

### Rule 2: Telegram Webhook IP Guard
* **Rule name**: `Telegram Webhook IP Whitelist (PDH)`
* **Expression**:
  ```text
  (http.host eq "your-domain.example.com" and http.request.uri.path in {"/api/webhooks"} and not ip.src in {149.154.160.0/20 91.108.4.0/22})
  ```
* **Action**: `Block`
* **Effect**: Ensures only Telegram's official delivery servers can touch `/api/webhooks`.
