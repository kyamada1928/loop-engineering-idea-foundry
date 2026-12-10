# New Product M1B Smoke Fixture

This fixture defines the fixed input for reproducible New Product Discovery smoke tests.

`brief.json` is the source of truth. Markdown reports and templates may summarize this input, but runners must use the JSON fixture when invoking agents.

Ideation agents must be run independently. Do not provide an ideation agent with another ideation agent's output, past products, Cliche Detector evaluations, or the First 30 exclusion rule.
