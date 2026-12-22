{ lib }:
let
  slots = prefix: count: map (n: "${prefix}-${toString n}") (lib.range 1 count);
in
{
  GEMINI_API_KEY = slots "gemini-api-key" 3;
  OPENCODE_ZEN_FREE_API_KEY = slots "opencode-zen-key" 4;
  GROQ_API_KEY = slots "groq-api-key" 3;
  MISTRAL_API_KEY = slots "mistral-api-key" 3;
  COHERE_API_KEY = slots "cohere-api-key" 5;
  NVIDIA_API_KEY = [ "nvidia-api-key-1" ];
  CLOUDFLARE_WORKERS_AI_TOKEN = [ "cloudflare-workers-ai-token-1" ];
  CLOUDFLARE_ACCOUNT_ID = [ "cloudflare-account-id" ];
  HF_TOKEN = [ "huggingface-inference-token-1" ];
  CEREBRAS_API_KEY = [ "cerebras-api-key-1" ];
  AI_GATEWAY_API_KEY = [ "vercel-ai-gateway-key-1" ];
  SUBQ_API_KEY = slots "subq-api-key" 4;
}
