import re
from pathlib import Path

import hazop_agent.harness as harness
import hazop_agent.pipeline.step3.build_prompts as build_prompts
import hazop_agent.pipeline.step3.build_schema as build_schema

HERE = Path(harness.__file__).parent
FLOW_RULE = 'Flow: ask only for the maximum filling / emptying rate, and only where it sets the time from an alarm to a consequence or the load on a vent.'
PARAMETER_RULE = ('Flow: ask only for the maximum filling / emptying rate, and only where it sets the time from an alarm to a consequence or the load on a vent. '
                  'Temperature: do not ask for a value for storage at ambient temperature with no heat source; judge it qualitatively (fire exposure, solar). '
                  'Pressure: ask whether the vent or relief device can pass the maximum credible flow (its capacity against that flow), not the operating pressure of an atmospheric tank; the sizing calculation, test certificates and set-pressure records are actions to verify, not questions. '
                  'Level: ask for alarm and trip setpoints and the overflow level when an alarm or trip is to be credited.')
UNVERIFIED_RULE = 'Each missing value that passes the three tests, with the test it affects (credibility / safeguard / severity).'


def test_harness_prompt_carries_the_question_rules():
    task = (HERE / 'TASK.md').read_text(encoding='utf-8')
    for text in ('"purpose"', '"effect"', PARAMETER_RULE, '"needed | clarify | record"', FLOW_RULE, 'per data block or source document', UNVERIFIED_RULE):
        assert text in task, text
    assert 'fewer than 8 questions' not in task
    region = (HERE / 'REGION.md').read_text(encoding='utf-8')
    for prompt in (task, region):
        assert '"choices"' in prompt and 'Never invent numeric values.' in prompt
    assert '"purpose"' in region and '"effect"' in region and 'needed | clarify | record' in region
    assert PARAMETER_RULE in region
    schema_src = (Path(build_schema.__file__)).read_text(encoding='utf-8')
    assert re.search(r"'unverified': \{[^\n]*credibility", schema_src)
    assert UNVERIFIED_RULE in Path(build_prompts.__file__).read_text(encoding='utf-8')
