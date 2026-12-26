"""A small OpenAI application with a fixed local reply and synthetic token usage.

Run it with or without TraceMeter. No network access or API key is needed.
"""

import httpx
from openai import OpenAI


def reply(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "resp_example",
            "object": "response",
            "created_at": 1,
            "status": "completed",
            "model": "gpt-4o",
            "output": [
                {
                    "id": "msg_example",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {"type": "output_text", "text": "Your order shipped.", "annotations": []}
                    ],
                }
            ],
            "usage": {"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200},
        },
    )


with OpenAI(
    api_key="offline-example",
    base_url="https://example.invalid/v1",
    http_client=httpx.Client(transport=httpx.MockTransport(reply)),
) as client:
    response = client.responses.create(model="gpt-4o", input="Summarize the order update.")
    print(response.output_text)
