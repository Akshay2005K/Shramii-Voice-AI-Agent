"""Exercise the running React UI against a fresh local FastAPI process in CI."""

import os

from playwright.sync_api import expect, sync_playwright

URL = os.getenv("DEMO_URL", "http://localhost:5173/")


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def send(page, text):
    page.get_by_role("textbox", name="Customer reply").fill(text)
    button(page, "Send reply").click()


def check_voice(browser):
    """Exercise the browser speech callbacks without a microphone or cloud service."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.add_init_script("""
        window.spoken = []
        Object.defineProperty(navigator.mediaDevices, "getUserMedia", {value: async () => ({
            getTracks: () => [{ stop() { window.released = true } }]
        })})
        window.MediaRecorder = class {
            static isTypeSupported() { return true }
            constructor(stream) { this.stream = stream; this.mimeType = "audio/webm" }
            start() { this.state = "recording"; window.released = false }
            stop() {
                this.state = "inactive"
                this.ondataavailable({data: new Blob(["audio"])})
                this.onstop()
            }
        }
        Object.defineProperty(window, "speechSynthesis", {value: {
            speak: u => window.spoken.push([u.lang, u.text]),
            cancel: () => { window.stopped = true }
        }})
    """)
    page.goto(URL)
    # Start a fresh bilingual visit independent of the dashboard restart test.
    page.get_by_role("button", name="Meera Joshi", exact=False).click()
    button(page, "Text").click()
    button(page, "Read replies aloud").click()
    page.wait_for_function("spoken.length >= 2")
    assert page.evaluate("spoken.slice(-2).map(item => item[0])") == ["en-IN", "hi-IN"]
    uploads = []
    def transcribe(route):
        uploads.append(route.request.url)
        route.fulfill(json={"text": "Near Jayanagar Metro Station" if "step=landmark" in route.request.url else "One."})
    page.route("**/api/speech/transcribe**", transcribe)
    button(page, "Record with Groq").click()
    button(page, "Finish & transcribe").wait_for()
    button(page, "Cancel").click()
    assert page.evaluate("released") and not uploads
    send(page, "Hindi")
    button(page, "Record with Groq").click()
    button(page, "Finish & transcribe").click()
    draft = page.get_by_role("textbox", name="Customer reply")
    expect(draft).to_have_value("1")
    assert "language=hi" in uploads[-1]
    button(page, "Record with Groq").click()
    button(page, "Finish & transcribe").wait_for()
    button(page, "Close simulation").click()
    page.wait_for_function("released")
    assert len(uploads) == 1
    page.get_by_role("button", name="Divya Nair", exact=False).click()
    button(page, "Text").click()
    send(page, "1")
    send(page, "Motor noise")
    expect(page.get_by_role("log")).to_contain_text("Which landmark")
    button(page, "Record with Groq").click()
    button(page, "Finish & transcribe").click()
    expect(draft).to_have_value("Near Jayanagar Metro Station")
    assert "language=en" in uploads[-1] and "step=landmark" in uploads[-1]
    send(page, "Near Kalikamba Temple")
    expect(page.get_by_role("log")).to_contain_text("What time slot")
    expect(button(page, "11 AM – 1 PM Full")).to_be_disabled()
    expect(button(page, "9 AM – 11 AM Current booking")).to_be_enabled()
    # The dashboard scenario filled the last 4 PM vacancy. Restarting a call
    # preserves its reservation, so the next customer must use a different slot.
    expect(button(page, "4 PM – 6 PM Full")).to_be_disabled()
    button(page, "2 PM – 4 PM").click()
    expect(page.get_by_text("Simulation complete", exact=False)).to_be_visible()
    page.close()


def check_reviews(browser):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(URL)
    page.get_by_role("button", name="Sanjay Prasad", exact=False).click()
    button(page, "Text").click()
    send(page, "human")
    expect(page.get_by_role("log")).to_contain_text("human review")
    button(page, "Close simulation").click()
    reviews = page.get_by_role("link", name="Reviews (1)")
    reviews.click()
    expect(reviews).to_have_attribute("aria-current", "page")
    button(page, "Review case").click()
    expect(page.get_by_role("log")).to_contain_text("human review")
    button(page, "Back to reviews").click()
    button(page, "Continue review").click()
    page.go_back()
    button(page, "Continue review").click()
    button(page, "Leave for someone else").click()
    page.get_by_role("link", name="Schedule").click()
    page.get_by_role("button", name="Sanjay Prasad · ", exact=False).click()
    button(page, "Start review").click()
    expect(button(page, "Mark as done")).to_be_disabled()
    page.get_by_label("What did you do?").fill("Operator reviewed the customer question.")
    button(page, "Mark as done").click()
    expect(page.get_by_text("Sanjay Prasad's case is done.")).to_be_visible()
    expect(page.get_by_text("No open cases.")).to_be_visible()
    page.get_by_role("link", name="Call queue").click()
    check_next_day(page)
    page.get_by_role("link", name="Call queue").click()
    expect(page.get_by_role("searchbox", name="Search visits")).to_be_visible()
    page.close()


def check_next_day(page):
    """The earlier scenarios filled tomorrow, so the agent offers the day after."""
    observer = page.context.browser.new_page()
    observer.goto(URL)
    for tab in (page, observer):
        tab.get_by_role("button", name="Rohan Kumar", exact=False).click()
        expect(tab.get_by_text("Live updates", exact=True)).to_be_visible()
    button(page, "Text").click()
    for text in ("3", "Not heating", "Near the park", "9 AM"):
        send(page, text)
    log = page.get_by_role("log")
    expect(log).to_contain_text("09:00–11:00 is full tomorrow. Nothing else is free tomorrow.")
    expect(page.get_by_role("button", name="5 · None of these")).to_be_visible()
    # The other tab only learns this through its live channel.
    latest = observer.get_by_role("complementary").get_by_role("paragraph")
    expect(latest.filter(has_text="5 if none of these suit you")).to_be_visible()
    page.get_by_role("button", name="1 · 9 AM – 11 AM").click()
    expect(latest.filter(has_text="Your visit is confirmed for")).to_be_visible()
    observer.wait_for_timeout(1500)  # Long enough for a dropped channel to show.
    expect(observer.get_by_text("Live updates", exact=True)).to_be_visible()
    observer.close()
    expect(page.get_by_text("Simulation complete", exact=False)).to_be_visible()
    button(page, "Close simulation").click()
    page.get_by_role("link", name="Schedule").click()
    days = page.get_by_role("group", name="Day").get_by_role("button")
    expect(page.get_by_text("Rohan Kumar")).to_have_count(0)
    days.nth(1).click()
    expect(page.get_by_text("Rohan Kumar")).to_be_visible()
    expect(page.get_by_text("1 confirmed · 0 provisional · 11 open")).to_be_visible()


def check_phone(browser):
    """Play the phone program's part, so nobody is rung."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(URL)
    page.get_by_role("button", name="Sanjay Prasad", exact=False).click()
    expect(button(page, "Call")).to_be_disabled()
    expect(page.get_by_text("Start the phone program to use Call.")).to_be_visible()

    def phone(route, **data):
        response = page.request.post(URL + "api/phone/" + route, data=data)
        assert response.ok
        return response.json()

    assert phone("next") == {"id": None}
    expect(button(page, "Call")).to_be_enabled()
    button(page, "Call").click()
    expect(button(page, "Call")).to_be_disabled()
    work = phone("next")
    assert work["visit_id"] == "SR-1008"
    phone("progress", id=work["id"], status="ringing")
    expect(page.get_by_text("Ringing the customer…")).to_be_visible()
    phone("progress", id=work["id"], status="failed", message="Exotel refused the call: KYC pending")
    expect(page.get_by_text("KYC pending")).to_be_visible()
    expect(button(page, "Text")).to_be_enabled()  # The visit itself hasn't changed.
    page.close()


