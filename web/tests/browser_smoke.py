"""Exercise the running React UI against a fresh local FastAPI process in CI."""

from playwright.sync_api import expect, sync_playwright

URL = "http://localhost:5173/"


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def send(page, text):
    page.get_by_role("textbox", name="Customer reply").fill(text)
    button(page, "Send reply").click()


def check_dashboard(browser):
    caller = browser.new_page()
    observer = browser.new_page(viewport={"width": 390, "height": 844})
    for page in (caller, observer):
        page.goto(URL)
        expect(page.get_by_text("Live updates", exact=True)).to_be_visible(timeout=15000)

    button(caller, "Simulate call").click()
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
    button(caller, "Resume simulation").click()
    expect(caller.get_by_role("log")).to_contain_text("My washing machine is leaking")
    send(caller, "After 3 PM")
    expect(caller.get_by_text("Simulation complete", exact=False)).to_be_visible()
    button(observer, "Review simulation").click()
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
        finally:
            chromium.close()
