"""Flask application factory for Ather SmartRide."""

import sqlite3
from flask import Flask, jsonify, render_template, request

from config import Config
from smartride.db import close_db, init_db
from smartride.routes.api import api_bp
from smartride.routes.pages import pages_bp


def create_app(config_class=Config) -> Flask:
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    app.config.from_object(config_class)

    # Register teardown and initialize SQLite schema + idempotent demo seed
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    # Register blueprints
    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    @app.context_processor
    def inject_globals():
        from smartride.services.telemetry_service import get_profile

        try:
            profile = get_profile()
        except sqlite3.Error:
            profile = {}
        return {
            "app_name": app.config["APP_NAME"],
            "app_version": app.config["APP_VERSION"],
            "app_phase": app.config["APP_PHASE"],
            "demo_mode": app.config["DEMO_MODE"],
            "nav_profile": profile,
        }

    @app.errorhandler(404)
    def handle_404(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Endpoint not found.", "status": 404}), 404
        return render_template("errors/404.html", page_title="Page Not Found"), 404

    @app.errorhandler(500)
    def handle_500(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error.", "status": 500}), 500
        return render_template("errors/500.html", page_title="Server Error"), 500

    @app.errorhandler(sqlite3.Error)
    def handle_db_error(err):
        app.logger.exception("SQLite error occurred: %s", err)
        if request.path.startswith("/api/"):
            return jsonify({"error": "Database operation failed.", "status": 500}), 500
        return render_template("errors/500.html", page_title="Database Error"), 500

    return app
