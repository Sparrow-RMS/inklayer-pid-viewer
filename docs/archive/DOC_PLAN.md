Mission: Complete Step 4, Finalize the Harness Pipeline, Conduct a Deep Technical & Security Audit, and Produce Comprehensive Documentation
1. Objective

We need to complete Step 4 of the existing Harness implementation, finalize the end-to-end pipeline, and produce comprehensive technical documentation explaining exactly how the Harness works and how it compares against the baseline implementation.

This is not a superficial documentation exercise.

You must investigate the actual codebase, understand the architecture, inspect local execution traces, reconstruct the sequence of operations performed during previous runs, identify implementation gaps, and validate your conclusions against available evidence.

The final deliverables must include:

A completed and validated Step 4.
A finalized end-to-end Harness pipeline.
A comprehensive Markdown document.
A visually polished, detailed HTML document.
A comparison of Harness vs Baseline using actual metrics.
A deep technical and security audit.
A prioritized roadmap for improving architecture, performance, reliability, and cost.

All documentation must be saved inside the existing docs/ directory.

2. Phase 1: Investigate the Existing Codebase

Before making changes, thoroughly inspect the repository.

Understand:

Overall repository structure.
Existing Harness architecture.
Current implementation of Steps 1, 2, 3, and 4.
Components, modules, and their responsibilities.
Model integrations and configuration.
Prompt templates and system instructions.
Tool definitions and execution mechanisms.
State management and data flow.
Input/output contracts between components.
Logging, tracing, and observability mechanisms.
Baseline implementation and its execution path.
Existing evaluation and benchmarking mechanisms.
Test coverage and known limitations.

Inspect relevant source files rather than relying exclusively on README files or existing documentation.

Important instructions
Identify the actual implementation of Step 4 before changing anything.
Determine what has already been implemented and what remains incomplete.
Avoid rewriting working components unnecessarily.
Preserve existing interfaces unless there is a strong architectural reason to change them.
Identify dependencies between Step 4 and the preceding stages.
Do not assume that the existing documentation accurately represents the implementation.

Create an internal understanding of the complete execution flow before proceeding.

3. Phase 2: Reconstruct the Actual Pipeline Using Local Traces

This is one of the most important parts of the exercise.

Inspect all available local execution traces, logs, experiment outputs, intermediate artifacts, and run metadata.

Reconstruct what actually happened during the Harness runs.

For each significant execution, determine:

What triggered the execution?
What input was provided?
Which component executed first?
Which model was invoked?
What instructions were supplied?
Which tools were available?
Which tools were actually invoked?
What arguments were passed?
What intermediate outputs were generated?
How was state transferred between steps?
What decisions were made?
Were there retries, failures, or recovery mechanisms?
What was the final output?
How was the outcome evaluated?
Trace reconstruction requirements

Distinguish between:

Actions that are explicitly implemented in the pipeline.
Actions performed by the Harness during execution.
Actions performed manually during experimentation.
Actions performed by external tooling or the development environment.
Actions that occurred only in a particular run.

Build an evidence-backed execution timeline.

Where possible, associate every significant action with:

Source file and function.
Execution trace or log reference.
Relevant timestamp.
Input and output artifacts.
Associated model or tool invocation.

Do not confuse observed execution behavior with intended architecture.

If traces are incomplete, explicitly document what cannot be established.

4. Phase 3: Implement Step 4 and Finalize the Pipeline

Investigate the intended purpose of Step 4 from the existing architecture, project objectives, previous implementation stages, and available traces.

Determine:

What Step 4 is expected to accomplish.
What inputs it receives.
What outputs it must produce.
Which components it depends on.
How it interacts with the previous stages.
What failure conditions need to be handled.
How its success should be evaluated.

Implement Step 4 in accordance with the existing architecture.

Implementation expectations
Follow existing coding conventions.
Preserve compatibility with preceding stages.
Add appropriate validation and error handling.
Avoid unnecessary model calls.
Avoid redundant tool execution.
Ensure outputs conform to expected schemas.
Implement deterministic behavior wherever possible.
Add logging and tracing where necessary.
Ensure failures are observable and recoverable where appropriate.
Pipeline finalization

Once Step 4 is implemented, validate the complete pipeline from beginning to end.

Verify:

All stages execute in the correct order.
Inputs and outputs are correctly propagated.
State is preserved where required.
Tool calls behave as expected.
Errors are handled correctly.
Intermediate artifacts are generated correctly.
The final output satisfies the intended objective.

