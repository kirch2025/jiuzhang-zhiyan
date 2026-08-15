from .system_settings_schemas import AiModelProviderPreset

AI_MODEL_PROVIDER_PRESETS: tuple[AiModelProviderPreset, ...] = (
    AiModelProviderPreset(
        id="mimo",
        name="Xiaomi MiMo",
        base_url="https://token-plan-cn.xiaomimimo.com/v1",
        default_model="mimo-v2.5-pro",
        model_examples=["mimo-v2.5-pro", "mimo-v2.5"],
        note="MiMo OpenAI兼容端点；套餐、API Key与Base URL必须匹配。",
    ),
    AiModelProviderPreset(
        id="openai",
        name="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-5.2",
        model_examples=["gpt-5.2", "gpt-5-mini", "gpt-4.1"],
        note="使用OpenAI API项目密钥；模型可用性以当前账户返回为准。",
    ),
    AiModelProviderPreset(
        id="deepseek",
        name="DeepSeek",
        base_url="https://api.deepseek.com",
        default_model="deepseek-chat",
        model_examples=["deepseek-chat", "deepseek-reasoner"],
        note="DeepSeek官方OpenAI兼容接口。",
    ),
    AiModelProviderPreset(
        id="qwen",
        name="阿里云百炼 · 通义千问",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        default_model="qwen-plus",
        model_examples=["qwen-plus", "qwen-max", "qwen-flash"],
        note="默认北京地域按量付费兼容端点；业务空间或套餐地址可自行覆盖。",
    ),
    AiModelProviderPreset(
        id="zhipu",
        name="智谱BigModel",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4.5",
        model_examples=["glm-4.5", "glm-4.5-air"],
        note="智谱OpenAI兼容接口；模型ID允许直接改写。",
    ),
    AiModelProviderPreset(
        id="moonshot",
        name="Moonshot · Kimi",
        base_url="https://api.moonshot.cn/v1",
        default_model="kimi-k2.5",
        model_examples=["kimi-k2.5", "moonshot-v1-128k"],
        note="Moonshot官方OpenAI兼容端点；请按账户可用模型填写。",
    ),
    AiModelProviderPreset(
        id="doubao",
        name="火山引擎 · 豆包",
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        default_model="",
        model_examples=[],
        note="填写火山方舟推理接入点ID或账户实际开放的模型ID。",
    ),
    AiModelProviderPreset(
        id="hunyuan",
        name="腾讯混元",
        base_url="https://api.hunyuan.cloud.tencent.com/v1",
        default_model="hunyuan-turbos-latest",
        model_examples=["hunyuan-turbos-latest"],
        note="腾讯混元OpenAI兼容端点；可替换为账户实际开放模型。",
    ),
    AiModelProviderPreset(
        id="qianfan",
        name="百度智能云千帆",
        base_url="https://qianfan.baidubce.com/v2",
        default_model="ernie-4.5-turbo-128k",
        model_examples=["ernie-4.5-turbo-128k"],
        note="千帆OpenAI兼容端点；模型ID以控制台权限为准。",
    ),
    AiModelProviderPreset(
        id="openrouter",
        name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        default_model="",
        model_examples=[],
        note="聚合路由端点；填写provider/model形式的模型ID。",
    ),
    AiModelProviderPreset(
        id="siliconflow",
        name="SiliconFlow",
        base_url="https://api.siliconflow.cn/v1",
        default_model="",
        model_examples=[],
        note="模型聚合端点；填写控制台当前可用模型ID。",
    ),
    AiModelProviderPreset(
        id="custom",
        name="自定义兼容服务",
        base_url="http://127.0.0.1:11434/v1",
        default_model="",
        model_examples=[],
        note="支持任意OpenAI Chat Completions兼容端点；公网必须HTTPS，本机回环可用HTTP。",
        custom_endpoint=True,
    ),
)


def provider_presets() -> list[AiModelProviderPreset]:
    return [preset.model_copy(deep=True) for preset in AI_MODEL_PROVIDER_PRESETS]


def provider_display_name(provider: str) -> str:
    for preset in AI_MODEL_PROVIDER_PRESETS:
        if preset.id == provider:
            return preset.name
    return provider
