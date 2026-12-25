# Notes for Claude Code sessions in this repo

Read README.md, INVARIANTS.md and docs/ROADMAP.md first. Each main folder has an ELI5.md.

## Owner's rules (Yash)
- Build for free: free tiers and open-source packages only. Ask before anything paid.
- Never set up or run Ollama or any local model (the laptop cannot run them). Hosted models only, and only when asked.
- The hosted model API is plugged in at the END of the build (models/gateway.py HostedBackend). Keep everything
  working on the mock backend until then. Keys only in .env, never committed.
- Practices used in all his projects: contract checks (INVARIANTS.md + Hypothesis property tests, merge gate),
  ELI5.md guides in key folders, parallel agents in separate worktrees for big splittable tasks, design polish for UI.

## How the code is put together
- The engine holds no business words or rules. They live in packs/*.yaml, validated by backend/daftar/packs/schema.py.
  A new business type = a new pack file (+ at most a new check type in engine/matcher/checks.py, with tests).
- Every model call goes through ModelGateway.call(task, inputs). Each task has a free stand-in registered with
  @mock_task in the module that uses it. A hosted backend must implement the same task names and output schemas.
- Code, not the model, decides amounts, dates, permissions and whether numbers match.
- Every write goes through services.decide -> ToolGateway("approvals") -> a write tool that re-checks the approval.
- State changes only through engine/audit.py transition() (one audit row each).

## Commands
make data | make test | make eval (dev, with gate) | make eval-locked (milestones only) | make api | make web

## Do not
- Tune code on the locked set (data/generated/locked or *_locked scorecards). Use dev.
- Lower a check or skip a test to get green.
- Commit .env, data/generated, *.db or node_modules.