Do not declare the pipeline complete simply because the code executes without errors.

Run appropriate tests and inspect actual execution results.

Document any remaining blockers.

5. Phase 4: Low-Level Design (LLD) of the Harness

Produce a detailed technical breakdown of the actual Harness implementation.

5.1 Model architecture

Document:

Model provider.
Exact model name and version, if available.
Model configuration.
Temperature and other generation parameters.
Context window, where known.
Input and output token usage.
Model invocation frequency.
Model responsibilities at each pipeline stage.
Fallback models, if implemented.
5.2 Model costing

Calculate the cost of the Harness using actual usage information wherever available.

Include:

Input tokens.
Output tokens.
Cached tokens, if applicable.
Cost per model invocation.
Total cost per run.
Average cost across available runs.
Cost of retries and repeated invocations.
Estimated cost at different execution volumes.

Clearly distinguish between:

Observed costs.
Calculated costs.
Estimated costs.
Unknown costs.

Use the actual model's applicable pricing information. Do not assume pricing or fabricate token usage.

5.3 Architecture

Explain the architecture in detail.

Cover:

Main components.
Component responsibilities.
Control flow.
Data flow.
Model orchestration.
Tool orchestration.
State management.
Execution boundaries.
Error handling.
Observability.
External dependencies.

Include architecture diagrams and sequence diagrams wherever useful.

5.4 Architectural rationale

Explain:

Why the current architecture was selected.
What alternatives were considered or are reasonable.
What trade-offs the architecture introduces.
Why the current design is preferable for the project's objectives.
Where the architecture introduces complexity.
Whether any components can be simplified or consolidated.

Do not invent historical architectural decisions. Separate documented decisions from your own technical assessment.

6. Phase 5: Tools and Instructions Given to the Harness

Document the complete instruction and tool ecosystem.

Instructions

Inspect the actual system prompts, developer instructions, task prompts, templates, and dynamically generated instructions.

For each instruction set, explain:

Its purpose.
Which component receives it.
When it is supplied.
What behavior it is intended to influence.
Whether it is static or dynamically generated.
How it affects execution.
Whether it introduces ambiguity or conflicting requirements.

Include relevant instruction excerpts where appropriate.

Tools

Create an inventory of all available tools.

For each tool, document:

Tool name.
Purpose.
Input schema.
Output schema.
Which component can invoke it.
Whether invocation is automatic or model-directed.
Whether it was actually invoked in the observed runs.
Failure modes.
Security implications.

Clearly distinguish between tools that are available and tools that were actually used.

7. Phase 6: Explicit Actions Outside the Pipeline

Identify actions that helped achieve the observed outcome but were not actually part of the implemented Harness pipeline.

This distinction is critical.

Examples may include:

Manually editing prompts.
Manually inspecting intermediate outputs.
Running additional commands.
Providing extra contextual information.
Manually correcting generated artifacts.
Re-running failed steps.
Modifying configuration between runs.
Using external scripts or utilities.
Manually validating results.
Providing additional instructions that were not part of the normal execution path.

Create a detailed table:

Action	What Was Done	How It Helped	Evidence	Part of Pipeline?	Required in Future?	Recommendation
Example action	Actual observed activity	Contribution to outcome	Trace or source	Yes/No	Always/Conditional/No	Integrate/Automate/Remove

For each action, determine whether it is:

A permanent requirement that should become part of the architecture.
A temporary intervention required for that particular experiment.
A debugging or development activity.
An unnecessary manual dependency that should be eliminated.

Do not present hypothetical actions as things that actually happened.

8. Phase 7: Harness vs Baseline — Comparative Evaluation

Perform a rigorous comparison between the Harness and the baseline implementation.

The comparison must use equivalent inputs and comparable execution conditions wherever possible.

Evaluate:

Output quality.
Task completion rate.
Correctness.
Reliability.
Consistency.
Tool utilization.
Number of model calls.
Token consumption.
Execution time.
Total cost.
Failure rate.
Retry frequency.
Recovery behavior.
Operational complexity.
Comparison table
Metric	Baseline	Harness	Difference	Better Approach	Evidence
Task success rate					
Output quality					
Average latency					
Input tokens					
Output tokens					
Model calls					
Cost per run					
Failure rate					
Retry count					

Use actual measured values.

If a metric cannot be calculated, mark it as unavailable rather than inventing a number.

