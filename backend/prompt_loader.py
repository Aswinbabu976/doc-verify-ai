from pathlib import Path

PROMPT_DIRECTORY = Path(__file__).resolve().parent / "prompts"


def load_prompt(filename: str) -> str:
    prompt_path = PROMPT_DIRECTORY / filename
    return prompt_path.read_text(encoding="utf-8")