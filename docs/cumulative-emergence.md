# Cumulative emergence (version 1)

New year0 v6 runs always use cumulative emergence. Existing checkpoints are
not migrated; they continue with the policy they were created under. (The
former `--legacy-emergence` replay flag was removed on 2026-12-16; to compare
against the previous v6 opportunity/gate policy, check out the code from git
history.) `--phase off` disables external invention requests,
not ordinary endogenous dynamics or the imported catalog. Annual reviews
remain a separate required gate. A new year0 world starts with an empty
mechanism catalog by default. The reviewed catalog of five manually
generalized rules from the 20-year experimental run at period 80
(`mechanism_catalog_v1.json`) is loaded only when chosen explicitly with
`--mechanisms mechanism_catalog_v1.json`. Use an explicit catalog to replace
the empty default (including an empty catalog for controls).

## Run and batch interpretation

```sh
python run.py advance --start year0 --out trial --years 5 --phase on
python tools/emergence_batch/dump_requests.py trial > requests.jsonl
python run.py batch-answer --run trial --file answers.json
python run.py status --run trial
```

Every active actor has an independent seasonal opportunity, with a nonzero
baseline and modifiers from observed rewards, dissatisfaction, arrears and
research evidence. Genius is a multiplier, not a prerequisite or quota.
A pre-semantic phenomenon begins from locally observed evidence; small and
extinct ideas still reach the annual gate. A user can explicitly escalate
an unsupported effect, or select immediate timing for comparison.

Answer files map **all** current gate IDs to one of:

- `{"answer":{"name":"...","idea":"...","circumstances":"..."},"rule":{...}}`
  (schema 1 or 2 validated and installed)
- `{"answer":{"name":"...","idea":"...","circumstances":"..."},"record_only":"reason"}`
  (retain an idea even if inconsequential or not executable)
- `{"defer":"reason"}` (no semantic answer)

The batch validates frozen origins and all answers before publishing a single
checkpoint. If processing fails before LATEST changes, new rule files are
removed. The world must be reloaded after a failed attempt.

## Generalization

The annual packet lists observed innovation attempts, successes and outcomes.
A reviewer supplies a generalized schema-2 mechanism, explicitly choosing
actor predicates, probability, costs and observable outcome. An observed
failure can be generalized too: the rule encodes a process, not its result.

```sh
python run.py generalize --run trial --innovation 1:N0123 --id household_practice --file reviewed_rule.json --out catalog.json
python run.py advance --start year0 --out next_generation --years 5 --phase off --mechanisms catalog.json
```

Catalog entries carry source innovation ID, original rule hash and observed
attempt/success counts. There is no copied membership, actor ID, state or
historical outcome. The new world's actors are evaluated independently using
the existing causal primitives and local eligible peers. State/dependencies,
institution-instance motions and research-graph definitions are not supported
as portable rules. No automatic semantic review or generalization is claimed.

The reviewed five-mechanism catalog (`mechanism_catalog_v1.json`, loaded only via `--mechanisms`) preserves the effects, costs and outcome checks from five
observed source rules (rest request norm, rest preference, nonmonetary teaching,
small bridge loan, verification norm). Its local eligibility predicates and
reduced per-actor probabilities are new design choices, not fitted parameters.
The source SHA-256 hashes were checked against the saved rule files.

## History and branches

Real sale, default, bereavement and successful mining upgrade events can seed
a process; amplitude has a heavy-tailed mixture, and subsequent growth requires
actual contacts and reinforcement. These probabilities and vectors are model
assumptions, not empirically calibrated. Adult descendants may learn actual
parental beliefs and criteria with attenuated confidence. Personal choices
record scores, needs, values, budget and success; no synthetic narrative is
inserted. `run.py life` exposes relevant recorded events.

Forks try filesystem reflink (copy-on-write), falling back to independent file
copies. This is not cross-world in-memory deduplication. Frozen origins are
compressed/decompressed without a separate full compressed byte buffer;
batch validation caches one origin world at a time.

## Engine-owned candidate selection (version 1)

New cumulative year0 runs use this additional gate by default; old checkpoints
keep the original one-answer protocol until explicitly forked and configured.
Older checkpoints keep the original one-answer protocol; there is no
longer a flag to create a new cumulative control without this feature
(`--legacy-selection` was removed on 2026-12-16).

