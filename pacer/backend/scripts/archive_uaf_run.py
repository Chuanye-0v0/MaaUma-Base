"""Retire one local UAF series without entering the game or changing any receipts."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.career_session import BACKEND, PACER, SCENARIOS, run_path, target
from core.career_runtime.device import _owner_path
from core.career_runtime.series import PortraitSeries, unfinished
from core.cut_portable_lease import _lock, hold


def archive_pending(runs, serial, name, round_number, expected_key):
    """Use the same exclusion order as career_session. No Device or Log construction."""
    port = target(serial)
    root = run_path(name, port, runs)
    with _owner_path(runs, serial).open('a+b') as stream:
        _lock(stream)
        try:
            with hold(runs, serial, 'pacer'):
                if run_path(name, port, runs) != root or not (root / 'series.json').is_file():
                    raise ValueError('未找到原批次')

                def load(filename):
                    return json.loads((root / filename).read_bytes())

                # Re-read after taking both locks. An externally killed process can
                # leave status=running, so trust ownership, not that stale label.
                series = PortraitSeries(SimpleNamespace(root=root, load=load),
                                        serial, load('plan.json'), None, resume=True)
                if (series.key != expected_key or series.current()['started'] != round_number
                        or not unfinished(root)):
                    raise ValueError('当前设备、批次或局数已变化')
                marker = root / 'discarded.flag'
                # Readers use only existence. Exclusive creation cannot overwrite
                # a previous archive, even if a second panel had the same dialog.
                with marker.open('x', encoding='utf-8') as out:
                    out.write('user-stopped ' + datetime.now(timezone.utc).isoformat())
        finally:
            _lock(stream, unlock=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--run', required=True)
    parser.add_argument('--round', type=int, required=True)
    parser.add_argument('--plan-key', required=True)
    args = parser.parse_args(argv)
    try:
        port = target(args.serial)
        os.environ.update(UMA_ADB_PORT=str(port), UMA_PUBLIC_ENDPOINT=args.serial,
                          UMA_CUT_PORTABLE_ROOT=str(BACKEND))
        runs = PACER / 'runs' / SCENARIOS['uaf'][1]
        archive_pending(runs, args.serial, args.run, args.round, args.plan_key)
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError, KeyError, IndexError):
        print('未能结束本轮，请检查设备占用和本轮记录后重试。')
        return 2
    print('已结束本轮并保留复盘。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
