# Hosted routes accept non-sensitive inputs only. Keep the native catalog names for protocol selection.
retryPolicy:
let
  keyed =
    displayName: apiKeyEnv: extra:
    {
      inherit displayName apiKeyEnv retryPolicy;
    }
    // extra;

  cohereModels = [
    {
      id = "command-a-plus-05-2026"; # default; the page's own example model
      contextWindow = 256000;
      maxTokens = 8192;
      reasoningEfforts.high = "high";
    }
    {
      id = "command-a-reasoning-08-2025";
      contextWindow = 256000;
      maxTokens = 32768;
      reasoningEfforts.high = "high";
    }
    {
      id = "command-a-03-2025";
      contextWindow = 256000;
      maxTokens = 8192;
    }
    {
      id = "command-r-plus-08-2024";
      contextWindow = 128000;
      maxTokens = 4096;
    }
  ];
in
{
  google = {
    displayName = "Google Gemini (AI Studio)";
    apiKeyEnv = "GEMINI_API_KEY";
    inherit retryPolicy;
    models = [
      { id = "gemini-3.8-flash"; }
      { id = "gemini-3.7-flash"; }
      { id = "gemini-3.6-flash"; }
      { id = "gemini-3.5-flash"; }
      { id = "gemini-3-flash-preview"; }
      { id = "gemini-3.1-pro-preview"; }
      { id = "gemini-2.5-pro"; }
      { id = "gemini-2.5-flash"; }
      { id = "gemini-3.5-flash-lite"; }
      { id = "gemini-3.1-flash-lite"; }
      { id = "gemini-2.5-flash-lite"; }
    ];
  };

  groq = keyed "Groq" "GROQ_API_KEY" {
    retryPolicy = retryPolicy // {
      backoff = {
        initialDelayMs = 60000;
        maxDelayMs = 60000;
        jitterRatio = 0;
      };
    };
    models = [
      {
        id = "qwen/qwen3.8-27b"; # default; Tom's wanted model
        compat.supportsDeveloperRole = false;
      }
      { id = "openai/gpt-oss-120b"; }
      { id = "openai/gpt-oss-20b"; }
    ];
  };

  mistral = keyed "Mistral (Experiment plan)" "MISTRAL_API_KEY" {
    models = [
      { id = "mistral-medium-latest"; } # default; reasoning
      { id = "magistral-medium-latest"; } # reasoning
      { id = "codestral-latest"; } # code; DSH_ROUTE=codestral
      { id = "devstral-latest"; } # agentic code
      { id = "mistral-small-latest"; }
      { id = "ministral-14b-2512"; }
    ];
  };

  cohere = keyed "Cohere (trial)" "COHERE_API_KEY" {
    api = "openai-completions";
    baseURL = "https://api.cohere.com/compatibility/v1";
    compat = {
      supportsStore = false;
      supportsDeveloperRole = true;
      supportsReasoningEffort = true;
    };
    models = map (m: m // { input = [ "text" ]; }) cohereModels;
  };

  nvidia = keyed "NVIDIA NIM" "NVIDIA_API_KEY" {
    timeoutMs = 120000;
    streamIdleTimeoutMs = 120000;
    models = [
      {
        id = "nvidia/nemotron-3.5-lightning-30b-a3b";
        maxTokens = 4096;
        compat = {
          thinkingFormat = "chat-template";
          chatTemplateKwargs.enable_thinking = false;
        };
      }
      { id = "z-ai/glm-5.3-flash"; } # default; answered with reasoning
      { id = "deepseek-ai/deepseek-v4.1-flash"; }
      { id = "nvidia/nemotron-3.5-super-vl-120b-a12b"; }
      {
        id = "nvidia/nemotron-3-super-120b-a12b"; # listed, not in the catalog
        contextWindow = 262144;
        maxTokens = 32768;
      }
      {
        id = "minimaxai/minimax-m3.1-flash"; # listed, not in the catalog
        contextWindow = 262144;
        maxTokens = 32768;
      }
      { id = "openai/gpt-oss-20b"; }
    ];
  };

  cloudflare-workers-ai = keyed "Cloudflare Workers AI" "CLOUDFLARE_WORKERS_AI_TOKEN" {
    models = [
      { id = "@cf/qwen/qwen3.8-27b"; } # default
      { id = "@cf/deepseek-ai/deepseek-v4-pro-0813"; }
      { id = "@cf/openai/gpt-oss-120b"; }
      { id = "@cf/google/gemma-4-26b-a4b-it"; }
      { id = "@cf/meta/llama-4-scout-17b-16e-instruct"; }
    ];
  };

  huggingface = keyed "Hugging Face (no credits)" "HF_TOKEN" {
    models = [
      {
        id = "openai/gpt-oss-120b:cheapest"; # default; router picks the cheapest provider
        contextWindow = 131072;
        maxTokens = 32768;
      }
      { id = "openai/gpt-oss-120b"; }
      { id = "Qwen/Qwen3.8-27B"; }
      { id = "deepseek-ai/DeepSeek-V4.1-Flash"; }
      { id = "zai-org/GLM-5.3-Flash"; }
    ];
  };

  cerebras = keyed "Cerebras" "CEREBRAS_API_KEY" {
    models = [
      { id = "qwen-3.8-27b"; } # default; answered
      { id = "gpt-oss-120b"; }
    ];
  };

  vercel-ai-gateway = keyed "Vercel AI Gateway (no credits)" "AI_GATEWAY_API_KEY" {
    models = [
      { id = "alibaba/qwen3.8-27b"; } # default; catalog id, not measured
    ];
  };

  subq = keyed "SubQ" "SUBQ_API_KEY" {
    api = "openai-completions";
    baseURL = "https://api.subq.ai/v1";
    compat = {
      supportsStore = false;
      supportsDeveloperRole = false;
      supportsReasoningEffort = true;
      maxTokensField = "max_tokens";
    };
    models = [
      {
        id = "subq-savant-1.4";
        contextWindow = 4000000; # shared by input and output
        maxTokens = 32768; # declared; the docs advise above 16,000
        input = [
          "text"
          "image"
        ];
        reasoningEfforts = {
          low = "low";
          high = "high";
          max = "max";
        };
      }
    ];
  };
}
