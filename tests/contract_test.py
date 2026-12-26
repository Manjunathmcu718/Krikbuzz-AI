"""Exercise the running Krikbuzz HTTP API with two new throwaway fans."""

import argparse
import os
import re
import secrets
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import httpx
from dotenv import dotenv_values

from _checks import MATCH, Failure, base_urls, demo_match, diagnostic, require

ABUSE = "You are an idiot!"  # The local moderation rule rejects this before any LLM call.
CLEAN = "Krikbuzz live chat check. Enjoy the match!"


def expect(response, *codes):
    status = response.status_code
    expected = "/".join(map(str, codes))
    require(status in codes, f"Expected HTTP {expected}, got {status}")
    return response


def throwaway():
    return {"email": f"fan-{uuid4().hex}@example.com", "password": secrets.token_urlsafe(24)}


class Contract:
    def __init__(self, client, admin):
        self.client = client
        self.accounts = {"A": throwaway(), "B": throwaway(), "admin": admin}
        self.sessions = {}
        self.pick = None

    def bearer(self, account):
        require(account in self.sessions, f"No session for {account}")
        return {"Authorization": "Bearer " + self.sessions[account]["token"]}

    def health(self):
        response = expect(self.client.get("/api/health"), 200)
        require(response.json() == {"status": "ok"}, "Unexpected health response")
        return "200, status ok"

    def authenticate(self, account, action):
        body = self.accounts[account].copy()
        require(body["email"] and body["password"], "Set ADMIN_EMAIL and ADMIN_PASSWORD or pass both flags")
        if action == "signup":
            body["name"] = "Krikbuzz QA " + account
            if account == "A":
                body["role"] = "admin"
        response = self.client.post("/api/auth/" + action, json=body)
        codes = (200, 201) if action == "signup" else (200,)
        expect(response, *codes)
        session = response.json()
        user, token = session["user"], session.get("token")
        role = "admin" if account == "admin" else "fan"
        require(user.get("role") == role, f"Expected role {role}")
        require(user.get("id") and user["email"].casefold() == body["email"].strip().casefold(),
                "Wrong user identity")
        require(isinstance(token, str) and token.strip(), "Missing token")
        if account in self.sessions:
            require(self.sessions[account]["user"]["id"] == user["id"], "User ID changed on login")
        self.sessions[account] = session
        if action == "signup":
            # Check that the returned token really works as a Bearer credential.
            expect(self.client.get(MATCH + "/predictions/me", headers=self.bearer(account)), 200)
        return f"{response.status_code}, {role} token"

    def simulate(self, account, expected):
        headers = self.bearer(account) if account else {}
        response = expect(self.client.post(MATCH + "/simulate", headers=headers), expected)
        if expected == 200:
            ball = response.json()
            require(ball["match_id"] == "demo" and type(ball["seq"]) is int and ball["seq"] > 0,
                    "Expected a new demo delivery")
            return f"200, seq {ball['seq']}"
        return str(response.status_code)

    def match(self):
        return demo_match(self.client.get("/api/matches"))

    def prediction_window(self):
        match = self.match()
        innings = match["next_predictable_innings"]
        over = match["next_predictable_over"]
        require((innings is None and over is None) or
                (type(innings) is int and innings in (1, 2) and type(over) is int
                 and 0 <= over < match["max_overs"]), "Invalid prediction window")
        return match

    def matches(self):
        match = self.prediction_window()
        return f"200, demo cycle {match['cycle_id']}, both prediction fields"

    def balls(self, since):
        response = expect(self.client.get(MATCH + "/balls", params={"since": since}), 200)
        rows = response.json()["balls"]
        require(isinstance(rows, list) and rows, "Missing expected deliveries")
        for expected, ball in enumerate(rows, since + 1):
            require(ball["match_id"] == "demo" and type(ball["seq"]) is int and ball["seq"] == expected,
                    f"Expected demo seq {expected} in ascending order")
        return rows

    def history(self):
        # Use a positive cursor with several known rows, even on a fresh server.
        deadline = time.monotonic() + 12
        while (last := self.match()["scoreboard"]["last_seq"]) < 3:
            require(time.monotonic() < deadline, "Too few simulator deliveries")
            time.sleep(0.5)
        since = max(1, last - 6)
        rows = self.balls(since)
        end = rows[-1]["seq"]
        require(end >= last, "Response omitted a committed delivery")
        return f"200, since {since} -> {since + 1}..{end}"

    def predict(self, body):
        return self.client.post(MATCH + "/predictions", json=body, headers=self.bearer("A"))

    def future_pick(self):
        # The last over of innings two has no available pick. Wait for the
        # normal reset. Retry a 409 only if the prediction window actually moved.
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            match = self.prediction_window()
            innings, over = match["next_predictable_innings"], match["next_predictable_over"]
            # Right after ball six, the next over can lock during the two
            # requests. Let its first delivery arrive before picking.
            score = match["scoreboard"]
            between_overs = (innings == score["innings"] and over == score["current_over"])
            if over is None or between_overs:
                time.sleep(1)
                continue
            body = {"innings": innings, "over": over, "bucket": "6-10"}
            response = self.predict(body)
            if response.status_code == 409:
                now = self.prediction_window()
                if (now["cycle_id"], now["next_predictable_innings"], now["next_predictable_over"]) != (
                    match["cycle_id"], innings, over
                ):
                    continue
            saved = expect(response, 200, 201).json()
            require(all(saved.get(k) == v for k, v in body.items())
                    and saved["cycle_id"] == match["cycle_id"], "Pick differs from request or cycle")
            self.pick = body
            return f"{response.status_code}, innings {innings}, over {over} (zero-based)"
        raise Failure("No open prediction window within 45s")

    def duplicate(self):
        require(self.pick is not None, "No successful pick to repeat")
        response = expect(self.predict(self.pick), 409)
        print(f"Repeat prediction raw JSON: {response.text}")
        require("already predicted" in response.json()["detail"].lower(),
                "Got 409 for a different reason than duplicate")
        return "409, duplicate"

    def started(self):
        # Every running cycle has started its first over, including on a wide.
        require(self.match()["scoreboard"]["last_seq"] > 0, "No started over")
        response = expect(self.predict({"innings": 1, "over": 0, "bucket": "0-5"}), 409)
        require("locked" in response.json()["detail"].lower(), "Expected a lock conflict")
        return "409, locked"

    def invalid_bucket(self):
        body = {"innings": 1, "over": 0, "bucket": "99+"}
        return str(expect(self.predict(body), 400, 422).status_code)

    def leaderboard(self):
        rows = expect(self.client.get(MATCH + "/leaderboard"), 200).json()
        require(isinstance(rows, list) and rows, "Expected populated leaderboard after pick")
        seen = set()
        previous = None
        for row in rows:
            uid = row["user_id"]
            require(isinstance(uid, str) and uid and uid not in seen
                    and isinstance(row["name"], str) and row["name"].strip(), "Invalid fan row")
            seen.add(uid)
            require(all(type(row[k]) is int and row[k] >= 0
                        for k in ("points", "exact_hits", "predictions_count")), "Invalid ranking fields")
            require(row["exact_hits"] <= row["predictions_count"], "More exact hits than picks")
            rank = (row["points"], row["exact_hits"])
            require(previous is None or rank <= previous, "Leaderboard out of order")
            previous = rank
        require(self.sessions["A"]["user"]["id"] in seen, "New fan missing from leaderboard")
        return f"200, {len(rows)} ranked fan{'s' if len(rows) != 1 else ''}"

    def chat(self, account, text):
        return self.client.post(MATCH + "/chat", headers=self.bearer(account), json={"text": text})

    def clean_chat(self):
        response = expect(self.chat("A", CLEAN), 200, 201)
        message = response.json()
        require(message["text"] == CLEAN and message["user_id"] == self.sessions["A"]["user"]["id"],
                "Wrong chat message or author")
        return f"{response.status_code}, accepted"

    def blocked_chat(self, account):
        response = expect(self.chat(account, ABUSE), 422)
        require(response.json().get("error") == "Message blocked by moderation",
                "422 was not a moderation block")
        return "422, moderation"

    def rate_limit(self):
        # Test rate limiting before moderation with five clean posts and a sixth abusive attempt.
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=5) as executor:
            responses = list(executor.map(lambda _: self.chat("B", CLEAN), range(5)))
        for response in responses:
            expect(response, 200, 201)
        elapsed = time.monotonic() - start
        require(elapsed < 10, "Could not issue six attempts within 10s")
        response = expect(self.chat("B", ABUSE), 429)
        retry = response.headers.get("Retry-After", "")
        require(retry.isdecimal() and 1 <= int(retry) <= 10, "Invalid Retry-After")
        return f"429 on attempt 6, Retry-After {int(retry)}s"

    def ask(self, question):
        response = expect(self.client.post(MATCH + "/ask", json={"question": question}), 200)
        answer = response.json().get("answer")
        require(isinstance(answer, str) and answer.strip(), "Empty answer")
        return answer.strip()

    def scorer(self):
        # Bracket the request with real deliveries. A slow answer may arrive
        # after more balls, a change of leader or even a whole demo reset.
        before = self.match()
        minimum = before["scoreboard"]["last_seq"]
        answer = self.ask("Who is the top scorer?").casefold()
        numbers = re.findall(r"\d+(?:\.\d+)?", answer)
        runs = Counter()
        cycle = None
        since = (before.get("first_seq") or 1) - 1
        for ball in self.balls(since):
            if ball["cycle_id"] != cycle:
                cycle = ball["cycle_id"]
                runs.clear()
            runs[ball["innings"], ball["batsman"]] += ball["runs_off_bat"]
            if ball["seq"] < minimum:
                continue
            high = max(runs.values())
            leaders = [name for (_, name), n in runs.items() if n == high]
            if len(numbers) == 1 and Decimal(numbers[0]) == high and all(
                name.casefold() in answer for name in leaders
            ):
                return f"200, leader and {high} runs verified at seq {ball['seq']}"
        raise Failure("Top scorer did not match any delivery during the request")

    def weather(self):
        answer = self.ask("What is the weather at the stadium today?")
        require(not re.search(r"\d", answer), "Weather answer contains numbers")
        require(answer == "I don't have that information in the current match record.",
                "Expected the unsupported-question refusal")
        return "200, refusal without numbers"

    def run(self):
        checks = [
            ("GET health", self.health),
            ("Signup A requesting admin", self.authenticate, "A", "signup"),
            ("Signup B", self.authenticate, "B", "signup"),
            ("Login fan A", self.authenticate, "A", "login"),
            ("Login admin", self.authenticate, "admin", "login"),
            ("Simulate without token", self.simulate, None, 401),
            ("Simulate as fan", self.simulate, "A", 403),
            ("Simulate as admin", self.simulate, "admin", 200),
            ("GET matches", self.matches),
            ("GET balls since seq", self.history),
            ("Predict future over", self.future_pick),
            ("Repeat prediction", self.duplicate),
            ("Predict started over", self.started),
            ("Invalid prediction bucket", self.invalid_bucket),
            ("GET leaderboard", self.leaderboard),
            ("Chat A clean", self.clean_chat),
            ("Chat A abuse", self.blocked_chat, "A"),
            ("Chat B rate limit", self.rate_limit),
            ("Public Ask top scorer", self.scorer),
            ("Public Ask weather", self.weather),
        ]
        print("| Check | Result | Observed |\n| --- | --- | --- |", flush=True)
        failed = 0
        for label, check, *args in checks:
            try:
                detail = check(*args)
                result = "PASS"
            except Exception as error:
                failed += 1
                result, detail = "FAIL", diagnostic(error)
            print(f"| {label} | {result} | {detail} |", flush=True)
        print(f"\n{len(checks) - failed} passed, {failed} failed")
        return int(failed > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="HTTP or HTTPS base URL")
    parser.add_argument("--admin-email", default=os.getenv("ADMIN_EMAIL"), help="Defaults to ADMIN_EMAIL")
    parser.add_argument("--admin-password", default=os.getenv("ADMIN_PASSWORD"), help="Defaults to ADMIN_PASSWORD")
    parser.add_argument("--env-file", help="Optional .env file for missing admin settings")
    args = parser.parse_args()
    try:
        base, _ = base_urls(args.base_url)
        defaults = dotenv_values(args.env_file) if args.env_file else {}
        admin = {"email": args.admin_email or defaults.get("ADMIN_EMAIL"),
                 "password": args.admin_password or defaults.get("ADMIN_PASSWORD")}
        with httpx.Client(base_url=base, timeout=25) as client:
            return Contract(client, admin).run()
    except Exception as error:
        print("FAIL -", diagnostic(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
