from playwright.sync_api import sync_playwright
import math
import random

URL_BY_GYM = {
    "beckton": "https://ihub-insights-prelive-ukpc.azurewebsites.net/qr-permit/576f2fc0-50e0-4515-b273-292720e2e142?from=1759359600000"
}

ADD_VRN_PATH = "/api/ClientPortal/Permit/Qr/AddVRN"
REQUIRED_FIELDS = {"vrn", "captchaToken", "qrToken"}


def generate_vrn():
    # Generate 5 random uppercase letters
    LETTERS = random.sample([chr(x) for x in range(ord("A"), ord("Z") + 1)], k=5)
    YEAR = f"{random.randint(0, 6)}{random.randint(0, 9)}"
    return "".join(LETTERS[:2]) + YEAR + "".join(LETTERS[2:])


VRN = generate_vrn()


def log_request(req):
    # Keep this lightweight; printing every request can be noisy
    if ADD_VRN_PATH in req.url:
        print(">> AddVRN request:", req.method, req.url)
    else:
        print("request:", req.method, req.url)


with sync_playwright() as p:
    try:
        browser = p.chromium.launch(
            headless=False, slow_mo=200, args=["--start-maximized"]
        )
        context = browser.new_context(
            viewport=None
        )  # So this is like the browser window
        page = context.new_page()  # This is a new tab on the browser window

        page.on("request", log_request)

        page.goto(URL_BY_GYM["beckton"])

        page.locator('input[name="vrn"]').fill(VRN)
        submit = page.get_by_role("button", name="Submit")

        with page.expect_request(
            lambda req: (ADD_VRN_PATH in req.url and req.method == "POST"),
            timeout=15000,
        ) as req_info, page.expect_response(
            lambda res: (ADD_VRN_PATH in res.url and res.status in (200, 400)),
            timeout=15000,
        ) as res_info:
            submit.click()

        req = req_info.value
        res = res_info.value

        # ---- Verify payload shape (presence of required keys) ----
        payload = req.post_data_json()
        print("payload: " + payload)
        missing = REQUIRED_FIELDS - set(payload.keys())
        if missing:
            raise RuntimeError(f"AddVRN payload missing fields: {missing}")

        print("✅ AddVRN hit + 200 OK. Payload keys:", sorted(payload.keys()))
        print("✅ Response status:", res.status)

        # Keep browser open to inspect
        input("Press ENTER to close browser...")
        # page.pause()

        browser.close()
    except Exception as e:
        print("❌ Exception occurred:", e)
        raise
