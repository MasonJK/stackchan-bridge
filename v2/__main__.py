import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from .app import PORT, create_app
from .providers import Settings


if __name__ == "__main__":
    key_source = "environment" if "OPENAI_API_KEY" in os.environ else ".env"
    load_dotenv(Path(__file__).with_name(".env"))
    uvicorn.run(create_app(Settings.from_env(key_source=key_source)), host="127.0.0.1", port=PORT,
                proxy_headers=False, access_log=False)
