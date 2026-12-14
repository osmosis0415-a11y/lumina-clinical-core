"""Offline fictional-development terminology suggestions; never clinical facts."""
import re
from collections import defaultdict

WORD = re.compile(r"[A-Za-z]{3,64}", re.ASCII)
# Deliberately small, explicit starter vocabulary; no drug or dose substitutions.
VOCABULARY = {
    "dermatology": ("erythema", "papule", "plaque", "vesicle", "pruritus"),
    "medicine": ("dyspnea", "edema", "tachycardia", "hypotension"),
    "surgery": ("incision", "suture", "debridement"),
    "pediatrics": ("neonate", "jaundice", "feeding"),
    "obg": ("placenta", "gestation", "uterus"),
}
PROTECTED = {"no", "not", "nil", "none", "denies", "without", "absent", "negative", "positive", "normal", "abnormal"}

def _one_edit(a, b):
    if a == b or abs(len(a)-len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x,y in zip(a,b)) == 1
    if len(a) > len(b):
        a,b = b,a
    return any(b[:i]+b[i+1:] == a for i in range(len(b)))

def review_token(raw, specialty, *, writer=None, correction_packet=None):
    """Return review-only suggestions, never a replacement or assertion.

    Packet must originate from prepare_corrections; caller must verify its
    provenance. Digest is integrity evidence, not authentication.
    """
    if specialty not in VOCABULARY:
        raise ValueError("UNKNOWN_SPECIALTY")
    if not isinstance(raw,str) or len(raw)>4000:
        raise ValueError("INVALID_TOKEN")
    out = {"original":raw,"suggestions":[],"review_required":True,
           "automatic_replacement":False,"clinical_promotion":False}
    if not WORD.fullmatch(raw) or raw.isupper() or raw.lower() in PROTECTED:
        return out
    token=raw.lower()
    vocab=VOCABULARY[specialty]
    if token in vocab:
        return out
    candidates=defaultdict(set)
    if len(token)>=5:
        for term in vocab:
            if _one_edit(token,term):
                candidates[term].add("specialty_vocabulary")
    if correction_packet is not None:
        from dsa.correction_learning import digest
        p=correction_packet
        if not isinstance(p,dict) or p.get("packet_digest") != digest({k:v for k,v in p.items() if k!="packet_digest"}):
            raise ValueError("PACKET_INTEGRITY")
        if p.get("fictional_only") is not True or p.get("development_only") is not True or p.get("activation_allowed") is not False:
            raise PermissionError("DEVELOPMENT_PACKET_REQUIRED")
        # Existing packet retains reference but not raw prediction text.
        # Do not infer a correction pair from an index or a reference alone.
        # Writer-specific references only corroborate vocabulary suggestions.
        if writer is not None:
            for record in p["records"]:
                if record["writer"] != writer:
                    continue
                for row in record["reference"]:
                    term=row["text"].lower()
                    if term in candidates and WORD.fullmatch(term):
                        candidates[term].add("writer_reference")
    out["suggestions"]=[{"term":term,"sources":sorted(sources)} for term,sources in sorted(candidates.items())]
    return out
