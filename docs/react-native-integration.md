# React Native Integration Guide

Backend: FastAPI + Pipecat WebSocket  
Languages: Hindi + Marathi (auto-detect, code-switching)  
Model stack: Sarvam STT (`saaras:v3`) → Sarvam LLM (`sarvam-30b`) → Sarvam TTS (`bulbul:v3`)

---

## Server Endpoints

| Endpoint | Protocol | Purpose |
|---|---|---|
| `GET /health` | HTTP | Liveness probe — returns `{"status":"ok"}` |
| `GET /` | HTTP | Service info |
| `WS /ws` | WebSocket | Voice agent (RTVI + Protobuf protocol) |

> Replace `<server-ip>` with your machine's LAN IP (e.g. `192.168.1.42`).  
> The app on a physical device **cannot** use `localhost`.

```bash
# Confirm the server is reachable from your machine
curl http://<server-ip>:8000/health
# → {"status":"ok"}
```

---

## Audio Specifications

| Direction | Format | Sample Rate | Channels | Chunk |
|---|---|---|---|---|
| **Mic → Server** (you send) | PCM16 (signed 16-bit LE) | **16 000 Hz** | Mono (1) | ~640 bytes (20 ms) |
| **Server → Speaker** (you receive) | PCM16 (signed 16-bit LE) | **24 000 Hz** | Mono (1) | Variable |

> ⚠️ **Critical:** The bot's voice audio comes back at **24 kHz**, not 16 kHz.  
> Configure your audio output stream at 24 000 Hz or use the `sampleRate` field from the frame.

---

## Protocol: RTVI + Protobuf

All data over the WebSocket is **binary Protobuf**. Never send plain text.

### Protobuf schema (copy into your project)

```proto
syntax = "proto3";
package pipecat;

message TextFrame          { uint64 id=1; string name=2; string text=3; }
message AudioRawFrame      { uint64 id=1; string name=2; bytes  audio=3;
                             uint32 sample_rate=4; uint32 num_channels=5; }
message TranscriptionFrame { uint64 id=1; string name=2; string text=3;
                             string user_id=4; string timestamp=5; }
message MessageFrame       { string data=1; }
message Frame {
  oneof frame {
    TextFrame          text=1;
    AudioRawFrame      audio=2;
    TranscriptionFrame transcription=3;
    MessageFrame       message=4;
  }
}
```

### Connection lifecycle

```
App                              Server
 │                                  │
 │── WebSocket CONNECT ─────────────▶│
 │── RTVI: client-ready ────────────▶│  (triggers bot greeting)
 │◀─ RTVI: bot-ready ────────────────│  (bot is initialised)
 │◀─ Audio: PCM16 @ 24kHz ───────────│  (bot greets in Hindi)
 │── Audio: PCM16 @ 16kHz ──────────▶│  (user speaks)
 │◀─ RTVI: user-started-speaking ────│
 │◀─ RTVI: user-stopped-speaking ────│
 │◀─ RTVI: user-transcription ───────│  { text, final }
 │◀─ RTVI: bot-started-speaking ─────│
 │◀─ Audio: PCM16 @ 24kHz ───────────│  (bot responds)
 │◀─ RTVI: bot-transcription ────────│  { text }
 │◀─ RTVI: bot-stopped-speaking ─────│
 │── WebSocket CLOSE ───────────────▶│
```

### RTVI message format (inside a Protobuf `MessageFrame`)

```json
{
  "id": "<unique-string>",
  "label": "rtvi-ai",
  "type": "<event-type>",
  "data": { ... }
}
```

### Events the server sends

| Event | Payload | When |
|---|---|---|
| `bot-ready` | `{ version }` | Bot initialised, ready to talk |
| `user-started-speaking` | — | VAD detected voice start |
| `user-stopped-speaking` | — | VAD detected voice end |
| `user-transcription` | `{ text, final, timestamp }` | STT result |
| `bot-started-speaking` | — | TTS audio started |
| `bot-stopped-speaking` | — | TTS audio ended |
| `bot-transcription` | `{ text }` | Bot response text |
| `metrics` | `{ ttfb, tokens, … }` | Latency and usage data |
| `error` | `{ message, fatal }` | Error occurred |