At each actual opportunity, the engine freezes up to three randomly sampled
items (recent memories, known objects/knowledge, beliefs with stance and
confidence, personal memories, contacts, affect and experienced phenomena).
No ideology, moral outcome or importance category is sampled. The draw cannot
introduce any object or memory the actor does not already know. Sampling does
not force a meaningful combination.

At the semantic gate, request three distinct candidates per selection-enabled
request, with the first candidate the one the actor would most likely try.
A candidate is either `{"name":"...","idea":"...","circumstances":"..."}`
or `{"no_idea":"reason"}`. No rules or success claims are required yet.

```sh
python tools/emergence_batch/dump_requests.py RUN > requests.jsonl
python run.py batch-propose --run RUN --file candidates.json
# candidates.json: {"REQUEST_ID":[candidate1,candidate2,candidate3], ...}
python tools/emergence_batch/dump_requests.py RUN > selected.jsonl
python run.py batch-answer --run RUN --file answers.json
```

The engine chooses uniformly among all three candidates with probability
`--innovation-randomness` percent (default 30), otherwise selects index zero.
At 30%, index probabilities are 80%, 10%, 10%; at 100% the three are equally
likely. This is an experimental selection policy, not a calibrated human
creativity model. It removes semantic scoring for the random component; it
cannot create an idea that was absent from all the candidates.

The origin snapshot holds the policy and selection stream key; the proposal
commit freezes all candidates, selected index, mode and digest and records
`innovation_candidate_selected`. Identical resubmission is allowed but changes
are rejected. The normal answer paths reject any attempt to replace the
selected text or defer a selected idea. For an idea, compile the selected
candidate verbatim using the existing `answer` + `rule` or `record_only`
format. For selected `no_idea`, use `{"defer":"the exact reason"}`.
The other two proposals are preserved in the request as counterfactual
candidates, not treated as events that happened. Only the selected rule runs.

Example new branch from a resolved existing cumulative save (no held requests):

```sh
python run.py advance --run OLD --out NEW --years 1 --phase on \
    --innovation-randomness 100 --innovation-stream selection=7
```

Separate optional integer salts for `opportunity`, `materials`, and
`selection` allow controlled branches. Salt zero preserves the previous
opportunity stream. Later configuration cannot change already-frozen selection
keys or policies. Ordinary simulation RNG is not reseeded. Existing causal
rule trial probabilities, actual costs and cultural transmission still operate
as before; the new gate does not force outcomes or assign historical importance.
A host that can read and edit the entire checkpoint can of course inspect or
tamper with deterministic RNG; the protocol is not a security boundary.

The two-stage workflow requires one additional checkpoint per creation gate,
but no additional per-person seasonal inference and only one candidate needs
a causal rule. The extra text-generation stage and checkpoint still cost time;
their overhead should be measured in long runs.

## Experimental affective concepts (opt-in)

Use `--affective-culture` on a new independent branch, optionally together
with `--innovation-randomness`. Existing worlds are unchanged by default.

The engine maintains up to 32 salient emotion-tag references per actor.
Semantic requests draw up to 12 memories using recency, intensity, similar
and opposite valence, and an independent random sample. Raw records are
preserved. Enabling on an old branch builds the index once without replaying
historical concept draws.

Per eligible emotional encounter the default candidate probabilities are
0.01% for an emotion and 0.001% for a norm; actual creation is less frequent
because it requires prior experience, capacity, and (for norms) a known
practice matching the context. The probabilities are experimental parameters,
not empirical estimates. A concept starts unnamed, with source emotion IDs.
A second recognized encounter can name it via the existing regional naming
rules. Named concepts can spread via accepted contacts or parent-to-child
inheritance. Recognition, commitment, expected acceptance and forgetting are
local; history remains in concept events and definitions. Dynamic emotions
affect existing mood vectors, while experimental norms can weakly bias
practice choices in either direction. This requires no additional LLM call.

This is a substrate for future ethical and linguistic evolution, not a
complete model of moralization: semantic norm invention, sanctions, concept
mutation, and technology-driven value transformation remain future work.
The bounded index avoids scanning old memories for every request, but initial
migration and checkpoint size are additional costs.
