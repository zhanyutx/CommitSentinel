"""Human-in-the-loop interaction helpers."""

from __future__ import annotations

from typing import Literal

from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field, model_validator
from rich.console import Console
from rich.prompt import IntPrompt, Prompt

from commitsentinel.models.findings import AllFindings, Override
from commitsentinel.graph.nodes.verdict import visible_indexed_issues
from commitsentinel.graph.state import CommitSentinelState, collect_findings_from_state, deserialize_overrides


class HumanInterruptIssue(BaseModel):
    display_index: int
    target_agent: str
    target_issue_index: int
    file: str
    line: int | None = None
    category: str
    description: str
    severity: str


class HumanInterruptPayload(BaseModel):
    issues: list[HumanInterruptIssue] = Field(default_factory=list)


class HumanResumeAction(BaseModel):
    action: Literal["continue", "dismiss", "add_context"]
    target_agent: str | None = None
    target_issue_index: int | None = None
    context_note: str | None = None

    @model_validator(mode="after")
    def validate_action(self) -> "HumanResumeAction":
        if self.action == "dismiss":
            if self.target_agent is None or self.target_issue_index is None:
                raise ValueError("dismiss requires target_agent and target_issue_index")
        if self.action == "add_context":
            if not self.context_note or not self.context_note.strip():
                raise ValueError("add_context requires non-empty context_note")
        return self


def build_human_interrupt_payload(
    findings: AllFindings,
    overrides: list[Override],
) -> HumanInterruptPayload:
    visible = visible_indexed_issues(findings, overrides)
    return HumanInterruptPayload(
        issues=[
            HumanInterruptIssue(
                display_index=index,
                target_agent=item.target_agent,
                target_issue_index=item.target_issue_index,
                file=item.issue.file,
                line=item.issue.line,
                category=item.issue.category,
                description=item.issue.description,
                severity=item.issue.severity.value,
            )
            for index, item in enumerate(visible, start=1)
        ]
    )


def prompt_for_human_action(
    payload: HumanInterruptPayload,
    *,
    console: Console | None = None,
) -> HumanResumeAction:
    console = console or Console()
    if not payload.issues:
        return HumanResumeAction(action="continue")

    console.print("\n[bold yellow]Preliminary findings[/bold yellow]")
    for item in payload.issues:
        console.print(
            f"{item.display_index}. [{item.severity}] {item.target_agent} :: {item.file}:{item.line or '-'} :: {item.description}"
        )

    action = Prompt.ask(
        "Human checkpoint",
        choices=["continue", "dismiss", "context"],
        default="continue",
        console=console,
    )
    if action == "continue":
        return HumanResumeAction(action="continue")
    if action == "dismiss":
        target = IntPrompt.ask(
            "Enter the finding number to dismiss",
            default=1,
            console=console,
        )
        for item in payload.issues:
            if item.display_index == target:
                return HumanResumeAction(
                    action="dismiss",
                    target_agent=item.target_agent,
                    target_issue_index=item.target_issue_index,
                )
        console.print(f"Finding #{target} does not exist. Continuing without changes.")
        return HumanResumeAction(action="continue")
    note = Prompt.ask("Add context for the verdict", console=console)
    if note.strip():
        return HumanResumeAction(action="add_context", context_note=note.strip())
    return HumanResumeAction(action="continue")


def collect_human_overrides(
    findings: AllFindings,
    *,
    interactive: bool,
    console: Console | None = None,
) -> list[Override]:
    if not interactive:
        return []

    overrides: list[Override] = []
    while True:
        payload = build_human_interrupt_payload(findings, overrides)
        action = prompt_for_human_action(payload, console=console)
        if action.action == "continue":
            return overrides
        if action.action == "dismiss":
            overrides.append(
                Override(
                    action="dismiss",
                    target_agent=action.target_agent,
                    target_issue_index=action.target_issue_index,
                )
            )
            continue
        overrides.append(Override(action="add_context", context_note=action.context_note))


def human_in_the_loop_node(
    state: CommitSentinelState,
) -> Command[Literal["human_in_the_loop", "verdict"]]:
    if not state.get("interactive", False):
        return Command(goto="verdict")

    findings = collect_findings_from_state(state)
    overrides = deserialize_overrides(state.get("human_overrides"))
    payload = build_human_interrupt_payload(findings, overrides)
    if not payload.issues:
        return Command(goto="verdict")

    response = interrupt(payload.model_dump(mode="json"))
    action = HumanResumeAction.model_validate(response)
    if action.action == "continue":
        return Command(goto="verdict")

    updated_overrides = [*overrides]
    if action.action == "dismiss":
        updated_overrides.append(
            Override(
                action="dismiss",
                target_agent=action.target_agent,
                target_issue_index=action.target_issue_index,
            )
        )
    else:
        updated_overrides.append(Override(action="add_context", context_note=action.context_note))

    return Command(
        update={"human_overrides": [item.model_dump(mode="json") for item in updated_overrides]},
        goto="human_in_the_loop",
    )
