from playwright.sync_api import sync_playwright
import random
import string
from datetime import datetime
from playwright.sync_api import Page
import time


class SubmitResult:
    SUCCESS = "SUCCESS"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    CAPTCHA_FAILED = "CAPTCHA_FAILED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNKNOWN_FAILURE = "UNKNOWN_FAILURE"


ADD_VRN_PATH = "/api/ClientPortal/Permit/Qr/AddVRN"
REQUIRED_FIELDS = {"vrn", "captchaToken", "qrToken"}


def generate_vrn(fixed: str | None = None) -> str:
    """
    UK plates vary; for PoC either use a fixed VRN or generate a plausible pattern.
    """
    if fixed:
        return fixed.strip().upper()

    letters = "".join(random.choice(string.ascii_uppercase) for _ in range(2))
    year = f"{random.randint(0, 9)}{random.randint(0, 9)}"
    tail = "".join(random.choice(string.ascii_uppercase) for _ in range(3))
    return f"{letters}{year}{tail}"


# Choose which gym to target
def generate_url(selected_gym: str = "beckton"):
    """
    Generate URL to access based on selected gym
    """
    BASE_URL = "https://ihub-insights-prelive-ukpc.azurewebsites.net"
    QR_CODE_PATH = "qr-permit"
    QR_CODE_HASH_BY_GYM = {"beckton": "576f2fc0-50e0-4515-b273-292720e2e142"}
    QUERY_PARAM = {"from": 1759359600000}

    gym_code = QR_CODE_HASH_BY_GYM.get(selected_gym)
    if not gym_code:
        raise ValueError(f"Unknown gym: {selected_gym}")

    # Construct query string from QUERY_PARAM
    query_string = "&".join(f"{k}={v}" for k, v in QUERY_PARAM.items())

    url = f"{BASE_URL}/{QR_CODE_PATH}/{gym_code}?{query_string}"
    return url


# VRN = generate_vrn(fixed="HT65NNE")
SELECTED_GYM = "beckton"
VRN = generate_vrn()
URL = generate_url(SELECTED_GYM)
MAX_RETRIES = 3


def redact_payload(payload: dict) -> dict:
    """
    Don’t print secrets. Keep only structure.
    """
    redacted = dict(payload)
    if "captchaToken" in redacted and isinstance(redacted["captchaToken"], str):
        redacted["captchaToken"] = f"<redacted len={len(redacted['captchaToken'])}>"
    return redacted


def log_add_vrn_request(req):
    if ADD_VRN_PATH in req.url:
        try:
            data = req.post_data_json
            print(
                f">> AddVRN {req.method} {req.url} payload_keys={sorted(list(data.keys()))}"
            )
        except Exception:
            # Sometimes post_data_json can fail if body isn't JSON; still useful to know request happened
            print(f">> AddVRN {req.method} {req.url} (payload not JSON)")


def submit_once(page: Page) -> str:
    page.goto(URL, wait_until="domcontentloaded")

    # Actionability: ensure field is ready
    vrn_input = page.locator('input[name="vrn"]')
    vrn_input.wait_for(state="visible", timeout=30000)
    vrn_input.fill(VRN)

    submit = page.get_by_role("button", name="Submit")
    submit.wait_for(state="visible", timeout=30000)

    # Optional: quick debug
    print("Submit enabled before click:", submit.is_enabled())

    # Expect request + response together
    with page.expect_request(
        lambda req: (ADD_VRN_PATH in req.url and req.method == "POST"), timeout=15000
    ) as req_info, page.expect_response(
        lambda res: (ADD_VRN_PATH in res.url and res.status in (200, 400, 401)),
        timeout=15000,
    ) as res_info:
        submit.click()

    req = req_info.value
    res = res_info.value

    # Parse payload correctly (call the method)
    payload = req.post_data_json
    missing = REQUIRED_FIELDS - set(payload.keys())
    if missing:
        raise RuntimeError(f"AddVRN payload missing fields: {missing}")

    print(f"\n✅ Captured request: {req.method} {req.url}")
    print("✅ Payload (redacted):", redact_payload(payload))
    print("✅ HTTP status:", res.status)

    # Handle response by status
    if res.status == 200:
        # Expect JSON like {"to": "..."}
        try:
            data = res.json()
            expiry = data.get("to")
            print("✅ Added VRN:", VRN, "Valid until:", expiry)
        except Exception as e:
            print("⚠️ 200 OK but JSON parse failed:", e)
            print("Body:", res.text())
        return SubmitResult.SUCCESS

    if res.status == 400:
        # Often "already exists" or validation
        body = res.text()
        print("400 response body:", body)
        if "already exists" in body.lower():
            return SubmitResult.ALREADY_EXISTS
        return SubmitResult.VALIDATION_ERROR

    if res.status == 401:
        # Captcha rejected
        print("401 response body:", res.text())
        print(f"VRN {payload['vrn']} @ ({SELECTED_GYM.upper()}) requires re-entry.")
        # Helpful artifacts for debugging
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        page.screenshot(path=f"captcha-fail-{ts}.png", full_page=True)
        print(f"Saved screenshot captcha-fail-{ts}.png")
        return SubmitResult.CAPTCHA_FAILED

    return SubmitResult.UNKNOWN_FAILURE


with sync_playwright() as p:
    browser = p.chromium.launch(headless=False, slow_mo=200, args=["--start-maximized"])
    context = browser.new_context(viewport=None)
    page: Page = context.new_page()

    page.on("request", log_add_vrn_request)

    attempt = 1
    final_result = SubmitResult.UNKNOWN_FAILURE
    backoff_times = [1, 10, 30]  # in seconds, for attempts 1, 2, 3
    while attempt <= MAX_RETRIES:
        print(
            f"\n--- Attempt {attempt}/{MAX_RETRIES} for gym {SELECTED_GYM} VRN {VRN} ---"
        )
        result = submit_once(page)
        final_result = result
        if result == SubmitResult.CAPTCHA_FAILED and attempt < MAX_RETRIES:
            wait_time = backoff_times[min(attempt - 1, len(backoff_times) - 1)]
            print(
                f"Retrying after captcha failure... Waiting {wait_time} seconds before next attempt."
            )
            time.sleep(wait_time)
            attempt += 1
            continue
        break

    print(f"\nFinal result: {final_result}")
    input("\nPress ENTER to close browser...")
    browser.close()
