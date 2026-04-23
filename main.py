"""
main.py
-------
JARVIS — voice assistant orchestrator.

Architecture:
  - ONE persistent daemon thread owns the wake-word loop (never cancelled).
  - A queue.Queue bridges thread → async event loop cleanly.
  - A ThreadPoolExecutor handles blocking I/O (recording, transcription, LLM).
"""
import asyncio
import logging
import queue
import signal
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from audio_engine import AudioEngine
from llm_handler import JarvisBrain
from executor import execute_command, ExecutionResult

logging.basicConfig(
    level=logging.INFO,
    format="[JARVIS] %(asctime)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Response strings 
FALLBACK_SPEECH = "Sorry, I didn't catch that."
BLOCKED_SPEECH  = "I won't run that — it looks dangerous."
ERROR_SPEECH    = "I tried, but something went wrong on execution."

# ── Thread pool 
THREAD_POOL_SIZE = 4   # bumped to 4: wake + record + transcribe + LLM can overlap


async def _in_executor(executor: ThreadPoolExecutor, fn, *args):
    return await asyncio.get_running_loop().run_in_executor(executor, fn, *args)


# ── Activation pipeline 

async def handle_activation(
    audio: AudioEngine,
    brain: JarvisBrain,
    executor: ThreadPoolExecutor,
) -> None:
    log.info("▶  Wake word confirmed — recording...")

    # 1 ── Record + transcribe
    try:
        user_text: str = await _in_executor(executor, audio.record_and_transcribe)
        user_text = user_text.strip()
    except Exception as exc:
        log.error("Record/transcribe failed: %s", exc)
        await audio.speak("I had trouble hearing you.")
        return

    if not user_text:
        log.warning("Empty transcription — ignoring.")
        return

    log.info("User said: %r", user_text)

    # 2 ── LLM
    try:
        command, speech = await _in_executor(executor, brain.process_input, user_text)
    except Exception as exc:
        log.error("LLM error: %s", exc)
        await audio.speak("My brain hit an error.")
        return

    speech = speech or FALLBACK_SPEECH

    # 3 ── Execute command (if any)
    if command:
        try:
            result: ExecutionResult = await _in_executor(executor, execute_command, command)
            if result.blocked:
                speech = BLOCKED_SPEECH
            elif not result.success:
                speech = ERROR_SPEECH
        except Exception as exc:
            log.error("Executor error: %s", exc)
            speech = ERROR_SPEECH

    # 4 ── Speak
    await audio.speak(speech)


# ── Main 

async def main() -> None:
    log.info("Initialising JARVIS...")

    audio    = AudioEngine()
    brain    = JarvisBrain()
    executor = ThreadPoolExecutor(
        max_workers=THREAD_POOL_SIZE,
        thread_name_prefix="jarvis",
    )

    _assistant_busy = asyncio.Lock()
    shutdown_event  = asyncio.Event()

    # ── Signal handlers 
    def _signal_handler(*_):
        log.info("Shutdown signal received.")
        shutdown_event.set()

    signal.signal(signal.SIGINT,  _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # ── Wake-word bridge 
    # THIS is the fix: one thread, one queue. No timeouts. No zombie threads.
    detection_queue: queue.Queue[bool] = queue.Queue()

    def _wake_word_worker() -> None:
        """
        Persistent daemon thread. Runs the infinite wake-word generator.
        Each detection drops True into the queue for the async loop to pick up.
        Never exits unless the process dies (daemon=True guarantees cleanup).
        """
        log.info("Wake-word worker thread started.")
        try:
            for _ in audio.listen_for_wake_word():
                detection_queue.put(True)
        except Exception as exc:
            log.error("Wake-word worker crashed: %s", exc)
            # Put a sentinel so the main loop can surface the crash
            detection_queue.put(False)

    worker = threading.Thread(
        target=_wake_word_worker,
        name="wake-word-listener",
        daemon=True,   # dies automatically when main process exits
    )
    worker.start()

    log.info("JARVIS is online. Say 'Hey Jarvis'...")

    # ── Event loop ────────────────────────────────────────────────────────────
    while not shutdown_event.is_set():
        try:
            detected = detection_queue.get_nowait()
        except queue.Empty:
            await asyncio.sleep(0.05)
            continue

        if not detected:
            log.error("Wake-word worker thread died — restarting in 2 s.")
            await asyncio.sleep(2.0)
            worker = threading.Thread(
                target=_wake_word_worker, name="wake-word-listener", daemon=True
            )
            worker.start()
            continue

        if _assistant_busy.locked():
            log.debug("Assistant busy — ignoring trigger.")
            continue

        # ← Drain any extra triggers that stacked up while we were deciding
        drained = 0
        while not detection_queue.empty():
            try:
                detection_queue.get_nowait()
                drained += 1
            except queue.Empty:
                break
        if drained:
            log.debug("Drained %d stale wake-word trigger(s).", drained)

        async with _assistant_busy:
            await handle_activation(audio, brain, executor)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)