### Events the app must send

| Event | Payload | When |
|---|---|---|
| `client-ready` | `{ version, about }` | Immediately after WebSocket opens |
| `disconnect-bot` | — | Before closing the connection |

---

## npm Dependencies

```bash
npm install protobufjs
# Audio recording (pick one):
npm install react-native-audio-recorder-player   # recommended
# Audio playback of PCM16 (pick one):
npm install react-native-sound
# OR use Expo Audio if you are on Expo
```

### Android permissions — `AndroidManifest.xml`

```xml
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.INTERNET" />
```

### iOS permissions — `Info.plist`

```xml
<key>NSMicrophoneUsageDescription</key>
<string>This app uses the microphone to talk to the voice assistant.</string>
```

---

## Ready-to-use TypeScript Helper

Copy [`docs/rn-decoder.ts`](./rn-decoder.ts) into your project. It provides:

- `decodeFrame(buffer)` — decodes any binary frame from the server
- `encodeAudioFrame(pcm16)` — wraps your mic audio for sending
- `encodeRTVIMessage(type, data)` — wraps control messages
- `VoiceAgentClient` — a plug-and-play connection class

### Usage example

```typescript
import { VoiceAgentClient } from './rn-decoder';

const agent = new VoiceAgentClient('ws://192.168.1.42:8000/ws', {
  onBotReady: () => console.log('Bot is ready'),

  // pcm is Uint8Array of PCM16 bytes; sampleRate is 24000
  onBotAudio: (pcm, sampleRate) => {
    playPCM16(pcm, sampleRate);   // implement using your audio library
  },

  onUserTranscript: (text) => console.log('You said:', text),
  onBotTranscript:  (text) => console.log('Bot said:', text),

  onUserSpeaking: (speaking) => console.log(speaking ? 'You started' : 'You stopped'),
  onBotSpeaking:  (speaking) => console.log(speaking ? 'Bot started' : 'Bot stopped'),

  onError: (msg, fatal) => console.error('Error:', msg, fatal),
});

// Connect
agent.connect();

// Stream 20ms PCM16 mic chunks (call from your audio recorder callback)
agent.sendAudio(pcm16Chunk);   // Uint8Array, 640 bytes, 16kHz mono

// Disconnect
agent.disconnect();
```

### Recording at 16 kHz

The server STT expects **16 000 Hz mono PCM16**. Configure your recorder:

```typescript
// react-native-audio-recorder-player example
await audioRecorderPlayer.startRecorder(undefined, {
  AVSampleRateKeyIPhone: 16000,
  AVNumberOfChannelsKeyIPhone: 1,
  AVLinearPCMBitDepthKeyIPhone: 16,
});
```

Send recorded chunks as ~640-byte buffers (20 ms @ 16kHz × 2 bytes).

### Playing back bot audio at 24 kHz

The `onBotAudio` callback provides the `sampleRate` (always `24000`). Use this when
configuring your audio output:

```typescript
// Pseudocode — adapt to your audio library
function playPCM16(pcm: Uint8Array, sampleRate: number) {
  // Configure output at sampleRate (24000), mono, 16-bit signed
  // Then write the pcm bytes to the output stream
}
```

---

## Finding the Server IP

```bash
# macOS / Linux
ifconfig | grep "inet " | grep -v 127.0.0.1
# Example output:  inet 192.168.1.42

# Windows
ipconfig
# Example output:  IPv4 Address: 192.168.1.42
```

Use `ws://192.168.1.42:8000/ws` as the WebSocket URL.

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| Connection refused | Server not running | Run `uv run uvicorn server:app --host 0.0.0.0 --port 8000` |
| Can't reach from phone | Using `localhost` | Use LAN IP (e.g. `192.168.1.42:8000`) |
| Bot never starts | `client-ready` not sent | Send it immediately on WebSocket open |
| No audio back | Protobuf decode error | Verify you decode binary frames as shown in `rn-decoder.ts` |
| Audio too slow / low pitch | Wrong playback rate | Play back at **24 000 Hz**, not 16 000 Hz |
| STT not recognising speech | Wrong recording rate | Record at **16 000 Hz** mono |
| Firewall blocking | Port 8000 not open | Allow port 8000 in OS firewall or router |
