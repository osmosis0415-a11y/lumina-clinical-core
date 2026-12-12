"""Provisional LCQI engineering gate; never authorizes clinical release."""
import math
WEIGHTS={"facts":25,"handwriting":15,"completeness":15,"investigations":10,
         "medications":10,"context":10,"writing":5,"contradictions":5,"format":5}

def assess_quality(scores, critical_errors, unseen_evaluated, reference_reviewed):
    if set(scores)!=set(WEIGHTS):
        raise ValueError("All nine independently measured dimensions required")
    if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in scores.values()):
        raise ValueError("Scores must be finite fractions")
    if type(critical_errors) is not int or critical_errors<0:
        raise ValueError("Invalid critical error count")
    total=sum(scores[k]*w for k,w in WEIGHTS.items())
    return {"lcqi":total,"engineering_target_met":total>=95 and critical_errors==0 and unseen_evaluated is True and reference_reviewed is True,
            "clinical_release_allowed":False}
