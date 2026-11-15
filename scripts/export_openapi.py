import json
from pathlib import Path
from app.main import app

path = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"OpenAPI exportado para {path}")
