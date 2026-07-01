import os
import json
from flask import Flask, send_from_directory
from flask_cors import CORS
from routes.catalise import bp as catalise_bp
from services.catalise_ddl import init_catalise_tables
from db_oracle import get_connection

BASE_DIR = os.path.dirname(__file__)
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


def create_app():
    app = Flask(__name__, static_folder=None)
    CORS(app)

    with get_connection() as conn:
        init_catalise_tables(conn)

    app.register_blueprint(catalise_bp)

    @app.route("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "catalise_integracao.html")

    @app.route("/<path:page>")
    def pages(page):
        return send_from_directory(FRONTEND_DIR, page)

    @app.route("/assets/<path:filename>")
    def assets(filename):
        return send_from_directory(os.path.join(FRONTEND_DIR, "assets"), filename)

    return app


if __name__ == "__main__":
    cfg = json.load(open(os.path.join(BASE_DIR, "config.json"), encoding="utf-8"))
    porta = cfg.get("server", {}).get("porta", 5010)
    app = create_app()
    app.run(host="0.0.0.0", port=porta, debug=True)
