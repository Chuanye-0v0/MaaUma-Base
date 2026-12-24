"""Compatibility entry for saved UAF shortcuts. New callers use career_session."""
from pathlib import Path
import sys
BACKEND=Path(__file__).resolve().parents[1]
if __package__ in (None,''):
    sys.path.insert(0,str(BACKEND))
from scripts import career_session

RUNS=BACKEND.parent/'runs/uaf-cn'
target=career_session.target


def run_path(value,port):
    return career_session.run_path(value,port,RUNS)


def main(argv=None):
    return career_session.main(['--scenario','uaf',*(sys.argv[1:] if argv is None else argv)])


if __name__=='__main__':
    raise SystemExit(main())
