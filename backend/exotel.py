"""Ask Exotel to ring one phone and connect it to the Voicebot flow. Used by backend/phone.py."""
import re

import httpx

SETTINGS = ("EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_SID", "EXOTEL_NUMBER", "EXOTEL_FLOW_ID")
HOSTS = ("api.in.exotel.com", "api.exotel.com")  # Mumbai and Singapore. An account exists in only one.
RING_SECONDS = 30
LONGEST_CALL = 600


class ExotelError(Exception):
    """Exotel refused. The message is safe to show: no keys and no phone numbers."""


def last_digits(number) -> str:
    """Compare phone numbers however they are written: +91, 0 or neither."""
    digits = re.sub(r"\D", "", str(number or ""))
    return digits[-10:] if len(digits) >= 10 else ""


class Exotel:
    def __init__(self, settings: dict, phone: str, transport=None):
        self.settings, self.phone, self.root = settings, phone, None
        self.http = httpx.AsyncClient(auth=(settings["EXOTEL_API_KEY"], settings["EXOTEL_API_TOKEN"]),
                                      timeout=20, transport=transport)

    def reason(self, response: httpx.Response) -> str:
        if response.status_code == 401:
            return "Exotel did not accept the API key, token or SID in backend/.env."
        try:
            text = str(response.json()["RestException"]["Message"])
        except (ValueError, KeyError, TypeError):
            text = f"error {response.status_code}"
        for name in ("EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_SID"):
            text = text.replace(self.settings[name], "[hidden]")
        return "Exotel refused the call: " + re.sub(r"\+?\d[\d -]{6,}\d", "[number]", text)[:200]

    async def login(self):
        """Find the account's region by reading its call list. Rings nobody."""
        for host in HOSTS:
            root = f"https://{host}/v1/Accounts/{self.settings['EXOTEL_SID']}/Calls"
            try:
                response = await self.http.get(root + ".json", params={"PageSize": 1})
            except httpx.HTTPError as error:
                raise ExotelError("Exotel can't be reached. Check the internet connection.") from error
            if response.status_code == 200:
                self.root = root
                return
        raise ExotelError(self.reason(response))

    async def ring(self) -> str | None:
        """Ring the phone and return Exotel's call ID. None means no reply came, so it may still ring."""
        if not self.root:
            await self.login()
        flow = f"http://my.exotel.com/{self.settings['EXOTEL_SID']}/exoml/start_voice/{self.settings['EXOTEL_FLOW_ID']}"
        try:
            response = await self.http.post(self.root + "/connect.json", data={
                "From": "0" + self.phone, "CallerId": "0" + last_digits(self.settings["EXOTEL_NUMBER"]),
                "Url": flow, "CallType": "trans", "TimeOut": RING_SECONDS, "TimeLimit": LONGEST_CALL})
        except httpx.ConnectError as error:
            raise ExotelError("Exotel can't be reached. Check the internet connection.") from error
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            raise ExotelError(self.reason(response))
        try:
            return response.json()["Call"]["Sid"]
        except (ValueError, KeyError, TypeError):
            return None

    async def status(self, sid: str) -> str:
        """Read the call's state: queued, in-progress, completed, busy, no-answer or failed."""
        try:
            response = await self.http.get(f"{self.root}/{sid}.json")
            return response.raise_for_status().json()["Call"]["Status"] or ""
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return ""  # Ask again on the next round.
