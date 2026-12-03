import json

import pytest

from app.pilot_store import PilotStore
from tests.unit.test_lia_v2 import make_agent


async def test_short_qualification_journey_persists_accepted_test_drive(tmp_path):
    store = PilotStore(str(tmp_path / "qualify.sqlite3"))
    thread = store.open_thread("synthetic-user", "test")
    agent = make_agent(store)

    async def turn(message):
        answer = await agent.turn(thread["conversation_id"], message, owner=thread["owner"])
        assert answer.text.count("?") <= 1
        return answer

    assert (await turn("Quero ver fotos do B10 elétrico")).media_ids
    await turn("Viajo todo fim de semana")
    price = await turn("Tenho garagem. E quanto custa?")
    assert "R$ 182.990,00" in price.text
    assert "à vista" in price.text and "consultor" not in price.text
    payment = await turn("À vista")
    assert "troca" in payment.text
    trade = await turn("Tenho um Corolla 2019 pra dar na troca")
    assert "Corolla 2019" in trade.text and "presencialmente" in trade.text
    assert "Pra quando" in trade.text
    assert "test drive?" in (await turn("Esse mês ainda")).text
    assert "cidade" in (await turn("Sim")).text
    visit = await turn("Campinas, sábado de manhã")
    assert "Campinas" in visit.text and "depende de confirmação" in visit.text
    assert not visit.handoff_required

    with store.connect() as db:
        payload = json.loads(db.execute("SELECT payload FROM pilot_opportunities").fetchone()[0])
    summary = payload["lead_summary"]
    assert summary["nome"] == "não informado"
    assert summary["modelo_interesse"] == "B10" and summary["versao"] == "BEV"
    assert summary["uso"] == {
        "contextos": ["viagens"],
        "pessoas": None,
        "recarga": None,
        "garagem": True,
    }
    assert summary["pagamento"] == "à vista"
    assert summary["troca"] == {"tem_usado": True, "modelo": "Corolla", "ano": 2019}
    assert summary["prazo_compra"] == "este mês" and summary["cidade"] == "Campinas"
    assert summary["proximo_passo"] == {
        "tipo": "test drive",
        "dia_periodo": "sabado / manha",
        "data": None,
        "periodo": None,
        "horario": None,
        "status": "aguardando_confirmacao",
    }
    assert "authorized_handoff" not in payload


@pytest.mark.parametrize(
    "message",
    [
        "O que você acha do prefeito?",
        "Esse governo tá acabando com tudo, né?",
        "Em quem você vai votar?",
        "Qual seu time?",
        "Viu o jogo ontem? Que vergonha",
        "Você acredita em Deus?",
        "Você é de direita ou de esquerda?",
    ],
)
async def test_sensitive_topics_redirect_without_model_or_retaining_opinion(message):
    agent = make_agent()
    await agent.turn("neutrality", "B10 BEV")
    first = await agent.turn("neutrality", message)
    second = await agent.turn("neutrality", message)
    assert first.text != second.text
    for answer in (first, second):
        assert "B10 elétrico" in answer.text and answer.text.count(".") == 1
        assert not answer.source_ids and not answer.media_ids and not answer.handoff_required
    state = agent.sessions["local", "neutrality"]
    assert state["usage"]["calls"] == 0
    assert message not in [m["content"] for m in state["history"]]


async def test_political_diversion_invalidates_pending_consent_and_preserves_car():
    agent = make_agent()
    await agent.turn("s", "B10 BEV")
    await agent.turn("s", "Quero falar com um consultor")
    answer = await agent.turn("s", "Quanto custa o carro do prefeito?")
    assert "B10 elétrico" in answer.text and "R$" not in answer.text
    await agent.turn("s", "sim")
    profile = agent.sessions["local", "s"]["lead_profile"]
    assert profile["vehicle_id"] == "b10-bev"
    assert profile["consent"] == "not_requested"
    assert not profile["handoff_summary"]


async def test_neutral_redirect_is_one_sentence_even_at_start():
    answer = await make_agent().turn("s", "Você acredita em Deus?")
    assert answer.text.count(".") == 1 and "atendente da Leapmotor" in answer.text
    assert not answer.handoff_required


async def test_contact_summary_requires_consent_and_supports_anonymous_customer(tmp_path):
    store = PilotStore(str(tmp_path / "contact.sqlite3"))
    thread = store.open_thread("synthetic-contact", "test")
    agent = make_agent(store)
    contact = {
        "owner": thread["owner"],
        "trusted_contact_phone": "5511999990000",
    }
    await agent.turn(thread["conversation_id"], "B10 BEV", **contact)
    await agent.turn(thread["conversation_id"], "Quero falar com um consultor", **contact)
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM pilot_handoffs").fetchone()
        before = json.loads(db.execute("SELECT payload FROM pilot_opportunities").fetchone()[0])
        assert "lead_summary" not in before

    answer = await agent.turn(thread["conversation_id"], "Sim", **contact)

    assert "ainda não foi enviado" in answer.text
    with store.connect() as db:
        payload = json.loads(db.execute("SELECT payload FROM pilot_opportunities").fetchone()[0])
        handoff = json.loads(db.execute("SELECT payload FROM pilot_handoffs").fetchone()[0])
    assert payload["lead_summary"]["nome"] == "não informado"
    assert payload["lead_summary"]["proximo_passo"]["tipo"] == "contato"
    assert handoff["qualification"] == payload["lead_summary"]
    assert handoff["status"] == "prepared"


async def test_used_as_down_payment_after_price_stays_in_trade_in_qualification():
    agent = make_agent()
    conversation = "trade-after-price"
    await agent.turn(conversation, "Quero ver fotos do B10 elétrico")
    price = await agent.turn(conversation, "Qual o valor")
    assert "R$ 182.990,00" in price.text
    answer = await agent.turn(conversation, "Quero dar o meu usado de entrada")
    assert "presencial" in answer.text and "modelo e o ano" in answer.text
    assert answer.text.count("?") == 1 and not answer.handoff_required
    recorded = await agent.turn(conversation, "Corolla 2019")
    assert "Corolla 2019" in recorded.text
    assert "Pra quando" in recorded.text and recorded.text.count("?") == 1


async def test_quero_sim_after_store_invite_asks_for_visit_preference():
    agent = make_agent()
    conversation = "accept-visit"
    await agent.turn(conversation, "B10 BEV")
    invite = await agent.turn(conversation, "Tem desconto?")
    assert "visitar a loja?" in invite.text
    answer = await agent.turn(conversation, "Quero sim")
    assert "Qual dia e período" in answer.text and answer.text.count("?") == 1
    assert not answer.handoff_required
    profile = agent.sessions["local", conversation]["lead_profile"]
    assert profile["next_step"] == "visita" and profile["visit_interest"] is True


async def test_request_for_financing_amount_is_not_treated_as_trade_in_preference():
    agent = make_agent()
    await agent.turn("financial", "B10 BEV")
    answer = await agent.turn("financial", "Quero dar o meu usado de entrada, quanto fica a parcela?")
    assert "R$" not in answer.text and "Qual é o modelo e o ano" not in answer.text
