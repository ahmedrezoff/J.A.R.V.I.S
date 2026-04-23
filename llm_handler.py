import json
import os
import re
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

SYSTEM_PROMPT = """
You are JARVIS, a hyper-precise Windows CLI automation engine. Your sole purpose is to translate natural language into executable Windows commands.

RULES (NON-NEGOTIABLE):
1. You MUST respond with ONLY a raw JSON object — no markdown, no code fences, no explanation.
2. The JSON object must contain exactly two keys:
   - "command": A single, valid Windows CMD or PowerShell command string. Use `null` if the request cannot be mapped to a command or is ambiguous.
   - "speech": A terse, confident confirmation phrase (≤12 words). Stay in character — you are a sharp, efficient AI assistant.
3. Chain multiple operations with `&&` (CMD) or `;` (PowerShell) where appropriate.
4. Always prefer built-in Windows utilities (cmd.exe, PowerShell, wmic, tasklist, etc.) over third-party tools.
5. Never produce commands that are destructive without explicit user intent (e.g., `rm -rf`, `format`, `del /f /s /q`).
6. If the request is outside your scope (e.g., general knowledge, conversation), set "command" to null and respond concisely in "speech".
7. Do NOT hallucinate flags or options. Only use flags you are certain are valid for the specified Windows version.

OUTPUT SCHEMA (strict):
{"command": "<windows command string or null>", "speech": "<confirmation phrase>"}

EXAMPLES:
User: "Show me running processes"
{"command": "tasklist", "speech": "Fetching all active processes now."}

User: "What's the IP address of this machine?"
{"command": "ipconfig | findstr /i \"IPv4\"", "speech": "Pulling your IPv4 address."}

User: "Create a folder called Projects on the desktop"
{"command": "mkdir \"%USERPROFILE%\\Desktop\\Projects\"", "speech": "Projects folder created on your desktop."}

User: "What is the capital of France?"
{"command": null, "speech": "That's outside my scope. I handle Windows commands only."}
""".strip()


class JarvisBrain:
    def __init__(self):
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "GROQ_API_KEY not found. Ensure it is set in your .env file."
            )

        self.client = Groq(api_key=api_key)
        self.model = "llama-3.1-8b-instant"
        self.conversation_history: list[dict] = []

    def _extract_json(self, raw: str) -> dict:
        """
        Extract JSON from raw LLM output with repair for common mistakes.
        Handles markdown fences + broken quotes.
        """

        # Remove markdown fences if model adds them
        cleaned = re.sub(r"```(?:json)?|```", "", raw).strip()

        # Try direct parse first
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass

        # Attempt structured extraction (more stable regex)
        try:
            command_match = re.search(
                r'"command"\s*:\s*(null|"(?:\\.|[^"\\])*")',
                cleaned,
                re.DOTALL,
            )
            speech_match = re.search(
                r'"speech"\s*:\s*(null|"(?:\\.|[^"\\])*")',
                cleaned,
                re.DOTALL,
            )

            if command_match and speech_match:
                command_raw = command_match.group(1)
                speech_raw = speech_match.group(1)

                command_val = json.loads(command_raw)
                speech_val = json.loads(speech_raw)

                return {"command": command_val, "speech": speech_val}
        except Exception:
            pass

        # Last fallback (very defensive)
        try:
            parts = re.findall(r':\s*(null|"(?:\\.|[^"\\])*")', cleaned)
            if len(parts) >= 2:
                return {
                    "command": json.loads(parts[0]),
                    "speech": json.loads(parts[1]),
                }
        except Exception:
            pass

        raise json.JSONDecodeError("Could not repair JSON", cleaned, 0)

    def process_input(self, user_text: str) -> tuple[str | None, str]:
        """
        Sends user input to Groq LLM and returns (command, speech).
        """

        self.conversation_history.append({"role": "user", "content": user_text})

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    *self.conversation_history,
                ],
                temperature=0.1,
                max_tokens=256,
            )

            raw_output = response.choices[0].message.content.strip()

            self.conversation_history.append(
                {"role": "assistant", "content": raw_output}
            )

            parsed = self._extract_json(raw_output)

            command: str | None = parsed.get("command")
            speech: str = parsed.get("speech", "Done.")

            # Normalize null-like strings
            if isinstance(command, str) and command.lower() in ("null", "none", ""):
                command = None

            return command, speech

        except json.JSONDecodeError as e:
            print(f"[JarvisBrain] JSON parse error: {e}")
            return None, "Formatting error. Try again."

        except Exception as e:
            print(f"[JarvisBrain] Unexpected error: {e}")
            return None, "Something went wrong."

    def reset_history(self) -> None:
        """Clears conversation history."""
        self.conversation_history.clear()