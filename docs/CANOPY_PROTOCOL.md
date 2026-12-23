# Project Canopy — pilot protocol v0.1

Status: frozen pilot baseline; implementation pending. Changes require a documented reason and approval.

## Research question
Does access to peer answers and reasoning improve accuracy over independent self-review at equal model-call counts? Equal calls do not imply equal tokens or cost. Five items validate machinery, not superiority.

## Inputs
Three configured live models, aliases not hardcoded. Five unpublished freshly written or recently published self-contained items with established single numeric or listed-option answers. Set publication cutoff before inspecting pool if using published items. Randomly draw two calculation, two false/conflicting-premise, one rule-based applied judgment item from separate eligible pools; record pool, criteria, seed and draw. No swaps after inspection. Keys and scoring notes separate from prompt-building code; key disputes reviewed without knowledge of benefiting condition, changes logged and applied uniformly.

## Execution
For each item collect three isolated blind answers with brief reasoning and a fixed final-answer format. Lock all initial responses before revision. Each valid initial response branches into one self-review and one peer-review revision. Both revision prompts identical except peer block; peer block contains other two raw replies, unnamed, in recorded randomized order. No revision visible to any other call. No history, participant memory, tools or answer keys. Nine scheduled calls per item, 45 total before retries and dry run. Use configured providers and credentials without logging secrets. Record exact model and settings. No simulation presented as live.

Retry technical failures only once (timeout, empty response, transport failure). Nonempty malformed answers are invalid, never retried. If initial answer invalid or missing, skip that model's revisions and mark missing with reason. Other models see received raw peer replies including invalid ones; mark absent peers unavailable. Record failures, retries, skips, invalids separately. Never replace a result because it looks wrong.

## Conditions
Solo (one call per model); individual self-review (two); blind majority vote (three); independent-review majority vote (six); peer-review majority vote (six). Two matching valid normalized answers required for any vote; otherwise no answer. Predefine answer normalization per item without keys in prompts. Primary accuracy denominator includes all scheduled items, no answer counts unsuccessful. Report missing and invalid separately, including three-way splits.

## Metrics
Correctness per model and condition; pairwise agreement with valid pair denominator; unanimous correct versus unanimous wrong; correct-to-wrong and wrong-to-correct transitions per model and vote; net rescues minus damage. Report actual spend including retries separately from standalone condition costs, counting shared initial calls in each applicable condition but never summing allocations as actual spend. Record token usage, unknown usage/prices as unknown, not zero. Pilot selects best solo comparator before main experiment; document tie rule before scoring.

## Audit
Export exact generated prompts, raw replies, parsed answers, model versions, settings, timestamps, retries, peer order, random seed, selection procedure, prompt templates and usage/cost. No secrets. Pre-scoring export excludes keys; post-scoring export explicitly labeled and includes scoring inputs and changes. Reproduction means same inputs and settings, not guaranteed identical outputs.

## Acceptance
One throwaway dry run before pilot; human inspects every generated prompt for isolation and key leakage. Pilot passes if all scheduled outcomes are recorded or failures logged, no leaks found, mechanical scoring works and scores recalculate from export. Winning condition irrelevant. No dashboards, free-text grading, open sequential condition or extra rounds in pilot. Main remains unchanged pending review.
