"""FastAPI server for the Sarvam voice agent.

Endpoints
---------
GET  /health        → liveness probe
GET  /              → basic info
WS   /ws            → voice agent WebSocket (RTVI protocol, ProtobufFrameSerializer)

Each WebSocket connection spawns an isolated Pipecat pipeline with:
  - Sarvam STT  (saaras:v3, codemix — Hindi + Marathi code-switching)
  - Sarvam LLM  (sarvam-30b)
  - Sarvam TTS  (bulbul:v3, streaming)

React Native client should connect using the pipecat-client-react-native SDK or
any WebSocket client that speaks the RTVI / Protobuf frame protocol.

Usage
-----
    uv run uvicorn server:app --host 0.0.0.0 --port 8000 --reload
"""

import asyncio
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from pipecat.serializers.protobuf import ProtobufFrameSerializer
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

from bot import run_bot

load_dotenv(override=True)

app = FastAPI(title="Sarvam Voice Agent", version="0.1.0")

# Allow React Native app to connect (adjust origins for production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "service": "Sarvam Voice Agent",
        "version": "0.1.0",
        "websocket": "ws://<host>:8000/ws",
        "docs": "/docs",
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    Accept a WebSocket connection and run an isolated Sarvam voice pipeline.

    The client MUST speak the RTVI/Protobuf frame protocol used by pipecat
    client SDKs (pipecat-client-react-native, pipecat-client-js, etc.).
    """
    await websocket.accept()
    logger.info(f"WebSocket client connected from {websocket.client}")

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,  # raw PCM16 frames
            serializer=ProtobufFrameSerializer(),
        ),
    )

    try:
        await run_bot(transport)
    except Exception as e:
        logger.error(f"Bot error: {e}")
    finally:
        logger.info("WebSocket session ended")


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("server:app", host=host, port=port, reload=True)
