"""Differentiable Qwen2 attention with a shared causal prefix and isolated branches."""

from itertools import accumulate
import math

import torch
import torch.nn.functional as F
from torch.nn.attention import SDPBackend, sdpa_kernel
from transformers.integrations.sdpa_attention import repeat_kv

from torch.utils.checkpoint import checkpoint
from functools import partial


MASK_BUDGET = 64 * 1024**2
DECISION_MASK_BUDGET = 384 * 1024**2


def branch_attention(module, query, key, value, attention_mask, dropout=0., scaling=None,
                     branch_layout=None, **kwargs):
    if branch_layout is None:
        raise ValueError("Missing candidate layout")
    if attention_mask is not None or dropout or kwargs.get("sliding_window") is not None:
        raise ValueError("Expected full causal attention with attention dropout disabled")
    prefix_length, suffix_masks = branch_layout
    key = repeat_kv(key, module.num_key_value_groups)
    value = repeat_kv(value, module.num_key_value_groups)
    prefix = slice(None, prefix_length)
    with sdpa_kernel(SDPBackend.EFFICIENT_ATTENTION):
        parts = [F.scaled_dot_product_attention(
            query[:, :, prefix], key[:, :, prefix], value[:, :, prefix],
            scale=scaling, is_causal=True,
        )]
        for query_slice, mask in suffix_masks:
            parts.append(F.scaled_dot_product_attention(
                query[:, :, query_slice], key, value, attn_mask=mask, scale=scaling,
            ))
    return torch.cat(parts, dim=2).transpose(1, 2).contiguous(), None


def common_prefix(ids):
    longest_match = next(
        (i for i, tokens in enumerate(zip(*ids)) if len(set(tokens)) != 1),
        min(map(len, ids)),
    )
    # Leave a terminal token in every branch, even when one sequence is a prefix of another.
    return min(longest_match, min(map(len, ids)) - 1)


def shared_groups(ids, max_suffix_tokens):
    prefix_length = common_prefix(ids)
    if prefix_length < 2:
        for index in range(len(ids)):
            yield slice(index, index + 1)
        return
    # Bound the total suffix attention bias, including its aligned row stride.
    mask_width = prefix_length + 7
    mask_limit = (math.isqrt(mask_width**2 + 2 * DECISION_MASK_BUDGET) - mask_width) // 2
    max_suffix_tokens = min(max_suffix_tokens, mask_limit)
    start = suffix_tokens = 0
    for index, candidate in enumerate(ids):
        length = len(candidate) - prefix_length
        if index > start and suffix_tokens + length > max_suffix_tokens:
            yield slice(start, index)
            start, suffix_tokens = index, 0
        suffix_tokens += length
    yield slice(start, len(ids))


