"""Start the Helping Desk website.

    python run.py

Then open http://localhost:3000 in a browser. Stop the server with Ctrl+C.
"""

import os

import uvicorn

from app import config

if __name__ == "__main__":
    # 127.0.0.1 = only this computer. Set HOST=0.0.0.0 in .env to open the site
    # from other devices in the same network.
    host = os.getenv("HOST") or "127.0.0.1"
    print(f"Helping Desk is starting at http://localhost:{config.PORT}")
    uvicorn.run("app.main:app", host=host, port=config.PORT,
                reload=config.env_bool("RELOAD", False))
