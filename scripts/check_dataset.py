"""Phase 0 sanity check: verify the dataset files exist and count observation records.

Run:  python scripts/check_dataset.py
Expected counts: complete/partial/sparse = 1000, corrupt = 60.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
EXPECTED = {"complete": 1000, "partial": 1000, "sparse": 1000, "corrupt": 60}


def main() -> int:
    ok = True
    for name, want in EXPECTED.items():
        path = DATA / "observations" / f"obs_{name}.jsonl"
        if not path.exists():
            print(f"MISSING  {path}")
            ok = False
            continue
        n = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        flag = "OK " if n == want else "BAD"
        ok &= n == want
        print(f"{flag}  obs_{name}.jsonl: {n} records (expected {want})")

    scen = sorted(p for p in (DATA / "scenarios").iterdir() if p.is_dir())
    pairs = [p for p in scen if (p / "old.yaml").exists() and (p / "new.yaml").exists()]
    print(f"{'OK ' if len(pairs) == 14 else 'BAD'}  scenarios with old+new.yaml: {len(pairs)} (expected 14)")
    ok &= len(pairs) == 14

    manifest = DATA / "scenarios" / "manifest.json"
    print(f"{'OK ' if manifest.exists() else 'BAD'}  manifest.json present (harness only)")
    ok &= manifest.exists()

    real = list((DATA / "real_istio_policies").glob("*.yaml"))
    print(f"{'OK ' if len(real) == 27 else 'BAD'}  real Istio policies: {len(real)} (expected 27)")
    ok &= len(real) == 27

    print("DATASET OK" if ok else "DATASET PROBLEM")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
