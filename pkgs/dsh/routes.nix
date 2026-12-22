{ localModel }:
let
  defaultRoute = {
    provider = "google";
    model = "gemini-3.8-flash";
  };

  zenProvider = "opencode-zen-free-provider";
in
{
  inherit defaultRoute zenProvider;
  # A null effort removes the field for models that reject it.
  routes = {
    gemini = defaultRoute;
    gemini-pro = {
      provider = "google";
      model = "gemini-3.1-pro-preview";
    };
    gemini-lite = {
      provider = "google";
      model = "gemini-3.5-flash-lite";
    };
    gufo = {
      provider = "gufo";
      model = localModel.modelId;
      reasoningEffort = null;
    };
    groq = {
      provider = "groq";
      model = "qwen/qwen3.8-27b";
    };
    groq-oss = {
      provider = "groq";
      model = "openai/gpt-oss-120b";
    };
    mistral = {
      provider = "mistral";
      model = "mistral-medium-latest";
    };
    codestral = {
      provider = "mistral";
      model = "codestral-latest";
    };
    cohere = {
      provider = "cohere";
      model = "command-a-plus-05-2026";
    };
    nvidia = {
      provider = "nvidia";
      model = "nvidia/nemotron-3.5-lightning-30b-a3b";
      reasoningEffort = null;
    };
    nvidia-glm = {
      provider = "nvidia";
      model = "z-ai/glm-5.3-flash";
    };
    nvidia-deepseek = {
      provider = "nvidia";
      model = "deepseek-ai/deepseek-v4.1-flash";
    };
    cloudflare = {
      provider = "cloudflare-workers-ai";
      model = "@cf/qwen/qwen3.8-27b";
      reasoningEffort = null;
    };
    cloudflare-deepseek = {
      provider = "cloudflare-workers-ai";
      model = "@cf/deepseek-ai/deepseek-v4-pro-0813";
      reasoningEffort = null;
    };
    huggingface = {
      provider = "huggingface";
      model = "openai/gpt-oss-120b:cheapest";
      reasoningEffort = null;
    };
    cerebras = {
      provider = "cerebras";
      model = "qwen-3.8-27b";
    };
    cerebras-oss = {
      provider = "cerebras";
      model = "gpt-oss-120b";
    };
    vercel = {
      provider = "vercel-ai-gateway";
      model = "alibaba/qwen3.8-27b";
    };
    subq = {
      provider = "subq";
      model = "subq-savant-1.4";
    };
    zen-deepseek = {
      provider = zenProvider;
      model = "deepseek-v4.1-flash-free";
    };
    zen-glm = {
      provider = zenProvider;
      model = "glm-5.3-flash-free";
    };
  };
}
