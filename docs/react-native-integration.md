# React Native Integration Guide

This document is for the **React Native team** integrating the Sarvam voice agent backend.

---

## How the Backend Works (Quick Summary)

```
React Native App
      │
      │  WebSocket  ws://<server-ip>:8000/ws
      │  Protocol:  RTVI + Protobuf binary frames
      ▼
Backend (FastAPI + Pipecat)
  → Sarvam STT  → Sarvam LLM  → Sarvam TTS
      │
      │  Audio response as Protobuf binary frames
      ▼
React Native App (plays audio)
```

- **Transport:** Raw WebSocket (no WebRTC)
- **Protocol:** [RTVI (Real-Time Voice Interaction)](https://github.com/rtvi-ai/rtvi) standard
- **Frame serialization:** Google Protobuf binary format (what pipecat uses internally)
- **Audio format:** PCM16, 16 kHz, mono (both directions)

---

## ⚠️ Important: No Official WebSocket Transport in React Native SDK

The official `@pipecat-ai/client-react-native` SDK currently supports **WebRTC only**
(Daily and SmallWebRTC). There is no official WebSocket transport for React Native.

**You have two practical options:**

| Option | Effort | Notes |
|---|---|---|
| **A. Custom raw WebSocket** (recommended for POC) | Low | Stream raw PCM16 audio; backend team removes Protobuf layer |
| **B. Implement RTVI+Protobuf protocol** | High | Full compatibility; use pipecat's protobuf spec |
| **C. Ask backend to switch to SmallWebRTC** | Low | Easiest; you use the official `@pipecat-ai/client-react-native` SDK |

> **Recommended for POC:** Ask the backend team to enable **Option A** (raw audio mode).
> It takes ~5 minutes to switch. See [Raw Audio Mode](#option-a-raw-audio-mode-recommended-for-poc) below.

---

## Option A: Raw Audio Mode (Recommended for POC)

In this mode:
- You send **raw PCM16 binary** frames over WebSocket
- You receive **raw PCM16 binary** frames back
- No Protobuf, no RTVI messages needed
- The bot starts automatically when the WebSocket connects

> **Backend team:** To enable this mode, remove `serializer=ProtobufFrameSerializer()`
> from `server.py` and set `add_wav_header=True` to send WAV-wrapped frames.
> Also remove the `on_client_ready` trigger in `bot.py` and start immediately on connect.

### React Native Setup (Option A)

#### 1. Install dependencies

```bash
npm install react-native-audio-recorder-player
# or
npm install @react-native-voice/voice
```

For audio **playback** of PCM16:
```bash
npm install react-native-sound
# or use Expo Audio
```

#### 2. Request microphone permissions

**Android** — add to `AndroidManifest.xml`:
```xml
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.INTERNET" />
```

**iOS** — add to `Info.plist`:
```xml
<key>NSMicrophoneUsageDescription</key>
<string>This app uses the microphone to talk to the voice assistant.</string>
```

#### 3. Connect and stream audio

```typescript
import { useEffect, useRef, useState } from 'react';

const SERVER_URL = 'ws://192.168.x.x:8000/ws'; // Replace with your machine's LAN IP

export function useVoiceAgent() {
  const ws = useRef<WebSocket | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [isBotSpeaking, setIsBotSpeaking] = useState(false);

  function connect() {
    ws.current = new WebSocket(SERVER_URL);
    ws.current.binaryType = 'arraybuffer';

    ws.current.onopen = () => {
      setIsConnected(true);
      console.log('Connected to voice agent');
    };

    ws.current.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        // Raw PCM16 audio from the bot — play it
        playPCMAudio(event.data);
      }
    };

    ws.current.onclose = () => {
      setIsConnected(false);
      console.log('Disconnected from voice agent');
    };

    ws.current.onerror = (error) => {
      console.error('WebSocket error:', error);
    };
  }

  function sendAudioChunk(pcm16Buffer: ArrayBuffer) {
    if (ws.current?.readyState === WebSocket.OPEN) {
      ws.current.send(pcm16Buffer);
    }
  }

  function disconnect() {
    ws.current?.close();
  }

  return { connect, disconnect, sendAudioChunk, isConnected, isBotSpeaking };
}

function playPCMAudio(buffer: ArrayBuffer) {
  // Implement PCM16 playback using your chosen audio library
  // PCM16, 16kHz, mono
}
```

#### 4. Record and stream microphone audio

```typescript
// Record at 16kHz mono PCM16 and call sendAudioChunk() with each buffer
// The exact API depends on your audio library choice.
// Target chunk size: ~20ms = 640 bytes (320 samples × 2 bytes)
```

---

## Option B: Full RTVI + Protobuf Protocol

This is the complete protocol the backend speaks. Only use this if you want maximum
compatibility with the pipecat ecosystem.

### Connection lifecycle

```
Client                              Server
  │                                   │
  │──── WebSocket CONNECT ────────────▶│
  │                                   │  (transport connects)
  │──── RTVI: client-ready ──────────▶│
  │                                   │  (bot initializes, greets user)
  │◀─── RTVI: bot-ready ──────────────│
  │                                   │
  │──── Binary: PCM16 audio ─────────▶│  (user speaks)
  │◀─── RTVI: user-started-speaking ──│
  │◀─── RTVI: user-stopped-speaking ──│
  │◀─── RTVI: user-transcription ─────│  { text, final }
  │◀─── RTVI: bot-started-speaking ───│
  │◀─── Binary: PCM16 audio ──────────│  (bot speaks)
  │◀─── RTVI: bot-transcription ──────│  { text }
  │◀─── RTVI: bot-stopped-speaking ───│
  │                                   │
  │──── WebSocket CLOSE ─────────────▶│
```

### RTVI message format

All RTVI messages are sent as **JSON text frames** alongside binary audio frames:

```json
{
  "id": "unique-string",
  "label": "rtvi-ai",
  "type": "client-ready",
  "data": {
    "version": "1.0",
    "about": {
      "library": "custom-rn-client",
      "library_version": "0.1.0",
      "platform": "react-native"
    }
  }
}
```

### Events the server sends

| Event type | Direction | Payload | Meaning |
|---|---|---|---|
| `bot-ready` | Server → Client | `{ version }` | Bot initialized, ready to talk |
| `user-started-speaking` | Server → Client | — | VAD detected voice start |
| `user-stopped-speaking` | Server → Client | — | VAD detected voice end |
| `user-transcription` | Server → Client | `{ text, final, timestamp }` | STT result |
| `bot-started-speaking` | Server → Client | — | Bot TTS started |
| `bot-stopped-speaking` | Server → Client | — | Bot TTS ended |
| `bot-transcription` | Server → Client | `{ text }` | Bot response text |
| `error` | Server → Client | `{ message, fatal }` | Error occurred |

### Events the client sends

| Event type | Direction | Payload | Meaning |
|---|---|---|---|
| `client-ready` | Client → Server | `{ version, about }` | Client ready to start |
| `disconnect-bot` | Client → Server | — | Graceful disconnect |

### Audio frames (Protobuf binary)

Audio is wrapped in pipecat's Protobuf frame format. To use this, you'd need to:
1. Add the protobuf schema from [`pipecat/frames/frames.proto`](https://github.com/pipecat-ai/pipecat/blob/main/src/pipecat/frames/frames.proto)
2. Generate TypeScript bindings: `npx protoc --ts_out=. frames.proto`
3. Encode outgoing audio in `AudioRawFrame` and decode incoming frames

> This is non-trivial. For a POC, use **Option A** instead.

---

## Option C: Switch Backend to SmallWebRTC

If your team prefers WebRTC (which has an official React Native SDK), ask the backend
team to change the transport. This is a small change in `server.py` and `bot.py`.

**You would then use:**
```bash
npm install @pipecat-ai/client-js
npm install @pipecat-ai/react-native-small-webrtc-transport
```

```typescript
import { PipecatClient } from '@pipecat-ai/client-js';
import { SmallWebRTCTransport } from '@pipecat-ai/react-native-small-webrtc-transport';

const client = new PipecatClient({
  transport: new SmallWebRTCTransport(),
  enableMic: true,
  callbacks: {
    onConnected: () => console.log('Connected!'),
    onBotReady: () => console.log('Bot is ready'),
    onUserTranscript: (data) => console.log('You said:', data.text),
    onBotTranscript: (data) => console.log('Bot said:', data.text),
    onError: (err) => console.error('Error:', err),
  },
});

await client.connect({ url: 'http://192.168.x.x:8000/offer' });
```

---

## Finding the Server IP

The React Native app on a physical device cannot use `localhost`. Use your machine's LAN IP:

```bash
# macOS / Linux
ifconfig | grep "inet " | grep -v 127.0.0.1
# → inet 192.168.1.42

# Windows
ipconfig
# → IPv4 Address: 192.168.1.42
```

Use `ws://192.168.1.42:8000/ws` (or `http://192.168.1.42:8000/offer` for WebRTC).

---

## Audio Specs (for custom implementation)

| Property | Value |
|---|---|
| Format | PCM16 (signed 16-bit little-endian) |
| Sample rate | 16,000 Hz |
| Channels | Mono (1) |
| Chunk size | ~640 bytes (20ms @ 16kHz) |
| Direction | Bidirectional |

---

## Backend API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/` | GET | Service info |
| `/health` | GET | Liveness probe — returns `{"status":"ok"}` |
| `/ws` | WebSocket | Voice agent connection |
| `/docs` | GET | Auto-generated Swagger UI |

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| Connection refused | Server not running | Run `uv run uvicorn server:app --host 0.0.0.0 --port 8000` |
| Can't reach from phone | Using `localhost` instead of LAN IP | Use `192.168.x.x:8000` |
| Bot never starts | `client-ready` not sent (Option B) | Send RTVI `client-ready` or switch to Option A |
| No audio back | Protobuf decode error | Verify you're decoding binary frames correctly |
| Audio sounds wrong | Wrong sample rate | Ensure you're recording at **16 kHz mono** |
| Firewall blocking | Port 8000 not open | Allow port 8000 in OS firewall / router |
