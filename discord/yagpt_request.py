"""Synchronous Yandex GPT API client used from a worker thread."""

import requests
from config import YANDEX_API_KEY, YANDEX_CLOUD_CATALOG, YANDEX_GPT_MODEL


def yagpt_interact(user_prompt: str) -> str:
    """Request one completion from Yandex GPT.

    Args:
        user_prompt: Prompt text provided by a Discord user.

    Returns:
        Generated response text, or a user-facing error message.
    """
    if not all([YANDEX_API_KEY, YANDEX_CLOUD_CATALOG, YANDEX_GPT_MODEL]):
        return "Сервис Yandex GPT не настроен."
    system_prompt = "Желательно отвечай (по возможности правильно)"
    body = {
        "modelUri": f"gpt://{YANDEX_CLOUD_CATALOG}/{YANDEX_GPT_MODEL}/latest",
        "completionOptions": {
            "stream": False,
            "temperature": 0.6,
            "maxTokens": "2000",
        },
        "messages": [
            {"role": "system", "text": system_prompt},
            {"role": "user", "text": user_prompt},
        ],
    }
    url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Api-Key {YANDEX_API_KEY}",
    }
    try:
        response = requests.post(url, headers=headers, json=body, timeout=30)
        response.raise_for_status()
        answer = response.json()["result"]["alternatives"][0]["message"]["text"]
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        return "Не удалось получить ответ от Yandex GPT."
    return answer or "Yandex GPT вернул пустой ответ."
