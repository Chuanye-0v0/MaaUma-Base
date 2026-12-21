"""Single list shared by public staging, the offline issuer and extension verification."""


def extension_files() -> tuple[str, ...]:
    return (
        "scripts/cut_farming.py",
        "scripts/cut_farming_parts/__init__.py",
        "scripts/cut_farming_parts/attempts.py",
        "scripts/cut_farming_parts/diagnostics.py",
        "scripts/cut_farming_parts/panel_execution.py",
        "scripts/career_sieve_cycle.py",
        "core/auto_trainer/cut_race_freeze_recovery.py",
        "core/auto_trainer/cut_screenshot_lifecycle.py",
        "core/auto_trainer/cut_character_event.py",
        "core/auto_trainer/cut_benchmark.py",
        "core/auto_trainer/larc_ss_sieve.py",
    )
