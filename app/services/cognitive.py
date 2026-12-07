import os
import random
import httpx
from app.schemas.cognitive import CognitivePromptRequest, CognitiveMessageResponse

# Primary Fallback Messages for deterministic test & baseline
FALLBACK_MESSAGES = {
    "HIGH": "You already know exactly how this ends. Close the tab before you regret it.",
    "ELEVATED": "Take a breath. Do you still need to keep scrolling?",
    "NORMAL": "Stay mindful of your time."
}

# Rich Pool of Reality Checks & Grounding Prompts
VISUAL_RELAPSE_FALLBACKS = [
    "You already know exactly how this ends. Close the tab before you regret it.",
    "Don't trade your peace of mind for cheap pixels. Shut it down.",
    "Is this really who you want to be right now? Break the loop.",
    "Take your hands off the screen right now. Lock the phone and stand up.",
    "Go drink a cold glass of water and wash your face. Let the urge pass.",
    "This is just a 3-minute chemical spike. Put the phone face-down and breathe.",
    "Hey—catch yourself. You're on autopilot. Put it down.",
    "Ten minutes from now, you'll be proud you walked away."
]

BEHAVIORAL_DOOMSCROLL_FALLBACKS = [
    "Take a breath. Do you still need to keep scrolling?",
    "Are you looking for something specific, or just scrolling out of habit?",
    "Pause for a moment. What are you looking to feel right now?",
    "Check in with yourself before you dive back in.",
    "Give your eyes a rest. Is this giving you what you actually came here for?"
]

class CognitiveInterventionService:
    """Generates reflective intervention copy via OpenRouter using abstract metadata only."""

    def __init__(self, api_key: str | None = None, model: str = "liquid/lfm-2.5-2.6b:free"):
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.model = model

    def _get_fallback(self, req: CognitivePromptRequest) -> str:
        return FALLBACK_MESSAGES.get(req.risk_level, FALLBACK_MESSAGES["NORMAL"])

    async def generate_message(self, req: CognitivePromptRequest) -> CognitiveMessageResponse:
        fallback = self._get_fallback(req)
        
        if not self.api_key:
            return CognitiveMessageResponse(message=fallback, source="fallback")

        is_visual = req.trigger == "sustained_visual_risk" or req.risk_level == "HIGH"
        
        if is_visual:
            system_prompt = (
                "You are an empathetic, grounded friend helping someone snap out of an impulsive explicit/NSFW screen trance. "
                "Write exactly ONE punchy, direct reality check encouraging them to lock their phone and walk away. "
                "Do not be polite or soft, but never preach, guilt-trip, or use religious language. Speak like a candid friend."
            )
        else:
            system_prompt = (
                "You are a calm, mindful companion helping someone interrupt a mindless doomscrolling loop. "
                "Write exactly ONE short, reflective sentence questioning if they really need to keep scrolling. "
                "Be gentle, grounding, and clear."
            )

        user_prompt = (
            f"Risk Level: {req.risk_level}\n"
            f"Trigger Type: {req.trigger}\n"
            f"Intervention Style: {req.intervention_style}\n"
            f"Maximum sentences: {req.max_sentences}"
        )

        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                        "HTTP-Referer": "https://github.com/jeda-project",
                        "X-Title": "JEDA Companion"
                    },
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "max_tokens": 60,
                        "temperature": 0.7
                    }
                )
                if res.status_code == 200:
                    data = res.json()
                    msg = data["choices"][0]["message"]["content"].strip().strip('"')
                    return CognitiveMessageResponse(message=msg, source="ai")
        except Exception:
            pass

        return CognitiveMessageResponse(message=fallback, source="fallback")

