"""MediNearby: one Flask app serving pages, the API-first JSON API (the same
one the future mobile app will use) and SQL data."""

from __future__ import annotations

from flask import Flask, request

from .config import Config
from .db import close_db, init_db


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    config = Config.from_env(overrides)
    app.config["MEDINEARBY"] = config
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # prescription photo + JSON
    init_db(config.database_path)

    from .routes import bp
    app.register_blueprint(bp)
    app.teardown_appcontext(close_db)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if response.mimetype == "application/json":
            response.headers["Cache-Control"] = "no-store"
        if request.path.startswith(("/pharmacy", "/rider", "/track/", "/orders", "/product/")):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            response.headers["Cache-Control"] = "no-store, private"
        # CORS only for exact configured origins -- never wildcard, and
        # credentials only ever with a named origin. A native app needs no
        # CORS at all; this is for a future web app on another domain.
        origin = request.headers.get("Origin")
        if origin and origin in config.cors_allowed_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = \
                "Content-Type, Authorization, X-Requested-With"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Vary"] = "Origin"
        return response

    # Role JavaScript is behind the same wall as its page: the customer
    # app's code is not served to a visitor, and a console's code is not
    # served to anyone but that console's role. A plain 404, so the answer
    # does not even confirm the file exists.
    gated_scripts = {
        "/static/js/customer.js": "customer",
        "/static/js/product.js": "customer",
        "/static/js/track.js": "customer",
        "/static/js/my_orders.js": "customer",
        "/static/js/pharmacy.js": "pharmacy",
        "/static/js/rider.js": "rider",
    }

    @app.before_request
    def gate_role_scripts():
        role = gated_scripts.get(request.path)
        if role is not None:
            from . import auth
            user = auth.current_user()
            if user is None or user["role"] != role:
                return "Page not found.", 404

    @app.before_request
    def cors_preflight():
        if request.method == "OPTIONS" and \
                request.headers.get("Origin") in config.cors_allowed_origins:
            return "", 204

    @app.errorhandler(404)
    def not_found(_error):
        from .utils import error_response
        if request.path.startswith("/api/"):
            return error_response("Not found.", 404, "not_found")
        return "Page not found. <a href='/'>Go to MediNearby</a>", 404

    @app.errorhandler(413)
    def too_large(_error):
        from .utils import error_response
        return error_response("That upload is too large (8 MB maximum).",
                              413, "too_large")

    return app
