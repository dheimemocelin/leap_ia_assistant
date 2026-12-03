"""Bounded interpretation of customer-owned facts in a sales conversation."""

import re
from datetime import date

from app.agent.consultative import LeadProfile
from app.catalog.media_library import norm
from app.policy.catalog_pricing import PAYMENT_QUESTION, TRADE_IN_QUESTION

QUESTIONS = {
    "payment_method": PAYMENT_QUESTION,
    "trade_in": TRADE_IN_QUESTION,
    "trade_in_vehicle": "Qual é o modelo e o ano do seu usado?",
    "purchase_timeline": "Pra quando você está pensando na compra?",
    "test_drive": "Você gostaria de fazer um test drive?",
    "city": "Em que cidade você prefere fazer o test drive?",
    "visit_preference": "Qual dia e período funcionam melhor pra você?",
    "passengers": "Quantas pessoas costumam viajar com você?",
}

DECLINE = re.compile(
    r"(?:prefiro nao(?: responder| informar| dizer)?|nao quero (?:responder|informar|dizer)|pode pular)"
)
YES = {"sim", "pode", "quero", "quero sim", "pode ser", "com certeza"}


def next_question(profile: LeadProfile, *keys: str) -> str:
    for key in keys:
        if key in profile.asked:
            continue
        if key == "trade_in_vehicle":
            if profile.trade_in_model and profile.trade_in_year:
                continue
        elif key == "trade_in":
            if profile.trade_in_interest is not None:
                continue
        elif key == "test_drive":
            if profile.next_step or profile.visit_interest is not None:
                continue
        elif getattr(profile, key, None) is not None:
            continue
        profile.asked.append(key)
        profile.pending_question = key
        return QUESTIONS[key]
    return ""


def observe_details(profile: LeadProfile, raw: str) -> str | None:
    """Record only express preferences. Returns the main fact for this turn."""
    text = norm(raw).strip("!.? ")
    pending = profile.pending_question
    if pending in QUESTIONS and DECLINE.fullmatch(text):
        profile.pending_question = None
        return "declined"
    payment = re.fullmatch(
        r"(?:(?:vou|quero|pretendo) (?:pagar )?|(?:penso em|prefiro) )?"
        r"(a vista|financiar|financiamento|consorcio)",
        text,
    )
    if payment:
        profile.payment_method = {
            "a vista": "à vista",
            "financiar": "financiamento",
            "financiamento": "financiamento",
            "consorcio": "consórcio",
        }[payment[1]]
        profile.pending_question = None
        return "payment_method"
    used = re.fullmatch(
        r"(?:(?:eu )?tenho (?:um |uma )?)?"
        r"([a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*){0,4}) ((?:19|20)\d{2})"
        r"(?: (?:pra|para) (?:dar |por |colocar )?na troca| na troca)?",
        text,
    )
    if used and (pending == "trade_in_vehicle" or "troca" in text):
        year = int(used[2])
        if 1950 <= year <= date.today().year + 1:
            profile.trade_in_interest = True
            profile.trade_in_model, profile.trade_in_year = used[1].title(), year
            profile.pending_question = None
            return "trade_in_vehicle"
    if re.fullmatch(
        r"(?:(?:eu )?(?:quero|vou|pretendo|penso em) )?"
        r"(?:dar|usar|colocar) (?:o |um )?(?:meu )?(?:usado|carro atual|carro|veiculo)"
        r" (?:de entrada|na troca|como entrada)",
        text,
    ):
        profile.trade_in_interest = True
        profile.pending_question = None
        return "trade_in"
    if pending in {"trade_in", "trade_in_vehicle"} and text in {"nao", "nao tenho", *YES}:
        profile.trade_in_interest = text in YES
        profile.pending_question = None
        return "trade_in"
    timelines = {
        "este mes": "este mês",
        "esse mes": "este mês",
        "esse mes ainda": "este mês",
        "este mes ainda": "este mês",
        "ate 3 meses": "até 3 meses",
        "ate tres meses": "até 3 meses",
        "so pesquisando": "só pesquisando",
        "to so pesquisando": "só pesquisando",
        "to so pesquisando por enquanto": "só pesquisando",
        "estou so pesquisando": "só pesquisando",
    }
    if text in timelines:
        profile.purchase_timeline = timelines[text]
        profile.pending_question = None
        return "purchase_timeline"
    if pending in {"test_drive", "visit"} and text in {"nao", "agora nao", *YES}:
        profile.pending_question = None
        profile.visit_interest = text in YES
        if profile.visit_interest:
            profile.next_step = "test drive" if pending == "test_drive" else "visita"
        return "test_drive" if pending == "test_drive" else "visit"
    if re.fullmatch(
        r"(?:quero|gostaria de) (?:fazer |marcar |agendar )?(?:um )?test[ -]?drive", text
    ):
        profile.next_step, profile.visit_interest = "test drive", True
        return "test_drive"
    if not profile.city and (
        pending == "city"
        or (
            profile.next_step in {"visita", "test drive"}
            and pending == "visit_preference"
            and ("," in text or text.startswith(("em ", "moro em ")))
        )
    ):
        city = re.fullmatch(r"(?:em |moro em )?([a-z]+(?:[ -][a-z]+){0,3})(?:, .+)?", text)
        if city and not re.search(
            r"\b(?:sim|nao|hoje|amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo|"
            r"manha|tarde|noite|quero|tenho|consultor|fotos|preco|autonomia|recarga|bolo)\b",
            city[1],
        ):
            profile.city = city[1].title()
            profile.pending_question = None
            return "city"
    passengers = re.fullmatch(
        r"(?:(?:viajamos|somos|costumamos ir) em )?(\d{1,2})(?: pessoas)?", text
    )
    if passengers and (pending == "passengers" or "pessoas" in text):
        count = int(passengers[1])
        if 1 <= count <= 20:
            profile.passengers = count
            profile.pending_question = None
            return "passengers"
    return None


