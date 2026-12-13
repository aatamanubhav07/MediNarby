"""Start MediNearby locally:  python run.py"""

from app import create_app

app = create_app()

if __name__ == "__main__":
    cfg = app.config["MEDINEARBY"]
    print(f"MediNearby running at http://{cfg.host}:{cfg.port}")
    print("  Customer : /")
    print("  Pharmacy : /pharmacy")
    print("  Rider    : /rider")
    app.run(host=cfg.host, port=cfg.port, debug=cfg.debug)
