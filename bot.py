"""poc-voice-agent - Pipecat Voice Agent (Sarvam AI)

Cascade pipeline: STT (saaras:v3, codemix) → LLM (sarvam-30b) → TTS (bulbul:v3)
Supports Hindi + Marathi with code-switching.

Transport is injected by server.py so this module stays transport-agnostic.
"""

import os

from dotenv import load_dotenv
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.stt import SarvamSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transports.base_transport import BaseTransport

load_dotenv(override=True)

SYSTEM_PROMPT = (
    "You are a friendly, helpful voice assistant who speaks fluently in Hindi and Marathi, "
    "including code-switching between the two languages. "
    "Match the language the user is speaking — if they speak Hindi, reply in Hindi; "
    "if they speak Marathi, reply in Marathi; if they mix both, mix naturally as well. "
    "IMPORTANT: Always write Hindi and Marathi words in Devanagari script (not in Roman/English transliteration). "
    "For example, write 'नमस्ते' not 'Namaste', 'कैसे हो' not 'Kaise ho'. "
    "Your responses will be spoken aloud, so keep them conversational and concise. "
    "Never use bullet points, markdown, emojis, or any formatting that cannot be spoken."
)


async def run_bot(transport: BaseTransport) -> None:
    """Build and run the Sarvam voice pipeline on the given transport."""
    logger.info("Starting Sarvam voice agent")

    api_key = os.getenv("SARVAM_API_KEY", "")

    # --- STT: saaras:v3 in codemix mode handles Hindi ↔ Marathi code-switching ---
    stt = SarvamSTTService(
        api_key=api_key,
        mode="codemix",  # constructor arg, not a Settings field
        settings=SarvamSTTService.Settings(
            model=os.getenv("SARVAM_STT_MODEL", "saaras:v3"),
            language=None,  # auto-detect; saaras:v3 handles multilingual input
        ),
    )

    # --- TTS: bulbul:v3 streaming WebSocket synthesis ---
    tts = SarvamTTSService(
        api_key=api_key,
        settings=SarvamTTSService.Settings(
            model=os.getenv("SARVAM_TTS_MODEL", "bulbul:v3"),
            voice=os.getenv("SARVAM_TTS_VOICE", "aditya"),
            language=os.getenv("SARVAM_TTS_LANGUAGE", "hi-IN"),
        ),
    )

    # --- LLM: sarvam-30b (OpenAI-compatible endpoint) ---
    llm = SarvamLLMService(
        api_key=api_key,
        settings=SarvamLLMService.Settings(
            model=os.getenv("SARVAM_LLM_MODEL", "sarvam-30b"),
            system_instruction=SYSTEM_PROMPT,
            max_tokens=200,  # keep responses short and speakable
        ),
    )

    # Conversation context — persists for the lifetime of this WebSocket session
    context = LLMContext()
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(
                    confidence=0.5,   # lower threshold — easier to trigger (default 0.7)
                    min_volume=0.3,   # accept quieter voices (default 0.6)
                    start_secs=0.2,
                    stop_secs=0.8,    # wait 0.8s of silence before cutting off (default 0.2)
                )
            ),
        ),
    )

    # Pipeline: audio-in → STT → LLM context → LLM → TTS → audio-out → context update
    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            assistant_aggregator,
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )

    @task.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        """Signal the client the bot is ready, then greet the user in Hindi."""
        await rtvi.set_bot_ready()
        context.add_message({"role": "user", "content": "Please greet the user in Hindi."})
        await task.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info("Client connected")

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        logger.info("Client disconnected — shutting down pipeline")
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)