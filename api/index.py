"""
The website's backend: a small Flask app.

It has one job: /api/check?condition=asthma runs a live check and sends
back the results as JSON. The pages themselves (HTML, CSS, JavaScript)
live in the public/ folder.

Run it on your own computer with:
    flask --app api/index run
then open http://127.0.0.1:5000
"""

import sys
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request

# Let this file import classify.py, fetch.py and friends from the folder above.
PROJECT_FOLDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_FOLDER))

import fetch  # noqa: E402  (must come after the line above)
import website  # noqa: E402

load_dotenv(PROJECT_FOLDER / ".env")

# On your computer, Flask also serves the pages in public/. On Vercel,
# Vercel serves public/ itself and only sends /api/... requests here.
app = Flask(__name__, static_folder=str(PROJECT_FOLDER / "public"), static_url_path="")


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.get("/api/check")
def check():
    condition = (request.args.get("condition") or "").strip()
    if not 2 <= len(condition) <= 100:
        return jsonify(error="Please type a condition between 2 and 100 characters long."), 400

    try:
        return jsonify(website.live_check(condition))
    except website.TooManyTrials as problem:
        return jsonify(error=(
            f"'{condition}' matches {problem.args[0]:,} trials, which is too many to check live. "
            "Please try something more specific, such as a particular type of the condition."
        )), 422
    except fetch.LookupFailed:
        return jsonify(error=(
            "ClinicalTrials.gov didn't answer, so we couldn't check this condition. "
            "Please try again in a few minutes."
        )), 503
