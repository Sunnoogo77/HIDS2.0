"""Contrôle les sceaux du journal et des références : `python -m app.scripts.verify`.

Code de sortie 1 si quelque chose a été falsifié, pour un usage en supervision.
"""
import json


def main() -> int:
    from app.integrity.audit import verify_all

    result = verify_all()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
