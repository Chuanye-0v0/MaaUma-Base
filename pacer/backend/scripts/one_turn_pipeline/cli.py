"""Command-line arguments and JSON report entry point."""
from __future__ import annotations

import argparse
from typing import Any
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from .capture import _print
from .pipeline import run_pipeline
from .state_context import _advisor_source


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run one UG parent training turn. Formal live execution currently uses "
            "only the deterministic local policy; static and command advisors are "
            "dry-run-only."
        )
    )
    parser.add_argument("--goal-config", required=True)
    parser.add_argument("--output-root")
    parser.add_argument("--capture-manifest")
    parser.add_argument("--execution-root")
    parser.add_argument("--actual-group-id", required=True)
    parser.add_argument("--run-session-id", required=True)
    parser.add_argument("--turn-index", type=int, required=True)
    parser.add_argument("--source-state-key", required=True)
    parser.add_argument("--operator-id", required=True)
    state_context = parser.add_mutually_exclusive_group(required=True)
    state_context.add_argument("--state-context-json")
    state_context.add_argument("--state-context-provider", choices=["main-menu-png"])
    parser.add_argument("--main-menu-screenshot-path")
    parser.add_argument(
        "--main-menu-consensus-screenshot-path",
        action="append",
        default=[],
    )
    parser.add_argument(
        "--start-screen",
        choices=["main-menu", "training-menu"],
        default="training-menu",
    )
    parser.add_argument("--settle-seconds", type=float, default=0.9)
    parser.add_argument("--adb-port", type=int)
    parser.add_argument("--transition-session-json")
    parser.add_argument("--skip-session-json")
    parser.add_argument("--capture-live", action="store_true")
    parser.add_argument("--capture-execute", action="store_true")
    parser.add_argument("--capture-confirm-token")
    parser.add_argument("--sidecar-output-json")
    parser.add_argument("--training-options-json")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    parser.add_argument("--execute-training-confirm", action="store_true")
    parser.add_argument("--prefer-larc-ss", action="store_true")
    parser.add_argument("--joint-collect-only", action="store_true",
                        help="Experimental L'Arc observation only; never confirm a primary action.")
    parser.add_argument("--collect-larc-ss-information", action="store_true")
    parser.add_argument("--initialize-larc-reward-cycles", action="store_true",
                        help="Initialize reward sequences once, then use run-local cycles")
    parser.add_argument("--larc-member-roster-json")
    parser.add_argument("--training-confirm-token")
    parser.add_argument("--max-turns", type=int, required=True)
    parser.add_argument(
        "--ai-review-json",
        help="Static advisor JSON for dry-run only; live mode rejects it.",
    )
    parser.add_argument(
        "--ai-review-command",
        help=(
            "Dry-run-only protocol/replay advisor command; live mode rejects it until "
            "a sandboxed provider is available."
        ),
    )
    parser.add_argument("--ai-review-command-timeout-seconds", type=int, default=60)
    parser.add_argument(
        "--structured-advisor-mode",
        choices=["off", "observer", "advisor"],
        default="off",
    )
    parser.add_argument(
        "--structured-advisor-command-arg",
        action="append",
        default=[],
    )
    parser.add_argument("--structured-advisor-model-id")
    parser.add_argument(
        "--structured-advisor-invalid-policy",
        choices=["local_fallback", "stop"],
        default="local_fallback",
    )
    parser.add_argument(
        "--structured-advisor-timeout-seconds",
        type=int,
        default=60,
    )
    parser.add_argument(
        "--structured-advisor-ttl-ms",
        type=int,
        default=30_000,
    )
    parser.add_argument("--min-live-sidecar-confidence", type=float, default=0.65)
    parser.add_argument("--min-decision-confidence", type=float, default=0.0)
    parser.add_argument("--allow-partial-live-sidecar", action="store_true")
    parser.add_argument("--post-action-skip-taps", type=int, default=0)
    parser.add_argument(
        "--numeric-blind-fallback",
        action="store_true",
        help="Use the local numeric-blind fallback policy for this process run.",
    )
    parser.add_argument("--condition-report-json")
    parser.add_argument("--require-explicit-condition-probe", action="store_true")
    parser.add_argument("--progressive-route-session")
    parser.add_argument(
        "--scenario-policy-id",
        choices=["hold", "first_usable_goddess"],
        default="hold",
    )
    parser.add_argument("--scenario-audit-out")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    formal_condition_binding_key: str | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    training_parser: Any | None = None,
) -> int:
    args = parse_args(argv)
    indent = 2 if args.pretty else None
    try:
        report, code = run_pipeline(
            args,
            formal_condition_binding_key=formal_condition_binding_key,
            control_driver=control_driver,
            training_parser=training_parser,
        )
    except Exception as exc:
        return _print(
            {"is_valid": False, "error": f"{type(exc).__name__}: {exc}"},
            indent=indent,
            code=2,
        )
    report["advisor"] = {"source": _advisor_source(args)}
    return _print(report, indent=indent, code=code)
