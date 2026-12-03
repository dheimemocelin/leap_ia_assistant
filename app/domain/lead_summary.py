"""Structured, local summary for an accepted next step in the sales journey."""


def lead_summary(profile: dict) -> dict | None:
    signals = set(profile.get("signals") or [])
    if profile.get("visit_interest") is True:
        step = profile.get("next_step")
        if step not in {"visita", "test drive"}:
            step = "visita"
        status = (
            "aguardando_confirmacao"
            if profile.get("visit_preference")
            or (
                profile.get("visit_date")
                and (profile.get("visit_period") or profile.get("visit_time"))
            )
            else "aguardando_preferencia"
        )
    elif profile.get("consent") == "granted" and signals.intersection(
        {"human_contact_requested", "handoff_offer_accepted"}
    ):
        step = "contato"
        status = "autorizado"
    else:
        return None

    return {
        "nome": profile.get("display_name") or profile.get("contact_name") or "não informado",
        "modelo_interesse": profile.get("interest_model"),
        "versao": profile.get("powertrain"),
        "uso": {
            "contextos": profile.get("use_contexts")
            or ([profile["usage"]] if profile.get("usage") else []),
            "pessoas": profile.get("passengers"),
            "recarga": profile.get("charging_access"),
            "garagem": profile.get("has_garage"),
        },
        "pagamento": profile.get("payment_method"),
        "troca": {
            "tem_usado": profile.get("trade_in_interest"),
            "modelo": profile.get("trade_in_model"),
            "ano": profile.get("trade_in_year"),
        },
        "prazo_compra": profile.get("purchase_timeline"),
        "cidade": profile.get("city"),
        "proximo_passo": {
            "tipo": step,
            "dia_periodo": profile.get("visit_preference"),
            "data": profile.get("visit_date"),
            "periodo": profile.get("visit_period"),
            "horario": profile.get("visit_time"),
            "status": status,
        },
        "observacoes": {
            "necessidades": profile.get("needs") or [],
            "objecoes": profile.get("objections") or [],
            "duvidas_em_aberto": profile.get("open_questions") or [],
        },
    }
