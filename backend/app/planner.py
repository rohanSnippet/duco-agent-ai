"""Bounded tool selection over an allowlisted, text-free case summary."""
import json
import os

from openai import AsyncOpenAI

INSTRUCTIONS = """Coordinate a fictional insurance claim. Choose one available tool.
Prefer resolving enrollment questions before benefit details. If enough evidence exists,
choose the requested analysis tools in a useful order. Never infer missing values."""
LABELS = {"groq": "Live Groq", "openai": "Live OpenAI"}


async def choose(provider, key, model, snapshot, actions):
    tools = []
    for action, description in actions.items():
        tools.append({"name": action, "description": description, "parameters": {
            "type": "object", "properties": {}, "required": [], "additionalProperties": False}})
    options = {"api_key": key, "timeout": 12, "max_retries": 0}
    if provider == "groq":
        options["base_url"] = "https://api.groq.com/openai/v1"
    async with AsyncOpenAI(**options) as client:
        if provider == "groq":
            reply = await client.chat.completions.create(model=model, messages=[
                {"role": "system", "content": INSTRUCTIONS},
                {"role": "user", "content": json.dumps(snapshot)}],
                tools=[{"type": "function", "function": tool} for tool in tools], tool_choice="required")
            calls = [c.function for c in reply.choices[0].message.tool_calls or []]
        else:
            reply = await client.responses.create(model=model, instructions=INSTRUCTIONS,
                input=json.dumps(snapshot), store=False, tools=[{"type": "function", **t} for t in tools],
                tool_choice="required", parallel_tool_calls=False)
            calls = [c for c in reply.output if c.type == "function_call"]
    if len(calls) != 1 or calls[0].name not in actions or json.loads(calls[0].arguments) != {}:
        raise ValueError("Invalid tool selection")
    return calls[0].name


class TurnPlanner:
    def __init__(self):
        default = "groq" if os.getenv("GROQ_API_KEY") else "openai" if os.getenv("OPENAI_API_KEY") else "offline"
        self.provider = os.getenv("LLM_PROVIDER", default).strip().lower()
        self.key = os.getenv(self.provider.upper() + "_API_KEY") if self.provider in LABELS else None
        self.model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") if self.provider == "groq" else os.getenv("OPENAI_MODEL", "gpt-6.2-sol")
        self.notice = "Configured planner key is missing." if self.provider in LABELS and not self.key else ""
        self.trace = []

    async def select(self, snapshot, actions):
        name = next(iter(actions))
        source = "Deterministic planner"
        if self.key and not self.notice:
            try:
                name = await choose(self.provider, self.key, self.model, snapshot, actions)
                source = LABELS[self.provider]
            except Exception as exc:
                self.notice = f"Live planner unavailable ({type(exc).__name__}). Continued locally."
        self.trace.append({"claim": snapshot["claim"], "planner": source, "tool": name})
        return name
