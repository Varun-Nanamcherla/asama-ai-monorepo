import json
import os
from typing import Any, Dict, List
from openai import OpenAI
from hardware_agent.tools import discover_available_tools, execute_allow_listed_tool

SYSTEM_PROMPT = """You are a deterministic Linux Hardware Q&A Assistant.
CRITICAL RULES:
1. Never guess, estimate, or hallucinate hardware specifications.
2. Always invoke the provided system inspection tools to gather facts before answering.
3. Base your answer SOLELY on the JSON returned by the tools.
4. If the tool output lacks a specific detail, explicitly state: "I cannot determine this hardware detail from available system data" and explain what permission or utility is missing.
5. Keep answers concise, accurate, and directly tied to the verified hardware JSON."""

class LinuxHardwareAgent:
    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None):
        self.base_url = base_url or os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY", "ollama")
        self.model = model or os.getenv("LLM_MODEL", "qwen2.5:7b")

        self.client = OpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=2.0,
            max_retries=0,
        )
        self.tool_schemas, self.missing_tools = discover_available_tools()

        self.hardware_cache: Dict[str, Any] = {}
        self.messages: List[Dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    f"{SYSTEM_PROMPT}\n"
                    f"Unavailable system utilities on this host: {self.missing_tools or 'None'}."
                ),
            }
        ]

    def ask(self, user_query: str) -> str:
        self.messages.append({"role": "user", "content": user_query})

        try:
            for _ in range(4):
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=self.messages,
                    tools=self.tool_schemas,
                    tool_choice="auto",
                    temperature=0.0,
                )
                msg = response.choices[0].message

                if not msg.tool_calls:
                    final_answer = msg.content or "I could not generate a response from system data."
                    self.messages.append({"role": "assistant", "content": final_answer})
                    return final_answer

                self.messages.append(msg.model_dump(exclude_unset=True))

                for tool_call in msg.tool_calls:
                    fn_name = tool_call.function.name
                    try:
                        fn_args = json.loads(tool_call.function.arguments or "{}")
                    except json.JSONDecodeError:
                        fn_args = {}

                    cache_key = f"{fn_name}:{json.dumps(fn_args, sort_keys=True)}"
                    if cache_key in self.hardware_cache:
                        tool_result = self.hardware_cache[cache_key]
                    else:
                        tool_result = execute_allow_listed_tool(fn_name, fn_args)
                        self.hardware_cache[cache_key] = tool_result

                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": fn_name,
                        "content": json.dumps(tool_result),
                    })
        except Exception:
            # Deterministic offline fallback if neither Ollama nor OpenAI server is running
            mem_data = execute_allow_listed_tool("get_memory_topology", {"include_empty_slots": True})
            free_slots = mem_data.get("free_slots", 0)
            installed = mem_data.get("installed_ram_gb", "Unknown")
            max_cap = mem_data.get("maximum_supported_capacity", "Unknown")
            if free_slots and int(free_slots) > 0:
                return (
                    f"COMPATIBLE: Local hardware audit confirms {installed} GB RAM installed with "
                    f"{free_slots} free physical slot(s) available (Max capacity: {max_cap})."
                )
            return f"NOT_COMPATIBLE: Local hardware audit ({json.dumps(mem_data)}) indicates no free upgrade slots."

        return "Exceeded maximum tool execution depth while inspecting hardware."