"""B02.3: deterministic, synthetic-only model routing. No network transport."""
from dataclasses import dataclass
from contracts.ai_gateway_v1 import AIRequest, Scope, _id, _count

@dataclass(frozen=True)
class ModelManifest:
    provider: str
    model: str
    revision: str
    media: tuple
    max_pages: int
    max_tokens: int
    approved: bool = False
    def __post_init__(self):
        for v in (self.provider, self.model, self.revision):
            _id(v)
        if type(self.media) is not tuple or not self.media or any(v not in ("image", "pdf", "text") for v in self.media) or len(set(self.media)) != len(self.media):
            raise ValueError("Invalid capabilities")
        if not _count(self.max_pages, 100) or not _count(self.max_tokens, 100000):
            raise ValueError("Invalid limits")
        if type(self.approved) is not bool:
            raise ValueError("Invalid approval")

@dataclass(frozen=True)
class RouteDecision:
    state: str
    reason: str
    model: ModelManifest | None = None

def select_basic(request, *, authorized_scope, plan, media, manifest=None, available=False, synthetic=False):
    """Server-owned configuration only; never dispatches or grants authorization."""
    if type(request) is not AIRequest or type(authorized_scope) is not Scope or request.scope != authorized_scope:
        return RouteDecision("REJECTED", "SCOPE_MISMATCH")
    if plan != "basic":
        return RouteDecision("REJECTED", "ENTITLEMENT_DENIED")
    if synthetic is not True:
        return RouteDecision("REJECTED", "SYNTHETIC_ONLY")
    if type(manifest) is not ModelManifest or not manifest.approved:
        return RouteDecision("UNAVAILABLE", "NO_APPROVED_MODEL")
    if available is not True:
        return RouteDecision("UNAVAILABLE", "PROVIDER_UNAVAILABLE")
    if media not in manifest.media or request.pages > manifest.max_pages or request.max_tokens > manifest.max_tokens:
        return RouteDecision("REJECTED", "CAPABILITY_LIMIT")
    return RouteDecision("READY", "BASIC_ROUTE", manifest)
