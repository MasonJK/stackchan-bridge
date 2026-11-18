import uvicorn

if __name__ == "__main__":
    # Bind to loopback only. Never expose the unauthenticated MVP on the internet.
    uvicorn.run("stackchan_bridge.app:app", host="127.0.0.1", port=8765, workers=1)
