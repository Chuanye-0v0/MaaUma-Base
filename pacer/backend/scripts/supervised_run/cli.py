"""Command-line arguments and JSON report entry point."""
from __future__ import annotations

import argparse
from core.auto_trainer.condition_gate import ConditionProbePolicy
from .paths import ROOT
from .provider import _advisor_source
from .route_io import _print
from .supervisor import run_supervised


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    indent = 2 if args.pretty else None
    try:
        report, code = run_supervised(args)
    except Exception as exc:
        return _print(
            {"is_valid": False, "status": "error", "error": f"{type(exc).__name__}: {exc}"},
            indent=indent,
            code=2,
        )
    advisor_report = {"source": _advisor_source(args)}
    contract_sha256 = getattr(
        args,
        "deepseek_two_run_trial_contract_sha256",
        None,
    )
    if contract_sha256:
        advisor_report["trial"] = {
            "trial_id": args.deepseek_two_run_trial_id,
            "role": args.deepseek_two_run_trial_role,
            "contract_sha256": contract_sha256,
        }
    report["advisor"] = advisor_report
    return _print(report, indent=indent, code=code)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Supervised UG parent training runner. Formal live execution currently uses "
            "only the deterministic local policy; static and command advisors are "
            "dry-run-only."
        )
    )
    parser.add_argument("--goal-config", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--run-session-id", required=True)
    parser.add_argument("--operator-id", required=True)
    parser.add_argument("--consumed-terminal-handoff")
    parser.add_argument("--expected-consumed-terminal-handoff-sha256")
    parser.add_argument("--terminal-skill-lifecycle-root")
    parser.add_argument("--expected-terminal-skill-lifecycle-root-sha256")
    parser.add_argument("--external-terminal-skill-handoff")
    parser.add_argument("--expected-external-terminal-skill-handoff-sha256")
    parser.add_argument("--allow-career-end-finish-after-skill-handoff", action="store_true")
    parser.add_argument("--dashboard-run-dir")
    parser.add_argument(
        "--career-goal-ledger-json",
        help=(
            "Persistent run-bound career goal ledger. Defaults to the current "
            "output root; set this when rotating evidence output directories."
        ),
    )
    parser.add_argument(
        "--skip-session-json",
        help="Persistent run-bound skip state used when rotating evidence output directories.",
    )
    parser.add_argument(
        "--route-transition-json",
        help="Persistent run-bound route transition state used when rotating evidence output directories.",
    )
    parser.add_argument("--dashboard-display-title", default="当前大师杯育成")
    parser.add_argument("--dashboard-display-subtitle", default="进行中")
    parser.add_argument(
        "--race-calendar-json",
        default=str(ROOT / "data" / "race_calendar" / "cn_standard_v1.json"),
    )
    parser.add_argument("--race-plan-json")
    parser.add_argument("--recover-career-goal-from-main-menu", action="store_true",
                        help="Recover the current named goal only from this run's fresh main-menu provider.")
    state_context = parser.add_mutually_exclusive_group(required=True)
    state_context.add_argument("--state-context-json")
    state_context.add_argument(
        "--state-context-pattern",
        help="Per-turn context path pattern, for example state_context_turn{turn_index}.json.",
    )
    state_context.add_argument("--state-context-provider", choices=["main-menu-png"])
    parser.add_argument("--start-turn-index", type=int, default=1)
    parser.add_argument("--max-training-turns", type=int, required=True)
    parser.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    parser.add_argument(
        "--route-engine",
        choices=["legacy", "progressive"],
        default="legacy",
    )
    parser.add_argument("--progressive-run-id")
    parser.add_argument("--progressive-session")
    parser.add_argument("--progressive-transition-packet")
    parser.add_argument("--progressive-frame-trace")
    parser.add_argument("--progressive-frame-trace-sha256")
    parser.add_argument("--progressive-max-directives", type=int, default=2)
    parser.add_argument(
        "--progressive-recovery",
        choices=["disabled"],
        default="disabled",
    )
    parser.add_argument(
        "--start-screen",
        choices=["main-menu", "training-menu"],
        default="training-menu",
    )
    parser.add_argument("--adb-port", type=int)
    parser.add_argument("--capture-live", action="store_true")
    parser.add_argument("--capture-execute", action="store_true")
    parser.add_argument("--capture-confirm-token")
    parser.add_argument("--collect-larc-ss-information", action="store_true")
    parser.add_argument(
        "--enable-explicit-condition-probe",
        action="store_true",
        help="Formal-live only: require a verified condition-details probe before each turn.",
    )
    parser.add_argument(
        "--condition-probe-policy",
        choices=[policy.value for policy in ConditionProbePolicy],
    )
    parser.add_argument("--condition-audit-interval", type=int, default=6)
    parser.add_argument("--condition-probe-confirm-token")
    parser.add_argument(
        "--condition-triggered-recovery",
        action="store_true",
        help=(
            "One action only: re-probe when triggered authority cache is missing; "
            "disabled by default."
        ),
    )
    parser.add_argument("--execute-training-confirm", action="store_true")
    parser.add_argument("--training-confirm-token")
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
    parser.add_argument("--deepseek-two-run-trial-contract")
    parser.add_argument(
        "--deepseek-two-run-trial-role",
        choices=["observer", "advisor"],
    )
    parser.add_argument("--min-live-sidecar-confidence", type=float, default=0.65)
    parser.add_argument("--min-decision-confidence", type=float, default=0.0)
    parser.add_argument("--allow-partial-live-sidecar", action="store_true")
    parser.add_argument(
        "--numeric-blind-fallback",
        action="store_true",
        help="Use the local numeric-blind fallback policy for this process run.",
    )
    _add_route_options(parser)
    return parser.parse_args(argv)


def _add_route_options(parser):
    parser.add_argument("--advance-between-turns", action="store_true")
    parser.add_argument("--advance-after-final-action", action="store_true")
    parser.add_argument("--advance-execute", action="store_true")
    parser.add_argument("--advance-confirm-token")
    parser.add_argument("--advance-post-wait-freeze-poll-seconds", type=float)
    parser.add_argument("--advance-post-wait-freeze-timeout-seconds", type=float)
    parser.add_argument("--advance-post-wait-freeze-stable-frames", type=int)
    parser.add_argument("--advance-post-wait-freeze-max-frame-diff", type=float)
    parser.add_argument("--allow-terminal-skill-entry", action="store_true")
    parser.add_argument("--terminal-skill-entry-settle-seconds", type=float, default=1.0)
    parser.add_argument("--allow-team-formation-confirm", action="store_true")
    parser.add_argument("--allow-return-main-menu-from-training", action="store_true")
    parser.add_argument("--allow-startup-promo-skip", action="store_true")
    parser.add_argument(
        "--allow-unbound-goal-summary-continue",
        action="store_true",
        help=(
            "Allow one revalidated, exact-action goal-summary continue when "
            "structured next-goal binding abstains."
        ),
    )
    parser.add_argument("--advance-max-steps", type=int, default=12)
    parser.add_argument("--race-route-between-turns", action="store_true")
    parser.add_argument("--race-route-execute", action="store_true")
    parser.add_argument("--race-route-confirm-token")
    parser.add_argument("--race-route-max-steps", type=int, default=30)
    parser.add_argument("--inspect-current-count-races", action="store_true",
                        help="Inspect the current bound-count race list and return; never train or enter a race.")
    parser.add_argument("--inspection-resume-report")
    parser.add_argument("--inspection-resume-report-sha256")
    parser.add_argument("--count-race-previous-training-report")
    parser.add_argument("--count-race-previous-invocation")
    parser.add_argument("--count-race-post-training-route-report")
    parser.add_argument("--count-race-zero-action-report")
    parser.add_argument("--count-race-inspection-report")
    parser.add_argument("--count-race-history-json", help="Original prior count result and return-to-main evidence paths.")
    parser.add_argument("--count-race-resume-report")
    parser.add_argument("--count-race-resume-report-sha256")
    parser.add_argument("--count-race-restart-evidence")
    parser.add_argument("--count-race-restart-evidence-sha256")
    parser.add_argument("--race-scene-wait-limit", type=int, default=5)
    parser.add_argument("--allow-enter-race", action="store_true")
    parser.add_argument("--allow-enter-race-from-main-menu", action="store_true")
    parser.add_argument("--allow-fan-goal-recommended-race", action="store_true")
    parser.add_argument("--allow-select-visible-g1", action="store_true")
    parser.add_argument("--allow-scan-race-list-for-g1", action="store_true")
    parser.add_argument("--allow-leave-race-list", action="store_true")
    parser.add_argument("--allow-leave-race-detail", action="store_true")
    parser.add_argument("--allow-confirm-race", action="store_true")
    parser.add_argument("--allow-quick-result", action="store_true")
    parser.add_argument("--allow-skip-race-scene", action="store_true")
    parser.add_argument("--allow-result-continue", action="store_true")
    parser.add_argument("--allow-locked-race-entry", action="store_true")
    parser.add_argument(
        "--allow-grand-masters-final-race-confirm",
        action="store_true",
    )
    parser.add_argument("--event-choice-between-turns", action="store_true")
    parser.add_argument("--event-choice-execute", action="store_true")
    parser.add_argument("--event-choice-confirm-token")
    parser.add_argument("--event-choice-max-steps", type=int, default=1)
    parser.add_argument("--event-formal-generation", type=int, default=1)
    parser.add_argument("--run-trainee-authority-json")
    parser.add_argument("--allow-choose-event", action="store_true")
    parser.add_argument("--event-choice-selection", choices=["top", "bottom"], default="top")
    parser.add_argument("--speed-toggle-between-turns", action="store_true")
    parser.add_argument("--speed-toggle-execute", action="store_true")
    parser.add_argument("--speed-toggle-confirm-token")
    parser.add_argument("--route-max-cycles", type=int, default=12)
    parser.add_argument("--route-before-first-turn", action="store_true")
    parser.add_argument("--verify-ready-after-advance", action="store_true")
    parser.add_argument("--ready-recheck-delay-seconds", type=float, default=0.0)
    parser.add_argument("--post-action-skip-taps", type=int, default=0)
    parser.add_argument("--settle-seconds", type=float, default=0.9)
    parser.add_argument("--pretty", action="store_true")