def qualification_reply(profile: LeadProfile, observed: str, raw: str) -> str:
    if observed == "declined":
        return "Tudo bem, seguimos sem essa informação."
    if observed == "payment_method":
        body = "Entendi como você pensa em fazer a compra."
        question = next_question(profile, "trade_in", "purchase_timeline")
    elif observed == "trade_in_vehicle":
        body = (
            f"Anotei o {profile.trade_in_model} {profile.trade_in_year}. "
            "A avaliação é feita presencialmente na loja."
        )
        question = next_question(profile, "purchase_timeline", "test_drive")
    elif observed == "trade_in":
        body = (
            "A equipe da loja faz a avaliação presencialmente."
            if profile.trade_in_interest
            else "Certo, sem carro na troca."
        )
        question = next_question(
            profile, "trade_in_vehicle" if profile.trade_in_interest else "purchase_timeline"
        )
    elif observed == "purchase_timeline":
        if profile.purchase_timeline == "só pesquisando":
            return "Tranquilo, sem pressa. Quer que eu compare o B10 e o C10?"
        body = f"Entendi, você está pensando na compra {profile.purchase_timeline}."
        question = next_question(profile, "test_drive")
    elif observed == "test_drive":
        if profile.visit_interest is False:
            return "Tudo bem. Podemos continuar explorando as versões por aqui."
        body = "Anotei seu interesse no test drive. A loja precisa confirmar o horário."
        question = next_question(profile, "city", "visit_preference")
    elif observed == "visit":
        if profile.visit_interest is False:
            return "Tudo bem. Podemos continuar vendo os veículos por aqui."
        body = "Anotei seu interesse em visitar a loja."
        question = next_question(profile, "visit_preference")
    elif observed == "city":
        _, sep, preference = raw.partition(",")
        if sep and profile.next_step:
            from app.agent.consultative import observe

            profile.pending_question = "visit_preference"
            observe(profile, preference.strip())
        body = f"Anotei {profile.city} como cidade de preferência."
        if profile.visit_preference:
            body += (
                " Também anotei sua preferência de dia e período. "
                "O test drive ainda depende de confirmação da loja."
                if profile.next_step == "test drive"
                else " A preferência de visita ficou anotada para confirmação da loja."
            )
            if (
                not profile.prefers_chat
                and not profile.handoff_offer_made
                and profile.consent == "not_requested"
            ):
                profile.handoff_offer_made = profile.handoff_offer_pending = True
                profile.pending_question = "handoff_offer"
                return body + " Quer que um consultor confirme o horário com você?"
        question = next_question(profile, "visit_preference")
    else:
        body = f"Vou considerar {profile.passengers} pessoas nas suas viagens."
        question = ""
    return body + (" " + question if question else "")
