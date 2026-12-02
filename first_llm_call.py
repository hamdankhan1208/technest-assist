import os
import sys
from contextvars import ContextVar

from groq import Groq, GroqError
from ollama import chat

from observability import sanitize_trace_value, trace_observation

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")
_LAST_PROVIDER: ContextVar[str | None] = ContextVar("last_llm_provider", default=None)
MESSAGES = [
    {
        "role": "user",
        "content": (
            "You are helping build TechNest Assist, an assistant for a "
            "technology retailer. In two short sentences, explain what "
            "you can help a customer with."
        ),
    }
]


def get_last_provider() -> str | None:
    """Return the provider that produced the latest response in this context."""

    return _LAST_PROVIDER.get()


def _ollama_response(messages):
    with trace_observation(
        name="generate-response",
        as_type="generation",
        input=messages,
        model=OLLAMA_MODEL,
        metadata={"provider": "ollama"},
    ) as observation:
        response = chat(
            model=OLLAMA_MODEL,
            messages=messages,
        )
        content = response.message.content or ""
        _LAST_PROVIDER.set("ollama")
        if observation is not None:
            usage = {
                "input": getattr(response, "prompt_eval_count", 0),
                "output": getattr(response, "eval_count", 0),
            }
            observation.update(
                output={"content": sanitize_trace_value(content)},
                usage_details={key: value for key, value in usage.items() if value},
            )
    return content


def generate_response(messages):
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        print("GROQ_API_KEY is unset; using Ollama.", file=sys.stderr)
        return _ollama_response(messages)

    try:
        with trace_observation(
            name="generate-response",
            as_type="generation",
            input=messages,
            model=GROQ_MODEL,
            metadata={"provider": "groq"},
        ) as observation:
            response = Groq(api_key=api_key).chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or ""
            _LAST_PROVIDER.set("groq")
            if observation is not None:
                usage = getattr(response, "usage", None)
                observation.update(
                    output={"content": sanitize_trace_value(content)},
                    usage_details=(
                        {
                            "input": usage.prompt_tokens,
                            "output": usage.completion_tokens,
                        }
                        if usage is not None
                        else None
                    ),
                )
    except GroqError as error:
        print(
            f"Groq request failed ({type(error).__name__}); falling back to Ollama.",
            file=sys.stderr,
        )
        return _ollama_response(messages)

    return content


def main() -> None:
    print(generate_response(MESSAGES))


if __name__ == "__main__":
    main()