def check_dashboard(browser):
    caller = browser.new_page()
    observer = browser.new_page(viewport={"width": 390, "height": 844})
    for page in (caller, observer):
        page.goto(URL)
        expect(page.get_by_text("Live updates", exact=True)).to_be_visible(timeout=15000)

    button(caller, "Text").click()
    send(caller, "Hindi mein baat kijiye")
    button(caller, "1 · पुष्टि करें").click()
    send(caller, "My washing machine is leaking")
    # The closed dialog also contains the transcript. Check the visible card.
    preview = observer.get_by_role("paragraph").filter(has_text="Which landmark is near your home?")
    expect(preview).to_be_visible()
    send(caller, "kalikambha devi ke sannidhi hai")
    send(caller, "mere address tumko patha hai kya?")
    expect(caller.get_by_role("log")).to_contain_text("पूरा पता")
    expect(caller.get_by_role("log")).to_contain_text("किस समय")

    caller.reload()
    button(caller, "Resume text").click()
    expect(caller.get_by_role("log")).to_contain_text("My washing machine is leaking")
    send(caller, "After 3 PM")
    expect(caller.get_by_text("Simulation complete", exact=False)).to_be_visible()
    button(observer, "View text").click()
    expect(observer.get_by_role("log")).to_contain_text("After 3 PM")
    button(observer, "Restart").click()
    expect(caller.get_by_role("log")).not_to_contain_text("After 3 PM")
    expect(caller.get_by_role("log")).to_contain_text("Would you prefer English or Hindi?")
    print("Passed bilingual UI, mobile live updates, address, reload and restart checks.")


if __name__ == "__main__":
    with sync_playwright() as driver:
        chromium = driver.chromium.launch(channel="chrome", headless=True)
        try:
            check_dashboard(chromium)
            check_voice(chromium)
            check_phone(chromium)
            check_reviews(chromium)
        finally:
            chromium.close()
