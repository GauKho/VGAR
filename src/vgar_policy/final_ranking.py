"""Full-completion LM likelihood ranking after the model itself chooses to stop.

No symbol-name heuristic, patch/gold input, or host-written replacement answer.
Scores measure the model's preferences, not semantic correctness/confidence.
"""
import json
import math
import time

INSTRUCTION = (
    "You chose to finish retrieval. Select the single primary function whose own "
    "implementation is responsible for the reported behavior and needs a change. "
    "A helper or accessor mentioned in the issue is not automatically the cause. "
    "Use only the source already observed. Return only the files/functions JSON."
)


def final_pool(choices):
    """Compare single-function answers with each other, not with longer unions."""
    found = {}
    for choice in choices:
        if choice['kind'] != 'final': continue
        answer = json.loads(choice['text'])
        if len(answer['functions']) == 1:
            found[choice['text']] = choice
    return [found[key] for key in sorted(found)]


def select_scored(choices, scores):
    if not choices or len(choices) != len(scores): raise ValueError('Ranking count mismatch')
    if any(not math.isfinite(score) for score in scores): raise ValueError('Nonfinite candidate score')
    # Stable ties do not depend on the order returned by graph search.
    ordering = sorted(range(len(choices)), key=lambda i: (scores[i], choices[i]['text']))
    return choices[ordering[0]], [dict(text=choices[i]['text'], mean_nll=scores[i], rank=rank+1)
        for rank, i in enumerate(ordering)]


def rank_final(backend, messages, tools, choices):
    from .bounded import encode_choices
    pool = final_pool(choices)
    if len(pool) <= 1: return None, {'status': 'SINGLE_OR_NO_FUNCTION_CANDIDATE', 'forward_passes': 0}
    ranking_messages = messages + [{'role': 'user', 'content': INSTRUCTION}]
    _, prefix, sequences, accepted = encode_choices(backend.tokenizer, ranking_messages, tools, pool, backend.cfg.max_new_tokens)
    if len(accepted) != len(pool):
        return None, {'status': 'SKIPPED_OUTPUT_BUDGET', 'forward_passes': 0}
    if any(len(prefix)+len(sequence) > backend.cfg.context_tokens for sequence in sequences):
        return None, {'status': 'SKIPPED_CONTEXT_BUDGET', 'forward_passes': 0}
    import torch
    import torch.nn.functional as F
    started, scores = time.monotonic(), []
    for sequence in sequences:
        ids = torch.tensor([prefix+sequence], dtype=torch.long, device='cuda:0')
        # Completion logits only, same shifted-token convention as the SFT loss.
        positions = torch.arange(len(prefix)-1, ids.shape[1]-1, device=ids.device)
        with torch.inference_mode():
            output = backend.model(input_ids=ids, attention_mask=torch.ones_like(ids),
                logits_to_keep=positions, use_cache=False, return_dict=True)
            score = F.cross_entropy(output.logits.float().reshape(-1, output.logits.shape[-1]),
                ids[:, len(prefix):].reshape(-1)).item()
        scores.append(float(score)); del ids, positions, output
    chosen, ranking = select_scored(accepted, scores)
    return chosen, {'status': 'RANKED_BY_LM', 'method': 'minimum mean completion negative log likelihood',
        'instruction': INSTRUCTION, 'scores': ranking, 'seconds': time.monotonic()-started,
        'forward_passes': len(scores), 'prompt_tokens': len(prefix)*len(scores),
        'completion_tokens_scored': sum(map(len, sequences)), 'semantic_correctness_claim': False,
        'gold_or_teacher_input': False}
