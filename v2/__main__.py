from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from .app import PORT, create_app


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    uvicorn.run(create_app(), host="127.0.0.1", port=PORT, proxy_headers=False, access_log=False)
