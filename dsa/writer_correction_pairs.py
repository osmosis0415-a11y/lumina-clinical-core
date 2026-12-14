"""Fictional development only. No clinical replacement or model activation."""
from dsa.correction_learning import prepare_corrections, digest

def build_writer_pairs(directory, manifest_sha256, observations, *, writer,
                       attest_fictional_consent=False):
    """Revalidate source pixels and frozen labels before deriving exact pairs.

    Writer is a selection key, not authentication. Raw OCR remains untrusted.
    """
    if not isinstance(writer,str) or not writer:
        raise ValueError("WRITER_REQUIRED")
    packet=prepare_corrections(directory,manifest_sha256,observations,
                               attest_fictional_consent=attest_fictional_consent)
    by_id={o["sample_id"]:o for o in observations}
    pairs=[]
    for record in packet["records"]:
        if record["writer"] != writer:
            continue
        obs=by_id[record["sample_id"]]
        if digest(obs)!=record["observation_digest"]:
            raise ValueError("OBSERVATION_CHANGED")
        for match in record["matches"]:
            if match["state"]!="TEXT_CORRECTION":
                continue
            ref=record["reference"][match["reference_index"]]
            pred=obs["predictions"][match["prediction_index"]]
            pairs.append({"sample_id":record["sample_id"],
                          "image_sha256":record["image_sha256"],
                          "model_revision":record["model_revision"],
                          "observation_digest":record["observation_digest"],
                          "reference_digest":record["reference_digest"],
                          "bbox":list(ref["bbox"]),
                          "original":pred["text"],"reference":ref["text"]})
    result={"version":1,"writer":writer,"manifest_sha256":manifest_sha256,
            "source_packet_digest":packet["packet_digest"],"pairs":pairs,
            "fictional_only":True,"development_only":True,
            "automatic_replacement":False,"activation_allowed":False}
    result["pair_digest"]=digest(result)
    return result
