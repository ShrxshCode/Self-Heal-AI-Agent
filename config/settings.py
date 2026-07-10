import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

    @classmethod
    def validate_config(cls):
        if not cls.GEMINI_API_KEY or cls.GEMINI_API_KEY == "AI.Ab8RN6ItKOwr02U8g1zshjgXYztugfqqu9rqiwuAWopWk56TXg":
            raise ValueError(
                "CRITICAL ERROR: GEMINI_API_KEY is missing or unconfigured in your .env file!\n"
                "Please add a valid Gemini API key to proceed."
            )

Settings.validate_config()