Analysis

Explain:

Where the Harness outperforms the baseline.
Where it performs worse.
Whether improvements are statistically meaningful, where sufficient samples exist.
Whether additional complexity is justified.
Whether the Harness provides measurable value.
Which improvements are attributable to the architecture versus additional manual interventions.

Conclude whether the Harness is genuinely better, worse, or inconclusive based on the available evidence.

9. Phase 8: Deep Security and Vulnerability Audit

Conduct a comprehensive defensive security review of the entire codebase and Harness architecture.

The objective is to identify vulnerabilities, insecure assumptions, and architectural weaknesses before the system is considered production-ready.

Inspect the following areas.

9.1 Input and instruction security
Prompt injection exposure.
Untrusted input handling.
Instruction hierarchy and conflicts.
Unsafe dynamic prompt construction.
External content entering model context.
Improper trust boundaries.
Data leakage through prompts or outputs.
9.2 Tool security
Excessive tool permissions.
Missing input validation.
Unsafe argument handling.
Improper authorization.
Tool invocation without appropriate checks.
Unintended access to filesystem or external resources.
Unsafe execution of generated commands or code.
Missing execution limits.
9.3 Data security
Sensitive information in logs.
Secrets or API keys exposed in source files.
Insecure configuration handling.
Excessive data retention.
Unnecessary transmission of private data.
Missing access controls.
Insecure temporary files or artifacts.
9.4 Execution and reliability security
Missing timeouts.
Unbounded retries.
Resource exhaustion.
Race conditions.
Unsafe concurrency.
Improper error handling.
Incomplete cleanup.
Dependency vulnerabilities.
Insecure external integrations.
9.5 Model-specific risks
Hallucinated tool arguments.
Unvalidated model outputs.
Model behavior exceeding intended permissions.
Improper handling of malformed structured outputs.
Cross-run context contamination.
Unexpected behavior from tool feedback.
Failure to distinguish trusted instructions from untrusted content.
Vulnerability reporting format

For every finding, include:

Field	Description
Finding ID	Unique identifier
Title	Short vulnerability description
Severity	Critical / High / Medium / Low / Informational
Confidence	High / Medium / Low
Affected Component	File, function, or architectural boundary
Evidence	Actual code or configuration reference
Root Cause	Why the issue exists
Potential Impact	What could happen
Preconditions	Conditions necessary for the risk
Recommended Fix	Concrete remediation
Validation	Safe way to verify the fix
Status	Open / Fixed / Accepted Risk

Prioritize findings using severity, exploitability, exposure, and potential impact.

Use static inspection, dependency auditing, existing tests, and controlled defensive validation.

Do not perform destructive testing, access systems outside the authorized repository, or execute real attacks against external targets.

Do not expose secrets in documentation. Redact sensitive values.

Security deliverable

Include a prioritized vulnerability register and a security remediation roadmap.

Explicitly distinguish confirmed vulnerabilities from potential risks and hardening recommendations.

10. Phase 9: Open Problems and Architectural Limitations

Identify everything that remains unresolved.

Categorize problems into:

Functional limitations.
Architectural limitations.
Model-related limitations.
Tool-related limitations.
Reliability issues.
Performance bottlenecks.
Cost inefficiencies.
Observability gaps.
Security vulnerabilities.
Testing and evaluation gaps.

For each issue, document:

Problem description.
Evidence.
Why it matters.
Current workaround.
Recommended resolution.
Priority.
Estimated implementation complexity.

Do not hide unresolved issues simply to present the Harness as complete.

11. Phase 10: Future Improvements and Roadmap

Recommend improvements in three primary dimensions.

A. Architecture

Explain potential improvements to:

Component separation.
Orchestration.
State management.
Model selection.
Tool execution.
Parallelism.
Caching.
Validation.
Recovery mechanisms.
Observability.

Explain why each improvement matters and what trade-offs it introduces.

B. Time and Performance

Investigate:

Redundant model calls.
Sequential operations that could be parallelized.
Excessive context.
Unnecessary tool invocations.
Repeated processing.
Slow external dependencies.
Retry-related latency.

Estimate potential improvements only where evidence supports the estimates.

C. Cost

Investigate:

Model selection opportunities.
Token consumption.
Prompt optimization.
Context reduction.
Caching opportunities.
Unnecessary model invocations.
Retry overhead.
Opportunities for deterministic processing instead of model calls.
Important presentation requirement

