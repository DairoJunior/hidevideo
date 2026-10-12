"""User-safe errors for unavailable model capabilities."""


class ModelCapabilityUnavailable(RuntimeError):
    def __init__(self, capabilities: tuple[str, ...]):
        self.capabilities = capabilities
        super().__init__("model_capability_unavailable:" + ",".join(capabilities))
