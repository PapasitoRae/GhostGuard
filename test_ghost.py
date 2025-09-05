import sys, requests, json

def main():
    if len(sys.argv) < 2:
        print("Usage: python test_ghost.py <JOB_URL> [PORT]")
        print("Example: python test_ghost.py https://boards.greenhouse.io/company/jobs/123456 9000")
        return

    url = sys.argv[1]
    port = sys.argv[2] if len(sys.argv) > 2 else "8000"  # default to 8000 if not given

    endpoint = f"http://127.0.0.1:{port}/analyze_url"
    print(f"Sending to: {endpoint}")

    try:
        r = requests.post(endpoint, json={"url": url}, timeout=40)
        print("Status:", r.status_code)
        try:
            print(json.dumps(r.json(), indent=2))
        except Exception:
            print("Raw response:")
            print(r.text)
    except Exception as e:
        print("Error connecting to server:", e)

if __name__ == "__main__":
    main()
