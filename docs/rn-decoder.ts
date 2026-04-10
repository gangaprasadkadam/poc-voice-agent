/**
 * Pipecat Protobuf frame codec for React Native
 *
 * Install: npm install protobufjs
 *
 * Usage:
 *   import { decodeFrame, encodeAudioFrame, encodeRTVIMessage } from './rn-decoder';
 */

import protobuf from 'protobufjs';

// ---------------------------------------------------------------------------
// Protobuf schema (mirrors pipecat/frames/frames.proto)
// ---------------------------------------------------------------------------
const PROTO_SCHEMA = `
  syntax = "proto3";
  package pipecat;
  message TextFrame          { uint64 id = 1; string name = 2; string text = 3; }
  message AudioRawFrame      { uint64 id = 1; string name = 2; bytes  audio = 3;
                               uint32 sample_rate = 4; uint32 num_channels = 5; }
  message TranscriptionFrame { uint64 id = 1; string name = 2; string text = 3;
                               string user_id = 4; string timestamp = 5; }
  message MessageFrame       { string data = 1; }
  message Frame {
    oneof frame {
      TextFrame          text          = 1;
      AudioRawFrame      audio         = 2;
      TranscriptionFrame transcription = 3;
      MessageFrame       message       = 4;
    }
  }
`;

const root  = protobuf.parse(PROTO_SCHEMA).root;
const Frame = root.lookupType('pipecat.Frame');

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------
export type DecodedFrame =
  | { type: 'audio';         pcm: Uint8Array; sampleRate: number }
  | { type: 'transcription'; text: string; userId: string; timestamp: string }
  | { type: 'rtvi';          event: string;   data: unknown }
  | { type: 'text';          text: string }
  | null;

// ---------------------------------------------------------------------------
// Decode incoming frames (server → React Native)
// ---------------------------------------------------------------------------
export function decodeFrame(buffer: ArrayBuffer): DecodedFrame {
  try {
    const decoded = Frame.decode(new Uint8Array(buffer)) as any;
    const which   = decoded.frame as string;

    switch (which) {
      case 'audio':
        return {
          type:       'audio',
          pcm:        decoded.audio.audio as Uint8Array,
          sampleRate: decoded.audio.sample_rate as number,
        };

      case 'transcription':
        return {
          type:      'transcription',
          text:      decoded.transcription.text      as string,
          userId:    decoded.transcription.user_id   as string,
          timestamp: decoded.transcription.timestamp as string,
        };

      case 'message': {
        const rtvi = JSON.parse(decoded.message.data as string);
        return { type: 'rtvi', event: rtvi.type, data: rtvi.data };
      }

      case 'text':
        return { type: 'text', text: decoded.text.text as string };

      default:
        return null;
    }
  } catch (e) {
    console.error('[pipecat] decodeFrame error:', e);
    return null;
  }
}

// ---------------------------------------------------------------------------
// Encode outgoing audio (React Native → server)
// Record mic at 16 kHz, mono, PCM16 and call this per ~20ms chunk
// ---------------------------------------------------------------------------
export function encodeAudioFrame(pcm16: Uint8Array): Uint8Array {
  const frame = Frame.create({
    audio: { audio: pcm16, sample_rate: 16000, num_channels: 1 },
  });
  return Frame.encode(frame).finish() as Uint8Array;
}

// ---------------------------------------------------------------------------
// Encode RTVI control messages (React Native → server)
// ---------------------------------------------------------------------------
export function encodeRTVIMessage(type: string, data?: object): Uint8Array {
  const payload = JSON.stringify({
    id:    Math.random().toString(36).slice(2),
    label: 'rtvi-ai',
    type,
    data,
  });
  const frame = Frame.create({ message: { data: payload } });
  return Frame.encode(frame).finish() as Uint8Array;
}

// ---------------------------------------------------------------------------
// Connection helper
// ---------------------------------------------------------------------------
export interface VoiceAgentCallbacks {
  onConnected?:      ()                                       => void;
  onDisconnected?:   ()                                       => void;
  onBotReady?:       ()                                       => void;
  /** Bot audio arrives as PCM16 at sampleRate Hz (typically 24 000 Hz). */
  onBotAudio?:       (pcm: Uint8Array, sampleRate: number)   => void;
  onUserTranscript?: (text: string)                           => void;
  onBotTranscript?:  (text: string)                           => void;
  onUserSpeaking?:   (speaking: boolean)                      => void;
  onBotSpeaking?:    (speaking: boolean)                      => void;
  onError?:          (msg: string, fatal: boolean)            => void;
}

export class VoiceAgentClient {
  private ws: WebSocket | null = null;

  constructor(
    private readonly serverUrl: string,   // e.g. "ws://192.168.x.x:8000/ws"
    private readonly callbacks: VoiceAgentCallbacks = {},
  ) {}

  connect(): void {
    this.ws = new WebSocket(this.serverUrl);
    this.ws.binaryType = 'arraybuffer';

    this.ws.onopen = () => {
      this.callbacks.onConnected?.();
      // Signal client is ready — bot will greet the user
      this.ws!.send(encodeRTVIMessage('client-ready', {
        version: '1.0',
        about: { library: 'custom-rn-client', library_version: '0.1.0', platform: 'react-native' },
      }));
    };

    this.ws.onmessage = ({ data }) => {
      if (!(data instanceof ArrayBuffer)) return;
      const frame = decodeFrame(data);
      if (!frame) return;

      if (frame.type === 'audio')         this.callbacks.onBotAudio?.(frame.pcm, frame.sampleRate);
      if (frame.type === 'transcription') this.callbacks.onUserTranscript?.(frame.text);

      if (frame.type === 'rtvi') {
        const ev = frame.event as string;
        const d  = frame.data  as any;
        switch (ev) {
          case 'bot-ready':              this.callbacks.onBotReady?.(); break;
          case 'bot-transcription':      this.callbacks.onBotTranscript?.(d?.text ?? ''); break;
          case 'user-started-speaking':  this.callbacks.onUserSpeaking?.(true);  break;
          case 'user-stopped-speaking':  this.callbacks.onUserSpeaking?.(false); break;
          case 'bot-started-speaking':   this.callbacks.onBotSpeaking?.(true);   break;
          case 'bot-stopped-speaking':   this.callbacks.onBotSpeaking?.(false);  break;
          case 'error':                  this.callbacks.onError?.(d?.message, d?.fatal); break;
        }
      }
    };

    this.ws.onclose = () => this.callbacks.onDisconnected?.();
    this.ws.onerror = (e) => console.error('[VoiceAgent] WebSocket error', e);
  }

  /** Send a PCM16 audio chunk (16 kHz, mono, ~640 bytes per 20ms) */
  sendAudio(pcm16: Uint8Array): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(encodeAudioFrame(pcm16));
    }
  }

  /** Gracefully disconnect */
  disconnect(): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(encodeRTVIMessage('disconnect-bot'));
    }
    this.ws?.close();
    this.ws = null;
  }
}
