import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("server.main:app", host="127.0.0.1", port=int(os.environ.get("SCORA_PORT", "8765")))
