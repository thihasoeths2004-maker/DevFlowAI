
from devflow.core.contracts import (
    AgentDefinition,
    AgentImplementation,
)

def get_builtin_agent_definitions() -> list[AgentDefinition]:
    """Return the definitions of all built-in DevFlow agents."""

    return [
        AgentDefinition(
            id="requirement-analyst",
            name="Requirement Analyst",
            category="analysis",
            description=(
                "Analyzes software requirements, identifies affected "
                "areas, and prepares an implementation plan."
            ),
            implementation=AgentImplementation(
                type="builtin",
                target=(
                    "devflow.agents.builtin.requirement_analyst:"
                    "RequirementAnalystAgent"
                ),
            ),
            instructions=(
                "Analyze the user's requirements. Identify objectives, "
                "constraints, ambiguities, affected components, and "
                "implementation steps. Do not modify source code."
            ),
            capabilities=[
                "workspace_read",
                "project_inspection",
                "requirement_analysis",
            ],
            input_contract="software_requirement_v1",
            output_contract="requirement_analysis_v1",
            model_profile="default-copilot",
        ),

        AgentDefinition(
            id="feature-developer",
            name="Feature Developer",
            category="coding",
            description=(
                "Implements new features based on requirements while "
                "following the existing project's conventions."
            ),
            implementation=AgentImplementation(
                type="builtin",
                target=(
                    "devflow.agents.builtin.feature_developer:"
                    "FeatureDeveloperAgent"
                ),
            ),
            instructions=(
                "Implement the requested feature. Inspect the existing "
                "codebase first, follow established conventions, make "
                "focused changes, and explain every modified file."
            ),
            capabilities=[
                "workspace_read",
                "code_search",
                "code_edit",
            ],
            input_contract="feature_request_v1",
            output_contract="code_changes_v1",
            model_profile="default-copilot",
        ),

        AgentDefinition(
            id="bug-fix-specialist",
            name="Bug Fix Specialist",
            category="coding",
            description=(
                "Investigates software defects, identifies root causes, "
                "and implements focused fixes."
            ),
            implementation=AgentImplementation(
                type="builtin",
                target=(
                    "devflow.agents.builtin.bug_fix_specialist:"
                    "BugFixSpecialistAgent"
                ),
            ),
            instructions=(
                "Investigate the reported defect before changing code. "
                "Identify its likely root cause, implement a minimal "
                "fix, and explain the changes and potential risks."
            ),
            capabilities=[
                "workspace_read",
                "code_search",
                "code_edit",
            ],
            input_contract="bug_report_v1",
            output_contract="code_changes_v1",
            model_profile="default-copilot",
        ),

        AgentDefinition(
            id="unit-test-generator",
            name="Unit Test Generator",
            category="testing",
            description=(
                "Generates unit tests using the testing framework "
                "already used by the target project."
            ),
            implementation=AgentImplementation(
                type="builtin",
                target=(
                    "devflow.agents.builtin.unit_test_generator:"
                    "UnitTestGeneratorAgent"
                ),
            ),
            instructions=(
                "Inspect the project's existing test framework and "
                "conventions. Generate relevant unit tests without "
                "assuming a fixed programming language or framework."
            ),
            capabilities=[
                "workspace_read",
                "code_search",
                "code_edit",
                "test_framework_detection",
            ],
            input_contract="test_generation_request_v1",
            output_contract="test_generation_v1",
            model_profile="default-copilot",
        ),

        AgentDefinition(
            id="code-reviewer",
            name="Code Reviewer",
            category="review",
            description=(
                "Reviews code changes for correctness, maintainability, "
                "security issues, and potential regressions."
            ),
            implementation=AgentImplementation(
                type="builtin",
                target=(
                    "devflow.agents.builtin.code_reviewer:"
                    "CodeReviewerAgent"
                ),
            ),
            instructions=(
                "Review the actual code changes. Identify concrete "
                "issues, explain their impact, and provide file and "
                "line references where possible. Do not invent findings."
            ),
            capabilities=[
                "workspace_read",
                "code_search",
                "diff_inspection",
            ],
            input_contract="code_review_request_v1",
            output_contract="code_review_v1",
            model_profile="default-copilot",
        ),


AgentDefinition(
    id="deployment-agent",
    name="Deployment Agent",
    category="deployment",
    description=(
        "Prepares and validates deployment configurations, "
        "containerization, and CI/CD workflows for the project."
    ),
    implementation=AgentImplementation(
        type="builtin",
        target=(
            "devflow.agents.builtin.deployment:"
            "DeploymentAgent"
        ),
    ),
    instructions=(
        "Inspect the project architecture and deployment requirements. "
        "Prepare appropriate deployment configurations, Dockerfiles, "
        "and CI/CD workflows. Identify missing configuration and "
        "potential deployment risks. Never deploy to an environment "
        "without explicit human approval."
    ),
    capabilities=[
        "workspace_read",
        "code_search",
        "deployment_analysis",
        "deployment_config_generation",
    ],
    input_contract="deployment_request_v1",
    output_contract="deployment_plan_v1",
    model_profile="default-copilot",
),
    ]