Explain all future improvements in natural language.

Do not provide code snippets or implementation pseudocode in this section.

For each recommendation, explain:

What should change.
Why it should change.
What problem it solves.
Expected benefits.
Potential drawbacks.
Implementation priority.

Conclude with a prioritized roadmap divided into:

Immediate improvements.
Short-term improvements.
Medium-term architectural improvements.
Long-term opportunities.
12. Phase 11: Testing and Final Validation

Before declaring the work complete:

Run the existing test suite.
Add tests for Step 4.
Add end-to-end pipeline tests.
Validate important execution paths.
Validate error handling.
Verify expected output schemas.
Check compatibility with the baseline.
Validate metrics calculations.
Review generated documentation against source code and traces.
Check all documentation references and diagrams.
Ensure no secrets or sensitive information are included.

Record:

Commands executed.
Tests passed.
Tests failed.
Known skipped tests.
Environment limitations.
Remaining risks.

Never claim a test passed unless it was actually executed successfully.

13. Final Deliverables

Save all deliverables in the existing docs/ directory.

Create the following files:

1. docs/HARNESS_TECHNICAL_DOCUMENTATION.md

The complete technical documentation covering:

Executive overview.
Objectives and scope.
Harness architecture.
Detailed LLD.
Model selection and costing.
Tool and instruction ecosystem.
End-to-end execution flow.
Actual trace reconstruction.
Step 4 implementation.
Explicit out-of-pipeline activities.
Harness vs Baseline.
Metrics and evaluation.
Open problems.
Future improvements.
Security assessment.
Vulnerability register.
Implementation and validation results.
2. docs/HARNESS_TECHNICAL_DOCUMENTATION.html

Create a polished, visually rich HTML version of the technical documentation.

This should feel like a professional engineering architecture report rather than a basic HTML page.

HTML design requirements
Premium, clean technical-documentation aesthetic.
Professional typography.
Clear visual hierarchy.
Responsive layout.
Sticky table of contents.
Executive summary.
Architecture diagrams.
Pipeline flow diagrams.
Sequence diagrams.
Model and tool breakdowns.
Metric comparison visualizations.
Detailed comparison tables.
Vulnerability severity indicators.
Open-problem tracker.
Roadmap visualization.
Expandable technical sections.
Clear source and evidence references.
Print-friendly styling.

Use diagrams and visualizations to explain complex interactions.

The HTML must be self-contained wherever practical, with CSS and JavaScript embedded rather than requiring an external frontend framework.

Do not sacrifice technical accuracy for visual presentation.

Both documents must contain consistent information.

14. Rules of Engagement

These rules apply throughout the task:

Investigate before implementing.
Use the actual codebase as the primary source of truth.
Use local execution traces to reconstruct what happened.
Never fabricate metrics, costs, model configurations, or execution events.
Clearly distinguish observed facts, inferred behavior, and recommendations.
Cite relevant source files, functions, logs, and trace artifacts.
Avoid unnecessary architectural rewrites.
Preserve existing working functionality.
Treat security as a first-class requirement.
Validate every meaningful implementation change.
Keep the Markdown and HTML documentation synchronized.
Do not mark incomplete work as complete.

If information is missing, explicitly identify the gap and explain how it affects the conclusions.

If Step 4's intended functionality cannot be established confidently, document the ambiguity before making architectural assumptions.

15. Final Completion Report

After finishing, provide a concise completion report containing:

What was implemented in Step 4.
What changed in the overall pipeline.
Files created or modified.
Tests executed and their results.
Key findings from trace reconstruction.
Harness vs Baseline conclusion.
Most important security findings.
Remaining open problems.
Highest-priority future improvements.
Exact locations of the generated Markdown and HTML documentation.
Definition of Done

The task is complete only when:

Step 4 is implemented and validated.
The full Harness pipeline has been tested.
Actual execution behavior has been reconstructed from available traces.
Model, tool, architecture, and cost details have been documented.
Manual interventions outside the pipeline have been identified.
Harness vs Baseline has been evaluated using available evidence.
A defensive security audit has been completed.
Open problems and future improvements are documented.
Both Markdown and HTML documents exist in docs/.
Documentation accurately reflects the final codebase.

The ultimate goal is to produce an evidence-backed engineering report that allows another engineer to understand, reproduce, evaluate, audit, and further improve the Harness without having to reverse-engineer the entire project from scratch.