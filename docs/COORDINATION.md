# Coordination and ownership
Single source of truth: osmosis0415-a11y/lumina-clinical-core, main is imported development baseline, NOT production.
GPT: architecture, benchmark, quality gate and contracts; feature/gpt-architecture.
Claude: reconciliation, timeline, narrative, verification backend; feature/claude-clinical-engine.
Gemini Neon: dsa/local_vision.py, dsa/image_preparation.py, dsa/batch_capture.py and vision tests; dsa/multimodal/, exact proposed multimodal schema and requirements-multimodal.txt subject to current workflow policy; feature/neon-multimodal-intelligence.
Gemini: independent evaluation scripts and synthetic evaluation tests; feature/gemini-evaluation.
Antigravity: dashboard, API client, browser and integration tests; feature/antigravity-integration.
Do not edit another owner's files without explicit issue/PR coordination. Each task records ID, owner, branch, acceptance criteria, dependencies, test evidence and blockers. PRs target main; founder approves integration after review. Existing applications are not changed until integration explicitly approved.
Strategy: Build -> Validate -> Establish demand -> Monetize -> Scale -> Expand. Design for future 1500-bed hospitals and distributed residents; pilot 5–15 authorized users. Copilot Free optional. Basic online AI uses one approved economical provider, no payment activation without founder approval; Premium disabled. Firebase Spark is optional initial identity infrastructure, not clinical storage.
Windows alpha branch is archived in scope (history retained); no Windows deliverable in V1. Antigravity owns smartphone PWA and gateway orchestration after prerequisite gates; GPT owns B02 provider-neutral contracts. See docs/AGENT-HANDOFF.md for current instructions.
