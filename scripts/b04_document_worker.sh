#!/usr/bin/env bash
set -euo pipefail
engine="${1:?engine required}"
case "$engine" in
  smolvlm)
    repo="HuggingFaceTB/SmolVLM-256M-Instruct"
    revision="03ba0073fef899ac2cac7e7f8c15e6711b5ff32f"
    digest="74dea5904032e5ae99a2e0eef5179e6ac0f1dedc3ab0c7c2a5d4d387c843203e"
    extra="chat_template.json"
    limit=540
    ;;
  florence)
    repo="florence-community/Florence-2-base"
    revision="00921df66db728a9ceb750f5eca43e5c203a2051"
    digest="62f3e696da74f8869a68ddb529a9b3e14eb25b21c592cb3dea6179bf944df6a0"
    extra=""
    limit=180
    ;;
  *) exit 2 ;;
esac
report="$RUNNER_TEMP/b04-doc-report"
dir="$(mktemp -d "$RUNNER_TEMP/b04-model.XXXXXXXX")"
trap 'rc=$?; printf "%s\\n" "$rc" > "$report/$engine-exit-code.txt"; rm -rf -- "$dir"' EXIT
base="https://huggingface.co/$repo/resolve/$revision"
printf '%s %s\n' "$repo" "$revision" > "$report/$engine-revision.txt"
for f in added_tokens.json config.json generation_config.json merges.txt preprocessor_config.json processor_config.json special_tokens_map.json tokenizer.json tokenizer_config.json vocab.json $extra; do
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 20 --max-filesize 6000000 "$base/$f" -o "$dir/$f"
done
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 150 --max-filesize 650000000 "$base/model.safetensors" -o "$dir/model.safetensors"
printf '%s  %s\n' "$digest" "$dir/model.safetensors" | sha256sum --check
(cd "$dir" && sha256sum *) > "$report/$engine-sha256.txt"
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 timeout --kill-after=5s "${limit}s" python -m dsa.document_vision_models "$engine" "$dir" > "$report/$engine.json.tmp"
mv "$report/$engine.json.tmp" "$report/$engine.json"
