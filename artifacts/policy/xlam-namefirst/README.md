# Selected VGAR retrieval adapter

This folder contains the actual xLAM name-first LoRA weights used by the optional
VGAR retrieval policy, from run `20261124T095827643889Z`. It is committed directly
to Git (no Git LFS or separate adapter download is required).

| Item | Value |
| --- | --- |
| Base model | `Qwen/Qwen3-1.7B` |
| Base revision | `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e` |
| Weight file | `adapter_model.safetensors`, 6,437,272 bytes |
| Weight SHA256 | `59172f917d199c74e9f5d064b8224dd1d2d141435615bed0deaa96540ab6a229` |
| LoRA | rank 8, alpha 16, dropout 0.05, `q_proj` and `v_proj` |

The weight file is byte-identical to the selected training output. For portability,
`adapter_config.json` replaces the training machine's absolute base-model path
with the public model ID and pins its revision. All LoRA settings are unchanged.
`manifest.json` records both distributed files and these metadata changes.

The runtime supplies the separately loaded base model to PEFT explicitly and uses
the base snapshot's tokenizer. Adapter-side tokenizer copies are therefore not
needed here. The approximately 4.07 GB base model is not committed.

Follow [the usage guide](../../../docs/local_retrieval_policy.md) to install the
environment, prepare the pinned base model and create an external ON/OFF profile.
Pass this folder to `vgar_policy.setup --adapter-path`.
