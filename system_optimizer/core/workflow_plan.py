from __future__ import annotations

from system_optimizer.core.workflow_contracts import WorkflowOptions, WorkflowStepSpan

# Relative user-perceived cost. The values are normalized to 100 at runtime.
_STEP_WEIGHTS: tuple[tuple[str, str, float], ...] = (
    ("auto_cleanup", "cleanup", 8.0),
    ("space_recovery", "space_recovery", 22.0),
    ("print_queue", "print_queue", 3.0),
    ("update_residue", "update_residue", 4.0),
    ("programs", "programs", 7.0),
    ("disk_health", "disk_health", 8.0),
    ("security_scan", "security_scan", 10.0),
    ("performance_test", "performance_test", 18.0),
    ("system_diagnostics", "system_diagnostics", 12.0),
    ("file_analysis", "file_analysis", 18.0),
    ("disk", "disk", 57.0),
    ("selectable", "selectable", 15.0),
)


def build_workflow_plan(options: WorkflowOptions) -> dict[str, WorkflowStepSpan]:
    enabled = [
        (step_name, weight)
        for option_name, step_name, weight in _STEP_WEIGHTS
        if bool(getattr(options, option_name))
    ]
    total_weight = sum(weight for _, weight in enabled) or 1.0
    current = 0.0
    plan: dict[str, WorkflowStepSpan] = {}
    for name, weight in enabled:
        width = weight / total_weight * 100.0
        plan[name] = WorkflowStepSpan(name=name, start=current, width=width)
        current += width
    return plan
