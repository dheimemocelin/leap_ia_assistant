"""Approved starting prices per version, loaded from the single reviewed price table.

The model-level "a partir de" is the lowest version price, so "Quanto custa o B10?" and
"Quanto custa o B10 elétrico?" never contradict each other.
"""

import json
import re
from pathlib import Path

PRICE_TABLE_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "validation" / "pricing" / "starting-prices.json"
)


def amount(value: str) -> int:
    return int(re.sub(r"\D", "", value))


def load_price_table(path: Path = PRICE_TABLE_PATH) -> tuple[dict[str, dict[str, str]], str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    prices = data["prices"]
    if not prices or not all(
        re.fullmatch(r"[A-Z]\d{2}", model)
        and versions
        and set(versions) <= {"BEV", "REEV"}
        and all(re.fullmatch(r"R\$ \d{1,3}(?:\.\d{3})*,\d{2}", v) for v in versions.values())
        for model, versions in prices.items()
    ):
        raise ValueError("Invalid approved price table")
    return {m: dict(v) for m, v in prices.items()}, data["source_id"]


VERSION_PRICES, PRICE_SOURCE = load_price_table()
# Model-level "a partir de": the lowest approved version price.
APPROVED_PRICES = {m: min(v.values(), key=amount) for m, v in VERSION_PRICES.items()}
POWERTRAIN_LABELS = {"BEV": "elétrico", "REEV": "ultra-híbrido"}
STORE_CONFIRMATION = "sujeito a confirmação na loja."
FINANCING = "A simulação de parcelas é feita na loja. "
CONSULTANT = " Se quiser, posso te colocar em contato com um consultor para confirmar o valor."
PRICE_INVITE = "Quer passar lá pra ver de perto?"
PAYMENT_QUESTION = "Você pensa em pagar à vista, financiar ou usar consórcio?"
TRADE_IN_QUESTION = "Você pensa em dar um carro na troca?"
PRICE_QUALIFICATION_QUESTIONS = (PAYMENT_QUESTION, TRADE_IN_QUESTION)

POWERTRAIN = r"bev|reev|eletric[oa]|(?:ultra[- ]?)?hibrid[oa]"
PRICE_QUESTION = re.compile(
    r"(?:e )?(?:quanto (?:custa|ta|esta|fica)|(?:qual )?(?:o )?(?:preco|valor))"
    r"(?: del[ea]| (?:do|da|o|a) (?:leapmotor )?(?:(?P<model>b\d{2}|c\d{2}|carro|modelo)"
    rf"(?: (?P<powertrain>{POWERTRAIN}))?|(?P<powertrain_only>{POWERTRAIN})))?"
)
FINANCING_QUESTION = re.compile(
    r"(?:qual (?:a )?)?(?:parcela|parcelas|financiamento) (?:do|da) "
    rf"(?:leapmotor )?(?P<model>b10|c10)(?: (?P<powertrain>{POWERTRAIN}))?(?: em \d+\s*x)?"
)
# Any commercial money question the funnel answers with the table price and a visit invite.
MONEY_QUESTION = re.compile(
    r"\b(?:quanto (?:custa|fica|sai|ta|esta)|preco|valor|parcelas?|financ\w*|entrada|"
    r"juros|prestac\w*|\d{1,3}\s*x)\b"
)
CHARGING_THEN_PRICE = re.compile(
    r"(?P<setting>(?:eu )?tenho garagem|posso (?:carregar|recarregar) em casa)"
    r"[.!?,;]+\s+(?P<question>.+)"
)


def starting_price_text(
    model, *, powertrain=None, financing=False, offer=False, question="", invite=False
):
    """Fixed wording: the version price when the powertrain is known, else the model's lowest."""
    if model and powertrain in VERSION_PRICES.get(model, {}):
        amounts = (
            f"{model} {POWERTRAIN_LABELS[powertrain]} a partir de "
            f"{VERSION_PRICES[model][powertrain]}"
        )
    else:
        models = (model,) if model else tuple(APPROVED_PRICES)
        amounts = " e ".join(f"{m} a partir de {APPROVED_PRICES[m]}" for m in models)
    return (
        (FINANCING if financing else "")
        + amounts + ", " + STORE_CONFIRMATION
        + (CONSULTANT if offer else "")
        + (" " + question if question else "")
        + (" " + PRICE_INVITE if invite else "")
    )


def is_approved_price_response(data):
    if (
        data.get("confidence") != "grounded"
        or data.get("source_ids") != [PRICE_SOURCE]
        or data.get("handoff_required")
        or data.get("media_ids")
    ):
        return False
    text = re.sub(
        r"^(?:(?:Olá|Oi|Opa)[!,] )?Sou a Lia, (?:atendente da Leapmotor|"
        r"assistente virtual d(?:a Leapmotor|e IA de pré-vendas Leapmotor))\. ",
        "",
        data["text"],
    )
    return any(
        text == starting_price_text(
            model,
            powertrain=powertrain,
            financing=financing,
            offer=offer,
            question=question,
            invite=invite,
        )
        for model in (None, *APPROVED_PRICES)
        for powertrain in ((None, *VERSION_PRICES[model]) if model else (None,))
        for financing in (False, True)
        for offer in (False, True)
        for invite in (False, True)
        for question in ("", *PRICE_QUALIFICATION_QUESTIONS)
        if not (offer and question) and not (invite and (offer or question))
    )
