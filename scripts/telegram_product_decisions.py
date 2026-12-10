from scripts.product_decisions import DECISION_TYPES, ProductDecisionError, validate_decision


def _target_label(context):
    target = context.get("target") if isinstance(context.get("target"), dict) else {}
    decision_type = context.get("decision_type")
    if decision_type == "new_product_candidate_selection":
        return target.get("candidate_id", "")
    if decision_type == "existing_product_improvement_selection":
        return target.get("proposal_id", "")
    if decision_type == "handoff_confirmation":
        return target.get("work_item_id", "")
    if decision_type == "repository_creation_approval":
        return target.get("repository", "")
    if decision_type == "initial_issue_approval":
        return target.get("work_item_id", "")
    if decision_type == "continuous_loop_recovery":
        return target.get("incident_id") or target.get("repository", "")
    return ""


def render_decision_prompt(context):
    if not isinstance(context, dict):
        raise ProductDecisionError("decision context must be an object")
    decision_type = context.get("decision_type")
    if decision_type not in DECISION_TYPES:
        raise ProductDecisionError("unknown decision type")
    target = _target_label(context)
    if not target:
        raise ProductDecisionError("target identity is missing")
    spec = DECISION_TYPES[decision_type]
    if decision_type == "initial_issue_approval":
        summary = context.get("approval_summary")
        lines = list(summary) if isinstance(summary, list) and summary else ["Initial implementation issue approval"]
        lines.extend(
            [
                f"Decision: {decision_type}",
                f"Decision ID: {context.get('decision_id', '')}",
                f"Target: {target}",
                f"Respond with APPROVED {target} or REJECTED {target}.",
                "APPROVE authorizes one live Issue from this draft fingerprint, then agent:ready.",
                "REJECT does not create an Issue, add agent:ready, start Codex, or change the consumer repository.",
                "This decision does not grant implementation write approval.",
            ]
        )
        return "\n".join(lines)
    return "\n".join(
        [
            f"Decision: {decision_type}",
            f"Decision ID: {context.get('decision_id', '')}",
            f"Target: {target}",
            f"Respond with {spec['positive'].upper()} {target} or {spec['negative'].upper()} {target}.",
            "This product decision does not grant implementation write approval, add agent:ready, or override Fleet policy.",
        ]
    )


def _response_result(decision_type, response_text):
    spec = DECISION_TYPES[decision_type]
    text = response_text.strip()
    first = text.split(maxsplit=1)[0].lower() if text else ""
    aliases = {
        "approve": "approved",
        "approved": "approved",
        "select": "selected",
        "selected": "selected",
        "reject": "rejected",
        "rejected": "rejected",
        "defer": "deferred",
        "deferred": "deferred",
    }
    result = aliases.get(first)
    if result is None and "承認" in text:
        result = "approved"
    if result is None and "却下" in text:
        result = "rejected"
    if result is None and ("保留" in text or "延期" in text):
        result = "deferred"
    # Map approved/selected aliases onto decision-type positive values.
    if result == "approved" and spec["positive"] == "selected":
        result = "selected"
    if result == "selected" and spec["positive"] == "approved":
        result = "approved"
    allowed = {spec["positive"], spec["negative"]}
    if spec.get("deferred"):
        allowed.add(spec["deferred"])
    if result not in allowed:
        raise ProductDecisionError("Telegram response does not match expected decision result")
    return result


def _response_mentions_target(response_text, target):
    if not target:
        raise ProductDecisionError("target identity is missing")
    if target in response_text:
        return True
    words = response_text.split()
    return target in words or response_text.strip().endswith(target)


def normalize_telegram_response(context, *, response_text, human_actor, observed_at, provenance):
    if not isinstance(response_text, str):
        raise ProductDecisionError("Telegram response must be text")
    render_decision_prompt(context)
    decision_type = context["decision_type"]
    target_label = _target_label(context)
    result = _response_result(decision_type, response_text)
    if not _response_mentions_target(response_text, target_label):
        raise ProductDecisionError("Telegram response target is missing or ambiguous")
    decision = {
        "decision_id": context["decision_id"],
        "decision_type": decision_type,
        "target": context["target"],
        "result": result,
        "human_actor": human_actor,
        "source_run": context["source_run"],
        "work_item_id": context.get("work_item_id"),
        "candidate": context.get("candidate"),
        "proposal": context.get("proposal"),
        "product": context.get("product"),
        "repository": context.get("repository"),
        "observed_at": observed_at,
        "provenance": provenance,
    }
    return validate_decision(decision)
