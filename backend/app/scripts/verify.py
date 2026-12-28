"""Contrôle les sceaux du journal et des références : `python -m app.scripts.verify`.

Avec `--copy fichier.jsonl`, compare aussi le journal à la copie exportée depuis
un SIEM, seul moyen de voir la falsification d'un attaquant root.

Code de sortie 1 si quelque chose a été falsifié, pour un usage en supervision.
"""
import argparse
import json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--copy", type=argparse.FileType("r", encoding="utf-8"),
                        help="événements exportés du SIEM, un objet JSON par ligne")
    args = parser.parse_args()

    from app.integrity.audit import verify_all

    result = verify_all()
    if args.copy:
        from app.export.compare import compare

        result["copy"] = compare(args.copy)
        result["ok"] = result["ok"] and result["copy"]["ok"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
