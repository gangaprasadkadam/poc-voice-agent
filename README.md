# poc-voice-agent 🎙️

A real-time voice AI agent built with **Pipecat** + **FastAPI** + **Sarvam AI**.
Supports **Hindi + Marathi** with natural code-switching.

---

## Table of Contents

1. [Architecture](#architecture)
2. [Project Structure](#project-structure)
3. [Prerequisites](#prerequisites)
4. [Backend Setup & Run](#backend-setup--run)
5. [Test the Backend](#test-the-backend)
6. [Connect the React Native Frontend](#connect-the-react-native-frontend)
7. [Environment Variables Reference](#environment-variables-reference)
8. [Sarvam AI Models](#sarvam-ai-models-used)
9. [Troubleshooting](#troubleshooting)
10. [Learn More](#learn-more)

---

## Architecture

```
React Native App  ──── WebSocket ws://host:8000/ws ────────────────────────────
                            │  (Protobuf-framed audio + RTVI events)
                  ┌─────────▼──────────────────────────────┐
                  │           server.py  (FastAPI)          │
                  │  FastAPIWebsocketTransport              │
                  │  + ProtobufFrameSerializer              │
                  └─────────┬──────────────────────────────┘
                            │
                  ┌─────────▼──────────────────────────────┐
                  │          bot.py  (Pipecat Pipeline)     │
                  │                                         │
                  │  [1] Sarvam STT  — saaras:v3            │  audio → text
                  │      mode: codemix (Hindi + Marathi)    │
                  │  [2] Silero VAD  — turn detection       │
                  │  [3] Sarvam LLM  — sarvam-30b           │  text → response
                  │  [4] Sarvam TTS  — bulbul:v3 streaming  │  text → audio
                  └─────────────────────────────────────────┘
```

### Why is there no `server/` folder?

The `pipecat init` scaffold creates files inside a nested `project/server/` structure.
We **flattened** it so `server.py` and `bot.py` live at the project root —
simpler to navigate, and one less `cd` command during development.

---

## Project Structure

```
poc-voice-agent/
├── bot.py                            # Pipecat pipeline (transport-agnostic)
├── server.py                         # FastAPI entry point — HTTP + WebSocket
├── pyproject.toml                    # Python dependencies (managed by uv)
├── uv.lock                           # Locked dependency versions
├── .env.example                      # Environment variable template
├── .env                              # Your secrets (NOT committed to git)
├── docs/
│   ├── react-native-integration.md   # Full RN integration guide
│   └── rn-decoder.ts                 # Copy-paste TypeScript codec for RN team
└── README.md                         # This file
```

| File | Responsibility |
|---|---|
| `server.py` | Starts the server; one WebSocket connection = one isolated pipeline instance |
| `bot.py` | Defines the AI pipeline; transport is injected by `server.py` |

---

## Prerequisites

| Tool | Version | Install |
|---|---|---|
| Python | ≥ 3.10 | https://python.org |
| `uv` | latest | `pip install uv` |
| Sarvam AI API key | — | https://dashboard.sarvam.ai/ |

---

## Backend Setup & Run

### Step 1 — Install dependencies

```bash
# from the project root
uv sync
```

Creates `.venv` and installs pipecat, fastapi, uvicorn, sarvam, and all dependencies.

---

### Step 2 — Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in at minimum:

```env
SARVAM_API_KEY=your_actual_key_here
```

All other values have sensible defaults. See [Environment Variables Reference](#environment-variables-reference).

---

### Step 3 — Start the server

```bash
uv run uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

Expected output:

```
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

> `--host 0.0.0.0` makes the server reachable from other devices on your LAN (required for React Native on a physical device).
> `--reload` auto-restarts on code changes. Remove in production.

---

## Test the Backend

### 1. Health check

```bash
curl http://localhost:8000/health
# → {"status":"ok"}
```

### 2. Service info

```bash
curl http://localhost:8000/
# → {"service":"Sarvam Voice Agent","version":"0.1.0",...}
```

### 3. Swagger UI (interactive docs)

Open in browser: **http://localhost:8000/docs**

### 4. Test the WebSocket (no React Native needed)

```bash
# Install wscat once
npm install -g wscat

# Connect to the voice agent
wscat -c ws://localhost:8000/ws
```

The WebSocket connection will be accepted and the bot pipeline will start.
Binary Protobuf frames (audio + RTVI events) will flow once a client sends `client-ready`.

### 5. Watch server logs

```
INFO  | WebSocket client connected from ('127.0.0.1', 52341)
INFO  | Starting Sarvam voice agent
INFO  | Client connected
INFO  | Client disconnected — shutting down pipeline
INFO  | WebSocket session ended
```

---

## Connect the React Native Frontend

The WebSocket endpoint speaks **RTVI protocol over Protobuf binary frames**.
We provide a ready-made TypeScript codec so the RN team doesn't need to implement the protocol.

> **Full guide for the RN team:** `docs/react-native-integration.md`
> **Ready-to-use codec:** `docs/rn-decoder.ts` (copy into the RN project)

### Step 1 — Find your machine's LAN IP

A physical device cannot use `localhost`. Find your LAN IP:

```bash
# macOS / Linux
ifconfig | grep "inet " | grep -v 127.0.0.1
# Windows
ipconfig
```

Use the IP shown (e.g. `192.168.1.42`).

### Step 2 — RN team installs one dependency

```bash
npm install protobufjs
```

### Step 3 — RN team copies the codec

Copy `docs/rn-decoder.ts` into the React Native project (e.g. `src/lib/voice-agent.ts`).

### Step 4 — Connect from the RN component

```typescript
import { VoiceAgentClient } from './lib/voice-agent';

const agent = new VoiceAgentClient('ws://192.168.1.42:8000/ws', {
  onConnected:     ()    => console.log('Connected'),
  onBotReady:      ()    => console.log('Bot ready — speak now'),

  // Bot speaks: PCM16, 16 kHz, mono — play through device speaker
  onBotAudio:      (pcm) => playPCMAudio(pcm),

  // Live transcripts
  onUserTranscript: (text) => setUserSubtitle(text),
  onBotTranscript:  (text) => setBotSubtitle(text),

  // Speaking indicators for your UI
  onUserSpeaking:  (on)  => setMicIndicator(on),
  onBotSpeaking:   (on)  => setBotIndicator(on),

  onError:         (msg) => console.error(msg),
  onDisconnected:  ()    => console.log('Session ended'),
});

agent.connect();                  // start session
agent.sendAudio(pcm16Chunk);     // stream mic audio (16 kHz, mono, PCM16, ~640 bytes/20ms)
agent.disconnect();               // end session
```

### Audio requirements for recording (RN side)

| Property | Required value |
|---|---|
| Format | PCM16 (signed 16-bit, little-endian) |
| Sample rate | **16,000 Hz** |
| Channels | **Mono** |
| Chunk size | ~640 bytes (20 ms) |

### Permissions

**Android** — `AndroidManifest.xml`:
```xml
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.INTERNET" />
```

**iOS** — `Info.plist`:
```xml
<key>NSMicrophoneUsageDescription</key>
<string>This app uses the microphone to talk to the voice assistant.</string>
```

---

## Environment Variables Reference

| Variable | Default | Description |
|---|---|---|
| `SARVAM_API_KEY` | *(required)* | Your Sarvam AI API key from dashboard.sarvam.ai |
| `SARVAM_STT_MODEL` | `saaras:v3` | STT model (`saaras:v3` recommended for codemix) |
| `SARVAM_LLM_MODEL` | `sarvam-30b` | LLM model (`sarvam-30b` or `sarvam-105b`) |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | TTS model (`bulbul:v3` or `bulbul:v2`) |
| `SARVAM_TTS_VOICE` | `aditya` | TTS voice (see Sarvam docs for full list) |
| `SARVAM_TTS_LANGUAGE` | `hi-IN` | TTS language (`hi-IN`, `mr-IN`, `en-IN`) |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8000` | Server port |

---

## Sarvam AI Models Used

| Service | Model | Reason |
|---|---|---|
| STT | `saaras:v3` | 23 Indian languages; `codemix` mode handles Hindi ↔ Marathi code-switching |
| LLM | `sarvam-30b` | Purpose-built for Indian language understanding & generation |
| TTS | `bulbul:v3` | Streaming WebSocket synthesis; natural Hindi/Marathi voices |

---

## Troubleshooting

| Problem | Likely Cause | Fix |
|---|---|---|
| `uv sync` fails | Python < 3.10 | Upgrade Python |
| `curl` returns nothing | Server not running | Run the `uvicorn` command above |
| RN can't reach server | Using `localhost` on device | Use machine's LAN IP `192.168.x.x` |
| Bot stays silent | `client-ready` not sent | `VoiceAgentClient` sends it automatically — check WS connection |
| No audio from bot | Wrong playback format | Play PCM16 at **16 kHz mono** |
| `401 Unauthorized` from Sarvam | Missing API key | Set `SARVAM_API_KEY` in `.env` |
| Port 8000 already in use | Another process | Add `PORT=8001` to `.env` and restart |
| `uv: command not found` | uv not installed | `pip install uv` |
| Firewall blocks connection | Port 8000 closed | Allow port 8000 in OS firewall / router settings |

---

## Learn More

- [React Native Integration Guide](docs/react-native-integration.md) ← **Share with your RN teammate**
- [RN TypeScript Codec](docs/rn-decoder.ts) ← **Copy into the RN project**
- [Pipecat Documentation](https://docs.pipecat.ai/)
- [Sarvam AI Documentation](https://docs.sarvam.ai/)
- [RTVI Protocol Spec](https://github.com/rtvi-ai/rtvi)
- [Discord Community](https://discord.gg/pipecat)
