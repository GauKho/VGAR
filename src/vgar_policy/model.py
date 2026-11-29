"""Pinned Qwen3-1.7B and selected LoRA adapter, loaded only by a worker request."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from .config import PolicyConfig, write_json


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class LocalQwen:
    def __init__(self, cfg: PolicyConfig, run_dir: Path):
        # No library import here happens at MCP startup/list_tools.
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, set_seed

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA required; CPU weight loading is disabled")
        if torch.cuda.mem_get_info(0)[0] < 4.5 * 2**30:
            raise RuntimeError("Insufficient free GPU memory; close other GPU kernels first")
        receipt = json.loads((Path(cfg.model_path) / "verified_weights.json").read_text(encoding="utf-8-sig"))
        if receipt["model_id"] != cfg.model_id or receipt["revision"] != cfg.model_revision:
            raise ValueError("Base-model identity differs from host pin")
        for name, expected in receipt["files"].items():
            path = (Path(cfg.model_path) / name).resolve()
            if not path.is_relative_to(Path(cfg.model_path).resolve()):
                raise ValueError("Invalid model inventory path")
            if path.stat().st_size != expected["bytes"] or sha256(path) != expected["sha256"]:
                raise ValueError(f"Base model checksum mismatch: {name}")
        if cfg.use_adapter and sha256(Path(cfg.adapter_path) / "adapter_model.safetensors") != cfg.adapter_sha256:
            raise ValueError("Adapter checksum differs from host pin")
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        set_seed(cfg.seed)
        torch.set_num_threads(4)
        self.cfg = cfg
        self.tokenizer = AutoTokenizer.from_pretrained(cfg.model_path, local_files_only=True)
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                  bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
        base = AutoModelForCausalLM.from_pretrained(cfg.model_path, local_files_only=True,
            quantization_config=quant, device_map={"": 0}, torch_dtype=dtype)
        if cfg.use_adapter:
            from peft import PeftModel
            self.model = PeftModel.from_pretrained(base, cfg.adapter_path, local_files_only=True, is_trainable=False)
        else:
            self.model = base
        self.model.eval()
        from importlib.metadata import version
        write_json(run_dir / "model-identity.json", {"model_id": cfg.model_id, "revision": cfg.model_revision,
            "variant": "adapter_" + cfg.adapter_label if cfg.use_adapter else "base_model", "policy_profile": cfg.policy_profile,
            "adapter_path": cfg.adapter_path if cfg.use_adapter else None,
            "adapter_sha256": cfg.adapter_sha256 if cfg.use_adapter else None,
            "all_base_checksums_verified": True, "dtype": str(dtype), "quantization": "nf4 double quant",
            "gpu": torch.cuda.get_device_name(0), "seed": cfg.seed, "do_sample": False,
            "enable_thinking": False, "max_new_tokens": cfg.max_new_tokens, "training": False,
            "adapter_config": json.loads((Path(cfg.adapter_path) / "adapter_config.json").read_text()) if cfg.use_adapter else None,
            "libraries": {name: version(name) for name in ("torch", "transformers", "peft", "bitsandbytes", "mcp")}})

    def render(self, messages, tools):
        return self.tokenizer.apply_chat_template(messages, tools=tools or None, tokenize=False,
                                                  add_generation_prompt=True, enable_thinking=False)

    def prompt_tokens(self, messages, tools):
        return len(self.tokenizer(self.render(messages, tools), add_special_tokens=False)["input_ids"])

    def generate(self, messages, tools):
        import torch
        from transformers import StoppingCriteria, StoppingCriteriaList
        first_token = [None]

        class FirstToken(StoppingCriteria):
            def __call__(self, input_ids, scores, **kwargs):
                if first_token[0] is None:
                    torch.cuda.synchronize()
                    first_token[0] = time.monotonic() - generation_started
                return False

        prepared_started = time.monotonic()
        inputs = self.tokenizer(self.render(messages, tools), add_special_tokens=False, return_tensors="pt").to("cuda:0")
        count = int(inputs.input_ids.shape[1])
        if count + self.cfg.max_new_tokens > self.cfg.context_tokens:
            raise RuntimeError("Context guard: no generation performed")
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        memory_before = cuda_memory(torch)
        generation_started = time.monotonic()
        with torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=self.cfg.max_new_tokens, do_sample=False,
                use_cache=True, logits_to_keep=1, eos_token_id=self.tokenizer.eos_token_id,
                pad_token_id=self.tokenizer.pad_token_id or self.tokenizer.eos_token_id,
                stopping_criteria=StoppingCriteriaList([FirstToken()]))
        torch.cuda.synchronize()
        generation_seconds = time.monotonic() - generation_started
        memory_after = cuda_memory(torch)
        new = output[0, count:].detach().cpu()
        text = self.tokenizer.decode(new, skip_special_tokens=False)
        for marker in ("<|im_end|>", "<|endoftext|>"):
            text = text.replace(marker, "")
        return text.strip(), {"prompt_tokens": count, "completion_tokens": len(new),
            "seconds": time.monotonic() - prepared_started, "output_hit_limit": len(new) >= self.cfg.max_new_tokens,
            "generation_only_seconds": generation_seconds, "first_token_seconds": first_token[0],
            "remaining_decode_seconds": max(0, generation_seconds - first_token[0]) if first_token[0] is not None else None,
            "cuda_before": memory_before, "cuda_after": memory_after,
            "timing_note": "First-token time includes prefill and first-token generation, not pure prefill."}


def cuda_memory(torch):
    free, total = torch.cuda.mem_get_info(0)
    return {"allocated_mib": round(torch.cuda.memory_allocated(0) / 2**20, 1),
            "reserved_mib": round(torch.cuda.memory_reserved(0) / 2**20, 1),
            "peak_allocated_mib": round(torch.cuda.max_memory_allocated(0) / 2**20, 1),
            "device_free_mib": round(free / 2**20, 1), "device_total_mib": round(total / 2**20, 1)}