def shared_layout(ids, pad_token, device="cuda"):
    prefix_length = common_prefix(ids)
    if prefix_length < 2:
        raise ValueError("A shared causal prefix of at least two tokens is required")

    prefix = ids[0][:prefix_length]
    suffixes = [row[prefix_length:] for row in ids]
    packed = prefix + [token for suffix in suffixes for token in suffix]
    packed_length = len(packed)
    suffix_positions = [prefix_length + i for suffix in suffixes for i in range(len(suffix))]
    positions = list(range(prefix_length)) + suffix_positions
    ends = [prefix_length + end - 1 for end in accumulate(map(len, suffixes))]
    branch_ids = torch.tensor(
        [i for i, suffix in enumerate(suffixes) for _ in suffix], device=device,
    )
    suffix_steps = torch.tensor(suffix_positions, device=device)
    last_non_pad = [max(i for i, token in enumerate(row) if token != pad_token) for row in ids]
    endpoints = [i if i < prefix_length else end - (len(row) - i - 1)
                 for i, end, row in zip(last_non_pad, ends, ids)]
    aligned_size = (packed_length + 7) // 8 * 8
    # Bound per-call mask size and retain an aligned row stride for efficient SDPA.
    chunk_size = max(1, min(256, MASK_BUDGET // (aligned_size * 2)))
    masks = []
    for start in range(0, len(branch_ids), chunk_size):
        stop = min(start + chunk_size, len(branch_ids))
        allowed = ((branch_ids[start:stop, None] == branch_ids[None, :])
                   & (suffix_steps[start:stop, None] >= suffix_steps[None, :]))
        bias = torch.zeros((stop - start, aligned_size), dtype=torch.float16, device=device)
        bias[:, prefix_length:packed_length].masked_fill_(~allowed, float("-inf"))
        masks.append((slice(prefix_length + start, prefix_length + stop),
                      bias[None, None, :, :packed_length]))
    return (
        torch.tensor([packed], device=device),
        torch.tensor([positions], device=device),
        torch.tensor(endpoints, device=device),
        (prefix_length, masks),
    )


def chunk_forward(original, hidden, chunk, threshold, recompute=False):
    # Short contexts already fit comfortably on the paired GPUs. Preserve the
    # original GEMM shapes there, avoiding extra FP16 rounding from token splits.
    # Long contexts retain the verified bounded-memory chunk/recompute policy.
    if hidden.shape[-2] <= threshold:
        return original(hidden)
    parts = []
    for value in hidden.split(chunk, dim=-2):
        parts.append(checkpoint(original, value, use_reentrant=False)
                     if recompute and torch.is_grad_enabled() else original(value))
    return torch.cat(parts, dim=-2)


class PairModel:
    """One replica, with 14 Qwen layers per GPU."""

    def __init__(self, path, first_device, graph):
        from peft import LoraConfig, TaskType, get_peft_model
        from transformers import AttentionInterface, AutoModelForSequenceClassification, AutoTokenizer
        from transformers.masking_utils import AttentionMaskInterface, ALL_MASK_ATTENTION_FUNCTIONS

        self.devices = [torch.device("cuda", first_device + i) for i in range(2)]
        self.tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
        self.tokenizer.pad_token = self.tokenizer.eos_token
        AttentionInterface.register("risk_sdpa", branch_attention)
        AttentionMaskInterface.register("risk_sdpa", ALL_MASK_ATTENTION_FUNCTIONS["sdpa"])
        base = AutoModelForSequenceClassification.from_pretrained(
            path, local_files_only=True, num_labels=1, dtype=torch.float16,
            attn_implementation="risk_sdpa",
        )
        if len(base.model.layers) != 28 or set(base.config.layer_types) != {"full_attention"}:
            raise ValueError("Expected Qwen2.5-1.5B with 28 full-attention layers")
        base.config.pad_token_id = self.tokenizer.pad_token_id
        base.config.use_cache = False
        self.model = get_peft_model(base, LoraConfig(
            task_type=TaskType.SEQ_CLS, r=8, lora_alpha=16, lora_dropout=0.05,
            target_modules=["q_proj", "v_proj"], modules_to_save=["score"], bias="none",
        ))
        self.model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        self.model.enable_input_require_grads()
        for parameter in self.model.parameters():
            if parameter.requires_grad:
                parameter.data = parameter.data.float()
        self.model.to(self.devices[0])
        self.block = 4
        self.shared_prefix_limit = 8000
        # State chunked all contexts. Event and Evidence kept short GEMMs intact.
        chunked = partial(chunk_forward, chunk=1024, threshold=0 if graph == "state" else 4096)
        base = self.model.get_base_model()
        backbone = base.model
        backbone.embed_tokens.to(self.devices[0])
        for i, layer in enumerate(backbone.layers):
            layer.to(self.devices[i // 14])
            # Per-token feedforward can be evaluated in chunks without changing attention.
            layer.mlp.forward = partial(chunked, layer.mlp.forward, recompute=True)
            for name in ('input_layernorm', 'post_attention_layernorm'):
                norm = getattr(layer, name)
                norm.forward = partial(chunked, norm.forward)
            for name in ('q_proj', 'v_proj'):
                linear = getattr(layer.self_attn, name)
                linear.forward = partial(chunked, linear.forward)
        backbone.norm.to(self.devices[1])
        backbone.norm.forward = partial(chunked, backbone.norm.forward)
        base.score.to(self.devices[1])
        self.model.train()
        torch.cuda.empty_cache()

    def grouped_logits(self, candidates):
        base = self.model.get_base_model()
        backbone = base.model
        packed, positions, endpoints, layout = shared_layout(
            candidates, self.tokenizer.pad_token_id, self.devices[0]
        )
        # Exactly one stage crossing of hidden state. Layout and RoPE are small metadata.
        layouts = [layout, (layout[0], [(s, m.to(self.devices[1])) for s, m in layout[1]])]
        with torch.autocast('cuda', dtype=torch.float16):
            hidden = backbone.embed_tokens(packed)
            rope0 = backbone.rotary_emb(hidden, positions)
            ropes = [rope0, tuple(v.to(self.devices[1]) for v in rope0)]
            for stage in range(2):
                hidden = hidden.to(self.devices[stage])
                layers = list(backbone.layers[stage*14:(stage+1)*14])
                for offset in range(0, 14, self.block):
                    segment = layers[offset:offset+self.block]
                    def run_segment(x, segment=segment, stage=stage):
                        for layer in segment:
                            x = layer(x, attention_mask=None, position_embeddings=ropes[stage],
                                      branch_layout=layouts[stage], use_cache=False)
                        return x
                    hidden = checkpoint(run_segment, hidden, use_reentrant=False)
            # Only terminal hidden states are consumed by the classifier; normalization
            # and the scalar head are token-local, so no unused full-sequence output.
            terminal = hidden[0, endpoints.to(self.devices[1])]
            return base.score(backbone.norm(terminal)).float().flatten()

    def decision_logits(self, ids):
        for group in shared_groups(ids, self.shared_prefix_limit):
            yield group, self.grouped_logits(ids[group])


def backward(model, ids, labels, scaler, divisor=1):
    targets = torch.tensor(labels, dtype=torch.float32, device=model.devices[-1])
    weights = (torch.ones_like(targets) if len(labels) == 1 else
               torch.where(targets == 1, 0.5, 0.5 / (len(labels) - 1)))
    for group, logits in model.decision_logits(ids):
        errors = F.binary_cross_entropy_with_logits(logits, targets[group], reduction="none")
        loss = (errors * weights[group]).sum()
        if not torch.isfinite(loss):
            raise ValueError("Nonfinite loss")
        scaler.scale(loss / divisor).backward()
