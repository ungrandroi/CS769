"""Pretrained Qwen sequence classifier with LoRA and a scalar risk head."""
from pathlib import Path


def efficient_attention(module, query, key, value, attention_mask, dropout=0., scaling=None, **kwargs):
    """Equivalent grouped attention using repeated KV on pre-Ampere GPUs.

    HF 4.57 enables native GQA for mask-free SDPA. On Turing that falls back
    to quadratic math attention. Explicit repetition permits PyTorch's efficient
    kernel without changing attention semantics or removing any graph tokens.
    """
    import torch
    from torch.nn.attention import SDPBackend, sdpa_kernel
    from transformers.integrations.sdpa_attention import repeat_kv
    key = repeat_kv(key, module.num_key_value_groups)
    value = repeat_kv(value, module.num_key_value_groups)
    if attention_mask is not None and attention_mask.ndim == 4:
        attention_mask = attention_mask[:, :, :, :key.shape[-2]]
    causal = query.shape[2] > 1 and attention_mask is None and getattr(module, "is_causal", True)
    with sdpa_kernel(SDPBackend.EFFICIENT_ATTENTION):
        output = torch.nn.functional.scaled_dot_product_attention(
            query, key, value, attn_mask=attention_mask, dropout_p=dropout,
            scale=scaling, is_causal=causal,
        )
    return output.transpose(1, 2).contiguous(), None


def load_tokenizer(model_path):
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
    tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"
    return tokenizer


def build(config, tokenizer):
    import torch
    from peft import LoraConfig, TaskType, get_peft_model
    from transformers import AutoModelForSequenceClassification, AttentionInterface
    from transformers.masking_utils import AttentionMaskInterface, ALL_MASK_ATTENTION_FUNCTIONS
    AttentionInterface.register("risk_efficient_sdpa", efficient_attention)
    AttentionMaskInterface.register("risk_efficient_sdpa", ALL_MASK_ATTENTION_FUNCTIONS["sdpa"])
    model = AutoModelForSequenceClassification.from_pretrained(
        config["model_path"], local_files_only=True, num_labels=config.get("output_heads", 1),
        dtype=torch.float16, attn_implementation="risk_efficient_sdpa",
    )
    model.config.pad_token_id = tokenizer.pad_token_id
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        task_type=TaskType.SEQ_CLS, r=config["lora_rank"],
        lora_alpha=2 * config["lora_rank"], lora_dropout=config.get("lora_dropout", .05),
        target_modules=["q_proj", "v_proj"], modules_to_save=["score"], bias="none",
    ))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    # FP32 trainable parameters allow stable scaling while frozen weights use FP16.
    for parameter in model.parameters():
        if parameter.requires_grad:
            parameter.data = parameter.data.float()
    return model.to("cuda")


def encode(rows, tokenizer, max_length):
    encoded = []
    for row in rows:
        ids = tokenizer(row["text"], add_special_tokens=False, truncation=False)["input_ids"]
        if len(ids) > max_length:
            raise ValueError(f"Input {row['id']} has {len(ids)} tokens, exceeds {max_length}; refusing silent truncation")
        encoded.append(ids)
    return encoded


def tensor_input(ids):
    import torch
    ids = torch.tensor([ids], dtype=torch.long, device="cuda")
    return {"input_ids": ids, "attention_mask": torch.ones_like(ids)}
